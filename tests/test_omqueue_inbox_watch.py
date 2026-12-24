# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/omqueue_inbox_watch"


def load_watch():
  loader = importlib.machinery.SourceFileLoader("omqueue_inbox_watch", str(SCRIPT))
  spec = importlib.util.spec_from_loader(loader.name, loader)
  assert spec is not None
  module = importlib.util.module_from_spec(spec)
  loader.exec_module(module)
  return module


class CheckInTests(unittest.TestCase):
  def run_main(self, watch_error: Exception | None) -> list[str]:
    module = load_watch()
    check_ins: list[str] = []

    def fake_watch(*_args: object) -> None:
      if watch_error:
        raise watch_error

    def fake_check_in(_inbox: str, name: str) -> None:
      check_ins.append(name)

    def fake_warn(_message: str) -> None:
      pass

    with (
      mock.patch.object(module, "watch", fake_watch),
      mock.patch.object(module, "check_in", fake_check_in),
      mock.patch.object(module, "warn", fake_warn),
      mock.patch.object(module, "host_name", return_value="testhost"),
      mock.patch.object(module.sys, "argv", ["omqueue_inbox_watch"]),
      mock.patch.dict(os.environ, {"OMQUEUE_WATCH_INBOX": "http://127.0.0.1:9"}),
    ):
      module.main()
    return check_ins

  def test_good_run_checks_in(self):
    self.assertEqual(self.run_main(None), ["queue-testhost"])

  def test_crashed_watch_does_not_check_in(self):
    self.assertEqual(self.run_main(RuntimeError("omq ls broke")), [])

  def test_trial_labels_never_alert(self):
    module = load_watch()
    skip = {"exact-label"}
    self.assertTrue(module.is_skipped("try-sp-ed25519-check6", skip))
    self.assertTrue(module.is_skipped("exact-label", skip))
    self.assertFalse(module.is_skipped("nightly", skip))
    self.assertFalse(module.is_skipped("retry-nightly", skip))
    self.assertFalse(module.is_skipped(None, skip))


class AlertTests(unittest.TestCase):
  def alert(self, stderr_text: str) -> dict[str, Any]:
    watch = load_watch()
    outcome = {"code": "COMMAND_EXITED_NONZERO", "exitCode": 2}
    job = {"jobId": "job-1", "label": "nightly", "state": "failed", "outcome": outcome}
    tail = watch.stderr_tail(stderr_text)
    return cast("dict[str, Any]", watch.build_alert(job, tail, "host1"))

  def test_stderr_tail_goes_to_context_not_body(self):
    lines = [f"Traceback line {i} " + "x" * 150 for i in range(40)] + [
      "token=abc123secret"
    ]
    alert = self.alert("\n".join(lines))
    self.assertNotIn("Traceback line", alert["body"])
    self.assertLess(len(alert["body"]), 800)
    tail: list[str] = alert["context"]["stderr_tail"]
    self.assertEqual(len(tail), 20)
    self.assertEqual(tail[-1], "token=***")
    self.assertIn("omq logs job-1 --err", alert["body"])
    self.assertLess(len(json.dumps(alert["context"])), 16 * 1024)

  def test_a_job_that_reported_itself_is_not_reported_twice(self):
    watch = load_watch()

    def reported(stderr: str, **outcome: object) -> bool:
      return watch.reported_itself({"outcome": outcome}, watch.stderr_tail(stderr))

    said = f"boom\n{watch.REPORTED_LINE}\n\n"
    self.assertTrue(reported(said, exitCode=65))
    self.assertFalse(reported(said, exitCode=None, exitSignal="SIGKILL"))
    self.assertFalse(reported("boom\n", exitCode=65))
    self.assertFalse(reported(f"echo {watch.REPORTED_LINE}\n", exitCode=65))
    # A Job that only quoted the line, then failed, still alerts.
    self.assertFalse(reported(said + "one more line\n", exitCode=65))
    self.assertFalse(reported("\n", exitCode=65))
    self.assertFalse(watch.reported_itself({}, [watch.REPORTED_LINE]))

  def test_non_ascii_stderr_fits_the_inbox_context_in_bytes(self):
    lines = [f"{i:02d} " + "日本語" * 130 for i in range(25)]
    alert = self.alert("\n".join(lines))
    tail: list[str] = alert["context"]["stderr_tail"]
    self.assertTrue(tail[-1].startswith("24 "))
    size = len(json.dumps(alert["context"], ensure_ascii=False).encode())
    self.assertLess(size, 16 * 1024)


FAKE_OMQ = Path(__file__).resolve().parent / "fake_omq.py"
HEALTHY: dict[str, Any] = {"healthy": True, "problems": []}


class OmqTests(unittest.TestCase):
  """Whole runs against tests/fake_omq.py."""

  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name)
    self.seen = self.root / "seen"
    self.state = self.root / "omq.json"
    self.jobs: list[dict[str, Any]] = []
    self.status: dict[str, Any] = HEALTHY

  def add_job(self, number: int, **more: object) -> str:
    job_id = f"019b0000-0000-7000-8000-{number:012x}"
    now = datetime.now(timezone.utc)
    finished = now - timedelta(minutes=60 - number)
    stamp = finished.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    self.jobs.append(
      {
        "jobId": job_id,
        "state": "failed",
        "label": "nightly",
        "concurrencyKey": None,
        "createdAt": stamp,
        "startedAt": stamp,
        "finishedAt": stamp,
        "origin": {"kind": "manual"},
        "outcome": {
          "code": "COMMAND_EXITED_NONZERO",
          "reason": None,
          "exitCode": 3,
          "exitSignal": None,
          "diagnostic": "Command exited with status 3.",
        },
        "command": {"executable": "/bin/x", "arguments": [], "workingDirectory": "/"},
        "stdin": f"input {number}",
        "err": "line one\npassword=hunter2\n",
        **more,
      }
    )
    return job_id

  def run_watch(self) -> tuple[list[dict[str, Any]], bool]:
    """One run: the alerts it posted, and whether it checked in."""
    document = {"jobs": self.jobs, "schedules": [], "status": self.status}
    self.state.write_text(json.dumps(document))
    module = load_watch()
    alerts: list[dict[str, Any]] = []
    check_ins: list[str] = []

    def fake_post(_inbox: str, alert: dict[str, Any]) -> None:
      alerts.append(json.loads(json.dumps(alert)))

    def fake_check_in(_inbox: str, name: str) -> None:
      check_ins.append(name)

    def fake_warn(_message: str) -> None:
      pass

    environment = {
      "HOME": str(self.root),
      "OMQUEUE_WATCH_INBOX": "http://127.0.0.1:9",
      "OMQUEUE_WATCH_STATE": str(self.seen),
      "BQ_OMQ": str(FAKE_OMQ),
      "FAKE_OMQ_STATE": str(self.state),
    }
    with (
      mock.patch.object(module, "post", fake_post),
      mock.patch.object(module, "check_in", fake_check_in),
      mock.patch.object(module, "warn", fake_warn),
      mock.patch.object(module, "host_name", return_value="host1"),
      mock.patch.object(module.sys, "argv", ["omqueue_inbox_watch"]),
      mock.patch.dict(os.environ, environment),
    ):
      module.main()
    return alerts, check_ins == ["queue-host1"]

  def test_a_failure_becomes_one_alert_with_the_same_shape(self) -> None:
    self.seen.write_text("")
    job_id = self.add_job(1)
    self.add_job(2, state="succeeded")
    alerts, checked_in = self.run_watch()

    self.assertTrue(checked_in)
    [alert] = alerts
    self.assertEqual(alert["dedupe_key"], "omqueue-host1-nightly")
    self.assertIn("nightly", alert["title"])
    self.assertEqual(alert["context"]["stderr_tail"], ["line one", "password=***"])
    self.assertIn(f"`omq show {job_id}`", alert["body"])
    self.assertIn(f"`omq logs {job_id} --err`", alert["body"])
    self.assertEqual(self.run_watch(), ([], True))

  def test_unnamed_jobs_are_told_apart_by_what_they_run(self) -> None:
    self.seen.write_text("")
    for number, text in ((1, "same"), (2, "same"), (3, "other")):
      self.add_job(number, label=None, stdin=text)
    alerts, _ = self.run_watch()
    first, second, third = (alert["dedupe_key"] for alert in alerts)
    self.assertEqual(first, second)
    self.assertNotEqual(first, third)

  def test_trial_labels_and_failures_older_than_two_days_never_alert(self) -> None:
    self.seen.write_text("")
    self.add_job(1, label="try-something")
    self.add_job(2, finishedAt="2026-01-01T00:00:00.000Z")
    self.assertEqual(self.run_watch(), ([], True))

  def test_the_first_run_ever_starts_from_what_is_there(self) -> None:
    self.add_job(1)
    self.run_watch()
    self.assertEqual(self.run_watch()[0], [])
    self.add_job(2)
    self.assertEqual(len(self.run_watch()[0]), 1)

  def test_an_unhealthy_engine_is_one_high_alert_and_still_a_check_in(self) -> None:
    self.seen.write_text("")
    self.status = {"healthy": False, "problems": ["the loop stopped", "disk is full"]}
    alerts, checked_in = self.run_watch()
    self.assertTrue(checked_in)
    [alert] = alerts
    self.assertEqual(alert["priority"], "high")
    self.assertEqual(alert["dedupe_key"], "omqueue-engine-host1")
    self.assertIn("- the loop stopped\n- disk is full", alert["body"])
    self.assertEqual(self.run_watch()[0][0]["dedupe_key"], alert["dedupe_key"])

  def test_health_is_reported_even_when_jobs_cannot_be_read(self) -> None:
    self.seen.write_text("")
    self.jobs = cast("list[dict[str, Any]]", [{"broken": True}])
    self.status = {"healthy": False, "problems": ["1 job can't be read"]}
    alerts, checked_in = self.run_watch()
    self.assertEqual(
      [alert["dedupe_key"] for alert in alerts], ["omqueue-engine-host1"]
    )
    self.assertFalse(checked_in)

  def test_a_missing_omq_does_not_check_in(self) -> None:
    self.seen.write_text("")
    with mock.patch.object(sys.modules[__name__], "FAKE_OMQ", Path("/nowhere/omq")):
      self.assertEqual(self.run_watch(), ([], False))


if __name__ == "__main__":
  unittest.main()
