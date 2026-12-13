# Copyright (c) 2026 Otávio Miranda
"""sannux_token_guard flags real Claude credentials in synced Sannux files."""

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

  def test_placeholders_comments_and_empty_login_pass(self):
    (self.template / ".env").write_text(
      f"# ANTHROPIC_API_KEY=sk-ant-...\n#CLAUDE_CODE_OAUTH_TOKEN={REAL}\n"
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
