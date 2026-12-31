# Copyright (c) 2026 Otávio Miranda

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]


class KeepwarmTests(unittest.TestCase):
  def assert_ping_runs_in_gui_session(self, command: str) -> None:
    """A Mac's host login is read by a job of its queue, in the login session (a
    fresh SSH session may not read its Keychain), with the prompt in argv since a
    job has no stdin."""
    self.assertNotIn("tmux", command)
    shell = shlex.split(command)
    self.assertEqual(shell[:5], ["zsh", "-l", "-i", "+m", "-c"])
    script = shlex.split(shell[5])
    self.assertEqual(script[:2], ["bash", "-c"])
    self.assertIn("bq --json", script[2])
    self.assertEqual(script[5:10], ["zsh", "-l", "-i", "+m", "-c"])
    self.assertEqual(
      shlex.split(script[10])[-1], "Reply with exactly: Oi. Do not use tools."
    )

  def assert_ssh_ping(self, row: dict[str, Any], *, gui: bool) -> None:
    args: list[str] = row["args"]
    self.assertEqual(row["prompt"], "Reply with exactly: Oi. Do not use tools.\n")
    self.assertIn("BatchMode=yes", args)
    self.assertIn("ConnectTimeout=10", args)
    if gui:
      self.assert_ping_runs_in_gui_session(args[-1])
    else:
      shell = shlex.split(args[-1])
      self.assertEqual(shell[:5], ["zsh", "-l", "-i", "+m", "-c"])

  def test_once_checks_every_ssh_target_without_replacing_a_worker(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      (home / "dotfiles/scripts").mkdir(parents=True)
      bin_dir = root / "bin"
      bin_dir.mkdir()
      state_file = home / ".cache/keepwarm/current"
      state_file.parent.mkdir(parents=True)
      state_file.write_text("existing-worker-token\n")
      ssh_log = root / "ssh.jsonl"
      ssh = bin_dir / "ssh"
      ssh.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "record = {'args': sys.argv[1:], 'prompt': sys.stdin.read()}\n"
        f"with open({str(ssh_log)!r}, 'a') as output:\n"
        "    output.write(json.dumps(record) + '\\n')\n"
        "if sys.argv[-2] == os.environ.get('FAIL_HOST'):\n"
        "    print('fixture missing login', file=sys.stderr)\n"
        "    sys.exit(23)\n"
        "print('Oi')\n",
        encoding="utf-8",
      )
      ssh.chmod(0o755)
      for name, body in (
        ("pkill", 'touch "$HOME/unexpected-kill"'),
        ("sleep", "exec /bin/sleep 300"),
        ("pi", "exit 92"),
        ("sannux", "exit 93"),
      ):
        command = bin_dir / name
        command.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        command.chmod(0o755)
      for failed_host in ("", "m4128"):
        with self.subTest(failed_host=failed_host):
          ssh_log.write_text("", encoding="utf-8")
          with (root / "output").open("w+", encoding="utf-8") as output:
            # Safe: all SSH/agent/process-replacement commands are fixture-only.
            process = subprocess.Popen(  # noqa: S603
              ["/bin/bash", str(REPOSITORY / "scripts/keepwarm"), "--once"],
              env={
                **os.environ,
                "HOME": str(home),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "KEEPWARM_INBOX": "none",
                "FAIL_HOST": failed_host,
              },
              stdin=subprocess.DEVNULL,
              stdout=output,
              stderr=output,
              start_new_session=True,
            )
            try:
              status = process.wait(timeout=10)
            finally:
              with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
              process.wait(timeout=5)
            output.seek(0)
            stdout = output.read()
          records = [json.loads(line) for line in ssh_log.read_text().splitlines()]
          self.assertEqual(len(records), 4)
          self.assertFalse((home / "unexpected-kill").exists())
          self.assertEqual(state_file.read_text(), "existing-worker-token\n")
          self.assertEqual(status, int(bool(failed_host)))
          # The daily driver skips its host Claude login; only the Macs run
          # Sannux.
          per_host = {"m132": 1, "m4128": 2, "fedoraair": 1}
          start = 0
          for host, count in per_host.items():
            host_records = records[start : start + count]
            start += count
            self.assertTrue(all(row["args"][-2] == host for row in host_records))
            for index, row in enumerate(host_records):
              self.assert_ssh_ping(row, gui=host == "m4128" and index == 0)
            if host == "fedoraair":
              self.assertNotIn(f"{host}/agy-sannux", stdout)
              continue
            agy = shlex.split(shlex.split(host_records[-1]["args"][-1])[-1])
            self.assertEqual(agy[:2], ["bash", "-c"])
            # The prompt goes in argv, not through sannux_agy_stdin's file.
            self.assertIn("exec sannux_ephemeral agy ", agy[2])
            self.assertIn('--print "$(cat)"', agy[2])
            self.assertIn(f"{host}/agy-sannux ping", stdout)
          self.assertIn(
            "2 successful, 2 failed" if failed_host else "4 successful, 0 failed",
            stdout,
          )

  def test_a_used_up_gemini_quota_is_a_working_login(self):
    quota = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED","error_code":429}'
    denied = 'AGY_ERROR: {"status":"UNAUTHENTICATED","error_code":401}'
    for target, error, status in (
      ("agy", quota, 0),
      ("agy", denied, 1),
      ("haiku", quota, 1),  # the host Claude pings
    ):
      with (
        self.subTest(target=target, error=error),
        tempfile.TemporaryDirectory() as temporary,
      ):
        home = Path(temporary)
        log = home / "dotfiles/scripts/keepwarm.log"
        log.parent.mkdir(parents=True)
        reply = f"*{target}*) echo '{error}' >&2; exit 3;;"
        for name, body in (
          ("ssh", f'cat >/dev/null\ncase "$*" in {reply} esac\necho Oi'),
          ("sleep", "exit 0"),
        ):
          command = home / name
          command.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
          command.chmod(0o755)
        # Safe: ssh is a fixture, so nothing leaves this process.
        result = subprocess.run(  # noqa: S603
          ["/bin/bash", str(REPOSITORY / "scripts/keepwarm"), "--once"],
          env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{home}{os.pathsep}{os.environ['PATH']}",
            "KEEPWARM_INBOX": "none",
          },
          stdin=subprocess.DEVNULL,
          capture_output=True,
          timeout=20,
          check=False,
        )
        text = log.read_text() if log.exists() else result.stdout.decode()
        self.assertEqual(result.returncode, status, text)
        self.assertEqual("login fine, quota used up" in text, status == 0, text)

  def test_a_ping_that_never_answers_fails_and_the_round_goes_on(self):
    with tempfile.TemporaryDirectory() as temporary:
      home = Path(temporary)
      log = home / "dotfiles/scripts/keepwarm.log"
      log.parent.mkdir(parents=True)
      ssh = home / "ssh"
      ssh.write_text(
        '#!/bin/sh\ncase "$*" in *" m4128 "*--json*) exec sleep 60;; esac\n'
        "cat >/dev/null\necho Oi\n",
        encoding="utf-8",
      )
      ssh.chmod(0o755)
      # Safe: ssh is a fixture, so nothing leaves this process.
      result = subprocess.run(  # noqa: S603
        ["/bin/bash", str(REPOSITORY / "scripts/keepwarm"), "--once"],
        env={
          **os.environ,
          "HOME": str(home),
          "PATH": f"{home}{os.pathsep}{os.environ['PATH']}",
          "KEEPWARM_INBOX": "none",
          "KEEPWARM_PING_TIMEOUT": "2",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
        check=False,
      )
      text = log.read_text()
      self.assertEqual(result.returncode, 1, text)
      self.assertIn("m4128/claude-host ping FAILED (rc=124): no answer in 2 s", text)
      self.assertIn("3 successful, 1 failed (m4128/claude-host)", text)

  def test_the_mac_ping_waits_for_its_job_and_says_what_it_said(self):
    """The Mac's side of the ping, run for real against a queue of two scripts."""
    submitted = 'echo \'{"jobId": "7"}\''
    job = '{"state": "%s", "outcome": {"exitCode": %s, "diagnostic": "%s"}}'
    done, never = job % ("failed", 1, ""), job % ("queued", "null", "")
    hung = job % ("running", "null", "")
    killed = job % ("failed", "null", "Execution timed out.")
    for name, bq, shown, status, text in (
      ("good", submitted, job % ("succeeded", 0, ""), 0, "ping ok: Oi"),
      ("logged out", submitted, done, 1, "FAILED (rc=1): Not logged in"),
      ("killed", submitted, killed, 1, "the job ended as failed: Execution timed out."),
      (
        "never ran",
        submitted,
        never,
        1,
        "the queue, not the login: the ping was still",
      ),
      ("hung", submitted, hung, 1, "(rc=1): Claude did not answer in 3 s"),
      ("no queue", "exit 1", never, 1, "the queue, not the login: bq did not take"),
    ):
      with self.subTest(name), tempfile.TemporaryDirectory() as temporary:
        home = Path(temporary)
        log = home / "dotfiles/scripts/keepwarm.log"
        log.parent.mkdir(parents=True)
        for command, body in {
          "ssh": 'case "$*" in *" m4128 "*--json*) ;; *) echo Oi; exit;; esac\n'
          'for command; do :; done; exec /bin/sh -c "$command"',
          # The login shell around the script, which would put another PATH first.
          "zsh": 'for command; do :; done; exec /bin/sh -c "$command"',
          "bq": bq,
          "omq": 'case $1 in cancel) touch "$HOME/cancelled";;\n'
          f"  show) echo '{shown}';;\n"
          f"  logs) echo '{'Oi' if name == 'good' else 'Not logged in'}';; esac",
        }.items():
          fake = home / command
          fake.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
          fake.chmod(0o755)
        # Safe: ssh, bq and omq are fixtures, so nothing leaves this process.
        result = subprocess.run(  # noqa: S603
          ["/bin/bash", str(REPOSITORY / "scripts/keepwarm"), "--once"],
          env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{home}{os.pathsep}{os.environ['PATH']}",
            "KEEPWARM_INBOX": "none",
            "KEEPWARM_PING_TIMEOUT": "4",
          },
          stdin=subprocess.DEVNULL,
          capture_output=True,
          timeout=30,
          check=False,
        )
        line = next(
          line for line in log.read_text().splitlines() if "m4128/claude-host" in line
        )
        self.assertEqual(result.returncode, status, log.read_text())
        self.assertIn(text, line)
        cancelled = (home / "cancelled").exists()
        self.assertEqual(cancelled, name in ("never ran", "hung"))

  def test_inbox_alert_waits_for_the_hold_down(self):
    posts: list[str] = []

    class Inbox(BaseHTTPRequestHandler):
      def record(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        posts.append(
          f"{self.command} done"
          if "done" in body
          else f"{self.command} {body['category']}:{body['priority']}"
        )
        self.send_response(201)
        self.end_headers()
        self.wfile.write(b'{"id": 7}')

      do_POST = do_PATCH = record  # noqa: N815 (http.server handler names)

      def log_message(self, format: str, *args: object) -> None:  # noqa: A002, ARG002 (silences the fake)
        return None

    server = HTTPServer(("127.0.0.1", 0), Inbox)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    self.addCleanup(server.shutdown)
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      (home / "dotfiles/scripts").mkdir(parents=True)
      bin_dir = root / "bin"
      bin_dir.mkdir()
      ssh = bin_dir / "ssh"
      ssh.write_text(
        "#!/bin/sh\ncat >/dev/null\n"
        'case "$*" in *" $FAIL_HOST "*) echo "login expired" >&2; exit 1;; esac\n'
        "echo Oi\n",
        encoding="utf-8",
      )
      ssh.chmod(0o755)
      state = home / ".cache/keepwarm"

      def once(fail_host: str) -> list[str]:
        posts.clear()
        # Safe: fixture-only ssh on PATH; the inbox is the local fake.
        subprocess.run(  # noqa: S603
          ["/bin/bash", str(REPOSITORY / "scripts/keepwarm"), "--once"],
          env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FAIL_HOST": fail_host or "no-such-host",
            "KEEPWARM_INBOX": f"http://127.0.0.1:{server.server_port}",
          },
          stdin=subprocess.DEVNULL,
          capture_output=True,
          timeout=20,
          check=False,
        )
        return sorted(posts)

      def age_holds(minutes: int) -> None:
        for since in state.glob("since-*"):
          since.write_text(f"{int(time.time()) - minutes * 60}\n")

      # m4128 has two targets: host Claude and Sannux agy (no Sannux Claude
      # on the Macs).
      self.assertEqual(once("m4128"), [], "a first failure only starts the hold")
      self.assertEqual(len(list(state.glob("since-m4128_*"))), 2)
      self.assertEqual(once(""), [], "a blip healed inside the hold posts nothing")
      self.assertEqual(list(state.glob("since-*")), [])

      once("m4128")
      age_holds(60)
      self.assertEqual(once("m4128"), [], "the next hourly round is still held")
      age_holds(91)
      self.assertEqual(once("m4128"), ["POST alert:high"] * 2)
      self.assertEqual(once(""), ["PATCH done"] * 2 + ["POST note:low"] * 2)
      self.assertEqual(list(state.glob("*-m4128_*")), [])

  def test_loop_retries_only_failed_targets_and_keeps_recent_log(self):
    """After a reboot a Mac's queue or Docker comes up minutes late: the
    worker retries just the failed targets soon, naming them, instead of
    leaving the round line red for an hour."""
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      (home / "dotfiles/scripts").mkdir(parents=True)
      log = home / "dotfiles/scripts/keepwarm.log"
      log.write_text("".join(f"old line {n}\n" for n in range(4500)))
      bin_dir = root / "bin"
      bin_dir.mkdir()
      calls = root / "calls"
      # m4128 fails its first four pings (the pair's two rounds), then heals.
      sleep = bin_dir / "sleep"
      sleep.write_text("#!/bin/sh\nexec /bin/sleep 0.001\n", encoding="utf-8")
      sleep.chmod(0o755)
      ssh = bin_dir / "ssh"
      ssh.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "sys.stdin.read()\n"
        "host = sys.argv[-2]\n"
        f"with open({str(calls)!r}, 'a+') as log:\n"
        "    log.write(host + '\\n')\n"
        "    log.seek(0)\n"
        "    seen = log.read().split().count(host)\n"
        "if host == 'm4128' and seen <= 4:\n"
        "    print('not up yet', file=sys.stderr)\n"
        "    sys.exit(255)\n"
        "print('Oi')\n",
        encoding="utf-8",
      )
      ssh.chmod(0o755)
      process = subprocess.Popen(  # noqa: S603
        ["/bin/bash", str(REPOSITORY / "scripts/keepwarm")],
        env={
          **os.environ,
          "HOME": str(home),
          "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
          "KEEPWARM_INBOX": "none",
          "KEEPWARM_INITIAL_DELAY": "0",
          "KEEPWARM_PAIR_GAP": "0",
          "KEEPWARM_RETRY_DELAYS": "1 1 1",
          "KEEPWARM_INTERVAL": "100000",
        },
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
      )
      try:
        self.assertEqual(process.wait(timeout=5), 0)
        deadline = time.monotonic() + 10
        while "Retry 1" not in log.read_text():
          self.assertLess(time.monotonic(), deadline, "no retry round")
          time.sleep(0.05)
        time.sleep(0.5)  # a second retry would show up by now
        text = log.read_text()
      finally:
        (home / ".cache/keepwarm/current").write_text("retired\n")
        with suppress(ProcessLookupError):
          os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)
      lines = text.splitlines()
      self.assertNotIn("old line 2499", text)
      self.assertIn("old line 2500", text)
      rounds = [line.split(" ", 1)[1] for line in lines if "keepwarm round:" in line]
      failed = "keepwarm round: 2 successful, 2 failed"
      failed += " (m4128/claude-host m4128/agy-sannux)."
      healed = "keepwarm round: 2 successful, 0 failed. Retry 1 of the failed targets."
      self.assertEqual(rounds, [failed, failed, healed])
      # The retry pinged only m4128's two targets: 4 + 4 + 2 calls.
      self.assertEqual(len(calls.read_text().splitlines()), 10)

  def prepare_replacement_fixture(self, root: Path) -> tuple[Path, Path]:
    bin_dir = root / "bin"
    bin_dir.mkdir()
    marker = "keepwarm-fixture-" + uuid.uuid4().hex
    launcher = root / marker
    shutil.copyfile(REPOSITORY / "scripts" / "keepwarm", launcher)
    real_pkill = shutil.which("pkill")
    self.assertIsNotNone(real_pkill)

    # Preserve original-code reproduction, but ONLY match this unique fixture.
    pkill = bin_dir / "pkill"
    pkill.write_text(
      f"#!{sys.executable}\n"
      "import os, sys\n"
      "args = sys.argv[1:]\n"
      "assert args[-1] == '[k]eepwarm'\n"
      f"args[-1] = '[k]' + {marker[1:]!r}\n"
      f"os.execv({real_pkill!r}, [{real_pkill!r}, *args])\n",
      encoding="utf-8",
    )
    pkill.chmod(0o755)
    # Accelerate only waits, never run a real network request.
    commands = {
      "sleep": 'printf "%s\\n" "$PPID" >> "$HOME/workers"\nexec /bin/sleep 0.05',
      "ssh": "exit 0",
      "sannux": 'touch "$HOME/unexpected-runner-call"; exit 1',
    }
    for name, body in commands.items():
      command = bin_dir / name
      command.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
      command.chmod(0o755)
    return bin_dir, launcher

  def assert_worker_stopped(self, pid: str) -> None:
    deadline = time.monotonic() + 5
    while True:
      # Read only the known fixture PID; an unreaped zombie is also done.
      status = subprocess.run(  # noqa: S603
        ["/bin/ps", "-p", pid, "-o", "stat="],
        capture_output=True,
        text=True,
        check=False,
      )
      if status.returncode or status.stdout.strip().startswith("Z"):
        return
      self.assertLess(time.monotonic(), deadline, "old worker still alive")
      time.sleep(0.02)

  def test_replacement_preserves_unrelated_editor_observer_and_caller(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      (home / "dotfiles" / "scripts").mkdir(parents=True)
      bin_dir, launcher = self.prepare_replacement_fixture(root)
      # Safe: fixed Bash command and a fixture-only process label.
      previous = subprocess.Popen(  # noqa: S603
        ["/bin/bash", "-c", "read -r line", "nvim", str(launcher)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
      )
      current = None
      try:
        # Safe: execute only the copied repository script with fixture PATH/HOME.
        current = subprocess.Popen(  # noqa: S603
          ["/bin/bash", str(launcher)],
          env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "KEEPWARM_INBOX": "none",
          },
          stdin=subprocess.DEVNULL,
          stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL,
          start_new_session=True,
        )
        self.assertEqual(current.wait(timeout=5), 0)
        self.assertIsNone(previous.poll(), "unrelated editor must survive startup")
        log = home / "dotfiles" / "scripts" / "keepwarm.log"
        self.assertIn("keepwarm started", log.read_text(encoding="utf-8"))
        deadline = time.monotonic() + 5
        while not (home / "workers").exists():
          self.assertLess(time.monotonic(), deadline)
          time.sleep(0.02)
        old_worker = (home / "workers").read_text().splitlines()[0]
        # Reuse a caller whose command line also contains the script path.
        replacement = subprocess.Popen(  # noqa: S603
          ["/bin/bash", "-c", 'bash "$1"; read -r line', "observer", str(launcher)],
          env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "KEEPWARM_INBOX": "none",
          },
          stdin=subprocess.PIPE,
          stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL,
          start_new_session=True,
        )
        try:
          deadline = time.monotonic() + 5
          while "worker replaced, exiting" not in log.read_text(encoding="utf-8"):
            self.assertLess(time.monotonic(), deadline, "old worker did not retire")
            time.sleep(0.02)
          self.assertIsNone(previous.poll())
          self.assertIsNone(replacement.poll(), "observer/caller must survive")
          self.assertEqual(log.read_text().count("keepwarm started"), 2)
          self.assert_worker_stopped(old_worker)
          self.assertIsNone(replacement.poll())
        finally:
          with suppress(ProcessLookupError):
            os.killpg(replacement.pid, signal.SIGKILL)
          replacement.wait(timeout=5)
          if replacement.stdin:
            replacement.stdin.close()
        self.assertFalse((home / "unexpected-runner-call").exists())
      finally:
        for process in (current, previous):
          if process is None:
            continue
          with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
          process.wait(timeout=5)
        if previous.stdin:
          previous.stdin.close()

  def test_concurrent_launches_replace_stale_state_and_leave_one_worker(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      (home / "dotfiles/scripts").mkdir(parents=True)
      state = home / ".cache/keepwarm/current"
      state.parent.mkdir(parents=True)
      state.write_text("stale-or-malformed-token\n")
      held = state.parent / "since-m4128_claude-host"
      held.write_text("1\n")
      bin_dir, launcher = self.prepare_replacement_fixture(root)
      processes: list[subprocess.Popen[bytes]] = []
      try:
        for _ in range(5):
          # Keep each accepted PID for cleanup even if a later spawn fails.
          processes.append(  # noqa: PERF401
            subprocess.Popen(  # noqa: S603
              ["/bin/bash", str(launcher)],
              env={
                **os.environ,
                "HOME": str(home),
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "KEEPWARM_INBOX": "none",
              },
              stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL,
              stderr=subprocess.DEVNULL,
              start_new_session=True,
            )
          )
        for process in processes:
          self.assertEqual(process.wait(timeout=5), 0)
        log = home / "dotfiles/scripts/keepwarm.log"
        deadline = time.monotonic() + 5
        while log.read_text().count("worker replaced, exiting") != len(processes) - 1:
          self.assertLess(time.monotonic(), deadline, "losing workers did not retire")
          time.sleep(0.02)
        self.assertEqual(log.read_text().count("keepwarm started"), 5)
        # A continuing wait from the winner proves it did not retire as well.
        waits = home / "workers"
        before = waits.read_text() if waits.exists() else ""
        deadline = time.monotonic() + 5
        while not waits.exists() or waits.read_text() == before:
          self.assertLess(time.monotonic(), deadline, "winning worker stopped")
          time.sleep(0.02)
        self.assertNotEqual(state.read_text(), "stale-or-malformed-token\n")
        self.assertFalse(held.exists(), "a new worker restarts every hold")
      finally:
        for process in processes:
          with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
          process.wait(timeout=5)

  def test_replacement_finishes_inflight_request_but_starts_no_more_old_requests(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      (home / "dotfiles/scripts").mkdir(parents=True)
      bin_dir = root / "bin"
      bin_dir.mkdir()
      commands = {
        "sleep": "exec /bin/sleep 0.01",
        "pkill": 'touch "$HOME/unexpected-kill"; exit 1',
        "ssh": (
          'printf "%s\\n" "$FIXTURE_WORKER" >> "$HOME/requests"\n'
          'if [ "$FIXTURE_WORKER" = old ]; then\n'
          '  while [ ! -f "$HOME/release" ]; do /bin/sleep 0.01; done\n'
          "fi\n"
          "printf 'Oi\\n'"
        ),
      }
      for name, body in commands.items():
        command = bin_dir / name
        command.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        command.chmod(0o755)
      processes: list[subprocess.Popen[bytes]] = []
      try:
        for worker in ("old", "new"):
          process = subprocess.Popen(  # noqa: S603
            ["/bin/bash", str(REPOSITORY / "scripts/keepwarm")],
            env={
              **os.environ,
              "HOME": str(home),
              "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
              "KEEPWARM_INBOX": "none",
              "FIXTURE_WORKER": worker,
            },
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
          )
          processes.append(process)
          self.assertEqual(process.wait(timeout=5), 0)
          deadline = time.monotonic() + 5
          requests = home / "requests"
          while (
            not requests.exists() or worker not in requests.read_text().splitlines()
          ):
            self.assertLess(time.monotonic(), deadline, "fixture request not reached")
            time.sleep(0.02)
        log = home / "dotfiles/scripts/keepwarm.log"
        self.assertNotIn("worker replaced, exiting", log.read_text())
        (home / "release").touch()
        deadline = time.monotonic() + 5
        while "worker replaced, exiting" not in log.read_text():
          self.assertLess(time.monotonic(), deadline, "inflight worker did not retire")
          time.sleep(0.02)
        self.assertEqual((home / "requests").read_text().splitlines().count("old"), 1)
        self.assertIn("m132/agy-sannux ping ok: Oi", log.read_text())
        self.assertFalse((home / "unexpected-kill").exists())
      finally:
        for process in processes:
          with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
          process.wait(timeout=5)


if __name__ == "__main__":
  unittest.main()
