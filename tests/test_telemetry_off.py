# Copyright (c) 2026 Otávio Miranda
"""scripts/telemetry_off in a throwaway HOME with fake tools."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/telemetry_off"

# Each fake keeps its switch in $HOME/<tool>.off, and prints what the real one does.
FAKES = {
  "brew": """case "$2" in
    state) [ -e ~/brew.off ] && echo "InfluxDB analytics are disabled." ||
      echo "InfluxDB analytics are enabled." ;;
    off) touch ~/brew.off ;; esac""",
  "gh": """case "$2" in
    get) [ -e ~/gh.off ] && echo disabled || echo enabled ;;
    set) touch ~/gh.off ;; esac""",
  "rtk": """case "$2" in
    status) [ -e ~/rtk.off ] && echo "  enabled:       no" ||
      echo "  enabled:       yes" ;;
    disable) touch ~/rtk.off ;; esac""",
}


class TelemetryOffTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.home = Path(temporary.name).resolve()
    self.bin = self.home / "bin"
    self.bin.mkdir()
    for name, body in FAKES.items():
      self.fake(name, body)
    self.claude = self.home / ".claude/settings.json"
    self.claude.parent.mkdir()
    self.claude.write_text('{"model": "opus", "env": {"KEEP": "é"}}')
    self.docker = (
      self.home / "Library/Group Containers/group.com.docker/settings-store.json"
    )

  def fake(self, name: str, body: str) -> None:
    path = self.bin / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)

  def run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [sys.executable, str(SCRIPT), *args],
      env={"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin"},
      capture_output=True,
      text=True,
      check=False,
    )

  def test_check_reports_and_changes_nothing(self) -> None:
    before = self.claude.read_text()
    result = self.run_script("check")
    self.assertEqual(result.returncode, 1, result.stderr)
    for tool in ("claude", "astro", "brew", "gh", "rtk"):
      if tool != "astro":  # its folder appears with the first apply
        self.assertRegex(result.stdout, rf"(?m)^{tool} +SENDS")
    self.assertRegex(result.stdout, r"(?m)^sbx +skip")
    self.assertEqual(self.claude.read_text(), before)
    self.assertFalse((self.home / "gh.off").exists())

  def test_apply_turns_everything_off_and_keeps_the_rest(self) -> None:
    self.claude.chmod(0o640)
    applied = self.run_script("apply")
    self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
    settings = json.loads(self.claude.read_text())
    self.assertEqual(settings["model"], "opus")
    self.assertEqual(settings["env"], {"KEEP": "é", "DISABLE_ERROR_REPORTING": "1"})
    self.assertEqual(self.claude.stat().st_mode & 0o777, 0o640)
    self.assertEqual(self.run_script("check").returncode, 0)
    self.assertNotIn("turned off now", self.run_script("apply").stdout)

  def test_a_key_with_a_dot_in_its_name(self) -> None:
    folder = "Library/Application Support/com.docker.sandboxes/sandboxes"
    settings = self.home / folder / "settings.json"
    settings.parent.mkdir(parents=True)
    self.assertRegex(self.run_script("check").stdout, r"(?m)^sbx +SENDS")
    self.assertEqual(self.run_script("apply").returncode, 0)
    self.assertEqual(json.loads(settings.read_text()), {"telemetry.disabled": True})

  def test_a_linked_settings_file_stays_a_link(self) -> None:
    real = self.home / "real.json"
    self.claude.rename(real)
    self.claude.symlink_to(real)
    self.run_script("apply")
    self.assertTrue(self.claude.is_symlink())
    self.assertIn("DISABLE_ERROR_REPORTING", real.read_text())

  def test_a_broken_settings_file_is_reported_and_left_alone(self) -> None:
    self.claude.write_text("{ not json")
    result = self.run_script("apply")
    self.assertEqual(result.returncode, 1)
    self.assertRegex(result.stdout, r"(?m)^claude +ERROR")
    self.assertEqual(self.claude.read_text(), "{ not json")
    self.assertRegex(result.stdout, r"(?m)^gh +off")

  def test_a_tool_that_refuses_fails_the_run(self) -> None:
    self.fake("gh", "echo enabled")
    result = self.run_script("apply")
    self.assertEqual(result.returncode, 1)
    self.assertRegex(result.stdout, r"(?m)^gh +SENDS")

  def test_docker_stopped_gets_its_file_edited(self) -> None:
    self.docker.parent.mkdir(parents=True)
    self.docker.write_text('{"AutoStart": true}')
    self.assertEqual(self.run_script("apply").returncode, 0)
    self.assertEqual(
      json.loads(self.docker.read_text()),
      {"AutoStart": True, "AnalyticsEnabled": False},
    )

  def test_docker_running_is_asked_through_its_socket(self) -> None:
    self.docker.parent.mkdir(parents=True)
    self.docker.write_text("{}")
    # Accepts the request without saving: the script must not edit the file itself.
    self.fake("curl", 'echo "$@" >~/curl.args')
    result = self.run_script("apply")
    self.assertEqual(result.returncode, 1)
    self.assertIn("backend.sock", (self.home / "curl.args").read_text())
    self.assertEqual(self.docker.read_text(), "{}")

  def test_nothing_sets_do_not_track(self) -> None:
    # Claude Code reads it as DISABLE_TELEMETRY and loses its feature flags.
    for path in [REPO / "install.sh", *(REPO / "zsh/config").iterdir()]:
      self.assertNotRegex(path.read_text(), r"(?m)^[^#\n]*DO_NOT_TRACK=", str(path))


if __name__ == "__main__":
  unittest.main()
