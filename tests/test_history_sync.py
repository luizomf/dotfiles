# Copyright (c) 2026 Otávio Miranda
"""history_sync on throwaway hosts, against the real zsh and bash.

Every command here is invented, and none of them runs: the shells only store it.
"""

import os
import pty
import re
import select
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOSTS = ("alpha", "beta", "gamma")
ZSH = shutil.which("zsh")
BASH = shutil.which("bash")
WRITERS = 3
COMMANDS_EACH = 100


def bash_is_new() -> bool:
  if not BASH:
    return False
  # Fixed command on the bash found above.
  version = subprocess.run(  # noqa: S603
    [BASH, "-c", "echo ${BASH_VERSINFO[0]}"], capture_output=True, text=True, check=True
  )
  return int(version.stdout) >= 5  # noqa: PLR2004


class Window:
  """A shell with a terminal, as a person has it open."""

  def __init__(self, shell: str, env: dict[str, str]) -> None:
    self.lines = 0
    self.pid, self.terminal = pty.fork()
    if self.pid == 0:
      os.execve(shell, [shell, "-i"], env)  # noqa: S606 - a fixed argv, no shell

  def type(self, line: str) -> str:
    """Send a line, and return what the screen got until the next one is done."""
    self.lines += 1
    # The echoed line has the quotes, its output doesn't.
    os.write(self.terminal, f"{line}\n: ; printf 'do''ne%s.' {self.lines}\n".encode())
    return self.read_until(f"done{self.lines}.")

  def read_until(self, mark: str) -> str:
    seen = b""
    end = time.monotonic() + 20
    while mark.encode() not in seen:
      if time.monotonic() > end:
        message = f"no {mark!r} in {seen!r}"
        raise TimeoutError(message)
      if select.select([self.terminal], [], [], 0.5)[0]:
        seen += os.read(self.terminal, 65536)
    return seen.decode(errors="replace")

  def close(self) -> None:
    os.write(self.terminal, b"exit\n")
    try:
      while os.read(self.terminal, 65536):
        pass
    except OSError:  # Linux: the other side closed
      pass
    os.close(self.terminal)
    os.waitpid(self.pid, 0)


@unittest.skipUnless(
  ZSH and bash_is_new() and shutil.which("python3.14"),
  "zsh, bash 5 and python3.14 are required",
)
class HistorySyncTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    checkout = self.root / "checkout"
    self.scripts = checkout / "scripts"
    self.scripts.mkdir(parents=True)
    self.off = self.root / "off"
    self.off.mkdir()

    runner = (REPO / "scripts/run_all_hosts").read_text()
    runner, found = re.subn(
      r"(?m)^hosts=\([^)]*\)$", f"hosts=({' '.join(HOSTS)})", runner
    )
    self.assertEqual(found, 1)
    tool = (REPO / "scripts/history_sync").read_text()
    self.assertEqual(tool.count("socket.gethostname()"), 1)
    tool = tool.replace("socket.gethostname()", 'os.environ["FAKE_HOST"]')
    for name, text in (("run_all_hosts", runner), ("history_sync", tool)):
      (self.scripts / name).write_text(text)
      (self.scripts / name).chmod(0o755)
    (self.scripts / "history_forget").write_text("# names only\nFORGET_ME=\n")

    # `ssh ... HOST COMMAND`: the command runs in that host's throwaway home.
    fake = self.root / "bin/ssh"
    fake.parent.mkdir()
    fake.write_text(
      "#!/bin/bash\n"
      "host=${@: -2:1} command=${@: -1}\n"
      f'[[ ! -e {self.off}/$host ]] || {{ echo "$host is off" >&2; exit 255; }}\n'
      f'HOME={self.root}/homes/$host FAKE_HOST=$host exec /bin/sh -c "$command"\n'
    )
    fake.chmod(0o755)
    for host in HOSTS:
      self.home(host).mkdir(parents=True)
      (self.home(host) / "dotfiles").symlink_to(checkout)
      self.write_zsh(host, "")

  def home(self, host: str) -> Path:
    return self.root / "homes" / host

  def zsh_file(self, host: str) -> Path:
    return self.home(host) / ".zsh_history"

  def bash_file(self, host: str) -> Path:
    return self.home(host) / ".bash_history_shared"

  def write_zsh(self, host: str, text: str) -> None:
    self.zsh_file(host).write_text(text)
    self.zsh_file(host).chmod(0o600)

  def write_bash(self, host: str, text: str) -> None:
    self.bash_file(host).write_text(text)
    self.bash_file(host).chmod(0o600)

  def env(self, host: str) -> dict[str, str]:
    path = f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}"
    return {**os.environ, "HOME": str(self.home(host)), "FAKE_HOST": host, "PATH": path}

  def sync(
    self, host: str, *args: str, answers: str = "", status: int = 0
  ) -> subprocess.CompletedProcess[str]:
    # The script under test, on a throwaway home and with a fake ssh.
    result = subprocess.run(  # noqa: S603
      [str(self.scripts / "history_sync"), *args],
      env=self.env(host),
      input=answers,
      capture_output=True,
      text=True,
      timeout=60,
      check=False,
    )
    self.assertEqual(result.returncode, status, result.stdout + result.stderr)
    return result

  def shell(self, *argv: str) -> subprocess.CompletedProcess[bytes]:
    # Literal programs of this file; what varies goes in as arguments.
    return subprocess.run(  # noqa: S603
      argv, capture_output=True, timeout=30, check=True
    )

  def zsh_loads(self, path: Path) -> list[bytes]:
    # $history leaves out the last event, so there is one more.
    program = 'fc -p "$1" 99999 99999; print -s end; print -rNn -- "${(@v)history}"'
    out = self.shell(str(ZSH), "-fc", program, "zsh", str(path)).stdout
    return [text for text in out.split(b"\0") if text]

  def bash_loads(self, path: Path) -> list[bytes]:
    # The date's format, a byte no command has, marks where each one begins.
    program = "HISTTIMEFORMAT=$'\\1'; history -r \"$1\"; history"
    out = self.shell(str(BASH), "--norc", "-c", program, "bash", str(path)).stdout
    return re.split(rb"(?:\A|\n) *\d+[ *] \x01", out.removesuffix(b"\n"))[1:]

  # Text that each format has to write in its own way.
  odd_commands = (
    "echo plain",
    "echo açaí àÀÉ 日本語 🎉",
    "for i in 1 2; do\n\n  echo $i\ndone",
    "echo ends in backslash \\",
    "echo backslash and spaces \\  ",
    "echo a \\\n  b",
    "echo a \\\\\nb",
    ": 1700000000:0;looks like zsh's",
    "echo a\n: 1700000000:0;looks like zsh's",
    "echo tab\tand \x7f and \u0083\u00a2",
  )

  def test_what_each_shell_writes_reaches_the_other_as_typed(self):
    typed = [f"{text} from {shell}" for shell in ("zsh", "bash") for text in ("a", "ç")]
    odd = list(self.odd_commands)
    zsh_program = (
      'fc -p "$1" 999 999; setopt extended_history; shift\n'
      'for text; do print -rs -- "$text"; done; fc -W'
    )
    self.shell(
      str(ZSH),
      "-fic",
      zsh_program,
      "zsh",
      str(self.zsh_file("alpha")),
      *odd,
      *typed[:2],
    )
    bash_program = (
      "HISTTIMEFORMAT= HISTFILE=$1; shift; set -o history\n"
      'for text; do history -s -- "$text"; done; history -a'
    )
    self.shell(
      str(BASH), "--norc", "-c", bash_program, "bash", str(self.bash_file("beta")),
      *odd, *typed[2:],
    )  # fmt: skip
    for host in ("alpha", "beta", "gamma"):
      self.sync(host)
    expected = {text.encode() for text in odd + typed}
    for host in HOSTS[1:]:
      with self.subTest(host=host):
        self.assertLessEqual(expected, set(self.zsh_loads(self.zsh_file(host))))
        self.assertLessEqual(expected, set(self.bash_loads(self.bash_file(host))))

  def test_hosts_converge_and_then_nothing_changes(self):
    self.write_zsh("alpha", ": 1700000100:7;echo from zsh\n: 1700000101:0;echo old\n")
    self.write_bash(
      "beta", "#1700000050\necho first\n#1700000200\necho old\n#1700000300\none\ntwo\n"
    )
    for host in (*HOSTS, *HOSTS):
      self.sync(host)
    files = [path(host) for host in HOSTS for path in (self.zsh_file, self.bash_file)]
    before = [(path.read_bytes(), path.stat().st_ino) for path in files]
    self.assertEqual(
      self.zsh_file("alpha").read_text(),
      ": 1700000050:0;echo first\n: 1700000100:7;echo from zsh\n"
      ": 1700000101:0;echo old\n: 1700000200:0;echo old\n: 1700000300:0;one\\\ntwo\n",
    )
    self.assertEqual(
      self.bash_file("alpha").read_text(),
      "#1700000050\necho first\n#1700000100\necho from zsh\n"
      "#1700000200\necho old\n#1700000300\none\ntwo\n",
    )
    for host in HOSTS:
      self.sync(host)
    self.assertEqual(
      before, [(path.read_bytes(), path.stat().st_ino) for path in files]
    )
    for path in files:
      self.assertEqual(path.stat().st_mode & 0o777, 0o600)

  def test_zsh_file_is_untouched_when_only_bash_needs_writing(self):
    text = (
      ": 1700000100:7;echo one\n: 1700000101:0;echo \\ \n: 1700000102:0;echo t\\\n\n"
    )
    self.write_zsh("alpha", text)
    inode = self.zsh_file("alpha").stat().st_ino
    self.sync("alpha")
    self.assertEqual(self.zsh_file("alpha").read_text(), text)
    self.assertEqual(self.zsh_file("alpha").stat().st_ino, inode)

  def test_dry_run_writes_nothing(self):
    self.write_zsh("beta", ": 1700000100:0;echo one\n")
    self.sync("alpha", "--dry-run")
    self.assertEqual(self.zsh_file("alpha").read_text(), "")
    self.assertFalse(self.bash_file("alpha").exists())

  def test_forget_reaches_every_copy_and_the_next_syncs(self):
    secret = "hunter2 xyz"  # noqa: S105 - invented
    self.write_zsh(
      "alpha", f": 1700000100:0;echo keep\n: 1700000101:0;x -p '{secret}'\n"
    )
    self.write_bash(
      "beta", f"#1700000101\necho same second\n#1700000200\none\n{secret}\nthree\n"
    )
    for host in (*HOSTS, *HOSTS):
      self.sync(host)
    # gamma goes away with its copies; its own secret nobody else has seen.
    late = f": 1700000400:0;echo late {secret}\n"
    with self.zsh_file("gamma").open("a") as history:
      history.write(late)
    (self.off / "gamma").touch()

    declined = self.sync("alpha", "--forget", answers=f"{secret}\nn\n", status=1)
    self.assertIn("Commands to forget: 2.", declined.stdout)
    self.assertIn(secret, self.zsh_file("alpha").read_text())
    result = self.sync("alpha", "--forget", answers=f"{secret}\ny\n", status=1)
    self.assertNotIn(secret, result.stdout + result.stderr)
    self.assertIn("Run this again when they are on: gamma", result.stdout)
    self.assert_gone(secret, "alpha", "beta")

    # Back on, gamma doesn't return the two, and hears about them.
    (self.off / "gamma").unlink()
    self.sync("gamma")
    self.assertEqual(self.zsh_file("gamma").read_text().count(secret), 1)
    self.sync("alpha", "--forget", answers=f"{secret}\ny\n")
    for host in HOSTS:
      self.sync(host)
    self.assert_gone(secret, *HOSTS)
    for host in HOSTS:
      for path in (self.zsh_file(host), self.bash_file(host)):
        self.assertIn("echo keep", path.read_text())
        self.assertIn("echo same second", path.read_text())

  def test_forget_finds_what_the_merge_does_not_read(self):
    self.write_zsh(
      "alpha",
      "no date hunter2\n: 1700000100:0;echo keep\n"
      ": 1700000101:0;FORGET_ME=hunter2\n: 1700000102:0;cut hunter2",
    )
    os.utime(self.zsh_file("alpha"), (1700000200, 1700000200))
    backup = self.home("beta") / ".zsh_history_bkp/zsh_history-20200101-000000"
    backup.parent.mkdir()
    backup.write_text(": 1600000000:0;only here hunter2")
    old_bash = self.home("beta") / ".bash_history"
    old_bash.write_text("sudo hunter2")

    result = self.sync("alpha", "--forget", answers="hunter2\ny\n", status=1)
    self.assertEqual(result.stdout.count("STILL THERE"), 1)
    self.assertIn(f"beta: {old_bash}", result.stdout)
    old_bash.unlink()
    last = self.home("gamma") / ".bash_history"
    last.write_text("no newline hunter2")
    shutil.rmtree(self.home("gamma") / ".zsh_history_bkp", ignore_errors=True)
    self.bash_file("gamma").unlink()
    result = self.sync("alpha", "--forget", answers="hunter2\ny\n", status=1)
    self.assertIn(f"gamma: {last}", result.stdout)
    last.unlink()
    self.assert_gone("hunter2", *HOSTS)
    self.assertEqual(self.zsh_file("alpha").read_text(), ": 1700000100:0;echo keep\n")
    self.assertIn("No copy", self.sync("alpha", "--forget", answers="hunter2\n").stdout)

    # An old shell writes its memory back (fc -W): gone again, backup included.
    with self.zsh_file("alpha").open("a") as history:
      history.write(": 1700000102:0;cut hunter2\n")
    self.sync("alpha")
    self.assert_gone("hunter2", "alpha")

  def test_forgetting_many_asks_for_their_number(self):
    lines = "".join(f": {1700000000 + i}:0;echo {i} hunter2\n" for i in range(12))
    self.write_zsh("alpha", lines)
    self.sync("alpha", "--forget", answers="hunter2\ny\n", status=1)
    self.assertEqual(self.zsh_file("alpha").read_text(), lines)
    self.sync("alpha", "--forget", answers="hunter2\n12\n")
    self.assertEqual(self.zsh_file("alpha").read_text(), "")

  def test_undated_lines_are_kept(self):
    self.write_zsh("alpha", "echo undated\n: 1700000100:0;echo dated\n")
    self.bash_file("alpha").write_text("echo undated too\n#1700000101\necho b\n")
    self.write_zsh("beta", "Welcome to beta\n: 1700000102:0;echo c\n")
    self.sync("alpha")
    self.assertEqual(
      {b"echo " + text for text in (b"undated", b"undated too", b"dated", b"b", b"c")},
      set(self.zsh_loads(self.zsh_file("alpha"))),
    )

  def assert_gone(self, secret: str, *hosts: str) -> None:
    for host in hosts:
      for path in self.home(host).rglob("*"):
        if path.is_file() and path.is_relative_to(self.home(host)):
          self.assertNotIn(secret.encode(), path.read_bytes(), path)

  def test_forget_list_applies_to_bash(self):
    self.write_bash("beta", "#1700000100\nFORGET_ME=1 x\n#1700000101\necho k\n")
    self.sync("alpha")
    self.sync("beta")
    for host in ("alpha", "beta"):
      self.assertEqual(self.bash_file(host).read_text(), "#1700000101\necho k\n")
      self.assertEqual(self.zsh_file(host).read_text(), ": 1700000101:0;echo k\n")

  def test_offline_host_is_skipped(self):
    self.write_zsh("beta", ": 1700000100:0;echo beta\n")
    (self.off / "gamma").touch()
    self.assertIn("gamma: skipped", self.sync("alpha").stdout)
    self.assertEqual(self.zsh_file("alpha").read_text(), ": 1700000100:0;echo beta\n")

  def test_commands_that_shells_write_during_syncs_all_survive(self):
    zsh_writer = (
      'fc -p "$1" 99999 99999; setopt extended_history inc_append_history\n'
      "for ((i = 0; i < $3; i++)); do\n"
      '  print -rs -- "echo zsh $2 $i"; fc -AI; sleep 0.02\n'
      "done"
    )
    # What bash/config/history does at each prompt.
    bash_writer = (
      "HISTTIMEFORMAT= HISTFILE=$1 HISTSIZE=99999 HISTFILESIZE=99999\n"
      "set -o history; shopt -s histappend\n"
      "for ((i = 0; i < $3; i++)); do\n"
      '  history -s -- "echo bash $2 $i"; history -a; history -c; history -r\n'
      "  sleep 0.02\n"
      "done"
    )
    # zsh rewrites the whole file, without the repeated commands, on its way out.
    zsh_exits = (
      "HISTFILE=$1 HISTSIZE=99999 SAVEHIST=99999\n"
      "setopt extended_history share_history hist_save_no_dups; fc -R\n"
      'print -rs -- "echo exit $2"\n'
    )
    writers: list[subprocess.Popen[bytes]] = []
    self.bash_file("alpha").touch(mode=0o600)
    for number in map(str, range(WRITERS)):
      for shell, program, path in (
        ([str(ZSH), "-fic"], zsh_writer, self.zsh_file("alpha")),
        ([str(BASH), "--norc", "-c"], bash_writer, self.bash_file("alpha")),
      ):
        argv = [*shell, program, "x", str(path), number, str(COMMANDS_EACH)]
        writers.append(subprocess.Popen(argv))  # noqa: S603 - literal programs above
    exits = 0
    syncs = 0
    while any(writer.poll() is None for writer in writers):
      # News from another host, so that every sync rewrites both files.
      with self.zsh_file("beta").open("a") as history:
        history.write(f": {1600000000 + syncs}:0;echo beta {syncs}\n")
      self.sync("alpha")
      syncs += 1
      self.shell(
        str(ZSH), "-fic", zsh_exits, "x", str(self.zsh_file("alpha")), str(exits)
      )
      exits += 1
      time.sleep(0.2)  # or the syncs hold zsh's lock most of the time
    self.assertTrue(all(writer.wait() == 0 for writer in writers))
    self.assertGreater(syncs, 2)
    time.sleep(0.1)
    self.sync("alpha")
    expected = {
      f"echo {shell} {number} {i}".encode()
      for shell in ("zsh", "bash")
      for number in range(WRITERS)
      for i in range(COMMANDS_EACH)
    } | {f"echo beta {i}".encode() for i in range(syncs)}
    self.assertEqual(expected - set(self.zsh_loads(self.zsh_file("alpha"))), set())
    self.assertEqual(expected - set(self.bash_loads(self.bash_file("alpha"))), set())

  def test_open_windows_share_and_never_bring_back_what_was_forgotten(self):
    checkout = self.scripts.parent
    for name in ("bash", "config", "zsh"):
      (checkout / name).symlink_to(REPO / name)
    home = self.home("alpha")
    (home / ".bashrc").symlink_to(REPO / "bash/.bashrc")
    (home / ".oh-my-zsh").mkdir()
    (home / ".oh-my-zsh/oh-my-zsh.sh").write_text("")
    (home / ".zshrc").write_text(
      "HISTFILE=~/.zsh_history\n. ~/dotfiles/zsh/config/config\nunsetopt zle\n"
    )
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "dumb"}
    env["ZDOTDIR"] = str(home)
    zsh, first, second = (Window(shell or "", env) for shell in (ZSH, BASH, BASH))
    windows = (zsh, first, second)

    first.type("echo from-bash-1 é")
    first.type("for i in 1 2; do\n  echo loop-$i\ndone")
    first.type("FORGET_ME=1 true")
    first.type("echo by-mistake hunter2")
    zsh.type("echo from-zsh")
    zsh.type("echo also hunter2")
    second.type("true")  # a window hears of the others at its next prompt
    self.assertIn("from-bash-1 é", second.type("history"))
    self.assertRegex(second.type("history"), r"do\r\n  echo loop-\$i\r\ndone\r\n")

    self.sync("alpha", "--forget", answers="hunter2\ny\n")
    for window in windows:
      window.type("echo after")
    for window in (first, second):
      listed = window.type("history")
      self.assertIn("echo from-zsh", listed)
      self.assertNotIn("hunter2", listed)
    for window in windows:
      window.close()
    self.sync("alpha")

    self.assert_gone("hunter2", "alpha")
    self.assert_gone("FORGET_ME=1", "alpha")
    for loaded in (
      self.zsh_loads(self.zsh_file("alpha")),
      self.bash_loads(self.bash_file("alpha")),
    ):
      for text in (
        "echo from-bash-1 é",
        "echo from-zsh",
        "for i in 1 2; do\n  echo loop-$i\ndone",
        "echo after",
      ):
        self.assertIn(text.encode(), loaded)


if __name__ == "__main__":
  unittest.main()
