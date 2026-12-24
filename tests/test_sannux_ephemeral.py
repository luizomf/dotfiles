# Copyright (c) 2026 Otávio Miranda

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SANNUX_EPHEMERAL = REPOSITORY / "scripts" / "sannux_ephemeral"


class SannuxEphemeralTests(unittest.TestCase):
  def setUp(self) -> None:
    self.temporary_directory = tempfile.TemporaryDirectory()
    self.addCleanup(self.temporary_directory.cleanup)
    self.root = Path(self.temporary_directory.name)
    self.home = self.root / "home"
    self.projects = self.root / "projects"
    self.sannux = self.projects / "sannux"
    self.pi_home = self.root / "agent-homes" / "pi"
    self.workspace = self.root / "workspace"
    self.docker_log = self.root / "docker.jsonl"

    for path in (
      self.home,
      self.pi_home,
      self.workspace,
      self.sannux / "templates" / "pi",
    ):
      path.mkdir(parents=True)

    (self.sannux / "templates" / "pi" / ".env").write_text(
      f"AGENT_HOME_PATH={self.pi_home}\n", encoding="utf-8"
    )

    self.fake_bin = self.root / "bin"
    self.fake_bin.mkdir()
    fake_docker = self.fake_bin / "docker"
    fake_docker.write_text(
      textwrap.dedent(
        """\
                #!/usr/bin/env python3
                import json
                import os
                import sys
                from pathlib import Path

                with open(os.environ["DOCKER_LOG"], "a", encoding="utf-8") as handle:
                    handle.write(json.dumps(sys.argv[1:]) + "\\n")
                for arg in sys.argv[1:]:
                    if arg.endswith(":/home/agent"):
                        home = Path(arg.removesuffix(":/home/agent"))
                        auth = home / ".pi/agent/auth.json"
                        gitconfig = home / ".gitconfig"
                        copy = Path(os.environ["DOCKER_LOG"] + ".gitconfig")
                        copy.write_text(gitconfig.read_text())
                        snapshot = auth.read_text() if auth.exists() else None
                        Path(os.environ["AUTH_SNAPSHOT"]).write_text(json.dumps(snapshot))
                        files = [str(p.relative_to(home)) for p in home.rglob("*")]
                        Path(os.environ["HOME_LISTING"]).write_text(json.dumps(files))
                        settings = home / ".claude/settings.json"
                        guard = home / ".claude/hooks/agent_delete_guard"
                        loaded = None
                        if settings.exists():
                            loaded = json.loads(settings.read_text())
                        Path(os.environ["CLAUDE_SNAPSHOT"]).write_text(json.dumps({
                            "settings": loaded,
                            "guard": guard.read_text() if guard.exists() else None,
                            "guard_executable": os.access(guard, os.X_OK),
                        }))
                """
      ),
      encoding="utf-8",
    )
    fake_docker.chmod(0o755)

  def environment(self) -> dict[str, str]:
    return {
      **os.environ,
      "HOME": str(self.home),
      "PROJECTS_DIR": str(self.projects),
      "CURDIR": str(self.workspace),
      "DOCKER_LOG": str(self.docker_log),
      "AUTH_SNAPSHOT": str(self.root / "auth-snapshot.json"),
      "HOME_LISTING": str(self.root / "home-listing.json"),
      "CLAUDE_SNAPSHOT": str(self.root / "claude-snapshot.json"),
      "PATH": f"{self.fake_bin}{os.pathsep}{os.environ['PATH']}",
      # The secret-proxy sandbox has its own tests (test_sannux_proxy).
      "SANNUX_PROXY": "0",
    }

  def run_script(
    self, *arguments: str, **variables: str
  ) -> subprocess.CompletedProcess[str]:
    # Safe: fixed repository script, test-supplied literals, and fake Docker PATH.
    return subprocess.run(  # noqa: S603
      [str(SANNUX_EPHEMERAL), *arguments],
      stdin=subprocess.DEVNULL,
      text=True,
      capture_output=True,
      env={**self.environment(), **variables},
      check=False,
    )

  def docker_invocations(self) -> list[list[str]]:
    if not self.docker_log.exists():
      return []
    invocations = [
      json.loads(line)
      for line in self.docker_log.read_text(encoding="utf-8").splitlines()
    ]
    # On Linux the launcher first asks whether the image exists.
    return [call for call in invocations if call[:2] != ["image", "inspect"]]

  def test_pi_home_uses_a_private_namespace_and_cleans_only_its_run(self) -> None:
    ephemeral_root = Path(f"{self.pi_home}.ephemeral-runs")
    concurrent_home = ephemeral_root / "run.concurrent"
    concurrent_home.mkdir(parents=True)
    marker = concurrent_home / "still-running"
    marker.write_text("keep", encoding="utf-8")

    result = self.run_script("pi", "--list-models")

    self.assertEqual(result.returncode, 0, result.stderr)
    invocations = self.docker_invocations()
    self.assertEqual(len(invocations), 1)
    home_mounts = [
      argument for argument in invocations[0] if argument.endswith(":/home/agent")
    ]
    self.assertEqual(len(home_mounts), 1)
    run_home = Path(home_mounts[0].removesuffix(":/home/agent"))
    self.assertEqual(run_home.parent, ephemeral_root)
    self.assertRegex(run_home.name, re.compile(r"^run\.[A-Za-z0-9]{6}$"))
    self.assertFalse(run_home.exists())
    self.assertEqual(stat.S_IMODE(ephemeral_root.stat().st_mode), 0o700)
    self.assertEqual(marker.read_text(encoding="utf-8"), "keep")

  def test_a_throwaway_workspace_replaces_the_shared_one_and_goes(self) -> None:
    (self.workspace / "CLAUDE.md").write_text("planted", encoding="utf-8")

    for variables, shared in (
      ({"SANNUX_THROWAWAY_WORKSPACE": "1"}, False),
      ({"SANNUX_THROWAWAY_WORKSPACE": "1"}, False),
      ({"SANNUX_THROWAWAY_WORKSPACE": "0"}, True),
      ({}, True),
    ):
      result = self.run_script("pi", "--list-models", **variables)
      self.assertEqual(result.returncode, 0, result.stderr)
      [mount] = [
        argument
        for argument in self.docker_invocations()[-1]
        if argument.endswith(":/workspace")
      ]
      workspace = Path(mount.removesuffix(":/workspace"))
      self.assertEqual(workspace == self.workspace, shared)
      self.assertEqual(workspace.exists(), shared)

    workspaces = {
      argument
      for call in self.docker_invocations()
      for argument in call
      if argument.endswith(":/workspace")
    }
    self.assertEqual(len(workspaces), 3, "each throwaway run has its own")
    self.assertEqual(list(Path(f"{self.pi_home}.ephemeral-runs").iterdir()), [])
    self.assertEqual((self.workspace / "CLAUDE.md").read_text("utf-8"), "planted")

  def test_pi_ephemeral_uses_its_own_login(self) -> None:
    (self.pi_home / ".pi/agent").mkdir(parents=True)
    auth = self.pi_home / ".pi/agent/auth.json"
    for credential in ("pi-login", None):
      with self.subTest(credential=credential):
        if credential is not None:
          auth.write_text(credential, encoding="utf-8")
        else:
          auth.unlink()
        result = self.run_script("pi", "--shell", "-c", "true")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
          json.loads((self.root / "auth-snapshot.json").read_text(encoding="utf-8")),
          credential,
        )
        if credential is not None:
          self.assertEqual(auth.read_text(encoding="utf-8"), credential)
        else:
          self.assertFalse(auth.exists())

  def test_claude_code_and_agy_runs_copy_their_whole_persistent_home(self) -> None:
    for template in ("claude-code", "agy"):
      with self.subTest(template=template):
        home = self.root / "agent-homes" / template
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
        (home / ".claude.json").write_text("{}", encoding="utf-8")
        template_dir = self.sannux / "templates" / template
        template_dir.mkdir()
        (template_dir / ".env").write_text(
          f"AGENT_HOME_PATH={home}\n", encoding="utf-8"
        )

        result = self.run_script(template, "-p", "hello")

        self.assertEqual(result.returncode, 0, result.stderr)
        listing = json.loads(
          (self.root / "home-listing.json").read_text(encoding="utf-8")
        )
        self.assertIn(".claude.json", listing)
        self.assertIn(".claude/settings.json", listing)
        invocation = self.docker_invocations()[-1]
        self.assertEqual(invocation[invocation.index("agent") + 1 :], ["-p", "hello"])
        run_home = next(
          Path(argument.removesuffix(":/home/agent"))
          for argument in invocation
          if argument.endswith(":/home/agent")
        )
        self.assertEqual(run_home.parent, Path(f"{home}.ephemeral-runs"))
        self.assertFalse(run_home.exists())

  def test_the_container_gets_an_identity_kept_in_an_included_file(self) -> None:
    (self.home / ".gitconfig").write_text(
      "[include]\n\tpath = ~/.gitconfig.local\n", encoding="utf-8"
    )
    (self.home / ".gitconfig.local").write_text(
      "[user]\n\tname = Ada\n\temail = ada@example.com\n", encoding="utf-8"
    )

    result = self.run_script("pi", "--list-models")

    self.assertEqual(result.returncode, 0, result.stderr)
    seen = Path(f"{self.docker_log}.gitconfig").read_text(encoding="utf-8")
    self.assertIn("email = ada@example.com", seen)
    self.assertIn("useConfigOnly = true", seen)

  def test_an_agent_homes_own_gitconfig_does_not_replace_the_runs(self) -> None:
    (self.home / ".gitconfig").write_text(
      "[user]\n\tname = Ada\n\temail = ada@example.com\n", encoding="utf-8"
    )
    old = (
      "[user]\n\tname = Old\n\tuseConfigOnly = false\n"
      "[include]\n\tpath = ~/other\n[safe]\n\tdirectory = *\n"
    )
    config = self.pi_home / ".gitconfig"
    linked = self.root / "linked.gitconfig"
    for is_link in (False, True):
      with self.subTest(is_link=is_link):
        (linked if is_link else config).write_text(old, encoding="utf-8")
        if is_link:
          config.unlink()
          config.symlink_to(linked)

        result = self.run_script("pi", "--list-models")

        self.assertEqual(result.returncode, 0, result.stderr)
        seen = Path(f"{self.docker_log}.gitconfig").read_text(encoding="utf-8")
        self.assertIn("directory = /workspace", seen)
        self.assertIn("email = ada@example.com", seen)
        self.assertIn("useConfigOnly = true", seen)
        # Nothing of it stays: an include there would win over the run's lines.
        for line in ("Old", "include", "directory = *"):
          self.assertNotIn(line, seen)
        # The run writes to its copy, never through a link to the real file.
        self.assertEqual(config.read_text(encoding="utf-8"), old)

  def test_sannux_agent_home_replaces_the_templates_home(self) -> None:
    usual, clean = (self.root / "agent-homes" / name for name in ("agy", "agy-clean"))
    template_dir = self.sannux / "templates" / "agy"
    template_dir.mkdir()
    (template_dir / ".env").write_text(f"AGENT_HOME_PATH={usual}\n", encoding="utf-8")
    for home, name in ((usual, "login"), (clean, "settings.json")):
      home.mkdir()
      (home / name).write_text("{}", encoding="utf-8")

    result = self.run_script("agy", "-p", "hello", SANNUX_AGENT_HOME=str(clean))

    self.assertEqual(result.returncode, 0, result.stderr)
    listing = json.loads((self.root / "home-listing.json").read_text(encoding="utf-8"))
    self.assertIn("settings.json", listing)
    self.assertNotIn("login", listing)

  def test_a_missing_sannux_agent_home_starts_no_container(self) -> None:
    result = self.run_script(
      "pi", "-p", "hello", SANNUX_AGENT_HOME=str(self.root / "missing")
    )

    self.assertNotEqual(result.returncode, 0)
    self.assertEqual(self.docker_invocations(), [])

  def test_claude_code_run_gets_the_current_delete_guard_hook(self) -> None:
    # The host hook path (~/dotfiles) doesn't exist in the container, so each
    # run's home gets the guard and its PreToolUse hook; other templates don't.
    guard = (REPOSITORY / "scripts" / "agent_delete_guard").read_text(encoding="utf-8")
    command = "/home/agent/.claude/hooks/agent_delete_guard"
    for template in ("claude-code", "agy"):
      with self.subTest(template=template):
        home = self.root / "agent-homes" / template
        (home / ".claude").mkdir(parents=True)
        settings = home / ".claude" / "settings.json"
        settings.write_text('{"theme": "dark"}', encoding="utf-8")
        template_dir = self.sannux / "templates" / template
        template_dir.mkdir()
        (template_dir / ".env").write_text(
          f"AGENT_HOME_PATH={home}\n", encoding="utf-8"
        )

        result = self.run_script(template, "-p", "hello")

        self.assertEqual(result.returncode, 0, result.stderr)
        snapshot = json.loads(
          (self.root / "claude-snapshot.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
          json.loads(settings.read_text(encoding="utf-8")), {"theme": "dark"}
        )
        if template == "agy":
          self.assertEqual(snapshot["settings"], {"theme": "dark"})
          self.assertIsNone(snapshot["guard"])
          continue
        self.assertEqual(snapshot["guard"], guard)
        self.assertTrue(snapshot["guard_executable"])
        self.assertEqual(snapshot["settings"]["theme"], "dark")
        self.assertEqual(
          snapshot["settings"]["hooks"]["PreToolUse"],
          [
            {
              "matcher": "Bash",
              "hooks": [{"type": "command", "command": command, "timeout": 10}],
            }
          ],
        )

  def test_claude_code_guard_hook_is_added_once(self) -> None:
    home = self.root / "agent-homes" / "claude-code"
    (home / ".claude").mkdir(parents=True)
    command = "/home/agent/.claude/hooks/agent_delete_guard"
    existing = {
      "hooks": {
        "PreToolUse": [
          {"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}
        ]
      }
    }
    (home / ".claude" / "settings.json").write_text(
      json.dumps(existing), encoding="utf-8"
    )
    template_dir = self.sannux / "templates" / "claude-code"
    template_dir.mkdir()
    (template_dir / ".env").write_text(f"AGENT_HOME_PATH={home}\n", encoding="utf-8")

    result = self.run_script("claude-code", "-p", "hello")

    self.assertEqual(result.returncode, 0, result.stderr)
    snapshot = json.loads((self.root / "claude-snapshot.json").read_text("utf-8"))
    self.assertEqual(snapshot["settings"], existing)

  def test_shell_mode_keeps_ephemeral_mounts_and_replaces_only_entrypoint(
    self,
  ) -> None:
    result = self.run_script("pi", "--shell", "-c", "printf shell-ready")

    self.assertEqual(result.returncode, 0, result.stderr)
    invocations = self.docker_invocations()
    self.assertEqual(len(invocations), 1)
    invocation = invocations[0]
    entrypoint_index = invocation.index("--entrypoint")
    self.assertEqual(invocation[entrypoint_index + 1], "bash")
    agent_index = invocation.index("agent")
    self.assertEqual(invocation[agent_index + 1 :], ["-c", "printf shell-ready"])
    home_mount = next(
      argument for argument in invocation if argument.endswith(":/home/agent")
    )
    run_home = Path(home_mount.removesuffix(":/home/agent"))
    self.assertEqual(run_home.parent, Path(f"{self.pi_home}.ephemeral-runs"))
    self.assertFalse(run_home.exists())

  def link_global_agents(self, host_agent: Path) -> None:
    host_agent.mkdir(parents=True, exist_ok=True)
    global_agents = self.root / "global-AGENTS.md"
    global_agents.write_text("# Global instructions\n", encoding="utf-8")
    (host_agent / "AGENTS.md").symlink_to(global_agents)

  @unittest.skipUnless(shutil.which("rsync"), "rsync is required")
  def test_refresh_replaces_the_home_agents_file_with_the_global_one(self) -> None:
    host_agent = self.home / ".pi" / "agent"
    for resource in ("extensions", "skills"):
      (host_agent / resource).mkdir(parents=True)
    stale = self.pi_home / ".pi" / "agent" / "AGENTS.md"
    stale.parent.mkdir(parents=True)
    stale.write_text("# Stale copy\n", encoding="utf-8")

    result = self.run_script("--refresh-pi-resources")
    self.assertNotEqual(result.returncode, 0)
    self.assertIn("AGENTS.md", result.stderr)
    self.assertEqual(stale.read_text(encoding="utf-8"), "# Stale copy\n")

    self.link_global_agents(host_agent)
    result = self.run_script("--refresh-pi-resources")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertFalse(stale.is_symlink())
    self.assertEqual(stale.read_text(encoding="utf-8"), "# Global instructions\n")

  @unittest.skipUnless(shutil.which("rsync"), "rsync is required")
  def test_refresh_resolves_links_and_excludes_all_host_node_modules(self) -> None:
    host_agent = self.home / ".pi" / "agent"
    extensions = host_agent / "extensions"
    skills = host_agent / "skills"
    locked = extensions / "locked"
    unlocked = extensions / "unlocked"
    skill = skills / "example"
    for path in (locked, unlocked, skill):
      path.mkdir(parents=True)

    (locked / "package.json").write_text("{}\n", encoding="utf-8")
    (locked / "package-lock.json").write_text("{}\n", encoding="utf-8")
    (unlocked / "package.json").write_text("{}\n", encoding="utf-8")
    (locked / "node_modules" / "native").mkdir(parents=True)
    (locked / "node_modules" / "native" / "host.node").write_text(
      "host", encoding="utf-8"
    )
    (skill / "SKILL.md").write_text("# Example\n", encoding="utf-8")
    (skill / "node_modules" / "dependency").mkdir(parents=True)
    (skill / "node_modules" / "dependency" / "package.json").write_text(
      "{}\n", encoding="utf-8"
    )
    (skills / ".omskills-managed-links").write_text("managed\n", encoding="utf-8")

    self.link_global_agents(host_agent)
    linked_source = self.root / "linked-extension.ts"
    linked_source.write_text("export const linked = true;\n", encoding="utf-8")
    (extensions / "linked.ts").symlink_to(linked_source)

    pi_auth = self.pi_home / ".pi" / "agent" / "auth.json"
    pi_auth.parent.mkdir(parents=True, exist_ok=True)
    pi_auth.write_text("pi-login", encoding="utf-8")

    result = self.run_script("--refresh-pi-resources")

    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(
      pi_auth.read_text(encoding="utf-8"),
      "pi-login",
    )
    snapshot = self.pi_home / ".pi" / "agent"
    self.assertEqual(
      (snapshot / "extensions" / "linked.ts").read_text(encoding="utf-8"),
      linked_source.read_text(encoding="utf-8"),
    )
    self.assertFalse((snapshot / "extensions" / "linked.ts").is_symlink())
    self.assertTrue((snapshot / "skills" / "example" / "SKILL.md").is_file())
    self.assertFalse((snapshot / "skills" / ".omskills-managed-links").exists())
    self.assertEqual(list(snapshot.rglob("node_modules")), [])
    installed_bq = self.pi_home / ".local" / "bin" / "bq"
    self.assertEqual(
      installed_bq.read_bytes(),
      (REPOSITORY / "scripts" / "bq").read_bytes(),
    )
    self.assertTrue(os.access(installed_bq, os.X_OK))

    invocations = self.docker_invocations()
    self.assertEqual(len(invocations), 2)
    commands_by_package: dict[str, list[str]] = {}
    for invocation in invocations:
      prefix_index = invocation.index("--prefix")
      package_path = invocation[prefix_index + 1]
      commands_by_package[Path(package_path).name] = invocation

    self.assertIn("ci", commands_by_package["locked"])
    self.assertIn("--omit=dev", commands_by_package["locked"])
    self.assertIn("install", commands_by_package["unlocked"])
    self.assertIn("--package-lock=false", commands_by_package["unlocked"])
    self.assertIn("--omit=dev", commands_by_package["unlocked"])
    for invocation in invocations:
      cache = invocation[invocation.index("--cache") + 1]
      # Container path, discarded with the --rm container.
      self.assertEqual(cache, "/tmp/npm-cache", invocation)  # noqa: S108


if __name__ == "__main__":
  unittest.main()
