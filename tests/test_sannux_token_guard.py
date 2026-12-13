# Copyright (c) 2026 Otávio Miranda
"""sannux_token_guard flags real Claude credentials in synced Sannux files."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
GUARD = REPOSITORY / "scripts" / "sannux_token_guard"
# Synthetic, token-shaped values: never a real credential.
REAL = "sk-ant-oat01-" + "A1b2C3d4E5f6G7h8" * 5
PLACEHOLDER = "sk-ant-proxymanaged-" + "x9" * 30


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

  def failing_tools(self, *tools: str) -> str:
    """PATH with awk/grep wrappers that fail on any file named breaker.txt
    and run the real tool otherwise."""
    fake = self.root / "fakebin"
    fake.mkdir(exist_ok=True)
    for tool in tools:
      real = shutil.which(tool)
      assert real
      (fake / tool).write_text(
        "#!/bin/sh\n"
        'for a in "$@"; do case "$a" in */breaker.txt) exit 2 ;; esac; done\n'
        f'exec {real} "$@"\n'
      )
      (fake / tool).chmod(0o755)
    return f"{fake}{os.pathsep}{os.environ['PATH']}"

  def test_awk_failure_on_a_readable_file_falls_back_and_names_no_other(self):
    # m4128 2026-12-13: a scan problem was blamed on an innocent file.
    (self.template / ".editorconfig").write_text("root = true\n")
    breaker = self.template / "breaker.txt"
    breaker.write_text(f"x\nTOKEN={REAL}\n# {PLACEHOLDER}\n")
    (self.template / "zz.env").write_text(f"CLAUDE_CODE_OAUTH_TOKEN={REAL}\n")
    result = self.guard(PATH=self.failing_tools("awk"))
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{breaker}:2: Claude token", result.stderr)
    self.assertNotIn(f"{breaker}:3:", result.stderr)
    self.assertIn(f"{self.template / 'zz.env'}:1: Claude token", result.stderr)
    self.assertNotIn("could not be scanned", result.stderr)
    self.assertNotIn(".editorconfig", result.stderr)
    self.assertNotIn(REAL, result.stderr + result.stdout)
    (self.template / "zz.env").unlink()
    breaker.write_text("nothing here\n")
    result = self.guard(PATH=self.failing_tools("awk"))
    self.assertEqual(result.returncode, 0, result.stderr)

  def test_file_no_tool_can_scan_is_named_and_fails_closed(self):
    (self.template / ".editorconfig").write_text("root = true\n")
    breaker = self.template / "breaker.txt"
    breaker.write_text("x\n")
    result = self.guard(PATH=self.failing_tools("awk", "grep"))
    self.assertEqual(result.returncode, 1)
    self.assertIn(f"{breaker}: could not be scanned", result.stderr)
    self.assertNotIn(".editorconfig", result.stderr)

  def test_no_separate_readability_probe(self):
    # A `[[ -r FILE ]]` while find still ran failed spuriously on macOS
    # (m4128, 2026-12-13); the scan itself decides what it can read.
    self.assertNotIn('-r "$file"', GUARD.read_text())

  @unittest.skipIf(os.geteuid() == 0, "root reads mode-000 folders")
  def test_unreadable_folder_fails(self):
    folder = self.template / "locked"
    folder.mkdir()
    folder.chmod(0)
    self.addCleanup(folder.chmod, 0o700)
    result = self.guard()
    self.assertEqual(result.returncode, 1)
    self.assertIn("could not list every file", result.stderr)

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
