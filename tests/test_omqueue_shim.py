# Copyright (c) 2026 Otávio Miranda
"""scripts/omqueue on a host whose bq runs on omq: scripts/omqueue_shim answers.

Every case goes through the real wrapper. tests/fake_omq.py plays omq, and a fake
node plays the old CLI: it logs its arguments and answers what the case gave it.
tests/fixtures/omqueue_recorded.json holds what the real OMQueue printed for the
same Jobs and Schedules, so a shape that drifts from it fails here.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from typing import Any, cast

Json = dict[str, Any]

REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPTS = REPOSITORY / "scripts"
OMQUEUE = SCRIPTS / "omqueue"
FAKE_OMQ = REPOSITORY / "tests" / "fake_omq.py"
RECORDED: Json = json.loads(
  (REPOSITORY / "tests" / "fixtures" / "omqueue_recorded.json").read_text("utf-8")
)
SUCCEEDED, FAILED, UNKNOWN, QUEUED, RUNNING = (
  f"019b0000-0000-7000-8000-00000000000{n}" for n in range(1, 6)
)
CRON, ONCE = (f"019b0000-0000-7000-9000-00000000000{n}" for n in range(1, 3))
OLD_ID = "77777777-7777-4777-8777-777777777777"
STDOUT = "wrote /home/me/report.md\n"
STDERR = "step one\nstep two\nlast line\n"
TRIGGER = {
  "executable": "/home/me/bin/report",
  "arguments": ["--draft"],
  "workingDirectory": "/home/me/site",
  "ollamaEnvironment": {"OLLAMA_HOST": "127.0.0.1:11434"},
}
BY_BQ = {
  "command": {
    "executable": "/home/me/dotfiles/scripts/bq",
    "arguments": ["--internal-run"],
    "workingDirectory": "/home/me",
  },
  "stdin": json.dumps(TRIGGER),
}
HEALTHY: Json = {
  "healthy": True,
  "problems": [],
  "loopRunning": True,
  "queued": 1,
  "running": 1,
  "capacity": 4,
  "version": "0.1.0",
}


def recorded_job(index: int, job_id: str, **more: Any) -> Json:  # noqa: ANN401
  """The omq Job that did what the recorded OMQueue Job did."""
  row = RECORDED["job list --json"]["jobs"][index]
  attempt = row["latestAttempt"]
  return {
    "jobId": job_id,
    "state": row["state"],
    "label": row["label"],
    "concurrencyKey": row["concurrencyKey"],
    "createdAt": row["createdAt"],
    "startedAt": attempt["claimedAt"],
    "finishedAt": attempt["finishedAt"],
    "origin": {"kind": "manual"},
    "timeoutMs": None,
    "outcome": {
      "code": attempt["outcomeCode"],
      "reason": None,
      "exitCode": None,
      "exitSignal": None,
      "diagnostic": "",
    },
    **BY_BQ,
    **more,
  }


def outcome(code: str, diagnostic: str, exit_code: int | None = None) -> Json:
  return {
    "code": code,
    "reason": None if exit_code is not None else "host_reboot",
    "exitCode": exit_code,
    "exitSignal": None,
    "diagnostic": diagnostic,
  }


def queue() -> Json:
  """The recorded Jobs and Schedules, plus one Job queued and one running."""
  origin = {
    "kind": "schedule",
    "scheduleId": CRON,
    "scheduledAt": "2026-06-18T12:00:00Z",
    "localMinute": "2026-06-18T09:00",
    "timeZone": "America/Sao_Paulo",
    "latenessMs": 0,
  }
  exited = outcome("COMMAND_EXITED_NONZERO", "Command exited with status 1.", 1)
  lost = outcome("EXECUTION_OUTCOME_UNKNOWN", "The host restarted while it ran.")
  waiting: Json = {
    "state": "queued",
    "label": None,
    "concurrencyKey": None,
    "startedAt": None,
    "finishedAt": None,
    "outcome": None,
  }
  started = {"state": "running", "startedAt": "2026-06-22T13:00:02.000Z"}
  return {
    "jobs": [
      recorded_job(0, SUCCEEDED, origin=origin),
      recorded_job(1, FAILED, out=STDOUT, err=STDERR, outcome=exited),
      recorded_job(2, UNKNOWN, origin=origin, timeoutMs=120_000, outcome=lost),
      recorded_job(0, QUEUED, **waiting, createdAt="2026-06-22T13:00:01.000Z"),
      recorded_job(
        0,
        RUNNING,
        **{**waiting, **started, "label": "long"},
        createdAt="2026-06-22T13:00:00.000Z",
        out="so far\n",
      ),
    ],
    "schedules": [
      {
        "scheduleId": CRON,
        "status": "enabled",
        "label": "tick",
        "cron": "*/5 * * * *",
        "timeZone": "America/Sao_Paulo",
        "concurrencyKey": "tick",
        "timeoutMs": 120_000,
        "createdAt": "2026-06-11T09:00:00.100Z",
        **BY_BQ,
      },
      {
        "scheduleId": ONCE,
        "status": "enabled",
        "label": "renewal",
        "at": "2030-01-02T12:00:00Z",
        "concurrencyKey": None,
        "timeoutMs": None,
        "createdAt": "2026-06-10T09:00:00.100Z",
        **BY_BQ,
      },
    ],
    "status": HEALTHY,
  }


def missing(recorded: Any, answer: Any, path: str = "") -> set[str]:  # noqa: ANN401
  """Paths where the answer lacks a recorded key, or holds another type there."""
  if isinstance(recorded, dict) and isinstance(answer, dict):
    ours = cast("Json", answer)
    lost: set[str] = set()
    for key, value in cast("Json", recorded).items():
      name = f"{path}.{key}"
      lost |= missing(value, ours[key], name) if key in ours else {name}
    return lost
  if isinstance(recorded, list) and isinstance(answer, list):
    pairs = zip(cast("list[Any]", recorded), cast("list[Any]", answer))
    return {gap for ours, theirs in pairs for gap in missing(ours, theirs, path)}
  same_type = type(cast("object", recorded)) is type(cast("object", answer))
  return set() if same_type else {path}


def anonymous(line: str) -> str:
  """A human line without its ids, which are the only thing meant to differ."""
  line = re.sub(r"definition=\S+", "definition=D", line)
  return re.sub(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}(-[12])?", "ID", line)


class ShimCase(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    self.config = self.root / "home" / ".config" / "bq" / "config.json"
    self.config.parent.mkdir(parents=True)
    self.config.write_text('{\n  "engine": "omq",\n  "definitionId": "d"\n}\n')
    self.state = self.root / "omq.json"
    self.write_queue(queue())
    self.old_answers = self.root / "old-answers.json"
    self.old_answers.write_text("{}", encoding="utf-8")
    self.old_log = self.root / "old.jsonl"
    self.old_database = self.root / "state" / "omqueue" / "queue.sqlite3"
    self.old_database.parent.mkdir(parents=True)
    self.old_database.touch()

    entrypoint = self.root / "repo" / "dist" / "src" / "bin.js"
    entrypoint.parent.mkdir(parents=True)
    entrypoint.write_text(
      textwrap.dedent(
        """\
        import json, os, sys
        arguments = sys.argv[1:]
        with open(os.environ["OLD_LOG"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(arguments) + "\\n")
        with open(os.environ["OLD_ANSWERS"], encoding="utf-8") as handle:
            answers = json.load(handle)
        answer = answers.get(" ".join(arguments))
        if answer is None:
            sys.exit("JOB_NOT_FOUND: Job does not exist.")
        print(answer)
        """
      ),
      encoding="utf-8",
    )
    tools = self.root / "bin"
    tools.mkdir()
    node = tools / "node"
    node.write_text(
      f'#!/bin/sh\n[ "$1" = -p ] && exec echo 24\nexec "{sys.executable}" "$@"\n'
    )
    node.chmod(0o755)
    self.environment = {
      **os.environ,
      "HOME": str(self.config.parents[2]),
      "PATH": f"{tools}:{SCRIPTS}:{os.environ['PATH']}",
      "XDG_STATE_HOME": str(self.root / "state"),
      "OMQUEUE_REPO": str(self.root / "repo"),
      "OLD_LOG": str(self.old_log),
      "OLD_ANSWERS": str(self.old_answers),
      "BQ_OMQ": str(FAKE_OMQ),
      "FAKE_OMQ_STATE": str(self.state),
    }
    self.environment.pop("OMQUEUE_ENGINE", None)

  def write_queue(self, state: Json) -> None:
    self.state.write_text(json.dumps(state), encoding="utf-8")

  def read_queue(self) -> Json:
    return cast("Json", json.loads(self.state.read_text(encoding="utf-8")))

  def answer_old(self, answers: dict[str, str]) -> None:
    self.old_answers.write_text(json.dumps(answers), encoding="utf-8")

  def run_command(
    self, *command: str, **environment: str
  ) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      command,
      capture_output=True,
      text=True,
      env={**self.environment, **environment},
      stdin=subprocess.DEVNULL,
      timeout=60,
      check=False,
    )

  def omqueue(
    self, *arguments: str, **environment: str
  ) -> subprocess.CompletedProcess[str]:
    return self.run_command(str(OMQUEUE), *arguments, **environment)

  def text(self, *arguments: str) -> str:
    result = self.omqueue(*arguments)
    self.assertEqual((result.returncode, result.stderr), (0, ""), arguments)
    return result.stdout

  def json(self, *arguments: str) -> Json:
    return cast("Json", json.loads(self.text(*arguments)))

  def error(self, *arguments: str) -> Json:
    result = self.omqueue(*arguments, "--json")
    self.assertEqual((result.returncode, result.stdout), (2, ""), arguments)
    answer = cast("Json", json.loads(result.stderr))
    self.assertFalse(answer["ok"])
    self.assertEqual(
      set(answer["error"]), {"code", "message", "evidence", "nextAction"}
    )
    return cast("Json", answer["error"])

  def calls(self, path: Path) -> list[list[str]]:
    if not path.exists():
      return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

  def old_calls(self) -> list[list[str]]:
    return self.calls(self.old_log)

  def omq_calls(self) -> list[list[str]]:
    return self.calls(Path(f"{self.state}.calls"))


class EngineChoiceTests(ShimCase):
  def test_only_the_omq_engine_changes_the_wrapper(self) -> None:
    self.answer_old({"status": "the old CLI"})
    for config in (None, "", '{"definitionId": "d"}', '{"engine": "omqueue"}'):
      with self.subTest(config=config):
        self.config.unlink(missing_ok=True)
        if config is not None:
          self.config.write_text(config)
        self.assertEqual(self.text("status"), "the old CLI\n")
    self.assertEqual(self.omq_calls(), [])

    for config in ('{"engine": "omq"}', '{"engine":"omq"}', '{\n"engine"\n:\t"omq"}'):
      with self.subTest(config=config):
        self.config.write_text(config)
        self.assertIn("(omq)", self.text("status"))

  def test_the_old_cli_stays_within_reach(self) -> None:
    self.answer_old({"job retry x": "retried"})
    result = self.omqueue("job", "retry", "x", OMQUEUE_ENGINE="omqueue")
    self.assertEqual((result.returncode, result.stdout), (0, "retried\n"))
    self.assertEqual(self.omq_calls(), [])

  def test_a_missing_omq_is_an_error_not_the_old_queue(self) -> None:
    result = self.omqueue("job", "list", BQ_OMQ="/nowhere/omq")
    self.assertEqual((result.returncode, result.stdout), (2, ""))
    self.assertIn("omq not found: /nowhere/omq", result.stderr)
    self.assertEqual(self.old_calls(), [])

  def test_a_failing_omq_is_an_error_not_the_old_queue(self) -> None:
    broken = self.root / "broken"
    broken.write_text("#!/bin/sh\necho 'omq: state directory unreadable' >&2\nexit 1\n")
    broken.chmod(0o755)
    for arguments in (["job", "inspect", FAILED], ["jobs", "--label", "x"], ["status"]):
      with self.subTest(arguments=arguments):
        result = self.omqueue(*arguments, BQ_OMQ=str(broken))
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("state directory unreadable", result.stderr)
    self.assertEqual(self.old_calls(), [])

  def test_what_the_shim_does_not_answer_is_refused(self) -> None:
    for arguments in (
      ["trigger", "definition", "--input", "-"],
      ["schedule", "apply", "file"],
      ["schedule", "enable", CRON],
      ["definition", "apply", "file"],
      ["job", "retry", FAILED],
      ["job", "list", "--unknown-option"],
      ["job", "inspect"],
      ["jobs", "--all", "--state", "failed"],
      ["jobs", "--limit", "0"],
      ["jobs", "--state", "lost"],
      ["output", "read", f"{FAILED}-1"],
    ):
      with self.subTest(arguments=arguments):
        error = self.error(*arguments)
        self.assertEqual(error["code"], "CLI_USAGE_INVALID")
        self.assertIn("OMQUEUE_ENGINE=omqueue", error["nextAction"])
    self.assertEqual(self.old_calls(), [])

  def test_help_and_completion(self) -> None:
    self.answer_old({"completion zsh": "#compdef omqueue"})
    self.assertEqual(self.text("completion", "zsh"), "#compdef omqueue\n")
    self.assertIn("from omq", self.text("--help"))


class RecordedShapeTests(ShimCase):
  """The shim's answers against the ones recorded from the real OMQueue."""

  def assert_shape(self, recorded: str, answer: Json, gaps: set[str]) -> None:
    self.assertEqual(missing(RECORDED[recorded], answer), gaps)

  def test_job_lists(self) -> None:
    ended = ["--state", "succeeded,failed,unknown"]
    listed = self.json("job", "list", *ended, "--json")
    self.assert_shape("job list --json", listed, set())
    self.assertEqual(
      [job["jobId"] for job in listed["jobs"]], [SUCCEEDED, FAILED, UNKNOWN]
    )
    lines = self.text("job", "list", *ended).splitlines()
    self.assertEqual(
      [anonymous(line) for line in lines[:-2]],
      [anonymous(line) for line in RECORDED["job list"]],
    )
    self.assertEqual(lines[-2], "Has more: false")

  def test_job_inspect(self) -> None:
    # omq has no input schema, no output quota and no digests of its output.
    snapshot = ".job.snapshot.definition"
    streams = [f".job.attempts.output.{name}" for name in ("stdout", "stderr")]
    gaps = {
      *(f"{snapshot}.{key}" for key in ("triggerInputSchema", "resourceLimits")),
      *(f"{stream}.{key}" for stream in streams for key in ("sha256", "expiresAt")),
    }
    failed = self.json("job", "inspect", FAILED, "--json")
    self.assert_shape("job inspect FAILED --json", failed, gaps)
    unknown = self.json("job", "inspect", UNKNOWN, "--json")
    self.assert_shape(
      "job inspect UNKNOWN --json", unknown, {*gaps, ".job.executionTimeout"}
    )

    recorded = RECORDED["job inspect FAILED --json"]["job"]
    [ours], [theirs] = failed["job"]["attempts"], recorded["attempts"]
    self.assertEqual(ours["outcome"], theirs["outcome"])
    self.assertEqual(failed["job"]["snapshot"]["triggerInput"], TRIGGER)
    self.assertTrue(failed["job"]["deadLetter"])
    for stream in ("stdout", "stderr"):
      for key in ("totalBytes", "omittedBytes", "first", "tail", "availability"):
        self.assertEqual(ours["output"][stream][key], theirs["output"][stream][key])
    [lost] = unknown["job"]["attempts"]
    self.assertEqual(lost["outcome"]["terminationEvidence"], "host_reboot")
    self.assertEqual(
      unknown["job"]["job"]["origin"]["scheduledAt"], "2026-06-18T12:00:00.000Z"
    )

  def test_schedules(self) -> None:
    listed = self.json("schedules", "--json")
    self.assert_shape("schedules --json", listed, set())
    self.assertEqual(listed, self.json("--json", "schedule", "list"))
    lines = self.text("schedules").splitlines()
    self.assertEqual(
      [anonymous(line) for line in lines[:-2]],
      [anonymous(line) for line in RECORDED["schedules"]],
    )
    inspected = self.json("schedule", "inspect", CRON, "--json")
    self.assert_shape("schedule inspect CRON --json", inspected, set())
    exported = self.json("schedule", "export", CRON)
    recorded = RECORDED["schedule export CRON"]
    self.assertEqual(exported, {**recorded, "definitionId": f"omq-schedule-{CRON}"})
    wrapped = self.json("schedule", "export", CRON, "--json")
    self.assert_shape("schedule export CRON --json", wrapped, set())

  def test_definitions(self) -> None:
    schedule = self.json("schedule", "export", CRON)
    definition_id = schedule["definitionId"]
    inspected = self.json("definition", "inspect", definition_id, "--json")
    lacks = {"triggerInputSchema", "resourceLimits"}
    self.assert_shape(
      "definition inspect CRON --json",
      inspected,
      {f".definition.{key}" for key in lacks},
    )
    exported = self.json("definition", "export", definition_id)
    recorded = RECORDED["definition export CRON"]
    self.assertEqual(
      {key: value for key, value in recorded.items() if key not in lacks},
      {**exported, "command": recorded["command"]},
    )

  def test_output_follow(self) -> None:
    lines = self.text("output", "follow", FAILED, "--json").splitlines()
    chunks = [cast("Json", json.loads(line)) for line in lines]
    chunks.sort(key=lambda chunk: chunk["output"]["stream"], reverse=True)
    recorded = RECORDED["output follow FAILED --json"]
    self.assertEqual(missing(recorded, chunks), set())
    self.assertEqual(
      [chunk["output"]["payload"] for chunk in chunks],
      [chunk["output"]["payload"] for chunk in recorded],
    )


class JobTests(ShimCase):
  def test_defaults_follow_each_listing(self) -> None:
    ids = [QUEUED, RUNNING, SUCCEEDED, FAILED, UNKNOWN]
    for arguments, expected in (
      (["job", "list"], ids),
      (["jobs", "--all"], ids),
      (["jobs"], [QUEUED, RUNNING, UNKNOWN]),
      (["jobs", "--all", "--concurrency-key", "tick"], [SUCCEEDED, UNKNOWN]),
      (["job", "list", "--state", "failed,retry_wait"], [FAILED]),
      (["job", "list", "--state", "retry_wait,cancel_requested"], []),
    ):
      with self.subTest(arguments=arguments):
        jobs = self.json(*arguments, "--json")["jobs"]
        self.assertEqual([job["jobId"] for job in jobs], expected)

  def test_a_queued_job_has_no_attempt_and_a_running_one_no_end(self) -> None:
    queued, running = self.json("jobs", "--limit", "2", "--json")["jobs"]
    self.assertIsNone(queued["latestAttempt"])
    self.assertNotIn("label", queued)
    self.assertEqual(running["latestAttempt"]["state"], "running")
    self.assertNotIn("finishedAt", running["latestAttempt"])
    self.assertEqual(
      self.json("job", "inspect", QUEUED, "--json")["job"]["attempts"], []
    )
    [attempt] = self.json("job", "inspect", RUNNING, "--json")["job"]["attempts"]
    self.assertNotIn("outcome", attempt)
    self.assertEqual(attempt["output"]["stdout"]["first"]["text"], "so far\n")
    for job_id in (QUEUED, RUNNING):
      self.assertIn(job_id, self.text("job", "inspect", job_id))

  def test_pages_cover_everything_once(self) -> None:
    for command, key, id_key in (
      (["job", "list"], "jobs", "jobId"),
      (["schedule", "list"], "schedules", "scheduleId"),
    ):
      seen: list[str] = []
      cursor: list[str] = []
      while True:
        answer = self.json(*command, "--limit", "1", "--json", *cursor)
        seen += [row[id_key] for row in answer[key]]
        if not answer["hasMore"]:
          self.assertNotIn("nextCursor", answer)
          break
        cursor = ["--cursor", answer["nextCursor"]]
      everything = self.json(*command, "--json")[key]
      self.assertEqual(seen, [row[id_key] for row in everything])
    self.assertEqual(
      self.error("jobs", "--cursor", OLD_ID)["code"], "CLI_USAGE_INVALID"
    )

  def test_a_timeout_is_its_own_attempt_state(self) -> None:
    state = queue()
    state["jobs"][1]["outcome"]["code"] = "EXECUTION_TIMED_OUT"
    self.write_queue(state)
    [attempt] = self.json("job", "inspect", FAILED, "--json")["job"]["attempts"]
    self.assertEqual(attempt["state"], "timed_out")

  def test_work_that_did_not_come_from_bq_shows_its_command(self) -> None:
    command = {"executable": "/bin/sh", "arguments": ["-s"], "workingDirectory": "/"}
    state = queue()
    state["jobs"][1].update(command=command, stdin="echo hi")
    self.write_queue(state)
    snapshot = self.json("job", "inspect", FAILED, "--json")["job"]["snapshot"]
    self.assertEqual(snapshot["triggerInput"], {**command, "stdin": "echo hi"})

  def test_cancel(self) -> None:
    result = self.json("job", "cancel", RUNNING, "--json")["result"]
    self.assertTrue(result["changed"])
    self.assertEqual(
      (result["job"]["jobId"], result["job"]["state"]), (RUNNING, "cancel_requested")
    )
    self.assertEqual(result["cancellation"]["status"], "requested")
    self.assertIn(["cancel", RUNNING], self.omq_calls())
    self.assertIn("cancel_requested", self.text("job", "cancel", QUEUED))

    error = self.error("job", "cancel", FAILED)
    self.assertEqual(error["code"], "JOB_CANCELLATION_NOT_ACTIVE")
    self.assertNotIn(["cancel", FAILED], self.omq_calls())


class OutputTests(ShimCase):
  def set_output(self, out: bytes, err: bytes = b"") -> None:
    state = queue()
    state["jobs"][1].update(out=out.decode("latin-1"), err=err.decode("latin-1"))
    self.write_queue(state)

  def test_previews_keep_the_first_2_kib_and_the_last_6(self) -> None:
    for size, omitted, tail in ((2048, 0, 0), (5000, 0, 2952), (20_000, 11_808, 6144)):
      with self.subTest(size=size):
        self.set_output(b"x" * (size - 1) + b"\n")
        [attempt] = self.json("job", "inspect", FAILED, "--json")["job"]["attempts"]
        view = attempt["output"]["stdout"]
        self.assertEqual((view["totalBytes"], view["omittedBytes"]), (size, omitted))
        self.assertEqual(len(view["first"]["text"]), 2048)
        self.assertEqual(len(view["tail"]["text"]), tail)

  def test_read_is_raw_from_any_byte(self) -> None:
    data = bytes(range(256)) * 400
    self.set_output(data, b"only stderr")
    command = [str(OMQUEUE), "output", "read", f"{FAILED}-1", "--raw"]
    for start in (0, 70_000, len(data)):
      ran = subprocess.run(  # noqa: S603
        [*command, "--cursor", str(start)],
        capture_output=True,
        env=self.environment,
        check=True,
      )
      self.assertEqual(ran.stdout, data[start:])
    self.assertEqual(self.text("output", "read", f"{FAILED}-2", "--raw"), "only stderr")
    past = str(len(data) + 1)
    error = self.error("output", "read", f"{FAILED}-1", "--raw", "--cursor", past)
    self.assertEqual(error["code"], "OUTPUT_CURSOR_OUT_OF_RANGE")

  def test_raw_follow_keeps_each_stream_on_its_own(self) -> None:
    for command in (["logs", FAILED, "--raw"], ["output", "follow", FAILED, "--raw"]):
      with self.subTest(command=command):
        result = self.omqueue(*command)
        self.assertEqual(
          (result.returncode, result.stdout, result.stderr), (0, STDOUT, STDERR)
        )
        self.assertEqual(self.omq_calls()[-1], ["logs", FAILED, "-f"])

  def test_follow_never_splits_a_character_and_prints_as_it_comes(self) -> None:
    slow = self.root / "slow"
    slow.write_text(
      textwrap.dedent(
        """\
        #!/bin/sh
        [ "$1" = show ] && exec "$REAL_FAKE" "$@"
        printf 'ol\\303'
        sleep 1
        printf '\\241\\n\\377'
        sleep 3
        """
      )
    )
    slow.chmod(0o755)
    with subprocess.Popen(  # noqa: S603
      [str(OMQUEUE), "output", "follow", FAILED, "--json"],
      stdout=subprocess.PIPE,
      env={**self.environment, "BQ_OMQ": str(slow), "REAL_FAKE": str(FAKE_OMQ)},
    ) as process:
      assert process.stdout is not None
      started = time.monotonic()
      chunks = [cast("Json", json.loads(process.stdout.readline()))["output"]]
      self.assertLess(time.monotonic() - started, 3)
      chunks += [json.loads(line)["output"] for line in process.stdout]
    self.assertEqual(process.returncode, 0)
    self.assertEqual(chunks[0]["payload"], {"encoding": "utf8", "text": "ol"})
    rest = base64.b64encode(b"\xc3\xa1\n\xff").decode()
    self.assertEqual(chunks[1]["payload"], {"encoding": "base64", "base64": rest})
    self.assertEqual(
      [(chunk["startByte"], chunk["endByte"]) for chunk in chunks], [(0, 2), (2, 6)]
    )


class ScheduleTests(ShimCase):
  def test_disable_unschedules_and_stays_listed_as_disabled(self) -> None:
    result = self.json("schedule", "disable", CRON, "--json")["result"]
    self.assertEqual(
      result,
      {"scheduleId": CRON, "status": "disabled", "revision": 1, "changed": True},
    )
    self.assertEqual(self.read_queue()["schedules"][0]["status"], "removed")
    self.assertEqual(
      self.text("schedule", "disable", CRON),
      f"Schedule {CRON} status=disabled revision=1 changed=false.\n",
    )
    [enabled] = self.json("schedules", "--json")["schedules"]
    self.assertEqual(enabled["scheduleId"], ONCE)
    [row] = self.json("schedules", "--all", "--label", "tick", "--json")["schedules"]
    self.assertEqual(row["status"], "disabled")
    # Its document stays readable, so it can be set up again.
    self.assertEqual(self.json("schedule", "export", CRON)["cron"], "*/5 * * * *")

  def test_archive_hides_it_from_every_listing(self) -> None:
    self.text("schedule", "disable", CRON)
    result = self.json("schedule", "archive", CRON, "--json")["result"]
    self.assertEqual((result["status"], result["changed"]), ("archived", True))
    self.assertEqual(self.read_queue()["schedules"][0]["status"], "removed")
    # The label is omq's: an empty answer is the answer, not the old Queue's.
    self.assertEqual(
      self.json("schedules", "--all", "--label", "tick", "--json")["schedules"], []
    )
    self.assertEqual(self.old_calls(), [])
    inspected = self.json("schedule", "inspect", CRON, "--json")["schedule"]
    self.assertEqual(inspected["status"], "archived")
    again = self.json("schedule", "archive", CRON, "--json")["result"]
    self.assertEqual((again["status"], again["changed"]), ("archived", False))

  def test_archive_also_stops_an_enabled_schedule(self) -> None:
    self.text("schedule", "archive", ONCE)
    self.assertEqual(self.read_queue()["schedules"][1]["status"], "removed")

  def test_a_completed_one_time_schedule(self) -> None:
    state = queue()
    state["schedules"][1]["status"] = "completed"
    self.write_queue(state)
    error = self.error("schedule", "disable", ONCE)
    self.assertEqual(error["code"], "SCHEDULE_COMPLETED")
    [row] = self.json("schedule", "list", "--status", "completed", "--json")[
      "schedules"
    ]
    self.assertEqual(row["scheduleId"], ONCE)


class OldQueueTests(ShimCase):
  """What is still in OMQueue after the switch: read there, never changed there."""

  def test_ids_omq_does_not_know_are_read_from_the_old_queue(self) -> None:
    for command in (
      ["job", "inspect", OLD_ID, "--json"],
      ["job", "inspect", "malformed"],
      ["logs", OLD_ID, "--raw"],
      ["output", "follow", OLD_ID, "--json"],
      ["output", "read", OLD_ID, "--cursor", "5", "--raw"],
      ["schedule", "inspect", OLD_ID, "--json"],
      ["schedule", "export", OLD_ID],
      ["definition", "inspect", OLD_ID, "--json"],
      ["definition", "export", OLD_ID],
    ):
      with self.subTest(command=command):
        self.answer_old({" ".join(command): "from the old queue"})
        self.assertEqual(self.text(*command), "from the old queue\n")
        self.assertEqual(self.old_calls()[-1], command)

  def test_an_id_nobody_knows_gets_the_old_queues_refusal(self) -> None:
    result = self.omqueue("job", "inspect", OLD_ID)
    self.assertNotEqual(result.returncode, 0)
    self.assertIn("JOB_NOT_FOUND", result.stderr)

  def test_a_host_without_the_old_queue_answers_by_itself(self) -> None:
    # Its CLI would say to start the daemon again.
    self.old_database.unlink()
    for command, code in (
      (["job", "inspect", OLD_ID], "JOB_NOT_FOUND"),
      (["output", "follow", OLD_ID], "JOB_NOT_FOUND"),
      (["output", "read", OLD_ID, "--raw"], "OUTPUT_ARTIFACT_NOT_FOUND"),
      (["schedule", "inspect", OLD_ID], "SCHEDULE_NOT_FOUND"),
      (["schedule", "export", OLD_ID], "SCHEDULE_NOT_FOUND"),
      (["definition", "inspect", OLD_ID], "DEFINITION_NOT_FOUND"),
      (["startup", "status"], "CLI_USAGE_INVALID"),
    ):
      with self.subTest(command=command):
        error = self.error(*command)
        self.assertEqual(error["code"], code)
        self.assertNotIn("OMQUEUE_ENGINE", error["nextAction"])
    error = self.error("output", "read", OLD_ID, "--raw")
    self.assertEqual(error["evidence"], {"artifactId": OLD_ID})
    answer = self.json("job", "list", "--label", "before", "--json")
    self.assertEqual(answer["jobs"], [])
    self.assertEqual(self.old_calls(), [])

  def test_changes_never_reach_the_old_queue(self) -> None:
    for command, code in (
      (["job", "cancel", OLD_ID], "JOB_NOT_FOUND"),
      (["schedule", "disable", OLD_ID], "SCHEDULE_NOT_FOUND"),
      (["schedule", "archive", OLD_ID], "SCHEDULE_NOT_FOUND"),
    ):
      with self.subTest(command=command):
        error = self.error(*command)
        self.assertEqual(error["code"], code)
        self.assertIn("OMQUEUE_ENGINE=omqueue", error["nextAction"])
    self.assertEqual(self.old_calls(), [])

  def test_a_label_only_the_old_queue_has_is_read_there(self) -> None:
    for listing, key in ((["job", "list"], "jobs"), (["schedules"], "schedules")):
      with self.subTest(key=key):
        command = [*listing, "--label", "before"]
        page = json.dumps({"hasMore": True, "nextCursor": "c", key: [{"label": "x"}]})
        self.answer_old(
          {
            " ".join(command): "a human line",
            " ".join([*command, "--json"]): page,
            " ".join([*command, "--json", "--cursor", "c"]): page,
          }
        )
        self.assertEqual(self.text(*command), "a human line\n")
        self.assertEqual(self.text(*command, "--json"), page + "\n")
        self.assertEqual(self.text(*command, "--json", "--cursor", "c"), page + "\n")

  def test_an_unknown_label_is_an_empty_answer(self) -> None:
    for command, key in ((["job", "list"], "jobs"), (["schedules"], "schedules")):
      for old in ({}, {f"{' '.join(command)} --label none --json": f'{{"{key}": []}}'}):
        with self.subTest(key=key, old=old):
          self.answer_old(old)
          answer = self.json(*command, "--label", "none", "--json")
          self.assertEqual((answer[key], answer["hasMore"]), ([], False))

  def test_a_label_omq_knows_is_never_looked_up_there(self) -> None:
    answer = self.json("job", "list", "--label", "tick", "--state", "failed", "--json")
    self.assertEqual(answer["jobs"], [])
    self.assertEqual(self.json("jobs", "--all", "--json")["hasMore"], False)
    self.assertEqual(self.old_calls(), [])


class StatusTests(ShimCase):
  def test_status(self) -> None:
    status = self.json("status", "--json")["status"]
    self.assertEqual(status["overall"]["health"], "healthy")
    self.assertEqual(status["queue"], {"state": "ready"})
    self.assertEqual(status["queueDepth"]["byState"], {"queued": 1, "running": 1})
    self.assertTrue(self.text("status").startswith("Overall: healthy observedAt="))

  def test_an_unhealthy_engine_still_answers(self) -> None:
    unhealthy = {**HEALTHY, "healthy": False, "problems": ["the clock moved back"]}
    self.write_queue({**queue(), "status": unhealthy})
    self.assertEqual(
      self.json("status", "--json")["status"]["overall"]["health"], "degraded"
    )
    self.assertIn("Problems: the clock moved back", self.text("status"))

  def test_a_stopped_loop_is_a_daemon_that_is_not_there(self) -> None:
    stopped = {**HEALTHY, "healthy": False, "loopRunning": False, "problems": ["down"]}
    self.write_queue({**queue(), "status": stopped})
    self.assertEqual(self.error("status")["code"], "QUEUE_DAEMON_UNAVAILABLE")


class CallerTests(ShimCase):
  """The scripts and one-liners that parse `omqueue`, run as they are."""

  def test_omqueue_top(self) -> None:
    result = self.run_command(str(SCRIPTS / "omqueue_top"), "--limit", "3")
    self.assertEqual((result.returncode, result.stderr), (0, ""))
    header, queued, running, succeeded = result.stdout.splitlines()
    self.assertTrue(header.startswith("JOB ID"))
    self.assertEqual(
      queued.split(), [QUEUED, "(unnamed)", "queued", "-", "-", "-", "-"]
    )
    self.assertEqual(running.split()[3:6], ["1", f"{RUNNING}-1", f"{RUNNING}-2"])
    self.assertIn('"tick"', succeeded)

    one = self.run_command(str(SCRIPTS / "omqueue_top"), "--job-id", FAILED)
    self.assertEqual((one.returncode, one.stderr), (0, ""))
    self.assertIn(f"{FAILED}-2", one.stdout.splitlines()[1])

  def test_omqueue_follow(self) -> None:
    follow = str(SCRIPTS / "omqueue_follow")
    result = self.run_command(follow, "--label", "nightly report", "--raw")
    self.assertEqual((result.returncode, result.stdout), (0, STDOUT))
    human = self.run_command(follow, FAILED)
    chunk = json.dumps({"encoding": "utf8", "text": STDOUT}, separators=(",", ":"))
    self.assertIn(f"Attempt 1 stdout [0..{len(STDOUT)}]: {chunk}", human.stdout)

  def test_omqueue_schedule(self) -> None:
    result = self.run_command(str(SCRIPTS / "omqueue_schedule"))
    self.assertEqual((result.returncode, result.stderr), (0, ""))
    _, once, cron = result.stdout.splitlines()
    self.assertIn("2030-01-02T12:00:00.000Z", once)
    self.assertIn("cron */5 * * * * [America/Sao_Paulo]", cron)
    self.assertIn('"/home/me/bin/report" "--draft"', cron)

  def test_a_probe_reads_the_state_from_the_first_line(self) -> None:
    line = self.run_command(
      "/bin/bash", "-c", "set -o pipefail; omqueue job list --label tick | head -1"
    ).stdout
    match = re.search(r"state=(\w+) createdAt=(\S+)", line)
    assert match is not None
    self.assertEqual(match.groups(), ("succeeded", "2026-06-22T12:00:00.100Z"))

  def test_sannux_update_reads_state_and_exit_code(self) -> None:
    source = (SCRIPTS / "sannux_update").read_text(encoding="utf-8")
    function = source[source.index("job_field() {") :]
    function = function[: function.index("\n}\n") + 3]
    result = self.run_command(
      "/bin/bash", "-c", f'{function}job_field "$1"', "_", FAILED
    )
    self.assertEqual((result.stdout, result.stderr), ("failed 1\n", ""))

  def test_an_artifact_can_be_found_in_the_human_text(self) -> None:
    inspected = self.text("job", "inspect", FAILED)
    artifacts = re.findall(r"Artifact: ([0-9a-f-]+)", inspected)
    self.assertEqual(artifacts, [f"{FAILED}-1", f"{FAILED}-2"])
    self.assertEqual(self.text("output", "read", artifacts[1], "--raw"), STDERR)


if __name__ == "__main__":
  unittest.main()
