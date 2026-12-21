# Copyright (c) 2026 Otávio Miranda
"""Every command in scripts/ is executable in Git, so it runs from PATH on every host.

A file written without the bit passes every other check and then fails on the
other hosts with "permission denied" (installs_sandbox_smoke, 2026-12-21).
"""

import subprocess
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
# Shebang files that are sourced, never run.
SOURCED = {"scripts/site_git_automation_lock"}


class ScriptsExecutableTests(unittest.TestCase):
  def test_shebang_scripts_are_executable_in_git(self) -> None:
    listing = subprocess.run(
      ["git", "ls-files", "-s", "--", "scripts"],  # noqa: S607
      cwd=REPOSITORY,
      capture_output=True,
      text=True,
      check=True,
    ).stdout
    missing: list[str] = []
    for line in listing.splitlines():
      meta, path = line.split("\t", 1)
      if path.count("/") != 1 or path in SOURCED:
        continue
      with (REPOSITORY / path).open("rb") as handle:
        if handle.read(2) != b"#!":
          continue
      if not meta.startswith("100755"):
        missing.append(path)
    self.assertEqual(missing, [], "run: git add --chmod=+x " + " ".join(missing))


if __name__ == "__main__":
  unittest.main()
