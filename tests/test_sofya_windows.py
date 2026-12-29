# Copyright (c) 2026 Otávio Miranda
"""tmuxns, tmuxnw and restart_terminal use the terminal that they're typed in."""

from __future__ import annotations

import os
import pty
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Full paths, so run_tests picks this file when one of them changes.
NEW_SESSION = "scripts/tmuxns"
NEW_WINDOW = "scripts/tmuxnw"
RESTART = "scripts/restart_terminal"
# Writes down each call, a line of it, and knows the sessions of $THERE.
FAKE = """#!/bin/sh
echo "${0##*/} $*" >>"$CALLS"
case $1 in
  has-session) case " $THERE " in *" $3 "*) ;; *) exit 1 ;; esac ;;
  display-message) echo own ;;
esac
"""
SOFYA = {"SOFYA_PANE": "%1"}
TMUX = {"TMUX": "/no/tmux,1,0"}


class SofyaWindowsTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="sofya windows ")
    self.addCleanup(temporary.cleanup)
    self.home = Path(temporary.name).resolve()
    self.projects = self.home / "projects"
    self.calls = self.home / "calls"
    (self.home / "dotfiles/zsh").mkdir(parents=True)
    (self.home / "dotfiles/zsh/.zshrc").touch()
    (self.home / "bin").mkdir()
    for name in ("sofya", "tmux"):
      fake = self.home / "bin" / name
      fake.write_text(FAKE)
      fake.chmod(0o755)

  def run_it(
    self,
    name: str,
    *args: str,
    env: dict[str, str],
    tty: int = subprocess.DEVNULL,
  ) -> list[str]:
    """Runs it, and returns the calls that it made."""
    self.calls.write_text("")
    outputs = subprocess.PIPE if tty == subprocess.DEVNULL else tty
    result = subprocess.run(  # noqa: S603
      [str(ROOT / name), *args],
      env={
        "HOME": str(self.home),
        "PROJECTS_DIR": str(self.projects),
        "PATH": f"{self.home / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(self.calls),
        "TERM": "dumb",
        **env,
      },
      cwd=self.home,
      stdin=tty,
      stdout=outputs,
      stderr=outputs,
      text=True,
      check=False,
    )
    self.assertEqual(result.returncode, 0, result.stderr)
    return self.calls.read_text().splitlines()

  def test_a_project_gets_a_session_and_its_windows(self) -> None:
    folder = self.projects / "site"
    calls = self.run_it(NEW_SESSION, "site", "term", "logs", env=SOFYA)
    self.assertTrue(folder.is_dir())
    windows = [
      f"sofya new-window -d -t site: -n term -c {folder}",
      f"sofya new-window -d -t site: -n logs -c {folder}",
    ]
    has = "sofya has-session -t site"
    new = f"sofya new-session -d -s site -c {folder} -n code"
    self.assertEqual(calls, [has, new, *windows])
    calls = self.run_it(NEW_SESSION, "site", "term", env={**SOFYA, "THERE": "site"})
    self.assertEqual(calls, [has, windows[0]], "one that is there stays")

  def test_a_window_opens_beside_the_one_where_it_is_typed(self) -> None:
    calls = self.run_it(NEW_WINDOW, "logs", "tail", "-f", "x", env=SOFYA)
    wanted = f"sofya new-window -c {self.home} -n logs tail -f x"
    self.assertEqual(calls, [wanted])
    calls = self.run_it(NEW_WINDOW, env=SOFYA)
    self.assertEqual(calls, [f"sofya new-window -c {self.home} -n tmp"])

  def test_in_a_tmux_it_is_tmux_even_in_a_window_of_sofya(self) -> None:
    for env in (TMUX, {**TMUX, **SOFYA}, {}):
      with self.subTest(env=env):
        session = self.run_it(NEW_SESSION, "site", "term", env=env)
        window = self.run_it(NEW_WINDOW, "logs", env=env)
        self.assertEqual((len(session), len(window)), (3, 2))
        for call in session + window:
          self.assertTrue(call.startswith("tmux "), call)

  def test_a_restart_gives_a_window_of_sofya_another_shell(self) -> None:
    main, tty = pty.openpty()
    self.addCleanup(os.close, main)
    self.addCleanup(os.close, tty)
    respawn = "sofya respawn-window -k"
    self.assertEqual(self.run_it(RESTART, tty=tty, env=SOFYA), [respawn])
    self.assertEqual(self.run_it(RESTART, tty=tty, env={}), [])
    # By ssh, or it would call the real tmux, wherever that is.
    ssh = {"SSH_CONNECTION": "1"}
    inside = self.run_it(RESTART, tty=tty, env={**SOFYA, **TMUX, **ssh})
    self.assertNotIn(respawn, inside, "that would end the tmux")
    self.assertEqual(self.run_it(RESTART, env=SOFYA), [], "nobody typed it")


if __name__ == "__main__":
  unittest.main()
