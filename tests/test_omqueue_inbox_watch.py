# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import os
import unittest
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
    self.assertEqual(self.run_main(RuntimeError("omqueue job list broke")), [])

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
    chunk = {
      "encoding": "base64",
      "base64": base64.b64encode(stderr_text.encode()).decode(),
    }
    stderr = {"availability": "available", "first": chunk, "artifactId": "art-1"}
    detail = {
      "attempts": [
        {
          "attemptNumber": 1,
          "state": "failed",
          "outcome": {"code": "EXIT_NONZERO", "exitCode": 2},
          "output": {"stderr": stderr},
        }
      ]
    }
    job = {"jobId": "job-1", "label": "nightly", "state": "failed"}
    return cast("dict[str, Any]", watch.build_alert(job, detail, "host1"))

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
    self.assertIn("omqueue output read art-1", alert["body"])
    self.assertLess(len(json.dumps(alert["context"])), 16 * 1024)

  def test_non_ascii_stderr_fits_the_inbox_context_in_bytes(self):
    lines = [f"{i:02d} " + "日本語" * 130 for i in range(25)]
    alert = self.alert("\n".join(lines))
    tail: list[str] = alert["context"]["stderr_tail"]
    self.assertTrue(tail[-1].startswith("24 "))
    size = len(json.dumps(alert["context"], ensure_ascii=False).encode())
    self.assertLess(size, 16 * 1024)


if __name__ == "__main__":
  unittest.main()
