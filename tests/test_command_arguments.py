# Copyright (c) 2026 Luiz Otávio Miranda
"""Commands that delete, pull, push or kill do nothing on --help or a mistake."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Full paths, so run_tests picks this file when one of them changes.
COMMANDS = (
  "scripts/clear_omnivoice_cache",
  "scripts/clear_projects",
  "scripts/clear_tts_cache",
  "scripts/commit_dotfiles",
  "scripts/pullall",
  "scripts/restart_terminal",
  "scripts/stop_omnivoicetts",
  "scripts/synchosts",
)
# These only check things, but a check run in place of the help answers nothing.
HELP_ONLY = ("scripts/installs_sandbox_smoke", "scripts/vuln_check")
# Anything one of them would act through.
ACTORS = (
  "docker",
  "find",
  "git",
  "npm",
  "pgrep",
  "pkill",
  "rm",
  "rsync",
  "ssh",
  "tmux",
  "uv",
)


class CommandArgumentsTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="arguments fixture ")
    self.addCleanup(temporary.cleanup)
    self.home = Path(temporary.name).resolve()
    self.log = self.home / "calls"
    self.bin = self.home / "bin"
    (self.home / "dotfiles/zsh").mkdir(parents=True)
    (self.home / "dotfiles/zsh/.zshrc").touch()
    self.bin.mkdir()
    for name in ACTORS:
      path = self.bin / name
      path.write_text('#!/bin/sh\nprintf "%s\\n" "${0##*/} $*" >>"$CALLS"\n')
      path.chmod(0o755)

  def run_command(self, name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(ROOT / name), *args],
      env={
        "HOME": str(self.home),
        "PROJECTS_DIR": str(self.home / "projects"),
        "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(self.log),
      },
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
    )

  def test_help_prints_and_does_nothing(self) -> None:
    for name in (*COMMANDS, *HELP_ONLY):
      with self.subTest(command=name):
        result = self.run_command(name, "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(Path(name).name, result.stdout)
        self.assertFalse(self.log.exists())

  def test_an_unknown_option_is_named_and_does_nothing(self) -> None:
    for name in COMMANDS:
      with self.subTest(command=name):
        result = self.run_command(name, "--tpyo")
        self.assertIn(result.returncode, (1, 2))
        self.assertIn("--tpyo", result.stderr)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
  unittest.main()
