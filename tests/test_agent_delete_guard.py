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
      ("rm -rf ~ # don't", REPOSITORY),
      ('# TODO: user\'s dir\nrm -rf "$UNSET_DIR"/*', REPOSITORY),
      ("(cd x && rm -rf /)", REPOSITORY),
      ("(echo a; rm -rf ~)", REPOSITORY),
      ("rm -rf ~>/dev/null", REPOSITORY),
      ('tr a-z A-Z <<< "hello"\nrm -rf ~', REPOSITORY),
      ("echo $((1 << n))\nrm -rf ~", REPOSITORY),
      ("cat <<'END-OF-FILE' > x\nbody\nEND-OF-FILE\nrm -rf ~", REPOSITORY),
      ("if [ -d x ]; then rm -rf ~; fi", REPOSITORY),
      ('for d in a b; do rm -rf "$UNSET_DIR"/*; done', REPOSITORY),
      ("rtk proxy rm -rf /", REPOSITORY),
      ("sudo -u root rm -rf /usr", REPOSITORY),
      ("timeout 5 rm -rf ~", REPOSITORY),
      ('rm -rf "$UNSET_DIR/$UNSET_DIR"/*', REPOSITORY),
      ("rm -rf //", REPOSITORY),
      ("bash -lc 'rm -rf ~'", REPOSITORY),
      ("find ~ -exec rm -rf {} +", REPOSITORY),
      ("rm -rf ~/*/*", REPOSITORY),
      ("rm --rec ~", REPOSITORY),
      ("rm -rf /etc/*", REPOSITORY),
      ("rm -rf /Volumes/NAS/*", REPOSITORY),
      ('rm -rf "${UNSET_DIR:-$UNSET_DIR}"/*', REPOSITORY),
      ("rm -rf $1/*", REPOSITORY),
      ('x=$(rm -rf "$UNSET_DIR"/*)', REPOSITORY),
      ("find ~ -type f -delete", REPOSITORY),
      ("builtin cd ~ && rm -rf *", REPOSITORY),
      ("rm -rf ~/.[!.]* ~/*", REPOSITORY),
      ("rm -rf ~/D*", REPOSITORY),
      ('rm -rf "${UNSET_DIR%/}"/*', REPOSITORY),
      ('rm -rf "${HOME%/}"', REPOSITORY),
      ('set -u; DIR=; rm -rf "$DIR"/*', REPOSITORY),
      ('[ -n "$UNSET_DIR" ] || rm -rf "$UNSET_DIR"/*', REPOSITORY),
      ('[ -n "$UNSET_DIR" ] && echo set; rm -rf "$UNSET_DIR"/*', REPOSITORY),
      ("bash <<'EOF'\nrm -rf ~\nEOF", REPOSITORY),
      ("sudo bash -c 'rm -rf ~'", REPOSITORY),
      ("bash -e -c 'rm -rf ~'", REPOSITORY),
      ("eval 'rm -rf ~'", REPOSITORY),
      ("zsh <<< 'rm -rf ~'", REPOSITORY),
      ("trap 'rm -rf ~' EXIT", REPOSITORY),
      ("( cd build && ls ) ; rm -rf *", HOME),
      ("pushd build && ls && popd; rm -rf *", HOME),
      ("(( x << 2 ))\nrm -rf ~", REPOSITORY),
      ("let x=1<<2\nrm -rf ~", REPOSITORY),
      ("rm -rf /{usr,etc}", REPOSITORY),
      ("find ~ -name '*' -delete", REPOSITORY),
      ("find ~ ! -name keep -delete", REPOSITORY),
      ("grm -rf ~", REPOSITORY),
      ("sudo VAR=1 rm -rf /usr", REPOSITORY),
      ("watch -n1 rm -rf ~", REPOSITORY),
      ("foo () { rm -rf ~; }; foo", REPOSITORY),
      ("function foo { rm -rf ~; }", REPOSITORY),
      ("case $x in (a) rm -rf ~ ;; esac", REPOSITORY),
      ("coproc rm -rf ~", REPOSITORY),
      ('[ "$UNSET_DIR" != "/" ] && rm -rf "$UNSET_DIR"/*', REPOSITORY),
      ('[ "$A" = "$B" ] && rm -rf "$A"/*', REPOSITORY),
      ("rm -rf 2>/dev/null ~", REPOSITORY),
      ("2>/dev/null rm -rf ~", REPOSITORY),
      ("trap -- 'rm -rf ~' EXIT", REPOSITORY),
      ("sudo --user root rm -rf ~", REPOSITORY),
      ("flock /tmp/l rm -rf ~", REPOSITORY),
      ("npx rimraf ~", REPOSITORY),
      (
        'if [ -z "$A" ] && [ -z "$B" ]; then exit 1; fi\nrm -rf "$A"/*',
        REPOSITORY,
      ),
      ('if [ -z "$A" -a -z "$B" ]; then exit 1; fi; rm -rf "$A"/*', REPOSITORY),
      ('[ -z "$A" ] && [ -z "$B" ] && { echo no; exit 1; }\nrm -rf "$B"/*', REPOSITORY),
      ('[ -d "$PREFIX/bin" ] && rm -rf "$PREFIX"/*', REPOSITORY),
      ('[ -e "$UNSET_DIR/" ] && rm -rf "$UNSET_DIR"/*', REPOSITORY),
      ('[ "$A$B" ] && rm -rf "$A"/*', REPOSITORY),
      ('rm -rf "" ~', REPOSITORY),
      (
        (
          'if [ -z "$A" ]; then\n  if [ -n "$CI" ]; then\n    echo "A required (CI)"\n'
          '    exit 1\n  fi\nfi\nrm -rf "$A"/*'
        ),
        REPOSITORY,
      ),
      ('check() { [ -z "$A" ] && exit 1; }; rm -rf "$A"/*', REPOSITORY),
      ('[ -n "$A" ] || [ -n "$B" ] && rm -rf "$B"/*', REPOSITORY),
      (">/dev/null 2>&1 rm -rf ~", REPOSITORY),
      ('[ -z "$A" ] && { ( echo no; exit 1 ); }; rm -rf "$A"/*', REPOSITORY),
      ('[ -z "$A" ] && { echo no | exit 1; }; rm -rf "$A"/*', REPOSITORY),
      ('if ! [ -z "$A" ]; then exit 1; fi; rm -rf "$A"/*', REPOSITORY),
      ('[ -z "$A" ] && return 1; rm -rf "$A"/*', REPOSITORY),
      ('[ -n "$A" -o -n "$B" ] && rm -rf "$A"/*', REPOSITORY),
      ('[ "$MODE" = clean -a "$DIR" != / ] && rm -rf "$DIR"/*', REPOSITORY),
      ("DIR=build; bash -c 'rm -rf \"$DIR\"/*'", REPOSITORY),
      (
        '[ -z "$UNSET_DIR" ] && { [ -f x ] && exit 1; }; rm -rf "$UNSET_DIR"/*',
        REPOSITORY,
      ),
      (
        'if [ -z "$UNSET_DIR" ]; then [ -f x ] && exit 1; fi; rm -rf "$UNSET_DIR"/*',
        REPOSITORY,
      ),
      (
        (
          'if [ -z "$UNSET_DIR" ]; then\n  if [ -f x ]; then exit 1; fi\nfi\n'
          'rm -rf "$UNSET_DIR"/*'
        ),
        REPOSITORY,
      ),
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", decide(command, cwd))

  def test_unreadable_deletes_are_blocked(self):
    self.assertIn("couldn't read", decide("rm -rf 'unterminated"))
    self.assertEqual(decide("echo 'unterminated"), "")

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
      'cd "${UNSET_DIR:?}" && rm -rf *',
      'cd "$(mktemp -d)" && rm -rf *',
      'for d in dist build; do\n  rm -rf "$d"/*\ndone',
      "find ~ -name .DS_Store -delete",
      "rm -rf build # clean /",
      "(cd ~ && ls); rm -rf build/*",
      "result=$( cd / && ls ); rm -rf build/*",
      'A=1 B=build; rm -rf "$B"/*',
      'rm -rf "${UNSET_DIR:=build}"/*',
      ': "${UNSET_DIR:?}"; rm -rf "$UNSET_DIR"/*',
      '[ -n "$UNSET_DIR" ] && rm -rf "$UNSET_DIR"/*',
      'set -u; rm -rf "$UNSET_DIR"/*',
      "rm -rf /tmp/x-*",
      'cat > run.sh <<\\EOF\nrm -rf "$D"/*\nEOF',
      "git commit -m \"$(cat <<'EOF'\nIt's done; rm -rf ~ is bad\nEOF\n)\"",
      "echo rm -rf ~",
      'tmp=$(mktemp -d); rm -rf "$tmp"/*',
      'ROOT=$(git rev-parse --show-toplevel); rm -rf "$ROOT"/*.log',
      "rm -rf ~/*.tmp",
      "rtk grep -rn trash ~",
      "sudo grep rm -r /etc",
      "mv trash /tmp",
      "ls trash ~",
      "cp -r cmd/rm -r /tmp",
      "ssh host rm -rf /tmp",
      "docker exec c rm -rf /",
      'while IFS= read -r d; do rm -rf "$d"/*; done < list',
      ': "${UNSET_DIR:=build}"; rm -rf "$UNSET_DIR"/*',
      '[ -z "$UNSET_DIR" ] && exit 1; rm -rf "$UNSET_DIR"/*',
      '[[ $UNSET_DIR ]] && rm -rf "$UNSET_DIR"/*',
      'if [ -n "$UNSET_DIR" ]; then\n  rm -rf "$UNSET_DIR"/*\nfi',
      "( cd / && ls ) ; rm -rf build",
      "pushd / && ls && popd && rm -rf *",
      "find /tmp -maxdepth 1 -type f -delete",
      "find /tmp -cmin +60 -delete",
      "find . -type l -delete",
      "rm -rf */node_modules",
      'clean() { rm -rf "$1"/*; }; clean build',
      'readonly DIR=build; rm -rf "$DIR"/*',
      "echo $'it\\'s'; rm -rf build",
      "cat <<'EOF 2'\nrm -rf /\nEOF 2",
      (
        'if [ -z "$UNSET_DIR" ]; then\n  echo "DIR required" >&2\n  exit 1\nfi\n'
        'rm -rf "$UNSET_DIR"/*'
      ),
      (
        '[ -z "$UNSET_DIR" ] && { echo "DIR required" >&2; exit 1; }\n'
        'rm -rf "$UNSET_DIR"/*'
      ),
      '[ -n "$UNSET_DIR" ] || { echo "no DIR"; exit 1; }\nrm -rf "$UNSET_DIR"/*',
      "tmp=$(mktemp -d); trap 'rm -rf \"$tmp\"/*' EXIT",
      "export DIR=build; bash -c 'rm -rf \"$DIR\"/*'",
      "rm -rf ./~",
      '[ "$UNSET_DIR" != "" ] && rm -rf "$UNSET_DIR"/*',
      "rm -rf build 2>&1 | tee log",
      "rm -rf build &>/dev/null",
      '[ -d "${UNSET_DIR}" ] && rm -rf "${UNSET_DIR}"/*',
      'if [ "$UNSET_DIR" != "" ]; then rm -rf "$UNSET_DIR"/*; fi',
      'select d in a b; do rm -rf "$d"/*; break; done',
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command), "")

  def test_ignores_payloads_without_a_command(self):
    # Safe: runs the guard itself, which only reads the payload.
    result = subprocess.run(  # noqa: S603
      [sys.executable, str(GUARD)],
      input='{"tool_input": "rm -rf /"}',
      capture_output=True,
      text=True,
      check=True,
    )
    self.assertEqual(result.stdout, "")


if __name__ == "__main__":
  unittest.main()
