# Copyright (c) 2026 Otávio Miranda
"""No script sources a startup file in front of a command it sends.

`ssh HOST CMD` already has PATH and the public variables, whichever the
account's shell; `. ~/.zshrc` there hands zsh's syntax to bash.
"""

import re
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SOURCING = re.compile(r"(?:\.|source)\s+~/\.(?:zsh|bash|profile)\w*\s*(?:>.*)?;")


class RemoteStartupTests(unittest.TestCase):
  def test_no_script_reads_a_startup_file_before_a_command(self) -> None:
    found = [
      f"{path.name}: {line.strip()}"
      for path in sorted((REPOSITORY / "scripts").iterdir())
      if path.is_file()
      for line in path.read_text(errors="replace").splitlines()
      if SOURCING.search(line) and not line.lstrip().startswith(("#", "alias "))
    ]
    self.assertEqual(found, [])
