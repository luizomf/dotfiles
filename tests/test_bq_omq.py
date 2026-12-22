# Copyright (c) 2026 Otávio Miranda
"""scripts/bq with "engine": "omq" in its config, against tests/fake_omq.py."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any, cast

REPOSITORY = Path(__file__).resolve().parents[1]
BQ = REPOSITORY / "scripts" / "bq"
FAKE_OMQ = REPOSITORY / "tests" / "fake_omq.py"
FIRST_ID = "019b0000-0000-7000-8000-000000000001"
SECOND_ID = "019b0000-0000-7000-8000-000000000002"
HEALTHY: dict[str, Any] = {
  "healthy": True,
  "problems": [],
  "loopRunning": True,
  "version": "0.1.0",
}
OMQ_CONFIG = {
  "engine": "omq",
  "definitionId": "definition-default",
  "concurrencyDefinitions": {"serial": "definition-serial"},
}


class BqCase(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    self.home = self.root / "home"
    self.config = self.home / ".config" / "bq" / "config.json"
    self.config.parent.mkdir(parents=True)
    self.state = self.root / "omq-state.json"
    self.write_state(HEALTHY)
    self.omqueue_log = self.root / "omqueue.jsonl"
    self.omqueue = self.root / "omqueue"
    self.omqueue.write_text(
      textwrap.dedent(
        """\
        #!/usr/bin/env python3
        import json, os, sys
        arguments = sys.argv[1:]
        with open(os.environ["FAKE_OMQUEUE_LOG"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(arguments) + "\\n")
        answers = {
            "trigger": {"job": {"jobId": "job-old", "state": "queued"}},
            "definition inspect": {"definition": {"currentRevision": 7}},
            "definition apply": {"result": {"definitionId": "definition-new"}},
            "definition enable": {},
        }
        name = arguments[0] if arguments[0] == "trigger" else " ".join(arguments[:2])
        if name == "definition apply":
            with open(arguments[2], encoding="utf-8") as handle:
                known = json.load(handle).get("definitionId")
            if known:
                answers[name] = {"result": {"definitionId": known}}
        print(json.dumps(answers[name]))
        """
      ),
      encoding="utf-8",
    )
    self.omqueue.chmod(0o755)

  def write_state(self, status: dict[str, Any]) -> None:
    document: dict[str, Any] = {"jobs": [], "schedules": [], "status": status}
    self.state.write_text(json.dumps(document), encoding="utf-8")

  def configure(self, config: dict[str, Any]) -> None:
    self.config.write_text(json.dumps(config), encoding="utf-8")

  def bq(
    self, *arguments: str, stdin: str = "", **environment: str
  ) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(BQ), *arguments],
      input=stdin,
      text=True,
      capture_output=True,
      cwd=self.root,
      env={
        **{key: value for key, value in os.environ.items() if "OLLAMA" not in key},
        "HOME": str(self.home),
        "BQ_OMQ": str(FAKE_OMQ),
        "BQ_OMQUEUE": str(self.omqueue),
        "FAKE_OMQ_STATE": str(self.state),
        "FAKE_OMQUEUE_LOG": str(self.omqueue_log),
        **environment,
      },
      check=False,
    )

  def lines(self, path: Path) -> list[Any]:
    if not path.exists():
      return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

  def documents(self) -> list[dict[str, Any]]:
    return cast("list[dict[str, Any]]", self.lines(Path(f"{self.state}.documents")))

  def omq_calls(self) -> list[list[str]]:
    return cast("list[list[str]]", self.lines(Path(f"{self.state}.calls")))

  def omqueue_calls(self) -> list[list[str]]:
    return cast("list[list[str]]", self.lines(self.omqueue_log))


class OmqSubmissionTests(BqCase):
  def setUp(self) -> None:
    super().setUp()
    self.configure(OMQ_CONFIG)

  def tearDown(self) -> None:
    # Whatever the case did, the old Queue heard nothing.
    self.assertEqual(self.omqueue_calls(), [])

  def test_immediate_submission_sends_the_internal_run_as_a_job(self) -> None:
    before = self.config.read_bytes()
    result = self.bq(
      *("--label", "relatório diário", "--concurrency-key", "new key", "--stdin"),
      *("--timeout", "2m", "--", "/usr/bin/true", "--flag", "a 'quoted' value"),
      stdin='Olá, "世界"\n',
      OLLAMA_HOST="http://127.0.0.1:11434",
    )

    self.assertEqual((result.returncode, result.stderr), (0, ""))
    self.assertEqual(result.stdout, f"bq: accepted Job {FIRST_ID} (queued)\n")
    [document] = self.documents()
    trigger = document.pop("stdin")
    self.assertEqual(
      document,
      {
        "label": "relatório diário",
        "concurrencyKey": "new key",
        "timeoutMs": 120_000,
        "command": {
          "executable": str(BQ),
          "arguments": ["--internal-run"],
          "workingDirectory": str(self.home),
        },
      },
    )
    self.assertEqual(
      json.loads(trigger),
      {
        "executable": "/usr/bin/true",
        "arguments": ["--flag", "a 'quoted' value"],
        "workingDirectory": str(self.root),
        "ollamaEnvironment": {"OLLAMA_HOST": "http://127.0.0.1:11434"},
        "stdin": 'Olá, "世界"\n',
      },
    )
    # A key needs no Definition here: the config other tools read stays as it was.
    self.assertEqual(self.config.read_bytes(), before)

  def test_the_job_document_really_runs_the_command(self) -> None:
    written = self.root / "written.txt"
    script = 'cat > "$1"; printf %s "$PROJECTS_DIR" >> "$1"'
    self.bq("--stdin", "--", "/bin/sh", "-c", script, "sh", str(written), stdin="olá\n")
    [document] = self.documents()
    command = document["command"]

    # What omq does with the document: this argv, this directory, this input.
    ran = subprocess.run(  # noqa: S603
      [command["executable"], *command["arguments"]],
      cwd=command["workingDirectory"],
      input=document["stdin"],
      text=True,
      env={"HOME": str(self.home), "PATH": os.environ["PATH"]},
      capture_output=True,
      check=False,
    )

    self.assertEqual(ran.returncode, 0, ran.stderr)
    projects = self.home / "Desktop" / "tutoriais_e_cursos"
    self.assertEqual(written.read_text(encoding="utf-8"), f"olá\n{projects}")

  def test_json_prints_only_the_accepted_job(self) -> None:
    result = self.bq("--json", "--concurrency-key", "k", "--", "/usr/bin/true")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(result.stdout, f'{{"jobId":"{FIRST_ID}","state":"queued"}}\n')

  def test_optional_fields_are_left_out(self) -> None:
    self.bq("--", "/usr/bin/true")
    [document] = self.documents()
    self.assertEqual(set(document), {"command", "stdin"})
    self.assertNotIn("stdin", json.loads(document["stdin"]))

  def test_one_time_and_cron_schedules_keep_their_receipts(self) -> None:
    at = self.bq("--at", "2030-01-02T09:00:00-03:00", "--", "/usr/bin/true")
    cron = self.bq(
      *("--cron", "0 9 * * 1-5", "--tz", "America/Sao_Paulo", "--timeout", "90s"),
      *("--label", "weekday", "--", "/usr/bin/true"),
    )

    self.assertEqual(
      at.stdout, f"bq: scheduled {FIRST_ID} at=2030-01-02T12:00:00Z\n", at.stderr
    )
    self.assertEqual(
      cron.stdout,
      f"bq: scheduled {SECOND_ID} cron='0 9 * * 1-5' timeZone=America/Sao_Paulo\n",
      cron.stderr,
    )
    once, weekly = self.documents()
    self.assertEqual(set(once), {"command", "stdin", "at"})
    self.assertEqual(once["at"], "2030-01-02T12:00:00Z")
    self.assertEqual(
      (weekly["cron"], weekly["timeZone"], weekly["timeoutMs"], weekly["label"]),
      ("0 9 * * 1-5", "America/Sao_Paulo", 90_000, "weekday"),
    )

  def test_finite_repetition_expands_to_one_time_schedules(self) -> None:
    result = self.bq(
      *("--at", "2030-01-02T12:00:00Z", "--every", "30m", "--count", "3"),
      *("--label", "ping", "--", "/usr/bin/true"),
    )

    self.assertEqual(result.returncode, 0, result.stderr)
    instants = [f"2030-01-02T{time}:00Z" for time in ("12:00", "12:30", "13:00")]
    receipts = [
      f"bq: scheduled {n}/3 at={at} 019b0000-0000-7000-8000-{n:012x}"
      for n, at in enumerate(instants, 1)
    ]
    self.assertEqual(
      result.stdout.splitlines(), [*receipts, "bq: scheduled all 3 one-time runs"]
    )
    self.assertEqual([doc["at"] for doc in self.documents()], instants)
    self.assertEqual({doc["label"] for doc in self.documents()}, {"ping"})

  def test_a_rejection_keeps_omqs_words_and_exit_code(self) -> None:
    for timing in ([], ["--at", "2030-01-02T12:00:00Z"]):
      with self.subTest(timing=timing):
        result = self.bq("--label", " ", *timing, "--", "/usr/bin/true")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("label must not be blank", result.stderr)

  def test_an_unusable_answer_is_an_error(self) -> None:
    liar = self.root / "liar"
    for answer in ("not json", "[]", "{}", '{"jobId": "", "state": "queued"}'):
      with self.subTest(answer=answer):
        liar.write_text(f"#!/bin/sh\ncat >/dev/null\necho '{answer}'\n")
        liar.chmod(0o755)
        for timing in ([], ["--at", "2030-01-02T12:00:00Z"]):
          result = self.bq(*timing, "--", "/usr/bin/true", BQ_OMQ=str(liar))
          self.assertEqual((result.returncode, result.stdout), (1, ""))
          self.assertIn("bq: omq returned an invalid", result.stderr)

  def test_a_missing_omq_never_falls_back(self) -> None:
    marker = self.root / "must-not-run"
    missing = str(self.root / "missing-omq")
    result = self.bq("--", "/usr/bin/touch", str(marker), BQ_OMQ=missing)
    self.assertEqual(result.returncode, 1)
    self.assertEqual(result.stderr, f"bq: omq not found: {missing}\n")
    self.assertFalse(marker.exists())

  def test_omq_is_found_where_it_installs_itself(self) -> None:
    installed = self.home / ".local" / "bin" / "omq"
    installed.parent.mkdir(parents=True)
    installed.symlink_to(FAKE_OMQ)
    result = self.bq("--", "/usr/bin/true", BQ_OMQ="")
    self.assertEqual(result.returncode, 0, result.stderr)

  def test_the_engine_key_alone_is_a_configuration(self) -> None:
    self.configure({"engine": "omq"})
    result = self.bq("--concurrency-key", "k", "--", "/usr/bin/true")
    self.assertEqual(result.returncode, 0, result.stderr)

  def test_bad_timeouts_are_usage_errors(self) -> None:
    for value in ("2d", "0m", "1.5h", "120", ""):
      with self.subTest(value=value):
        result = self.bq("--timeout", value, "--", "/usr/bin/true")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--timeout requires a duration", result.stderr)
    self.assertEqual(self.omq_calls(), [])


class OmqSetupTests(BqCase):
  def setUp(self) -> None:
    super().setUp()
    self.configure(OMQ_CONFIG)

  def assert_nothing_changed(self) -> None:
    self.assertEqual(
      [path.name for path in self.config.parent.iterdir()], ["config.json"]
    )
    self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), OMQ_CONFIG)
    self.assertEqual(self.omq_calls(), [["status", "--json"]])
    self.assertEqual(self.omqueue_calls(), [])

  def test_setup_reports_a_healthy_engine(self) -> None:
    result = self.bq("--setup")
    self.assertEqual((result.returncode, result.stderr), (0, ""))
    self.assertEqual(result.stdout, "bq: ready (omq 0.1.0)\n")
    self.assert_nothing_changed()

  def test_setup_says_what_is_wrong(self) -> None:
    problems = ["the loop isn't running", "2 jobs can't be read"]
    self.write_state({"healthy": False, "problems": problems, "version": "0.1.0"})
    result = self.bq("--setup")
    self.assertEqual((result.returncode, result.stdout), (1, ""))
    self.assertEqual(
      result.stderr,
      "bq: omq is not healthy: the loop isn't running; 2 jobs can't be read\n",
    )
    self.assert_nothing_changed()


class OmqueueStaysTests(BqCase):
  """What the second engine must not change for a host still on OMQueue."""

  def test_timeout_is_refused_before_anything_happens(self) -> None:
    configs: list[tuple[dict[str, Any] | None, str]] = [
      ({"definitionId": "d", "concurrencyDefinitions": {}}, "OMQueue"),
      (None, "the local background fallback"),
    ]
    marker = self.root / "must-not-run"
    for config, engine in configs:
      with self.subTest(engine=engine):
        self.config.unlink(missing_ok=True)
        if config is not None:
          self.configure(config)
        with tempfile.TemporaryFile() as unread:
          unread.write(b"leave this unread")
          unread.seek(0)
          result = subprocess.run(  # noqa: S603
            [
              *(str(BQ), "--timeout", "2m", "--concurrency-key", "new", "--stdin"),
              *("--", "/usr/bin/touch", str(marker)),
            ],
            stdin=unread,
            capture_output=True,
            text=True,
            env={
              **os.environ,
              "HOME": str(self.home),
              "BQ_OMQUEUE": str(self.omqueue),
              "FAKE_OMQUEUE_LOG": str(self.omqueue_log),
            },
            check=False,
          )
          self.assertEqual(unread.tell(), 0)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertEqual(
          result.stderr,
          f"bq: --timeout requires the omq engine; this host uses {engine}\n",
        )
    self.assertEqual(self.omqueue_calls(), [])
    self.assertFalse(marker.exists())

  def test_setup_and_new_keys_keep_other_config_keys(self) -> None:
    base = {
      "definitionId": "definition-default",
      "concurrencyDefinitions": {"serial": "definition-serial"},
    }
    others = {"engine": "omqueue", "someoneElses": {"kept": [1, 2]}}
    self.configure({**base, **others})

    setup = self.bq("--setup")
    self.assertEqual(setup.returncode, 0, setup.stderr)
    self.assertEqual(
      json.loads(self.config.read_text(encoding="utf-8")), {**base, **others}
    )

    new_key = self.bq("--concurrency-key", "new", "--", "/usr/bin/true")
    self.assertEqual(new_key.returncode, 0, new_key.stderr)
    keys = {"serial": "definition-serial", "new": "definition-new"}
    self.assertEqual(
      json.loads(self.config.read_text(encoding="utf-8")),
      {**base, "concurrencyDefinitions": keys, **others},
    )
    self.assertEqual(self.omq_calls(), [])

  def test_an_unknown_engine_runs_nothing(self) -> None:
    marker = self.root / "must-not-run"
    for engine in ("OMQ", "", None, ["omq"]):
      with self.subTest(engine=engine):
        self.configure({**OMQ_CONFIG, "engine": engine})
        for arguments in (["--", "/usr/bin/touch", str(marker)], ["--setup"]):
          result = self.bq(*arguments)
          self.assertEqual(result.returncode, 1)
          self.assertIn(f"unknown engine {engine!r}", result.stderr)
    self.assertEqual((self.omq_calls(), self.omqueue_calls()), ([], []))
    self.assertFalse(marker.exists())


if __name__ == "__main__":
  unittest.main()
