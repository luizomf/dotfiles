# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import unittest
from pathlib import Path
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


if __name__ == "__main__":
  unittest.main()
