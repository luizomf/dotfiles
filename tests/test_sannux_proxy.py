# Copyright (c) 2026 Otávio Miranda
"""Linux claude-code runs go through a secret-proxy sandbox, failing closed.

Covers scripts/lib/sannux-proxy.sh through both callers, scripts/sannux_ephemeral
and the scripts/sannux wrapper, with fake docker, just, uname and secret-proxy.
"""

from __future__ import annotations

import json
import socket
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SANNUX_EPHEMERAL = REPOSITORY / "scripts" / "sannux_ephemeral"
SANNUX = REPOSITORY / "scripts" / "sannux"
OVERRIDE = REPOSITORY / "scripts" / "lib" / "sannux-proxy.override.yml"
PLACEHOLDER = "sk-ant-proxymanaged-" + "q7" * 20

# Records what docker or just saw: argv and the variables the override reads.
RECORDER = textwrap.dedent(
  """\
  #!/usr/bin/env python3
  import json, os, sys
  if sys.argv[1:3] == ["context", "inspect"]:
      sys.exit(0)
  if sys.argv[1:3] == ["image", "inspect"]:  # the build-sandbox preflight: present
      sys.exit(0)
  keys = ("COMPOSE_FILE", "SANNUX_PROXY_ENV_FILE", "SANNUX_PROXY_SANDBOX_DIR",
          "SANNUX_PROXY_BIN")
  with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as handle:
      record = {"argv": sys.argv, **{k: os.environ.get(k) for k in keys}}
      handle.write(json.dumps(record) + "\\n")
  """
)


class SannuxProxyTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name)
    self.home = self.root / "home"
    self.projects = self.root / "projects"
    self.template = self.projects / "sannux/templates/claude-code"
    self.agent_home = self.root / "agent-homes/claude-code"
    self.workspace = self.root / "workspace"
    for path in (
      self.home / ".local/bin",
      self.template,
      self.agent_home,
      self.workspace,
    ):
      path.mkdir(parents=True)
    (self.template / ".env").write_text(f"AGENT_HOME_PATH={self.agent_home}\n")
    (self.projects / "sannux/justfile").write_text("")
    self.run_dir = Path(tempfile.mkdtemp(prefix="sp", dir="/tmp"))
    self.addCleanup(self.cleanup_run_dir)
    self.log = self.root / "calls.jsonl"
    self.bin = self.root / "bin"
    self.bin.mkdir()
    for name in ("docker", "just"):
      self.executable(self.bin / name, RECORDER)
    self.uname("Linux")
    self.proxy(f"CLAUDE_CODE_OAUTH_TOKEN={PLACEHOLDER}")
    self.sandbox("sannux")

  def cleanup_run_dir(self) -> None:
    subprocess.run(["rm", "-rf", str(self.run_dir)], check=False)  # noqa: S603, S607

  def executable(self, path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)

  def uname(self, system: str) -> None:
    self.executable(self.bin / "uname", f"#!/bin/sh\necho {system}\n")

  def proxy(self, *lines: str) -> None:
    body = "".join(f"echo '{line}'\n" for line in lines)
    self.executable(
      self.home / ".local/bin/secret-proxy",
      f'#!/bin/sh\necho "$*" >> "{self.root}/proxy-args"\n'
      '[ "$1 $2" = "env -sandbox" ] || exit 9\n' + body,
    )

  def sandbox(self, name: str) -> None:
    directory = self.run_dir / name
    directory.mkdir()
    (directory / "bundle.pem").write_text("fake bundle\n")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    self.addCleanup(sock.close)
    sock.bind(str(directory / "proxy.sock"))

  def launch(
    self, script: Path, *args: str, **env: str
  ) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(script), *args],
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
      env={
        "PATH": f"{self.bin}:/usr/bin:/bin",
        "HOME": str(self.home),
        "PROJECTS_DIR": str(self.projects),
        "CURDIR": str(self.workspace),
        "CALL_LOG": str(self.log),
        "SANNUX_PROXY_RUN_DIR": str(self.run_dir),
        **env,
      },
    )

  def calls(self) -> list[dict[str, str | None]]:
    if not self.log.exists():
      return []
    return [json.loads(line) for line in self.log.read_text().splitlines()]

  def assert_sandboxed(
    self, call: dict[str, str | None], sandbox: str = "sannux"
  ) -> None:
    self.assertEqual(call["COMPOSE_FILE"], f"{self.template}/compose.yml:{OVERRIDE}")
    self.assertEqual(call["SANNUX_PROXY_SANDBOX_DIR"], str(self.run_dir / sandbox))
    self.assertEqual(
      call["SANNUX_PROXY_BIN"], str(self.home / ".local/bin/secret-proxy")
    )
    env_file = Path(call["SANNUX_PROXY_ENV_FILE"] or "")
    self.assertEqual(env_file.name, f"{sandbox}.env")
    self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
    self.assertIn(f"CLAUDE_CODE_OAUTH_TOKEN={PLACEHOLDER}", env_file.read_text())
    self.assertEqual(list(env_file.parent.glob("*.env.*")), [])  # no temp left

  def test_ephemeral_and_wrapper_runs_get_the_sandbox(self) -> None:
    result = self.launch(SANNUX_EPHEMERAL, "claude-code", "-p", "hi")
    self.assertEqual(result.returncode, 0, result.stderr)
    for recipe in ("run", "shell", "compose", "up"):
      result = self.launch(SANNUX, recipe, "claude-code")
      self.assertEqual(result.returncode, 0, result.stderr)
    calls = self.calls()
    self.assertEqual(len(calls), 5)
    for call in calls:
      self.assert_sandboxed(call)

  def test_omnews_runner_sandbox_is_picked_by_name(self) -> None:
    self.sandbox("omnews")
    result = self.launch(
      SANNUX_EPHEMERAL, "claude-code", "-p", "hi", SANNUX_SANDBOX="omnews"
    )
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assert_sandboxed(self.calls()[0], "omnews")
    self.assertEqual((self.root / "proxy-args").read_text(), "env -sandbox omnews\n")

  def test_fails_closed_without_placeholder_socket_or_proxy(self) -> None:
    cases = {
      "no placeholder": lambda: self.proxy("HTTPS_PROXY=http://127.0.0.1:3128"),
      "real token only": lambda: self.proxy(
        "CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-real"
      ),
      "proxy fails": lambda: self.executable(
        self.home / ".local/bin/secret-proxy", "#!/bin/sh\nexit 4\n"
      ),
      "no socket": lambda: Path(self.run_dir, "sannux/proxy.sock").unlink(),
      "no proxy binary": lambda: Path(self.home, ".local/bin/secret-proxy").unlink(),
    }
    for name, breaks in cases.items():
      with self.subTest(name):
        self.setUp()
        breaks()
        for script, args in (
          (SANNUX_EPHEMERAL, ["claude-code"]),
          (SANNUX, ["run", "claude-code"]),
        ):
          result = self.launch(script, *args)
          self.assertEqual(result.returncode, 69, result.stderr)
        self.assertEqual(self.calls(), [])
        state = self.home / ".local/state/sannux-proxy"
        self.assertEqual(list(state.glob("*")) if state.exists() else [], [])

  def proxy_bin(self) -> Path:
    return self.home / ".local/bin/secret-proxy"

  def test_symlinked_proxy_binary_is_mounted_by_its_target(self) -> None:
    target = self.root / "build/secret-proxy"
    target.parent.mkdir()
    self.proxy_bin().rename(target)
    self.proxy_bin().symlink_to(target)
    result = self.launch(SANNUX_EPHEMERAL, "claude-code", "-p", "hi")
    self.assertEqual(result.returncode, 0, result.stderr)
    (call,) = self.calls()
    mounted = Path(call["SANNUX_PROXY_BIN"] or "")
    self.assertEqual(mounted.resolve(), target.resolve())
    self.assertFalse(mounted.is_symlink())

  def test_dangling_or_non_executable_proxy_binary_says_so(self) -> None:
    def dangle() -> None:
      self.proxy_bin().unlink()
      self.proxy_bin().symlink_to(self.root / "gone")

    for name, breaks in {
      "dangling": dangle,
      "not executable": lambda: self.proxy_bin().chmod(0o644),
    }.items():
      with self.subTest(name):
        self.setUp()
        breaks()
        result = self.launch(SANNUX_EPHEMERAL, "claude-code", "-p", "hi")
        self.assertEqual(result.returncode, 69, result.stderr)
        self.assertIn("no executable secret-proxy", result.stderr)
        self.assertEqual(self.calls(), [])

  def test_no_sandbox_off_linux_for_other_templates_or_own_compose_file(self) -> None:
    (self.projects / "sannux/templates/pi").mkdir()
    (self.projects / "sannux/templates/pi/.env").write_text(
      f"AGENT_HOME_PATH={self.agent_home}\n"
    )
    # A build skips the run sandbox (its own, test_sannux_build_proxy, is off here).
    self.launch(SANNUX, "build", "claude-code", SANNUX_BUILD_PROXY="0")
    self.launch(SANNUX, "run", "pi")
    self.launch(
      SANNUX_EPHEMERAL, "claude-code", "-p", "hi", COMPOSE_FILE="/daily/compose.yml"
    )
    result = self.launch(SANNUX_EPHEMERAL, "claude-code", "-p", "hi", SANNUX_PROXY="0")
    self.assertIn("SANNUX_PROXY=0", result.stderr)
    self.uname("Darwin")
    self.launch(SANNUX, "run", "claude-code")
    calls = self.calls()
    self.assertEqual(len(calls), 5)
    self.assertEqual(
      [c["COMPOSE_FILE"] for c in calls], [None, None, "/daily/compose.yml", None, None]
    )
    self.assertFalse((self.root / "proxy-args").exists())

  def test_override_keeps_the_sandbox_walls(self) -> None:
    text = OVERRIDE.read_text()
    for needle in (
      "network_mode: none",
      "['/usr/local/bin/secret-proxy', 'bridge', '/entrypoint.sh']",
      "${SANNUX_PROXY_ENV_FILE:?",
      "source: /dev/null",
      "target: /home/agent/.claude/.credentials.json",
      "/home/agent/.config/gh:",
      "target: /run/secret-proxy",
      "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: '1'",
      "DISABLE_AUTOUPDATER: '1'",
    ):
      self.assertIn(needle, text)
    self.assertNotIn("ca.key", text)


if __name__ == "__main__":
  unittest.main()
