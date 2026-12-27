# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ALERT = Path(__file__).resolve().parents[1] / "scripts/agent_alert"
BELL = {"terminalSequence": "\a"}


class AgentAlertTest(unittest.TestCase):
  def setUp(self) -> None:
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.folder = Path(folder.name)
    self.focus("%1 attached")
    self.fake("ioreg", """echo '"HIDIdleTime" = 1000000000'""")
    self.fake("pgrep", "echo 1")  # OBS is open: the tests make no sound

  def fake(self, name: str, body: str) -> None:
    path = self.folder / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)

  def focus(self, client: str) -> None:
    self.fake("tmux", f"echo '{client}'")

  def run_hook(self, event: str, entry: str = "cli", **data: str) -> object:
    # Safe: runs the hook itself, with fake commands first in the PATH.
    result = subprocess.run(  # noqa: S603
      [sys.executable, str(ALERT)],
      input=json.dumps({"hook_event_name": event, "session_id": "s", **data}),
      env={
        **os.environ,
        "PATH": f"{self.folder}:{os.environ['PATH']}",
        "TMPDIR": str(self.folder),
        "TMUX_PANE": "%1",
        "CLAUDE_CODE_ENTRYPOINT": entry,
      },
      capture_output=True,
      text=True,
      check=True,
    )
    return json.loads(result.stdout) if result.stdout else None

  def stop(self, **data: str) -> object:
    return self.run_hook("Stop", **{"last_assistant_message": "Done.", **data})

  def test_a_long_turn_alerts_and_a_quick_one_does_not(self) -> None:
    self.assertIsNone(self.run_hook("UserPromptSubmit"))
    self.assertIsNone(self.stop())
    note = next(self.folder.glob("agent-alert-*"))
    old = time.time() - 61
    os.utime(note, (old, old))
    self.assertEqual(self.stop(), BELL)

  def test_silent_while_the_pane_is_in_front(self) -> None:
    self.focus("%1 attached,focused,UTF-8")
    self.assertIsNone(self.stop())
    self.focus("%2 attached,focused,UTF-8")
    self.assertEqual(self.stop(), BELL)

  def test_in_front_of_nobody_alerts(self) -> None:
    self.focus("%1 attached,focused,UTF-8")
    self.fake("ioreg", """echo '"HIDIdleTime" = 121000000000'""")
    self.assertEqual(self.stop(), BELL)

  def test_silent_with_nothing_said_or_nobody_there(self) -> None:
    self.assertIsNone(self.stop(last_assistant_message=""))
    self.assertIsNone(self.stop(entry="sdk-cli"))

  def test_only_a_wait_for_an_answer_notifies(self) -> None:
    for kind, wanted in (("permission_prompt", BELL), ("idle_prompt", None)):
      with self.subTest(kind):
        self.assertEqual(self.run_hook("Notification", notification_type=kind), wanted)


if __name__ == "__main__":
  unittest.main()
