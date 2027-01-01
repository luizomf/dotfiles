# Copyright (c) 2026 Luiz Otávio Miranda
"""scripts/shell_parity: what it compares, and this host when it's deployed."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/shell_parity"
DEPLOYED = Path.home() / ".zshenv"


def load() -> Any:  # noqa: ANN401
  sys.dont_write_bytecode = True
  loader = importlib.machinery.SourceFileLoader("shell_parity", str(SCRIPT))
  spec = importlib.util.spec_from_loader(loader.name, loader)
  assert spec is not None
  module = importlib.util.module_from_spec(spec)
  loader.exec_module(module)
  return module


class ShellParityTests(unittest.TestCase):
  def test_the_first_match_on_path_counts_and_links_are_followed(self) -> None:
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary).resolve()
      for directory in ("a", "b"):
        (root / directory).mkdir()
        (root / directory / "tool").write_text("")
        (root / directory / "tool").chmod(0o755)
      (root / "a/notes").write_text("")
      (root / "c").symlink_to(root / "b")
      found = load().commands([str(root / "c"), str(root / "a"), "/nonexistent"])
      self.assertEqual(found, {"tool": str(root / "b/tool")})

  def test_drift_is_named_and_what_differs_on_purpose_is_not(self) -> None:
    lines = load().differences(
      {"cargo": "/x/cargo", "git": "/brew/git", "ls": "/bin/ls"},
      {"git": "/usr/bin/git", "ls": "/bin/ls"},
      {"EDITOR", "NVM_DIR", "MY_KEY", "LDFLAGS"},
      {"MY_KEY"},
    )
    self.assertEqual(
      lines,
      [
        "command git: is /usr/bin/git, not /brew/git",
        "command cargo: missing, in /x",
        "variable LDFLAGS: only a terminal has it",
      ],
    )

  def test_the_login_shell_is_the_terminal_not_the_variable(self) -> None:
    module = load()
    for login, expected in (
      ("/x/bin/bash", "/x/bin/bash"),
      ("/bin/sh", "/bin/zsh"),
      ("/bin/bash", "/x/new/bash"),  # a Mac on Apple's, which hands over
    ):
      entry = mock.Mock(pw_shell=login)
      with (
        mock.patch.object(module.pwd, "getpwuid", return_value=entry),
        mock.patch.object(module, "NEW_BASH", "/x/new/bash"),
        mock.patch.object(module.os, "access", return_value=True),
        mock.patch.object(module, "zsh", return_value="/bin/zsh"),
        mock.patch.dict(os.environ, {"SHELL": "/bin/zsh"}),
      ):
        self.assertEqual(module.login_shell(), expected)

  def test_bash_and_zsh_answer_the_probe_with_names_alone(self) -> None:
    module = load()
    for name in ("bash", "zsh"):
      shell = shutil.which(name)
      if shell is None:
        continue
      with self.subTest(shell=name), tempfile.TemporaryDirectory() as home:
        result = subprocess.run(  # noqa: S603
          [shell, "-c", module.PROBE],
          env={"HOME": home, "PATH": "/usr/bin:/bin", "SECRET": "hidden,value"},
          capture_output=True,
          text=True,
          check=False,
        )
        answer = module.parse(result.stdout)
        self.assertEqual(answer["path"], ["/usr/bin", "/bin"])
        self.assertIn("SECRET", answer["names"])
        self.assertNotIn("hidden", result.stdout)

  @unittest.skipUnless(
    shutil.which("zsh") and DEPLOYED.resolve() == REPO / "zsh/.zshenv",
    "only where this checkout is the one the shells read",
  )
  def test_this_hosts_shells_agree(self) -> None:
    result = subprocess.run(  # noqa: S603
      [sys.executable, str(SCRIPT)], capture_output=True, text=True, check=False
    )
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
  unittest.main()
