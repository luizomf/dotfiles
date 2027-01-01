# Copyright (c) 2026 Luiz Otávio Miranda
"""updateall with every tool faked: nothing here updates or deletes anything."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ZSH = shutil.which("zsh")
TOOLS = ("brew", "uv", "npm", "tmux", "sudo", "python3", "dnf")
HELPERS = (
  "cleanNeovimLogs",
  "docker-noprompt",
  "history_sync",
  "npm_global_upgrade",
  "shell_parity",
  "vuln_check",
)


@unittest.skipUnless(ZSH, "zsh not found")
class UpdateAllTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="updateall fixture ")
    self.addCleanup(temporary.cleanup)
    self.home = Path(temporary.name).resolve()
    self.log = self.home / "calls"
    self.bin = self.home / "bin"
    scripts = self.home / "dotfiles/scripts"
    omz = self.home / "omz/tools"
    self.omz_stamp = self.home / "omz/cache/.zsh-update"
    for directory in (self.bin, scripts, omz, self.omz_stamp.parent):
      directory.mkdir(parents=True)
    # FAIL holds the start of the call that fails, "brew upgrade" for one.
    fake = (
      '#!/bin/sh\ncall="${0##*/} $*"\nprintf "%s\\n" "$call" >>"$CALLS"\n'
      'case "$call" in "${FAIL:-none}"*) exit 7 ;; esac\n'
    )
    for path in (
      *(self.bin / name for name in TOOLS),
      *(scripts / name for name in HELPERS),
    ):
      path.write_text(fake)
      path.chmod(0o755)
    (omz / "upgrade.sh").write_text('print -r -- "omz $*" >>"$CALLS"\n')
    (self.home / ".zshrc").write_text(f'export ZSH="{self.home}/omz"\n')
    self.script = scripts / "updateall"
    shutil.copy2(ROOT / "scripts/updateall", self.script)

  def run_script(self, *args: str, fail: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(ZSH), "-f", str(self.script), *args],
      env={
        "HOME": str(self.home),
        "PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "CALLS": str(self.log),
        "FAIL": fail or "none",
      },
      capture_output=True,
      text=True,
      check=False,
    )

  def calls(self) -> list[str]:
    return self.log.read_text().splitlines() if self.log.exists() else []

  def test_help_and_mistakes_run_nothing(self) -> None:
    for argument, status in (("--help", 0), ("-h", 0), ("-n", 2), ("brew", 2)):
      with self.subTest(argument=argument):
        self.assertEqual(self.run_script(argument).returncode, status)
        self.assertEqual(self.calls(), [])

  def test_a_good_run_says_so_last(self) -> None:
    result = self.run_script()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("updateall: done", result.stdout.splitlines()[-1])
    self.assertEqual(self.calls().count("omz -i -v default"), 1)
    # Without the stamp, the next shell stops at Oh My Zsh's update question.
    self.assertRegex(self.omz_stamp.read_text(), r"^LAST_EPOCH=\d{5}\n$")

  def test_a_failed_step_is_named_and_stops_nothing(self) -> None:
    result = self.run_script(fail="brew upgrade")
    self.assertEqual(result.returncode, 1)
    self.assertIn("  brew upgrade (exit 7)", result.stderr.splitlines())
    calls = self.calls()
    for later in ("brew cleanup", "uv self update", "sudo dnf upgrade -y --refresh"):
      self.assertIn(later, calls)

  def test_python_gets_its_modules_and_a_distros_is_left_alone(self) -> None:
    """User site for uv's managed Python alone: elsewhere it shadows the distro's."""
    marker, purelib = self.home / "EXTERNALLY-MANAGED", self.home / "site-packages"
    python = self.bin / "python3"
    python.write_text(f'#!/bin/sh\nprintf "%s\\n" "{marker}" "{purelib}" /user/site\n')
    install = "uv pip install --quiet --upgrade --only-binary :all:"
    install += f" --python {python}"
    for case, expected in (
      ("distro", []),
      ("own", [f"{install} pillow pyyaml"]),
      ("managed", [f"{install} --target /user/site pillow pyyaml"]),
    ):
      with self.subTest(case=case):
        if case == "own":
          purelib.mkdir()
        elif case == "managed":
          marker.touch()
        self.log.unlink(missing_ok=True)
        self.assertEqual(self.run_script().returncode, 0)
        pips = [call for call in self.calls() if call.startswith("uv pip")]
        self.assertEqual(pips, expected)

  def test_a_drift_between_shells_is_a_failed_step(self) -> None:
    result = self.run_script(fail="shell_parity")
    self.assertEqual(result.returncode, 1)
    self.assertIn("shell_parity (exit 7)", result.stderr)

  def test_a_missing_tool_is_skipped(self) -> None:
    (self.bin / "brew").unlink()
    result = self.run_script()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertFalse([call for call in self.calls() if call.startswith("brew")])


if __name__ == "__main__":
  unittest.main()
