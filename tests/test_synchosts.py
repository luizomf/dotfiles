# Copyright (c) 2026 Luiz Otávio Miranda

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
  from collections.abc import Mapping

REPOSITORY = Path(__file__).resolve().parents[1]


class SyncHostsTests(unittest.TestCase):
  def setUp(self):
    self.temporary = tempfile.TemporaryDirectory(prefix="synchosts fixture ")
    self.addCleanup(self.temporary.cleanup)
    self.root = Path(self.temporary.name).resolve()
    self.home = self.root / "homes" / "m132"
    self.bin = self.root / "bin"
    self.bin.mkdir()
    self.log = self.root / "commands.jsonl"
    scripts = self.root / "checkout" / "scripts"
    (scripts / "lib").mkdir(parents=True)
    for name in [
      "synchosts",
      "run_all_hosts",
      "history_sync",
      "sannux_token_guard",
    ]:
      shutil.copy2(REPOSITORY / "scripts" / name, scripts / name)
    self.script = scripts / "synchosts"
    # Run the rsync synchosts itself selects: on macOS, Homebrew's before
    # Apple's openrsync, which cannot run the PATH-prefixed --rsync-path.
    real_rsync = shutil.which("rsync")
    if sys.platform == "darwin":
      for candidate in ("/opt/homebrew/bin/rsync", "/usr/local/bin/rsync"):
        if os.access(candidate, os.X_OK):
          real_rsync = candidate
          break
    if real_rsync is None:
      self.fail("rsync is required")
    self.real_rsync = real_rsync
    # Keep fixtures independent of the operator's editable default fleet.
    runner = scripts / "run_all_hosts"
    runner_text, replacements = re.subn(
      r"(?m)^hosts=\([^)]*\)$",
      "hosts=(m132 m4128 fedoraair)",
      runner.read_text(),
    )
    self.assertEqual(replacements, 1)
    runner.write_text(runner_text)
    # The merger uses Python's hostname API, not the fake hostname executable.
    # Give both the same fixture identity without changing the production API.
    history = scripts / "history_sync"
    history_text = history.read_text()
    self.assertEqual(history_text.count("socket.gethostname()"), 1)
    history.write_text(
      history_text.replace("socket.gethostname()", 'os.environ["FAKE_HOST"]')
    )
    for host in ["m132", "m4128", "fedoraair", "extra"]:
      home = self.root / "homes" / host
      for directory in [
        "Desktop/tutoriais_e_cursos/project/.omnews-data",
        "sannux-data/backups/omnews",
        ".pi/agent",
        ".agents/skills",
        ".claude",
        ".ollama/service",
        ".config/omxterm",
        ".codex/automations",
        ".local/share/tmux/lazy",
      ]:
        (home / directory).mkdir(parents=True)
      # Zsh's own syntax, as a real one has: bash reading it prints errors.
      (home / ".zshrc").write_text("setopt no_beep\ntypeset -U path\n")
      # Peers run their own guard (pullall keeps ~/dotfiles current).
      (home / "dotfiles/scripts").mkdir(parents=True)
      shutil.copy2(
        REPOSITORY / "scripts/sannux_token_guard",
        home / "dotfiles/scripts/sannux_token_guard",
      )
      (home / ".zsh_history").write_text(": 100:0;echo fixture\n")
      (home / "sannux-data/backups/omnews" / f"{host}.db").write_text(host)
      (home / ".pi/agent" / f"{host}.txt").write_text(host)
      (home / "Desktop/tutoriais_e_cursos/project" / f"{host}.txt").write_text(host)
      (home / "Desktop/tutoriais_e_cursos/project/.omnews-data/local.db").write_text(
        host
      )
      (home / ".local/share/tmux/lazy/state.json").write_text(
        '{"version": 1, "sessions": [{"name": "fixture"}]}\n'
      )
    (self.root / "tmp").mkdir()
    fake = self.bin / "fake-command"
    fake.write_text(
      f"#!{sys.executable}\n"
      "import json, os, pathlib, shutil, subprocess, sys\n"
      "name=pathlib.Path(sys.argv[0]).name; args=sys.argv[1:]\n"
      "root=pathlib.Path(os.environ['FIXTURE_ROOT'])\n"
      "with open(os.environ['COMMAND_LOG'],'a') as f: "
      "f.write(json.dumps([name,*args])+'\\n')\n"
      "if name==os.environ.get('FAIL_COMMAND'): sys.exit(17)\n"
      "if name=='hostname': "
      "print(os.environ.get('FAKE_HOST','m132')); sys.exit(0)\n"
      "if name in ['sleep','pullall','prline','stop_omnivoicetts','tmux']: "
      "sys.exit(0)\n"
      "if name=='gio':\n"
      " assert args[:2]==['trash','--']; args=args[2:]; name='trash'\n"
      "if name in ['trash','rm']:\n"
      " if os.environ.get('FAIL_TRASH') and name=='trash': sys.exit(9)\n"
      " store=root/'trash'; store.mkdir(exist_ok=True)\n"
      " for arg in args:\n"
      "  if arg.startswith('-'): continue\n"
      "  p=pathlib.Path(arg); assert p.is_absolute() and p.is_relative_to(root)\n"
      "  if p.exists() or p.is_symlink(): "
      "shutil.move(str(p),str(store/(str(len(list(store.iterdir())))+'-'+p.name)))\n"
      " sys.exit(0)\n"
      "if name=='ssh':\n"
      " host,command=args[-2:]; home=root/'homes'/host\n"
      " if 'scripts/clear_sannux_transients' in command: "
      "sys.exit(19 if os.environ.get('FAIL_IDLE') else 0)\n"
      " if 'scripts/stop_omnivoicetts' in command: sys.exit(0)\n"
      " if '.zsh_history' in command:\n"
      "  p=home/'.zsh_history'\n"
      "  if not p.is_file(): sys.exit(1)\n"
      "  sys.stdout.buffer.write(p.read_bytes()); sys.exit(0)\n"
      " env={**os.environ,'HOME':str(home),'ZDOTDIR':str(home)}\n"
      " if host==os.environ.get('FAIL_REMOTE_TRASH') and 'trash' in command: "
      "env['FAIL_TRASH']='1'\n"
      " shell=['bash','--norc','--noprofile','-c'] "
      "if os.environ.get('FAKE_SHELL')=='bash' else ['/bin/zsh','-fc']\n"
      " sys.exit(subprocess.call([*shell,command],env=env))\n"
      "if name=='rsync':\n"
      " src,dst=args[-2:]\n"
      " if src.startswith(os.environ.get('FAIL_PULL','!')+':'): sys.exit(23)\n"
      " if dst.startswith(os.environ.get('FAIL_PUSH','!')+':'): sys.exit(23)\n"
      " def local(value):\n"
      "  if ':~/' in value:\n"
      "   host,path=value.split(':~/',1); "
      "value=str(root/'homes'/host/path)+('/' if value.endswith('/') else '')\n"
      "  assert pathlib.Path(value).resolve().is_relative_to(root)\n"
      "  return value\n"
      " os.execv(os.environ['REAL_RSYNC'],"
      "[os.environ['REAL_RSYNC'],*args[:-2],local(src),local(dst)])\n"
      "raise SystemExit('Unexpected fixture command '+name)\n"
    )
    fake.chmod(0o755)
    for name in [
      "hostname",
      "sleep",
      "pullall",
      "prline",
      "ssh",
      "rsync",
      "trash",
      "gio",
      "rm",
      "stop_omnivoicetts",
      "tmux",
    ]:
      (self.bin / name).symlink_to(fake)
    for name in ["python3", "python3.14"]:
      (self.bin / name).symlink_to(sys.executable)
    cli = scripts / "tmux-lazy"
    cli.write_text(
      f"#!{sys.executable}\n"
      "import json, os, pathlib, shutil, sys\n"
      "assert 'TMUX' not in os.environ and 'TMUX_PANE' not in os.environ\n"
      "source=pathlib.Path(os.environ['HOME'])/'.local/share/tmux/lazy/state.json'\n"
      "if sys.argv[1:]==['save','--quiet','--if-running']:\n"
      " sys.exit(18 if os.environ.get('FAIL_SAVE') else 0)\n"
      "assert sys.argv[1]=='export' and len(sys.argv)==3\n"
      "if os.environ.get('FAIL_EXPORT'): sys.exit(19)\n"
      "json.loads(source.read_text())\n"
      "destination=pathlib.Path(sys.argv[2]); destination.mkdir()\n"
      "shutil.copy2(source,destination/'state.json')\n"
    )
    cli.chmod(0o755)

  def run_sync(
    self, *args: str, extra_env: Mapping[str, str] | None = None
  ) -> subprocess.CompletedProcess[str]:
    env = {
      **os.environ,
      "HOME": str(self.home),
      "ZDOTDIR": str(self.home),
      "HISTFILE": str(self.home / ".zsh_history"),
      "TMPDIR": str(self.root / "tmp"),
      "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
      "FIXTURE_ROOT": str(self.root),
      "FAKE_HOST": "m132",
      "COMMAND_LOG": str(self.log),
      "PROJECTS_DIR": "",
      "REAL_RSYNC": self.real_rsync,
      "RSYNC_BIN": str(self.bin / "rsync"),
      **(extra_env or {}),
    }
    # Fixed interpreter, fixture-owned script/argv and fake external commands.
    return subprocess.run(  # noqa: S603
      ["/bin/zsh", "-f", str(self.script), *args],
      cwd=self.root,
      env=env,
      capture_output=True,
      text=True,
      timeout=40,
      check=False,
    )

  def commands(self) -> list[list[str]]:
    return (
      [json.loads(line) for line in self.log.read_text().splitlines()]
      if self.log.exists()
      else []
    )

  def test_explicit_snapshot_replaces_newer_peer_state_without_touching_runtime(self):
    expected = '{"version": 1, "sessions": [{"name": "fixture"}]}\n'
    for host in ["m132", "m4128", "fedoraair"]:
      directory = self.root / "homes" / host / ".local/share/tmux/lazy"
      (directory / "state.json").write_text(
        expected if host == "m132" else "old peer state\n"
      )
      timestamp = 100 if host == "m132" else 2000000000
      os.utime(directory / "state.json", (timestamp, timestamp))
      for name in ["focus.json", "lazy.lock", "runtime.json", "socket-marker"]:
        (directory / name).write_text(host)
    result = self.run_sync(
      extra_env={"TMUX": "/fixture/custom,12,0", "TMUX_PANE": "%0"}
    )
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "m4128", "fedoraair"]:
      directory = self.root / "homes" / host / ".local/share/tmux/lazy"
      self.assertEqual((directory / "state.json").read_text(), expected)
      for name in ["focus.json", "lazy.lock", "runtime.json", "socket-marker"]:
        self.assertEqual((directory / name).read_text(), host)

  def test_new_files_from_each_peer_reach_every_host_in_one_run(self):
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "m4128", "fedoraair"]:
      home = self.root / "homes" / host
      for origin in ["m132", "m4128", "fedoraair"]:
        for directory, suffix in [
          ("Desktop/tutoriais_e_cursos/project", ".txt"),
        ]:
          self.assertEqual((home / directory / (origin + suffix)).read_text(), origin)
      self.assertEqual(
        (home / "Desktop/tutoriais_e_cursos/project/.omnews-data/local.db").read_text(),
        host,
      )
    copies = [c for c in self.commands() if c[0] == "rsync" and "--server" not in c]
    self.assertFalse(any("m132:~/" in arg for c in copies for arg in c))
    data_copies = [c for c in copies if "tmux/lazy" not in c[-1]]
    phases = ["pull" if ":~/" in c[-2] else "push" for c in data_copies]
    self.assertEqual(phases, sorted(phases))

  def test_whole_ollama_service_travels_with_shared_exclusions(self):
    portable = [
      "ollama_models.json",
      "CATALOGS.md",
      "sync-model-catalogs.py",
      "homebrew.mxcl.ollama.plist",
      "patches/runner.go",
      "bin/ollama-hotfix",
      "backups/previous.env",
      "server.log",
      "daemon.pid",
      "daemon.lock",
    ]
    local_only = [
      "local.sqlite-wal",
      ".git/config",
    ]
    origin = self.root / "homes/m4128/.ollama/service"
    for relative in portable + local_only:
      path = origin / relative
      path.parent.mkdir(parents=True, exist_ok=True)
      path.write_text("synthetic fixture")
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "fedoraair"]:
      destination = self.root / "homes" / host / ".ollama/service"
      for relative in portable:
        self.assertTrue((destination / relative).is_file(), relative)
      for relative in local_only:
        self.assertFalse((destination / relative).exists(), relative)
    for relative in local_only:
      self.assertTrue((origin / relative).is_file(), relative)

  def test_whole_private_roots_travel_with_only_shared_exclusions(self):
    portable = [
      ".config/omxterm/config.json",
      ".config/omxterm/snippets.json",
      ".config/omxterm/themes/custom.json",
      ".config/omxterm/assets/icon.svg",
      ".config/omxterm/runtime.json",
      ".pi/agent/models.json",
      "sannux-data/agent-homes/pi/.pi/agent/models.json",
      "sannux-data/agent-homes/pi/.pi/agent/settings.json",
      "sannux-data/agent-homes/pi/.pi/agent/extensions/example/index.ts",
      "sannux-data/agent-homes/pi/.pi/agent/skills/example/SKILL.md",
      "sannux-data/agent-homes/pi/.local/bin/codex_search",
      "sannux-data/agent-homes/codex/.codex/config.toml",
      "sannux-data/agent-homes/codex/.codex/rules/personal.rules",
      ".pi/agent/trust.json",
      ".pi/new-directory/unlisted-file.txt",
      "sannux-data/new-private-directory/unlisted-file.txt",
      "sannux-data/agent-homes/pi/.pi/agent/models-store.json",
      "sannux-data/agent-homes/pi/.pi/agent/private/runtime.json",
      "sannux-data/agent-homes/codex/.codex/hooks/state/lock",
      "sannux-data/agent-homes/codex/.codex/skills/.system/generated",
      "sannux-data/agent-homes/codex/.ssh/id_ed25519",
      "sannux-data/backups/omnews/export.db",
    ]
    local_only = [
      "sannux-data/agent-homes/pi/.pi/agent/extensions/example/node_modules/native.node",
      "sannux-data/agent-homes/pi/.local/node_modules/native.node",
      "sannux-data/agent-homes/codex.ephemeral-runs/run.ABC/.codex/config.toml",
      "sannux-data/worktrees/project/.git",
      "sannux-data/worktrees/project/.codex/config.toml",
      "sannux-data/live/queue.sqlite3",
      "sannux-data/backups/omnews/export.db-wal",
    ]
    origin = self.root / "homes/m4128"
    for relative in portable + local_only:
      path = origin / relative
      path.parent.mkdir(parents=True, exist_ok=True)
      path.write_text("synthetic fixture")
    link_path = Path(".pi/agent/extensions/shared")
    relative_target = "../../new-directory/unlisted-file.txt"
    (origin / link_path).parent.mkdir(parents=True, exist_ok=True)
    (origin / link_path).symlink_to(relative_target)
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "fedoraair"]:
      destination = self.root / "homes" / host
      self.assertTrue((destination / link_path).is_symlink())
      self.assertEqual((destination / link_path).readlink(), Path(relative_target))
      self.assertEqual((destination / link_path).read_text(), "synthetic fixture")
      for relative in portable:
        self.assertTrue((destination / relative).is_file(), relative)
      for relative in local_only:
        self.assertFalse((destination / relative).exists(), relative)

  def test_claude_shares_config_skills_and_memory_but_not_sessions_or_auth(self):
    memory = ".claude/projects/-Users-luizotavio-Desktop-tutoriais-e-cursos-x/memory"
    shared = [
      ".claude/settings.json",
      ".claude/keybindings.json",
      ".claude/skills/local-skill/SKILL.md",
      ".claude/agents/reviewer.md",
      ".claude/commands/ship.md",
      f"{memory}/MEMORY.md",
      f"{memory}/project-note.md",
    ]
    local_only = [
      ".claude/.credentials.json",
      ".claude/history.jsonl",
      ".claude/projects/-Users-luizotavio-Desktop-tutoriais-e-cursos-x/session.jsonl",
      ".claude/sessions/active.json",
      ".claude/file-history/abc/1",
      ".claude/cache/changelog.md",
      ".claude/plugins/installed_plugins.json",
      ".claude/skills/synced/account-skill/SKILL.md",
    ]
    origin = self.root / "homes/m4128"
    for relative in shared + local_only:
      path = origin / relative
      path.parent.mkdir(parents=True, exist_ok=True)
      path.write_text("synthetic fixture")
    instructions = Path(".claude/CLAUDE.md")
    instructions_target = "../sannux-data/agents/AGENTS.md"
    (origin / instructions).symlink_to(instructions_target)
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "fedoraair"]:
      destination = self.root / "homes" / host
      self.assertTrue((destination / instructions).is_symlink())
      self.assertEqual(
        (destination / instructions).readlink(), Path(instructions_target)
      )
      for relative in shared:
        self.assertTrue((destination / relative).is_file(), relative)
      for relative in local_only:
        self.assertFalse((destination / relative).exists(), relative)

  def test_known_auth_and_ephemeral_runs_stay_out_of_normal_data_sync(self):
    transient = [
      "Desktop/tutoriais_e_cursos/project/.cache/data",
      "Desktop/tutoriais_e_cursos/edgetts/.cache/edgetts/chunk.mp3",
      ".codex/automations/daily/hooks/state/marker",
      ".codex/auth.json",
      ".pi/agent/auth.json",
      # Pi's managed install is per host: its node_modules never travel, so a
      # peer's newer current-version would point at a release missing here.
      ".pi/agent/install/current-version",
      ".pi/agent/install/managed-install.json",
      ".pi/agent/bin/pi",
      "sannux-data/agent-homes/pi.ephemeral-runs/run.ABC123/auth",
      "sannux-data/agent-homes/pi/.pi/agent/auth.json",
      "sannux-data/agent-homes/codex/.codex/auth.json",
      "sannux-data/workspaces/pi-daily-paper-node-modules/package",
      "sannux-data/workspaces/user-project/code",
      "Desktop/tutoriais_e_cursos/omxterm-issue-278/source.txt",
    ]
    durable = [
      "Desktop/tutoriais_e_cursos/project/.scratch/evidence",
      "sannux-data/.scratch/handoff.md",
      ".pi/.scratch/notes.md",
      "Desktop/tutoriais_e_cursos/omnivoicetts/samples/reference.wav",
      "Desktop/tutoriais_e_cursos/loudterm/assets/reference.wav",
      ".agents/skills/example/SKILL.md",
      ".pi/agent/sessions/conversation",
      "sannux-data/agent-homes/pi-daily-paper-sessions/.hidden",
      "sannux-data/agent-homes/pi/.pi/agent/sessions/session",
      "sannux-data/agent-homes/pi/.pi/agent/RESOURCE_SNAPSHOT",
    ]
    origin = self.root / "homes/m4128"
    for rel in transient + durable:
      f = origin / rel
      f.parent.mkdir(parents=True, exist_ok=True)
      f.write_text("fixture only")
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for rel in transient:
      self.assertTrue((origin / rel).exists())
      self.assertFalse((self.home / rel).exists(), rel)
    for rel in durable:
      self.assertTrue((self.home / rel).exists(), rel)

  def test_auth_sync_uses_caller_not_newer_peer_credentials(self):
    paths = [
      ".pi/agent/auth.json",
      "sannux-data/agent-homes/pi/.pi/agent/auth.json",
    ]
    for host in ["m132", "m4128", "fedoraair"]:
      for relative in paths:
        path = self.root / "homes" / host / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic-" + host)
        path.chmod(0o644)
        timestamp = 100 if host == "m132" else 300
        os.utime(path, (timestamp, timestamp))
    result = self.run_sync("--sync-auth")
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "m4128", "fedoraair"]:
      for relative in paths:
        path = self.root / "homes" / host / relative
        self.assertEqual(path.read_text(), "synthetic-m132")
        if host != "m132":
          self.assertEqual(path.stat().st_mode & 0o777, 0o600)

  def test_auth_sync_uses_selected_rsync_when_path_finds_an_old_one(self):
    legacy_bin = self.root / "legacy-bin"
    legacy_bin.mkdir()
    legacy_rsync = legacy_bin / "rsync"
    legacy_rsync.write_text(
      "#!/bin/sh\nprintf 'old system rsync selected\\n' >&2\nexit 1\n"
    )
    legacy_rsync.chmod(0o755)
    source = self.home / ".pi/agent/auth.json"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("synthetic caller credentials")
    source.chmod(0o644)
    result = self.run_sync(
      "--sync-auth",
      extra_env={
        "PATH": f"{legacy_bin}:{self.bin}:{os.environ['PATH']}",
      },
    )
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(source.stat().st_mode & 0o777, 0o644)
    for host in ["m4128", "fedoraair"]:
      target = self.root / "homes" / host / ".pi/agent/auth.json"
      self.assertEqual(target.read_text(), "synthetic caller credentials")
      self.assertEqual(target.stat().st_mode & 0o777, 0o600)

  def test_auth_sync_keeps_machine_identity_and_absent_or_failed_auth(self):
    # Per-host Pi files that never travel (its managed install).
    identity_paths = [
      ".pi/agent/install/current-version",
      ".pi/agent/install/managed-install.json",
    ]
    agent_home_auth = "sannux-data/agent-homes/pi/.pi/agent/auth.json"
    for host in ["m132", "m4128", "fedoraair"]:
      home = self.root / "homes" / host
      for relative in identity_paths:
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(host)
      (home / ".pi/agent/auth.json").write_text("synthetic-" + host)
      if host != "m132":
        (home / agent_home_auth).parent.mkdir(parents=True, exist_ok=True)
        (home / agent_home_auth).write_text("synthetic-" + host)
    result = self.run_sync("--sync-auth", extra_env={"FAIL_PUSH": "m4128"})
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: auth push m4128", result.stdout)
    for host in ["m132", "m4128", "fedoraair"]:
      home = self.root / "homes" / host
      for relative in identity_paths:
        self.assertEqual((home / relative).read_text(), host, relative)
      expected = "m4128" if host == "m4128" else "m132"
      self.assertEqual(
        (home / ".pi/agent/auth.json").read_text(), "synthetic-" + expected
      )
      if host != "m132":
        self.assertEqual((home / agent_home_auth).read_text(), "synthetic-" + host)

  def test_git_metadata_stays_on_its_host_including_worktree_files(self):
    for host in ["m132", "m4128", "fedoraair"]:
      project = self.root / "homes" / host / "Desktop/tutoriais_e_cursos/project"
      pack = project / ".git/objects/pack" / (host + ".pack")
      pack.parent.mkdir(parents=True)
      pack.write_text(host)
      worktree = project / host
      worktree.mkdir()
      (worktree / ".git").write_text("gitdir: /host-local/fixture")
      (worktree / "source.txt").write_text(host)
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "m4128", "fedoraair"]:
      project = self.root / "homes" / host / "Desktop/tutoriais_e_cursos/project"
      self.assertEqual(
        [p.name for p in (project / ".git/objects/pack").iterdir()],
        [host + ".pack"],
      )
      for origin in ["m132", "m4128", "fedoraair"]:
        self.assertEqual((project / origin / "source.txt").read_text(), origin)
        self.assertEqual((project / origin / ".git").exists(), origin == host)

  def test_gio_fallback_uses_only_mocked_trash(self):
    # Force backend selection in this copied fixture script, never hide a
    # real tool and accidentally invoke the operator's desktop Trash.
    source = self.script.read_text()
    self.assertEqual(source.count("if command -v trash >/dev/null 2>&1; then"), 1)
    self.script.write_text(
      source.replace("if command -v trash >/dev/null 2>&1; then", "if false; then")
    )
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertTrue(any(c[0] == "gio" for c in self.commands()))

  def test_live_services_need_no_maintenance_and_keep_their_state_local(self):
    live = [
      ".pi/agent/auth.json",
      "sannux-data/agent-homes/pi/.pi/agent/auth.json",
      "sannux-data/live/current.db",
      ".codex/automations/daily/automation.toml",
      ".agents/runtime.json",
      "Desktop/tutoriais_e_cursos/omnivoicetts/data/job.json",
      "Desktop/tutoriais_e_cursos/omnivoicetts/outputs/audio.wav",
      "Desktop/tutoriais_e_cursos/loudterm/output/audio.wav",
      "Desktop/tutoriais_e_cursos/project/target/release/program",
      "Desktop/tutoriais_e_cursos/sofya-term/.scratch/picture.png",
      "Desktop/tutoriais_e_cursos/project/local.db-wal",
      "Desktop/tutoriais_e_cursos/project/.pi/session.json",
      "sannux-data/workspaces/user-project/code",
      "sannux-data/worktrees/user-project/feature/code",
      "sannux-data/WIP/project/notes.md",
      "sannux-data/services/immich/.env",
      "Desktop/tutoriais_e_cursos/pi-hole/.env",
      "Desktop/tutoriais_e_cursos/pi-hole/etc-pihole/tls.pem",
      "sannux-data/backups/pi-hole/update-1/.env",
      "sannux-data/backups/pi-hole/state-move/etc-pihole/pihole-FTL.db",
      "sannux-data/backups/pihole/clients.sql",
      "Desktop/tutoriais_e_cursos/omxterm-issue-278/source.txt",
    ]
    for host in ["m132", "m4128", "fedoraair"]:
      for rel in live:
        target = self.root / "homes" / host / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(host)
        timestamp = 100 if host == "m132" else 200
        os.utime(target, (timestamp, timestamp))
    result = self.run_sync(extra_env={"FAIL_IDLE": "1"})
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertFalse(
      any(
        any(
          token in arg
          for token in [
            "clear_sannux_transients",
            "stop_omnivoicetts",
            "tts-media-",
          ]
        )
        for call in self.commands()
        for arg in call
      )
    )
    for host in ["m132", "m4128", "fedoraair"]:
      for rel in live:
        self.assertEqual((self.root / "homes" / host / rel).read_text(), host, rel)

  def test_private_network_backup_archive_travels_without_opening_permissions(self):
    relative = "sannux-data/backups/fedora-network-archives/snapshot.tar.gz"
    source = self.root / "homes/fedoraair" / relative
    source.parent.mkdir(parents=True)
    source.write_bytes(b"synthetic private archive")
    source.chmod(0o600)
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "m4128", "fedoraair"]:
      target = self.root / "homes" / host / relative
      self.assertEqual(target.read_bytes(), source.read_bytes())
      self.assertEqual(target.stat().st_mode & 0o777, 0o600)

  def test_additional_host_receives_main_winner_without_contributing_newer_settings(
    self,
  ):
    expected = '{"theme":"chosen","defaultModel":"chosen-model"}\n'
    for host, content, timestamp in (
      ("m132", '{"theme":"old"}\n', 100),
      ("m4128", expected, 200),
      ("fedoraair", '{"theme":"middle"}\n', 150),
      ("extra", '{"lastChangelogVersion":"new"}\n', 300),
    ):
      path = self.root / "homes" / host / ".pi/agent/settings.json"
      path.write_text(content)
      os.utime(path, (timestamp, timestamp))
    result = self.run_sync("--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ("m132", "m4128", "fedoraair", "extra"):
      home = self.root / "homes" / host
      self.assertEqual((home / ".pi/agent/settings.json").read_text(), expected)
      if host != "extra":
        self.assertFalse((home / ".pi/agent/extra.txt").exists())
    copies = [c for c in self.commands() if c[0] == "rsync"]
    self.assertFalse(any(c[-2].startswith("extra:~/") for c in copies))
    history_reads = [
      c
      for c in self.commands()
      if c[0] == "ssh" and c[-2] == "extra" and ".zsh_history" in c[-1]
    ]
    self.assertEqual(history_reads, [])

  def test_additional_host_receives_merged_history_but_never_contributes_entries(self):
    main_hosts = ("m132", "m4128", "fedoraair")
    for caller in main_hosts:
      with self.subTest(caller=caller):
        self.home = self.root / "homes" / caller
        self.log.unlink(missing_ok=True)
        entries: dict[str, str] = {}
        for index, host in enumerate((*main_hosts, "extra"), start=1):
          entries[host] = f": {index * 100}:0;echo {host}\n"
          (self.root / "homes" / host / ".zsh_history").write_text(entries[host])
        expected = entries["m132"] + entries["m4128"] + entries["fedoraair"]
        result = self.run_sync(
          "--additional-hosts", "extra", extra_env={"FAKE_HOST": caller}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / ".zsh_history").read_text(), expected)
        self.assertEqual((self.root / "homes/extra/.zsh_history").read_text(), expected)
        history_reads = [
          c[-2] for c in self.commands() if c[0] == "ssh" and ".zsh_history" in c[-1]
        ]
        self.assertCountEqual(history_reads, [h for h in main_hosts if h != caller])

  def test_forgotten_history_entries_never_survive_a_sync(self):
    forget = self.root / "checkout" / "scripts" / "history_forget"
    forget.write_text("# names only\n\nFORGET_ME=\n")
    keep = ": 100:0;echo keep\n: 400:0;echo also keep\\\nsecond line\n"
    multi = ": 200:0;echo one\\\nexport FORGET_ME=x\\\necho three\n"
    single = ": 300:0;FORGET_ME=y run\n"
    contents = {
      "m132": keep.split("\n", 1)[0] + "\n" + single,
      "m4128": multi + keep,
      "fedoraair": single + multi,
      "extra": multi,
    }
    for host, content in contents.items():
      (self.root / "homes" / host / ".zsh_history").write_text(content)
    result = self.run_sync("--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    expected = keep
    # Main hosts clean their own file when they run the sync; the caller's
    # merge and what it pushes to additional hosts must be clean.
    for host in ("m132", "extra"):
      history = (self.root / "homes" / host / ".zsh_history").read_text()
      self.assertEqual(history, expected, host)

  def test_additional_destination_is_corrected_even_with_identical_size_and_mtime(self):
    for host in ("m132", "m4128", "fedoraair", "extra"):
      path = self.root / "homes" / host / ".pi/agent/settings.json"
      path.write_text('"good"' if host != "extra" else '"oops"')
      os.utime(path, (100, 100))
    result = self.run_sync("--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(
      (self.root / "homes/extra/.pi/agent/settings.json").read_text(), '"good"'
    )

  def test_main_member_remains_bidirectional_when_also_named_as_additional(self):
    path = self.root / "homes/m4128/.pi/agent/new-setting"
    path.write_text("from main member")
    result = self.run_sync("--additional-hosts", "m4128", "extra", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ("m132", "fedoraair", "extra"):
      self.assertEqual(
        (self.root / "homes" / host / ".pi/agent/new-setting").read_text(),
        "from main member",
      )
    extra_pi_pushes = [
      c for c in self.commands() if c[0] == "rsync" and c[-1] == "extra:~/.pi/"
    ]
    self.assertEqual(len(extra_pi_pushes), 1)

  def test_editing_the_main_fleet_promotes_a_machine_to_bidirectional_caller(self):
    runner = self.script.with_name("run_all_hosts")
    runner.write_text(
      runner.read_text().replace(
        "hosts=(m132 m4128 fedoraair)", "hosts=(m132 m4128 fedoraair extra)"
      )
    )
    self.home = self.root / "homes/extra"
    result = self.run_sync(extra_env={"FAKE_HOST": "extra"})
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ("m132", "m4128", "fedoraair", "extra"):
      for origin in ("m132", "m4128", "fedoraair", "extra"):
        self.assertEqual(
          (self.root / "homes" / host / ".pi/agent" / (origin + ".txt")).read_text(),
          origin,
        )

  def test_additional_push_failure_does_not_prevent_main_fleet_sync(self):
    result = self.run_sync(
      "--additional-hosts", "extra", extra_env={"FAIL_PUSH": "extra"}
    )
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: push extra", result.stdout)
    for host in ("m132", "m4128", "fedoraair"):
      for origin in ("m132", "m4128", "fedoraair"):
        self.assertTrue(
          (self.root / "homes" / host / ".pi/agent" / (origin + ".txt")).is_file()
        )
    self.assertNotIn("BLOCKED: data publication", result.stdout)

  def test_additional_auth_receives_caller_credentials_only_with_flag(self):
    caller = self.home / ".pi/agent/auth.json"
    receiver = self.root / "homes/extra/.pi/agent/auth.json"
    caller.write_text("synthetic main auth")
    receiver.write_text("synthetic temporary auth")
    result = self.run_sync("--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(receiver.read_text(), "synthetic temporary auth")
    self.assertEqual(caller.read_text(), "synthetic main auth")
    result = self.run_sync("--sync-auth", "--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(receiver.read_text(), "synthetic main auth")
    self.assertEqual(receiver.stat().st_mode & 0o777, 0o600)

  def test_receive_only_machine_cannot_publish_by_running_synchosts(self):
    self.home = self.root / "homes/extra"
    result = self.run_sync(extra_env={"FAKE_HOST": "extra"})
    self.assertEqual(result.returncode, 2, result.stderr)
    self.assertIn("main fleet", result.stderr)
    self.assertFalse(any(c[0] in {"ssh", "rsync"} for c in self.commands()))
    self.assertFalse((self.root / "trash").exists())

  def test_additional_host_does_not_trigger_idle_maintenance(self):
    result = self.run_sync("--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    calls = [c[-1] for c in self.commands() if c[0] == "ssh" and c[-2] == "extra"]
    relevant = [
      c
      for c in calls
      if "scripts/clear_sannux_transients" in c or "scripts/stop_omnivoicetts" in c
    ]
    self.assertEqual(relevant, [])

  def test_remote_commands_run_cleanly_under_either_account_shell(self):
    for shell in ("bash", "zsh"):
      with self.subTest(shell=shell):
        self.log.write_text("")
        result = self.run_sync(extra_env={"FAKE_SHELL": shell})
        self.assertEqual(result.returncode, 0, result.stderr)
        for error in ("command not found", "invalid option", "syntax error"):
          self.assertNotIn(error, result.stdout + result.stderr)
        self.assertEqual(sum(c[0] == "pullall" for c in self.commands()), 3)

  def test_no_script_reads_a_startup_file_before_a_command(self):
    # `ssh HOST CMD` already has PATH and the public variables, whichever the
    # account's shell; `. ~/.zshrc` there is zsh's syntax handed to bash.
    reading = re.compile(r"(?:\.|source)\s+~/\.(?:zsh|bash|profile)\w*\s*(?:>.*)?;")
    found = [
      f"{path.name}: {line.strip()}"
      for path in sorted((REPOSITORY / "scripts").iterdir())
      if path.is_file()
      for line in path.read_text(errors="replace").splitlines()
      if reading.search(line) and not line.lstrip().startswith(("#", "alias "))
    ]
    self.assertEqual(found, [])

  def test_newest_file_is_collected_before_distribution(self):
    for host, text, timestamp in [
      ("m132", "old", 100),
      ("m4128", "middle", 200),
      ("fedoraair", "newest", 300),
    ]:
      file = self.root / "homes" / host / ".agents/skills/version"
      file.write_text(text)
      os.utime(file, (timestamp, timestamp))
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    for host in ["m132", "m4128", "fedoraair"]:
      self.assertEqual(
        (self.root / "homes" / host / ".agents/skills/version").read_text(),
        "newest",
      )

  def test_fedora_can_be_the_caller_without_copying_to_itself(self):
    self.home = self.root / "homes/fedoraair"
    result = self.run_sync(extra_env={"FAKE_HOST": "fedoraair"})
    self.assertEqual(result.returncode, 0, result.stderr)
    copies = [c for c in self.commands() if c[0] == "rsync" and "--server" not in c]
    self.assertFalse(any("fedoraair:~/" in arg for c in copies for arg in c))
    for host in ["m132", "m4128", "fedoraair"]:
      for origin in ["m132", "m4128", "fedoraair"]:
        self.assertEqual(
          (
            self.root
            / "homes"
            / host
            / "Desktop/tutoriais_e_cursos/project"
            / (origin + ".txt")
          ).read_text(),
          origin,
        )

  def test_skip_pull_skips_git_updates_but_keeps_collection_auth_and_additional_push(
    self,
  ):
    (self.home / ".pi/agent/auth.json").write_text("synthetic caller auth")
    result = self.run_sync(
      "--additional-hosts",
      "extra",
      "--skip-pull",
      "--sync-auth",
      extra_env={"FAIL_COMMAND": "pullall"},
    )
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("Skipping Git updates (--skip-pull)", result.stdout)
    self.assertFalse(
      any(
        c[0] == "pullall" or (c[0] == "ssh" and "pullall" in c[-1])
        for c in self.commands()
      )
    )
    for host in ("m132", "m4128", "fedoraair", "extra"):
      home = self.root / "homes" / host
      for origin in ("m132", "m4128", "fedoraair"):
        self.assertEqual((home / ".pi/agent" / (origin + ".txt")).read_text(), origin)
      self.assertEqual(
        (home / ".pi/agent/auth.json").read_text(), "synthetic caller auth"
      )
    self.assertFalse((self.home / ".pi/agent/extra.txt").exists())

  def test_pullall_failure_warns_and_continues_copying(self):
    result = self.run_sync(extra_env={"FAIL_COMMAND": "pullall"})
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: pullall", result.stdout)
    self.assertTrue(any(c[0] == "rsync" for c in self.commands()))

  def test_failed_collection_does_not_distribute_partial_data(self):
    (self.home / ".pi/agent").mkdir(parents=True, exist_ok=True)
    (self.home / ".pi/agent/auth.json").write_text("synthetic-caller")
    result = self.run_sync("--sync-auth", extra_env={"FAIL_PULL": "fedoraair"})
    self.assertEqual(result.returncode, 1, result.stderr)
    copies = [
      c
      for c in self.commands()
      if c[0] == "rsync" and "--server" not in c and "tmux/lazy" not in c[-1]
    ]
    self.assertTrue(all(":~/" in c[-2] for c in copies))
    self.assertTrue(any(".agents/" in c[-2] for c in copies))
    self.assertIn("synchosts summary", result.stdout)
    self.assertIn("FAILED: pull fedoraair", result.stdout)
    self.assertIn("BLOCKED: data publication", result.stdout)

  # Synthetic token-shaped value, never a real credential.
  REAL_LINE = "CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-" + "Ab1" * 30 + "\n"
  PLACEHOLDER_LINE = "CLAUDE_CODE_OAUTH_TOKEN=sk-ant-proxymanaged-x\n"

  def sannux_env(self, host: str) -> Path:
    return (
      self.root
      / "homes"
      / host
      / "Desktop/tutoriais_e_cursos/sannux/templates/claude-code/.env"
    )

  def write_env(self, host: str, text: str, mtime: int) -> None:
    path = self.sannux_env(host)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (mtime, mtime))

  def test_peer_with_a_plaintext_token_keeps_its_sannux_files_and_the_rest_syncs(self):
    # The real token is in one host's .env, and that file is the newest.
    for host in ("m132", "m4128"):
      self.write_env(host, self.PLACEHOLDER_LINE, 1_000_000)
    self.write_env("fedoraair", self.REAL_LINE, 2_000_000)
    result = self.run_sync()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("Failed: sannux_token_guard on fedoraair (exit 1)", result.stderr)
    self.assertIn("claude-code/.env:1:", result.stderr)
    self.assertNotIn("Ab1Ab1", result.stdout + result.stderr)
    self.assertIn("BLOCKED: Sannux files from fedoraair", result.stdout)
    self.assertNotIn("BLOCKED: data publication", result.stdout)
    # The real token stays on that host only, and its file is left as it was.
    for host in ("m132", "m4128"):
      self.assertEqual(self.sannux_env(host).read_text(), self.PLACEHOLDER_LINE)
    self.assertEqual(self.sannux_env("fedoraair").read_text(), self.REAL_LINE)
    # Everything else from fedoraair still reaches the fleet.
    for host in ("m132", "m4128"):
      project = self.root / "homes" / host / "Desktop/tutoriais_e_cursos/project"
      self.assertEqual((project / "fedoraair.txt").read_text(), "fedoraair")
    # The override syncs everything on purpose.
    result = self.run_sync(extra_env={"SANNUX_TOKEN_GUARD": "allow"})
    self.assertIn("sannux_token_guard WARN", result.stderr)
    self.assertNotIn("BLOCKED: Sannux", result.stdout)
    self.assertEqual(self.sannux_env("m4128").read_text(), self.REAL_LINE)

  def test_local_plaintext_token_holds_back_only_sannux_publication(self):
    self.write_env("m132", self.REAL_LINE, 2_000_000)
    for host in ("m4128", "fedoraair"):
      self.write_env(host, self.PLACEHOLDER_LINE, 1_000_000)
    result = self.run_sync()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("Failed: sannux_token_guard (exit 1)", result.stderr)
    self.assertIn("BLOCKED: Sannux files to all peers", result.stdout)
    self.assertNotIn("BLOCKED: data publication", result.stdout)
    for host in ("m4128", "fedoraair"):
      self.assertEqual(self.sannux_env(host).read_text(), self.PLACEHOLDER_LINE)
      project = self.root / "homes" / host / "Desktop/tutoriais_e_cursos/project"
      self.assertEqual((project / "m132.txt").read_text(), "m132")

  def test_peer_that_cannot_run_the_guard_keeps_its_sannux_files(self):
    (self.root / "homes/m4128/dotfiles/scripts/sannux_token_guard").unlink()
    self.write_env("m4128", self.REAL_LINE, 2_000_000)
    result = self.run_sync()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("Failed: sannux_token_guard on m4128 (exit 127)", result.stderr)
    self.assertFalse(self.sannux_env("m132").exists())
    self.assertFalse(self.sannux_env("fedoraair").exists())
    self.assertEqual(
      (
        self.root / "homes/m132/Desktop/tutoriais_e_cursos/project/m4128.txt"
      ).read_text(),
      "m4128",
    )

  def test_peer_with_a_github_token_in_an_agent_home_keeps_agent_homes(self):
    # Synthetic token-shaped value, never a real credential.
    real = "gho_" + "Qw7E" * 9
    hosts = "sannux-data/agent-homes/pi/.config/gh/hosts.yml"
    path = self.root / "homes/m4128" / hosts
    path.parent.mkdir(parents=True)
    path.write_text(f"github.com:\n    oauth_token: {real}\n")
    result = self.run_sync()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("Failed: sannux_token_guard on m4128 (exit 1)", result.stderr)
    self.assertIn("pi/.config/gh/hosts.yml:2: GitHub token", result.stderr)
    self.assertNotIn(real, result.stdout + result.stderr)
    self.assertIn("BLOCKED: Sannux files from m4128", result.stdout)
    for host in ("m132", "fedoraair"):
      self.assertFalse((self.root / "homes" / host / hosts).exists())

  def test_clean_fleet_syncs_sannux_without_guard_failures(self):
    self.write_env("fedoraair", self.PLACEHOLDER_LINE, 2_000_000)
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
    self.assertNotIn("sannux_token_guard", result.stderr)
    self.assertEqual(self.sannux_env("m4128").read_text(), self.PLACEHOLDER_LINE)

  def test_failed_prerequisites_and_pushes_report_and_continue_independent_work(self):
    result = self.run_sync(
      extra_env={
        "FAIL_SAVE": "1",
        "FAIL_COMMAND": "pullall",
        "FAIL_PUSH": "m4128",
      }
    )
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("synchosts summary", result.stdout)
    for failure in ["tmux save", "pullall", "push m4128"]:
      self.assertIn("FAILED: " + failure, result.stdout)
    self.assertIn("BLOCKED: tmux publication", result.stdout)
    self.assertFalse(
      any(c[0] == "rsync" and "tmux/lazy" in c[-1] for c in self.commands())
    )
    self.assertTrue(
      (
        self.root / "homes/fedoraair/Desktop/tutoriais_e_cursos/project/m132.txt"
      ).exists()
    )

  def test_failed_export_does_not_publish_snapshot_but_keeps_data_sync(self):
    peer_state = self.root / "homes/fedoraair/.local/share/tmux/lazy/state.json"
    peer_state.write_text("previous peer snapshot\n")
    result = self.run_sync(extra_env={"FAIL_EXPORT": "1"})
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("BLOCKED: tmux publication", result.stdout)
    self.assertEqual(peer_state.read_text(), "previous peer snapshot\n")
    self.assertFalse(
      any(c[0] == "rsync" and "tmux/lazy" in c[-1] for c in self.commands())
    )
    self.assertTrue(
      (
        self.root / "homes/fedoraair/Desktop/tutoriais_e_cursos/project/m132.txt"
      ).exists()
    )

  def test_a_stopped_tmux_server_does_not_replace_a_peers_list(self):
    peer_state = self.root / "homes/fedoraair/.local/share/tmux/lazy/state.json"
    peer_state.write_text("the peer's own list\n")
    result = self.run_sync(extra_env={"FAIL_COMMAND": "tmux"})
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    self.assertNotIn("tmux publication", result.stdout)
    self.assertEqual(peer_state.read_text(), "the peer's own list\n")

  def test_failed_tmux_push_does_not_block_other_peers(self):
    peer = self.root / "homes/fedoraair/.local/share/tmux/lazy/state.json"
    peer.write_text("old peer snapshot")
    result = self.run_sync(extra_env={"FAIL_PUSH": "m4128"})
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: tmux push m4128", result.stdout)
    self.assertEqual(
      peer.read_text(),
      (self.home / ".local/share/tmux/lazy/state.json").read_text(),
    )

  def test_failed_staging_keeps_independent_data_sync(self):
    result = self.run_sync(extra_env={"TMPDIR": str(self.root / "missing")})
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: tmux staging directory", result.stdout)
    self.assertIn("BLOCKED: tmux publication", result.stdout)
    self.assertTrue(
      (
        self.root / "homes/fedoraair/Desktop/tutoriais_e_cursos/project/m132.txt"
      ).exists()
    )

  def test_failed_stage_cleanup_reports_failure_after_publication(self):
    result = self.run_sync(extra_env={"FAIL_TRASH": "1"})
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: tmux stage cleanup", result.stdout)
    self.assertTrue(
      any(c[0] == "rsync" and "tmux/lazy" in c[-1] for c in self.commands())
    )

  def test_help_and_invalid_arguments_have_no_operational_effects(self):
    self.assertEqual(self.run_sync("--help").returncode, 0)
    self.assertEqual(self.run_sync("--sync-auth", "--help").returncode, 0)
    self.assertEqual(self.run_sync("--skip-pull", "--help").returncode, 0)
    self.assertEqual(self.run_sync("--invalid").returncode, 2)
    self.assertEqual(self.commands(), [])

  def test_an_empty_additional_host_receives_the_collected_files(self):
    shutil.rmtree(self.root / "homes/extra")
    result = self.run_sync("--additional-hosts", "extra")
    self.assertEqual(result.returncode, 0, result.stderr)
    for origin in ["m132", "m4128", "fedoraair"]:
      source = (
        self.root / "homes/extra/Desktop/tutoriais_e_cursos/project" / (origin + ".txt")
      )
      self.assertEqual(source.read_text(), origin)
    self.assertTrue(
      (self.root / "homes/extra/.local/share/tmux/lazy/state.json").exists()
    )

  def write_post_sync_hook(self, body: str) -> Path:
    hook = self.home / ".config/synchosts/post-sync"
    hook.parent.mkdir(parents=True)
    hook.write_text(f"#!/bin/sh\n{body}\n")
    hook.chmod(0o755)
    return self.root / "hook-ran"

  def test_post_sync_hook_runs_last_on_the_caller_only_when_present(self):
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertNotIn("post-sync", result.stdout)
    marker = self.write_post_sync_hook(f'echo "$HOME" > "{self.root}/hook-ran"')
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(marker.read_text().strip(), str(self.home))
    self.assertIn("0 failed", result.stdout)
    # Outside the synced roots: peers never receive the caller's hook.
    self.assertFalse((self.root / "homes/m4128/.config/synchosts/post-sync").exists())

  def test_failed_post_sync_hook_is_reported_after_the_sync_completes(self):
    self.write_post_sync_hook("exit 7")
    result = self.run_sync()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: post-sync hook (exit 7)", result.stdout)
    self.assertTrue(
      (
        self.root / "homes/fedoraair/Desktop/tutoriais_e_cursos/project/m132.txt"
      ).exists()
    )

  @unittest.skipUnless(sys.platform == "darwin", "Helium settings sync on Macs only")
  def test_helium_settings_sync_once_and_a_failure_is_reported(self):
    command = self.script.with_name("helium-sync")
    command.write_text(f'#!/bin/sh\necho ran >> "{self.root}/helium-ran"\nexit 3\n')
    command.chmod(0o755)
    result = self.run_sync()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: helium settings (exit 3)", result.stdout)
    self.assertEqual((self.root / "helium-ran").read_text(), "ran\n")

  def test_only_disposable_stage_is_trashed(self):
    result = self.run_sync()
    self.assertEqual(result.returncode, 0, result.stderr)
    commands = self.commands()
    self.assertFalse(any(c[0] == "rm" for c in commands))
    self.assertFalse(any("--delete" in c for c in commands if c[0] == "rsync"))
    trashed = list((self.root / "trash").iterdir())
    self.assertEqual(len(trashed), 1)
    self.assertIn("-synchosts-tmux-lazy.", trashed[0].name)
    self.assertEqual(
      [p.name for p in (trashed[0] / "snapshot").iterdir()], ["state.json"]
    )


if __name__ == "__main__":
  unittest.main()
