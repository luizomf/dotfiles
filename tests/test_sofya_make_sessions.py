# Copyright (c) 2026 Otávio Miranda
"""sofya_make_sessions: a session for each project, and none twice."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

COMMAND = Path(__file__).resolve().parents[1] / "scripts" / "sofya_make_sessions"
# Keeps the list in a file: one line for each window, "session<TAB>folder".
FAKE = """#!/usr/bin/env bash
[[ -z ${SOFYA_FAILS:-} ]] || exit 1
command=$1; shift
if [[ $command == list-sessions ]]; then cut -f1 "$LIST" | uniq; exit; fi
while (($#)); do
  case $1 in
    -s|-t) session=${2%:}; shift ;;
    -c) folder=$2; shift ;;
  esac
  shift
done
printf '%s\\t%s\\n' "$session" "$folder" >>"$LIST"
"""


class SofyaMakeSessionsTestCase(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="sofya sessions ")
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    for folder in ("bin", "projects/my.site", "projects/two words", "projects/kept"):
      (self.root / folder).mkdir(parents=True)
    fake = self.root / "bin" / "sofya"
    fake.write_text(FAKE)
    fake.chmod(0o755)
    self.list = self.root / "list"
    self.list.write_text("kept\t/elsewhere\n")

  def run_it(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    path = f"{self.root / 'bin'}:{os.environ['PATH']}"
    ours = {"PATH": path, "LIST": str(self.list), "HOME": "/home/me"}
    return subprocess.run(  # noqa: S603
      [str(COMMAND), *args, str(self.root / "projects")],
      env={**os.environ, **ours, **env},
      capture_output=True,
      text=True,
      check=False,
    )

  def test_makes_what_is_missing_and_only_once(self) -> None:
    before = self.list.read_text()
    self.assertIn("4 missing", self.run_it("-n").stdout)
    self.assertEqual(self.list.read_text(), before)
    self.assertIn("4 made", self.run_it().stdout)
    after = self.list.read_text().splitlines()
    projects = self.root / "projects"
    wanted = [
      "HOME\t/home/me",
      "dotfiles\t/home/me/dotfiles",
      f"my_site\t{projects}/my.site",
      f"two words\t{projects}/two words",
    ]
    twice = [line for line in wanted for _ in range(2)]
    self.assertEqual(after, ["kept\t/elsewhere", *twice])
    self.assertIn("0 made", self.run_it().stdout)
    self.assertEqual(self.list.read_text().splitlines(), after)

  def test_makes_nothing_when_the_list_cannot_be_read(self) -> None:
    before = self.list.read_text()
    self.assertNotEqual(self.run_it(SOFYA_FAILS="1").returncode, 0)
    self.assertEqual(self.list.read_text(), before)


if __name__ == "__main__":
  unittest.main()
