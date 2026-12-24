# Copyright (c) 2026 Otávio Miranda
"""scripts/omqueue_top, omqueue_follow and omqueue_schedule, on tests/fake_omq.py."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPTS = REPOSITORY / "scripts"
FAKE_OMQ = REPOSITORY / "tests" / "fake_omq.py"
OLDER, NEWER = (f"019b0000-0000-7000-8000-00000000000{n}" for n in (1, 2))


def job(job_id: str, minute: int, state: str, out: str) -> dict[str, Any]:
  return {
    "jobId": job_id,
    "label": "nightly",
    "concurrencyKey": None,
    "state": state,
    "createdAt": f"2026-06-22T12:0{minute}:00.000Z",
    "finishedAt": None,
    "out": out,
  }


def schedule(name: str, command: dict[str, Any], **more: str) -> dict[str, Any]:
  row = {"scheduleId": f"id-{name}", "label": name, "status": "enabled", "at": None}
  return {**row, "createdAt": "2026-06-22T12:00:00.000Z", "command": command, **more}


def command(executable: str, *arguments: str) -> dict[str, Any]:
  return {"executable": executable, "arguments": arguments, "workingDirectory": "/"}


class HelperTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    root = Path(temporary.name)
    (root / "omq").symlink_to(FAKE_OMQ)
    self.state = root / "omq.json"
    self.environment = {
      **os.environ,
      "PATH": f"{root}:{os.environ['PATH']}",
      "FAKE_OMQ_STATE": str(self.state),
    }
    by_bq = command("/home/me/dotfiles/scripts/bq", "--internal-run")
    given = json.dumps(command("/home/me/bin/report", "--draft", "two words"))
    document = {
      "jobs": [
        job(OLDER, 1, "failed", "older\n"),
        job(NEWER, 2, "succeeded", "newer\n"),
      ],
      "schedules": [
        schedule("once", by_bq, stdin=given, at="2030-01-02T12:00:00Z"),
        schedule("cron", command("/bin/tick"), cron="0 * * * *", timeZone="UTC"),
        schedule("gone", command("/bin/gone"), at="2026-01-01T00:00:00Z"),
      ],
    }
    document["schedules"][2]["status"] = "removed"
    self.state.write_text(json.dumps(document), encoding="utf-8")

  def run_helper(self, name: str, *arguments: str) -> tuple[int, str]:
    result = subprocess.run(  # noqa: S603
      [str(SCRIPTS / name), *arguments],
      env=self.environment,
      capture_output=True,
      text=True,
      check=False,
    )
    return result.returncode, result.stdout

  def test_top_lists_what_omq_ls_lists(self) -> None:
    status, output = self.run_helper("omqueue_top", "--state", "failed")
    self.assertEqual(status, 0)
    self.assertEqual([row["jobId"] for row in json.loads(output)["jobs"]], [OLDER])

  def test_follow_takes_an_id_or_the_newest_match(self) -> None:
    follow = "omqueue_follow"
    self.assertEqual(self.run_helper(follow, OLDER), (0, "older\n"))
    label = ("--label", "nightly")
    self.assertEqual(self.run_helper(follow, *label), (0, "newer\n"))
    failed = self.run_helper(follow, *label, "--state", "failed")
    self.assertEqual(failed, (0, "older\n"))
    self.assertEqual(self.run_helper(follow, "--label", "none"), (1, ""))
    self.assertEqual(self.run_helper(follow)[0], 2)

  def test_schedule_shows_the_command_bq_was_given(self) -> None:
    status, output = self.run_helper("omqueue_schedule")
    self.assertEqual(status, 0)
    _, once, cron = output.splitlines()
    self.assertIn('"/home/me/bin/report" "--draft" "two words"', once)
    self.assertIn("2030-01-02T12:00:00Z", once)
    self.assertIn("cron 0 * * * * [UTC]", cron)
    self.assertIn('"/bin/tick"', cron)
    self.assertIn("removed", self.run_helper("omqueue_schedule", "--all")[1])


if __name__ == "__main__":
  unittest.main()
