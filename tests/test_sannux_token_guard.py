# Copyright (c) 2026 Otávio Miranda
"""sannux_token_guard flags real Claude and GitHub tokens in synced Sannux files."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
GUARD = REPOSITORY / "scripts" / "sannux_token_guard"
# Synthetic, token-shaped values: never a real credential.
REAL = "sk-ant-oat01-" + "A1b2C3d4E5f6G7h8" * 5
PLACEHOLDER = "sk-ant-proxymanaged-" + "x9" * 30
GH_REAL = "gho_" + "Zy9X" * 9
GH_PAT = "github_pat_" + "11AbC_dE2f" * 8
GH_PLACEHOLDER = "gho_proxymanagedSANNUXGHTOKEN00000000000"


class SannuxTokenGuardTests(unittest.TestCase):
  def setUp(self):
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name)
    self.projects = self.root / "projects"
    self.template = self.projects / "sannux/templates/claude-code"
    self.template.mkdir(parents=True)
    self.login = self.root / "sannux-data/agent-homes/claude-code/.claude"
    self.login.mkdir(parents=True)

  def guard(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(GUARD), *args],
      env={
        "PATH": os.environ["PATH"],
        "HOME": str(self.root),
        "PROJECTS_DIR": str(self.projects),
        **env,
      },
      capture_output=True,
      text=True,
      check=False,
    )

  def test_placeholders_short_examples_and_empty_login_pass(self):
    (self.template / ".env").write_text(
      f"# ANTHROPIC_API_KEY=sk-ant-...\n# e.g. sk-ant-oat01-xxxx\n"
      f"CLAUDE_CODE_OAUTH_TOKEN={PLACEHOLDER}\n"
    )
    (self.template / ".env.example").write_text("CLAUDE_CODE_OAUTH_TOKEN=\n")
    (self.login / ".credentials.json").write_text("")
    result = self.guard()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(result.stderr, "")

  def test_real_token_in_any_env_file_fails_without_printing_it(self):
    for name, line in (
      (".env", f"CLAUDE_CODE_OAUTH_TOKEN={REAL}"),
      (".env.bak", f"export CLAUDE_CODE_OAUTH_TOKEN='{REAL}'"),
      (".env.k2j3", f"OTHER=1 TOKEN={PLACEHOLDER} AND={REAL}"),
    ):
      with self.subTest(name=name):
        (self.template / name).write_text(f"A=1\n{line}\n")
        result = self.guard()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{self.template / name}:2:", result.stderr)
        self.assertNotIn(REAL, result.stderr + result.stdout)
        (self.template / name).unlink()

  def test_commented_out_real_token_fails(self):
    # A rotation or rollback leaves "#CLAUDE_CODE_OAUTH_TOKEN=<real>" behind.
    (self.template / ".env").write_text(f"#CLAUDE_CODE_OAUTH_TOKEN={REAL}\n")
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{self.template / '.env'}:1:", result.stderr)

  def test_any_file_under_sannux_or_the_agent_home_is_scanned(self):
    for path in (
      self.projects / "sannux/.env",
      self.template / "sub/.env",
      self.template / "env.bak",
      self.login / "projects/x/session.jsonl",
      self.login.parent / ".claude.json",
    ):
      with self.subTest(path=str(path.relative_to(self.root))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{{"token": "{REAL}"}}\n')
        result = self.guard()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{path}:1:", result.stderr)
        self.assertNotIn(REAL, result.stderr + result.stdout)
        path.unlink()

  def test_github_token_in_any_agent_home_or_run_copy_fails(self):
    homes = self.root / "sannux-data/agent-homes"
    for path, token in (
      (homes / "pi/.config/gh/hosts.yml", GH_REAL),
      (homes / "claude-code/.config/gh/hosts.yml", GH_REAL),
      (homes / "pi.ephemeral-runs/run.ABC/.config/gh/hosts.yml", GH_REAL),
      (homes / "agy/notes.md", GH_PAT),
      (self.template / ".env", GH_PAT),
    ):
      with self.subTest(path=str(path.relative_to(self.root))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"github.com:\n    oauth_token: {token}\n")
        result = self.guard()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{path}:2: GitHub token", result.stderr)
        self.assertNotIn(token, result.stderr + result.stdout)
        path.unlink()

  def test_github_placeholder_and_short_examples_pass(self):
    hosts = self.root / "sannux-data/agent-homes/pi/.config/gh/hosts.yml"
    hosts.parent.mkdir(parents=True)
    hosts.write_text(
      f"github.com:\n    oauth_token: {GH_PLACEHOLDER}\n"
      "# e.g. ghp_xxxxxxxx or github_pat_11ABC\n"
    )
    result = self.guard()
    self.assertEqual(result.returncode, 0, result.stderr)
    # A real token beside or glued onto a placeholder still counts.
    for line in (f"{GH_PLACEHOLDER} {GH_REAL}", f"{GH_PLACEHOLDER}_{GH_REAL}"):
      with self.subTest(line=line[:44]):
        hosts.write_text(f"{line}\n")
        result = self.guard()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{hosts}:1: GitHub token", result.stderr)

  def test_claude_token_glued_onto_a_placeholder_fails(self):
    (self.template / ".env").write_text(f"T=sk-ant-proxymanagedX-{REAL}\n")
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{self.template / '.env'}:1: Claude token", result.stderr)

  def test_git_objects_are_not_scanned(self):
    git = self.projects / "sannux/.git"
    git.mkdir()
    (git / "ORIG").write_text(f"{REAL}\n")
    result = self.guard()
    self.assertEqual(result.returncode, 0, result.stderr)

  @unittest.skipIf(os.geteuid() == 0, "root reads mode-000 files")
  def test_unreadable_file_fails_and_does_not_hide_later_ones(self):
    # macOS awk stops at the first unreadable file; a token after it must
    # still count, and the unreadable one is a finding of its own.
    blocked = self.template / ".env.a"
    blocked.write_text("A=1\n")
    blocked.chmod(0)
    self.addCleanup(blocked.chmod, 0o600)
    (self.template / ".env.z").write_text(f"CLAUDE_CODE_OAUTH_TOKEN={REAL}\n")
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{blocked}: could not be scanned", result.stderr)
    self.assertIn(f"{self.template / '.env.z'}:1:", result.stderr)
    (self.template / ".env.z").unlink()
    result = self.guard()
    self.assertEqual(result.returncode, 1, "an unreadable file alone fails")

  def test_token_after_a_nul_byte_on_the_same_line_fails(self):
    # BSD awk stopped the line at the NUL, so this passed on macOS.
    (self.template / ".env").write_bytes(
      b"A=1\0CLAUDE_CODE_OAUTH_TOKEN=" + REAL.encode() + b"\n"
    )
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{self.template / '.env'}:1: Claude token", result.stderr)

  def test_huge_line_and_binary_bytes_are_scanned(self):
    (self.template / "blob.bin").write_bytes(
      bytes(b for b in range(256) if b != ord("\n")) * 4000
      + b" "
      + REAL.encode()
      + b"\n"
    )
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{self.template / 'blob.bin'}:1:", result.stderr)

  def test_fifo_and_symlink_are_skipped_without_blocking(self):
    os.mkfifo(self.template / "pipe")
    (self.template / "link").symlink_to("/nonexistent")
    result = subprocess.run(  # noqa: S603
      [str(GUARD)],
      env={
        "PATH": os.environ["PATH"],
        "HOME": str(self.root),
        "PROJECTS_DIR": str(self.projects),
      },
      capture_output=True,
      text=True,
      check=False,
      timeout=20,
    )
    self.assertEqual(result.returncode, 0, result.stderr)

  def test_file_that_vanished_since_the_listing_is_skipped(self):
    # A live agent home loses files mid-scan; gone is not unscannable.
    loader = importlib.machinery.SourceFileLoader("guard", str(GUARD))
    spec = importlib.util.spec_from_loader("guard", loader)
    assert spec
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    findings: list[str] = []
    module.scan_file(self.template / "gone.env", findings)
    self.assertEqual(findings, [])

  @unittest.skipIf(os.geteuid() == 0, "root reads mode-000 folders")
  def test_unreadable_folder_fails(self):
    folder = self.template / "locked"
    folder.mkdir()
    folder.chmod(0)
    self.addCleanup(folder.chmod, 0o700)
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{folder}: could not list it", result.stderr)

  @unittest.skipIf(os.geteuid() == 0, "root searches mode-000 folders")
  def test_unsearchable_projects_dir_fails_instead_of_skipping(self):
    self.projects.chmod(0)
    self.addCleanup(self.projects.chmod, 0o700)
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{self.projects / 'sannux'}: could not check it", result.stderr)

  def test_non_empty_login_file_fails(self):
    (self.login / ".credentials.json").write_text('{"claudeAiOauth": {}}')
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn(".credentials.json", result.stderr)
    self.assertNotIn("claudeAiOauth", result.stderr)

  def test_warn_and_rollback_override_report_but_pass(self):
    (self.template / ".env").write_text(f"CLAUDE_CODE_OAUTH_TOKEN={REAL}\n")
    for args, env in (
      (("--warn",), {}),
      ((), {"SANNUX_TOKEN_GUARD": "allow"}),
    ):
      with self.subTest(args=args, env=env):
        result = self.guard(*args, **env)
        self.assertEqual(result.returncode, 0)
        self.assertIn("WARN", result.stderr)

  def test_missing_templates_pass_and_bad_usage_fails(self):
    result = self.guard()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(self.guard("--bogus").returncode, 2)


if __name__ == "__main__":
  unittest.main()
