# Copyright (c) 2026 Luiz Otávio Miranda
"""Isolated bash startup checks: quiet for commands, complete for a person."""

import os
import pty
import select
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BASH = next(
  (
    found
    for found in ("/opt/homebrew/bin/bash", shutil.which("bash") or "")
    if Path(found).is_file()
    and subprocess.run(  # noqa: S603
      [found, "-c", "((BASH_VERSINFO[0] >= 5))"], check=False
    ).returncode
    == 0
  ),
  None,
)


def on_a_terminal(argv: list[str], env: dict[str, str]) -> str:
  """What it prints with a terminal on every side, as a window gives it."""
  pid, master = pty.fork()
  if pid == 0:
    os.execve(argv[0], argv, env)  # noqa: S606 - a fixed argv, no shell
  output, end = b"", time.monotonic() + 30
  while time.monotonic() < end:
    if not select.select([master], [], [], 1)[0]:
      continue
    try:
      piece = os.read(master, 65536)
    except OSError:  # Linux: the other side closed
      break
    if not piece:
      break
    output += piece
  else:
    os.kill(pid, 9)
  os.close(master)
  os.waitpid(pid, 0)
  return output.decode(errors="replace")


@unittest.skipUnless(BASH, "bash 5 is required")
class BashEnvironmentTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.home = Path(temporary.name)
    (self.home / "dotfiles").symlink_to(REPO, target_is_directory=True)
    for name in (".bashrc", ".bash_profile"):
      (self.home / name).symlink_to(self.home / "dotfiles/bash" / name)
    self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "TERM": "xterm"}

  def test_without_a_terminal_it_is_quiet_and_has_the_path(self):
    for flags in (["-c"], ["-lc"], ["-ic"]):
      with self.subTest(flags=flags):
        # A login shell's system files define things too: only ours are asked for.
        script = '. ~/.bashrc; echo "$PATH"; alias j gst; declare -F dtouch; :'
        result = subprocess.run(  # noqa: S603
          [str(BASH), "--norc", *flags, script],
          env=self.env,
          stdin=subprocess.DEVNULL,
          capture_output=True,
          text=True,
          check=True,
        )
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        self.assertIn(str(self.home / "dotfiles/scripts"), lines[0].split(":"))

  def test_interactive_without_a_terminal_leaves_the_history_whole(self):
    history = self.home / ".bash_history"
    lines = "".join(f"echo {number}\n" for number in range(1000))
    for bash in {str(BASH), "/bin/bash"}:
      with self.subTest(bash=bash):
        history.write_text(lines)
        subprocess.run(  # noqa: S603
          [bash, "-i"],
          env=self.env,
          input="true\n",
          capture_output=True,
          text=True,
          check=False,
        )
        self.assertEqual(history.read_text(), lines)

  def test_a_person_gets_the_shared_and_the_bash_definitions(self):
    (self.home / ".env").write_text("LOADED_ENV=yes\n")
    (self.home / ".bashrc.local").write_text('HISTFILE="$HOME/elsewhere"\n')
    probe = (
      "alias j gst zs; declare -F dtouch; "
      'echo "got:$LOADED_ENV:$EDITOR:${SHELL##*/}:${HISTFILE##*/}"; '
      '. ~/.bashrc; echo "marks:${PROMPT_COMMAND[*]}"'
    )
    for flags in (["-i"], ["-li"]):
      with self.subTest(flags=flags):
        output = on_a_terminal([str(BASH), *flags, "-c", probe], self.env)
        for expected in (
          "alias j='just'",
          "alias gst='git status'",
          "alias zs='. ~/.bashrc'",
          "dtouch",
          "got:yes:nvim:bash:elsewhere",
        ):
          self.assertIn(expected, output)
        # Read again, as zs does: the marks and the history hook are still there.
        marks = output.split("marks:", 1)[1]
        self.assertIn("history -a", marks)
        self.assertIn("133;D", marks)
        self.assertNotIn("command not found", output)
        self.assertNotIn("syntax error", output)


if __name__ == "__main__":
  unittest.main()
