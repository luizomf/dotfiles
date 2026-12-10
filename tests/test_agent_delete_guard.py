# Copyright (c) 2026 Otávio Miranda

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
GUARD = REPOSITORY / "scripts/agent_delete_guard"
HOME = Path.home()


def decide(command: str, cwd: Path = REPOSITORY) -> str:
  """Return the deny reason, or "" when the hook lets the command run."""
  env = {key: value for key, value in os.environ.items() if key != "UNSET_DIR"}
  # Safe: runs the guard itself, which only reads the command.
  result = subprocess.run(  # noqa: S603
    [sys.executable, str(GUARD)],
    input=json.dumps({"tool_input": {"command": command}, "cwd": str(cwd)}),
    env=env,
    capture_output=True,
    text=True,
    check=True,
  )
  if not result.stdout.strip():
    return ""
  output = json.loads(result.stdout)["hookSpecificOutput"]
  assert output["permissionDecision"] == "deny"
  return output["permissionDecisionReason"]


class DeleteGuardTests(unittest.TestCase):
  def test_blocks_deletes_that_reach_root_or_home(self):
    for command, cwd in (
      ('rm -rf "$UNSET_DIR"/*', REPOSITORY),
      ("rm -rf ~", REPOSITORY),
      ("rm -fr $HOME/*", REPOSITORY),
      ("rm -rf *", HOME),
      ('cd "$UNSET_DIR" && rm -rf *', REPOSITORY),
      ("sudo rm -rf /usr", REPOSITORY),
      ("rtk rm -r -- /", REPOSITORY),
      ("(rm -rf /)", REPOSITORY),
      ("echo hi\nrm -rf /", REPOSITORY),
      ("trash ~/*", REPOSITORY),
      ("find ~ -delete", REPOSITORY),
      ("rm -rf `pwd`", HOME),
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", decide(command, cwd))

  def test_teaches_the_guarded_form(self):
    reason = decide('rm -rf "$UNSET_DIR"/*')
    self.assertIn("${VAR:?}", reason)
    self.assertIn("trash", reason)

  def test_allows_ordinary_scoped_deletes(self):
    for command in (
      "rm -rf node_modules",
      "rm -rf .scratch/*",
      "rm -rf $(pwd)/build",
      'rm -rf "${UNSET_DIR:?}"/*',
      'rm -rf "$(mktemp -d)"',
      'DIR=build; rm -rf "$DIR"/*',
      'export DIR=build && rm -rf "$DIR"/*',
      "rm -rf /tmp/some-run",
      "rm -rf ~/.cache/thing",
      "git rm -r docs/old",
      "find . -name '*.pyc' -delete",
      "rm file.txt",
      'cat > run.sh <<EOF\nrm -rf "$D"/*\nEOF',
      "echo 'rm -rf /' > notes.txt",
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command), "")

  def test_ignores_payloads_without_a_command(self):
    # Safe: runs the guard itself, which only reads the payload.
    result = subprocess.run(  # noqa: S603
      [sys.executable, str(GUARD)],
      input='{"tool_input": {"file_path": "x"}}',
      capture_output=True,
      text=True,
      check=True,
    )
    self.assertEqual(result.stdout, "")


if __name__ == "__main__":
  unittest.main()
