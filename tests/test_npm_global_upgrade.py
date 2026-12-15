# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/npm_global_upgrade"

# Prints canned `npm outdated` lines and records every other call.
FAKE_NPM = """#!/usr/bin/env bash
if [[ "$1" == outdated ]]; then
  cat "$NPM_FAKE_OUTDATED"
  exit "${NPM_FAKE_STATUS:-1}"
fi
printf '%s\\n' "$*" >> "$NPM_FAKE_LOG"
"""

OUTDATED = (
  "/lib/node_modules/@google/gemini-cli:@google/gemini-cli@0.72.1:"
  "@google/gemini-cli@0.73.0:@google/gemini-cli@0.72.1:lib\n"
  "/lib/node_modules/prettier:prettier@3.10.10:prettier@3.10.9:"
  "prettier@3.10.10:lib\n"
)


class NpmGlobalUpgradeTests(unittest.TestCase):
  def run_script(
    self, outdated: str, status: int = 1
  ) -> tuple[subprocess.CompletedProcess[str], str]:
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      npm = root / "npm"
      npm.write_text(FAKE_NPM)
      npm.chmod(0o755)
      (root / "outdated").write_text(outdated)
      log = root / "log"
      result = subprocess.run(  # noqa: S603
        [str(SCRIPT), "@google/gemini-cli", "prettier"],
        env={
          "PATH": f"{root}:/usr/bin:/bin",
          "NPM_FAKE_OUTDATED": str(root / "outdated"),
          "NPM_FAKE_LOG": str(log),
          "NPM_FAKE_STATUS": str(status),
        },
        capture_output=True,
        text=True,
        check=False,
      )
      return result, log.read_text() if log.exists() else ""

  def test_installs_upgrades_and_keeps_versions_newer_than_the_cutoff(self):
    result, calls = self.run_script(OUTDATED)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(calls, "install -g prettier@3.10.10\n")
    self.assertIn("keeping @google/gemini-cli@0.73.0", result.stdout)

  def test_does_nothing_when_nothing_is_outdated(self):
    result, calls = self.run_script("", status=0)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(calls, "")
    self.assertIn("nothing to upgrade", result.stdout)

  def test_fails_when_npm_outdated_fails_without_output(self):
    result, calls = self.run_script("", status=1)
    self.assertEqual(result.returncode, 1)
    self.assertIn("npm outdated failed", result.stderr)
    self.assertEqual(calls, "")

  def test_a_release_upgrades_its_prerelease_and_not_the_reverse(self):
    outdated = (
      "/lib/node_modules/a:a@2.0.0:a@2.0.0-rc.1:a@2.0.0:lib\n"
      "/lib/node_modules/b:b@3.0.0:b@3.1.0-beta.1:b@3.0.0:lib\n"
    )
    result, calls = self.run_script(outdated)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(calls, "install -g a@2.0.0\n")
    self.assertIn("keeping b@3.1.0-beta.1", result.stdout)


if __name__ == "__main__":
  unittest.main()
