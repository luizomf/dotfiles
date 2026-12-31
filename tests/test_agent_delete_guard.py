# Copyright (c) 2026 Otávio Miranda

import json
import os
import subprocess
import sys
import time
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


class ShellWordsTests(unittest.TestCase):
  """The same text, split into words as bash does and as zsh does."""

  def test_blocks_a_home_reached_through_a_value(self):
    for command, cwd in (
      ('X="build $HOME"; rm -rf $X', REPOSITORY),
      ("X='/tmp/a ~'; rm -rf $X", REPOSITORY),
      ('X="build $HOME"\nrm -rf $X', REPOSITORY),
      ('L="/tmp/a $HOME"; for d in $L; do rm -rf $d; done', REPOSITORY),
      ('L="/tmp/a $HOME"; for d in $L; do rm -rf "$d"; done', REPOSITORY),
      ('for d in /tmp/a ~; do rm -rf "$d"; done', REPOSITORY),
      ("A=(/tmp/a ~); rm -rf ${A[@]}", REPOSITORY),
      ('A=(/tmp/a ~); rm -rf "${A[@]}"', REPOSITORY),
      ('A=(\n  /tmp/a   # old\n  ~\n)\nrm -rf "${A[@]}"', REPOSITORY),
      ('A=(/tmp/a); A+=(~); rm -rf "${A[@]}"', REPOSITORY),
      ('declare -a A=(/tmp/a ~); for d in "${A[@]}"; do rm -rf "$d"; done', REPOSITORY),
      ("A=(~ /tmp/a); rm -rf $A", REPOSITORY),
      ("A=(/tmp/a ~); rm -rf ${A[1]}", REPOSITORY),
      ("A=(/tmp/a ~); rm -rf $A[2]", REPOSITORY),
      ('A=(/tmp/a ~); rm -rf ${A[@]+"${A[@]}"}', REPOSITORY),
      ('declare -A M=([a]=/tmp/a [b]=~); rm -rf "${M[b]}"', REPOSITORY),
      ('X=build; X+=" $HOME"; rm -rf $X', REPOSITORY),
      ('echo "/tmp/a $HOME" | { read X; rm -rf $X; }', REPOSITORY),
      ("echo '/tmp/a ~' | { read X; rm -rf $X; }", REPOSITORY),
      ('read X <<< "/tmp/a $HOME"; rm -rf $X', REPOSITORY),
      ('IFS=, read a b <<< "x,$HOME"; rm -rf "$b"', REPOSITORY),
      ('read -ra A <<< "x $HOME"; rm -rf "${A[@]}"', REPOSITORY),
      (
        'printf \'%s\\n\' /tmp/a "$HOME" | while read -r d; do rm -rf "$d"; done',
        REPOSITORY,
      ),
      (
        'while IFS= read -r d; do rm -rf "$d"; done <<EOF\n/tmp/a\n$HOME\nEOF',
        REPOSITORY,
      ),
      (
        "while read -r d; do rm -rf \"$d\"; done < <(printf '%s\\n' /tmp/a ~)",
        REPOSITORY,
      ),
      ("mapfile -t M < <(printf '%s\\n' /tmp/a ~); rm -rf \"${M[@]}\"", REPOSITORY),
      ('mapfile -t M <<< "$HOME"; rm -rf "${M[@]}"', REPOSITORY),
      ("n=HOME; rm -rf ${!n}", REPOSITORY),
      ("n=HOME; rm -rf ${(P)n}", REPOSITORY),
      ('declare -n r=HOME; rm -rf "$r"', REPOSITORY),
      ('X="a $HOME"; rm -rf ${=X}', REPOSITORY),
      ('set -- /tmp/a ~; rm -rf "$@"', REPOSITORY),
      ("set -- /tmp/a ~; rm -rf $*", REPOSITORY),
      ('set -- /tmp/a ~; rm -rf "$2"', REPOSITORY),
      ('set -- /tmp/a ~; shift; rm -rf "$1"', REPOSITORY),
      ('set -- /tmp/a ~; for d; do rm -rf "$d"; done', REPOSITORY),
      ('set -- /tmp/a ~; for d in "$@"; do rm -rf "$d"; done', REPOSITORY),
      ('IFS=,; X="build,$HOME"; rm -rf $X', REPOSITORY),
      ("IFS=$'\\n'; X=$'build\\n'\"$HOME\"; rm -rf $X", REPOSITORY),
      ('X="a,$HOME"; rm -rf ${X//,/ }', REPOSITORY),
      ('X="rm -rf $HOME"; eval "$X"', REPOSITORY),
      ('X="rm -rf $HOME"; eval $X', REPOSITORY),
      ("X='~'; eval \"rm -rf $X\"", REPOSITORY),
      ('X="rm -rf $HOME"; $X', REPOSITORY),
      ('X="rm -rf"; $X ~', REPOSITORY),
      ("F=-rf; rm $F ~", REPOSITORY),
      ('C=(rm -rf ~); "${C[@]}"', REPOSITORY),
      ('D=$HOME; bash -c "rm -rf $D"', REPOSITORY),
      ("D=$HOME bash -c 'rm -rf \"$D\"'", REPOSITORY),
      ("bash -c 'rm -rf \"$1\"' _ ~", REPOSITORY),
      ('bash -c "for d in a b; do rm -rf $d/*; done"', REPOSITORY),
      ("D=$HOME; bash <<EOF\nrm -rf $D\nEOF", REPOSITORY),
      ('echo "rm -rf $HOME" | bash', REPOSITORY),
      ("$SUDO rm -rf ~", REPOSITORY),
      ("G='*'; rm -rf $G", HOME),
      ('G="$HOME/*"; rm -rf $G', REPOSITORY),
      ('P="build/* $HOME/*"; rm -rf $P', REPOSITORY),
      ("echo ~ | xargs rm -rf", REPOSITORY),
      ('echo "build $HOME" | xargs rm -rf', REPOSITORY),
      ("printf '%s\\0' build ~ | xargs -0 rm -rf", REPOSITORY),
      ("printf '%s\\n' build ~ | xargs -I{} rm -rf {}", REPOSITORY),
      ("printf '%s\\n' build ~ | xargs -I{} sh -c 'rm -rf \"{}\"'", REPOSITORY),
      ("echo \"build,$HOME\" | tr ',' '\\n' | xargs rm -rf", REPOSITORY),
      ('xargs rm -rf <<< "$HOME"', REPOSITORY),
      ("find ~ | xargs rm -rf", REPOSITORY),
      ("ls -A | xargs rm -rf", HOME),
      ('for f in $(ls); do rm -rf "$f"; done', HOME),
      ('clean() { rm -rf "$1"; }; clean ~', REPOSITORY),
      ('clean() { rm -rf "$1"/*; }; clean "$UNSET_DIR"', REPOSITORY),
      ('clean() { rm -rf "$1"/*; }; clean', REPOSITORY),
      ('clean() { rm -rf "$@"; }\nclean build ~', REPOSITORY),
      (
        'clean() {\n  local dir="$1"\n  for d in $dir; do\n    rm -rf "$d"\n  done\n}\nclean "build $HOME"',  # noqa: E501
        REPOSITORY,
      ),
      ('function clean { rm -rf $1; }\nX="a $HOME"; clean "$X"', REPOSITORY),
      ("rm -rf ${NOPE:-build $HOME}", REPOSITORY),
      ("rm -rf $(echo build ~)", REPOSITORY),
      ('X=$(echo ~); rm -rf "$X"', REPOSITORY),
      ('f=$HOME/x; rm -rf "${f%/*}"', REPOSITORY),
      ('rm -rf "$(dirname "$HOME/x")"', REPOSITORY),
      ('[ -n "$HOME" ] && rm -rf "$HOME"', REPOSITORY),
      ('X=$HOME; [ -d "$X" ] && rm -rf "$X"', REPOSITORY),
      ('D=$HOME; out=$(rm -rf "$D" 2>&1)', REPOSITORY),
      ("cd /nope; rm -rf *", HOME),
      ("cd /nope && ls; rm -rf *", HOME),
      ("cd /nope || echo no\nrm -rf *", HOME),
      ("cd /; cd /nope; rm -rf *", REPOSITORY),
      ('(D="a $HOME"; rm -rf $D)', REPOSITORY),
      ("rm -rf $'/etc'", REPOSITORY),
      ('X="/Volumes/My Disk"; rm -rf "$X"', REPOSITORY),
      ('X="/Volumes/My Disk"; rm -rf $X', REPOSITORY),
      ('for i in 1 2 3; do for d in build ~; do rm -rf "$d"; done; done', REPOSITORY),
      ('while [ $# -gt 0 ]; do shift; done; set -- ~; rm -rf "$1"', REPOSITORY),
      ('X="a $HOME"; if true; then rm -rf $X; fi', REPOSITORY),
      ('X="$HOME /tmp/a"; find $X -delete', REPOSITORY),
      ('X="a $HOME"; trash $X', REPOSITORY),
      ('X="/tmp/a $HOME"; sudo rm -rf $X', REPOSITORY),
      ("printf -v X '%s %s' a \"$HOME\"; rm -rf $X", REPOSITORY),
      (
        'DIRS="$HOME /tmp/a"; for d in $DIRS; do [ -d "$d" ] && rm -rf "$d"; done',
        REPOSITORY,
      ),
      (
        'DIRS="$HOME /tmp/a"; for d in $DIRS; do if [ -d "$d" ]; then rm -rf "$d"; fi; done',  # noqa: E501
        REPOSITORY,
      ),
      ('BUILD_DIR=$HOME; rm -rf "$BUILD_DIR"/*', REPOSITORY),
      ('TARGETS=(dist "$HOME"); rm -rf -- "${TARGETS[@]}"', REPOSITORY),
      ('TARGETS=(dist "$HOME"); rm -rf -- "${TARGETS[@]:1}"', REPOSITORY),
      ('TARGETS=(dist "$HOME"); rm -rf "${TARGETS[-1]}"', REPOSITORY),
      (
        'TARGETS=(dist "$HOME"); for i in "${!TARGETS[@]}"; do rm -rf "${TARGETS[$i]}"; done',  # noqa: E501
        REPOSITORY,
      ),
      (
        'TARGETS=(dist "$HOME"); for ((i=0; i<2; i++)); do rm -rf "${TARGETS[i]}"; done',  # noqa: E501
        REPOSITORY,
      ),
      ('local -a T=(dist ~)\nrm -rf "${T[@]}"', REPOSITORY),
      ('readonly T="dist $HOME"; rm -rf $T', REPOSITORY),
      ("export T=\"dist $HOME\"; bash -c 'rm -rf $T'", REPOSITORY),
      (
        'export T="dist $HOME"; sh -c \'for d in $T; do rm -rf "$d"; done\'',
        REPOSITORY,
      ),
      ("T=\"dist $HOME\" sh -c 'rm -rf $T'", REPOSITORY),
      ("env T=\"dist $HOME\" bash -c 'rm -rf $T'", REPOSITORY),
      ('a=~; b=$a; c="x $b"; rm -rf $c', REPOSITORY),
      ('X="dist\n$HOME"; rm -rf $X', REPOSITORY),
      ('X="dist\t$HOME"; rm -rf $X', REPOSITORY),
      ("rm -rf ${X:=dist $HOME}", REPOSITORY),
      (': "${X:=dist $HOME}"; rm -rf $X', REPOSITORY),
      ('X="dist $HOME"; Y=$X; rm -rf "/tmp/a" $Y', REPOSITORY),
      ('X="dist $HOME/"; rm -rf $X*', REPOSITORY),
      ('X="dist /"; rm -rf $X*', REPOSITORY),
      ('X="$HOME "; rm -rf $X/*', REPOSITORY),
      ("set -- $HOME; for d in $1; do rm -rf $d; done", REPOSITORY),
      ('set -- "dist $HOME"; rm -rf $1', REPOSITORY),
      ('set -- "dist $HOME"; rm -rf $@', REPOSITORY),
      ('rmall() { for d in "$@"; do rm -rf "$d"; done; }; rmall dist ~', REPOSITORY),
      ('rmall() { for d; do rm -rf "$d"; done; }; rmall dist ~', REPOSITORY),
      (
        'rmall () {\n  while [ $# -gt 0 ]; do\n    rm -rf "$1"\n    shift\n  done\n}\nrmall dist ~',  # noqa: E501
        REPOSITORY,
      ),
      ('rmrf() { rm -rf "$@"; }; X="dist $HOME"; rmrf $X', REPOSITORY),
      (
        'rmrf() { command rm -rf -- "$1"; }; for d in dist ~; do rmrf "$d"; done',
        REPOSITORY,
      ),
      ('f() { echo hi; g "$1"; }; g() { rm -rf "$1"; }; f ~', REPOSITORY),
      ("{ echo dist; echo ~; } | xargs rm -rf", REPOSITORY),
      ('for d in dist ~; do echo "$d"; done | xargs rm -rf', REPOSITORY),
      ("echo dist ~ | xargs -n1 rm -rf", REPOSITORY),
      ("echo \"dist $HOME\" | tr ' ' '\\n' | xargs -I{} rm -rf \"{}\"", REPOSITORY),
      (
        "echo \"dist $HOME\" | tr ' ' '\\n' | while read -r d; do rm -rf \"$d\"; done",
        REPOSITORY,
      ),
      ("echo \"dist $HOME\" | tr ' ' '\\n' | sort -u | xargs rm -rf", REPOSITORY),
      ('echo "dist:$HOME" | { IFS=: read -r a b; rm -rf "$b"; }', REPOSITORY),
      ('echo "dist:$HOME" | (IFS=: read -r a b; rm -rf "$b")', REPOSITORY),
      ("cat <<EOF | xargs rm -rf\ndist\n$HOME\nEOF", REPOSITORY),
      ("xargs rm -rf <<EOF\ndist\n$HOME\nEOF", REPOSITORY),
      ("L=$(printf '%s\\n' dist ~); for d in $L; do rm -rf \"$d\"; done", REPOSITORY),
      ("L=`echo dist ~`; rm -rf $L", REPOSITORY),
      ('L="$(echo dist; echo ~)"; rm -rf $L', REPOSITORY),
      ('while read -r a b; do rm -rf "$b"; done <<< "x $HOME"', REPOSITORY),
      ('readarray -t M <<EOF\ndist\n$HOME\nEOF\nrm -rf "${M[@]}"', REPOSITORY),
      ('readarray M < <(echo ~); for d in "${M[@]}"; do rm -rf $d; done', REPOSITORY),
      ('ssh_cmd="rm -rf"; target=~; $ssh_cmd $target', REPOSITORY),
      ('CMD="rm -rf $HOME"; bash -c "$CMD"', REPOSITORY),
      ('CMD="rm -rf $HOME"; sudo sh -c "$CMD"', REPOSITORY),
      ('CMD="rm -rf $HOME"; echo "$CMD" | sh', REPOSITORY),
      ('CMD=(rm -rf); CMD+=("$HOME"); "${CMD[@]}"', REPOSITORY),
      ("CMD='rm -rf $HOME'; eval $CMD", REPOSITORY),
      ('eval "D=$HOME"; rm -rf "$D"', REPOSITORY),
      ('eval D=~; rm -rf "$D"/*', REPOSITORY),
      ('P="*"; rm -rf ./$P', HOME),
      ('P="* .*"; rm -rf $P', HOME),
      ("p=$HOME; rm -rf $p/{*,.*}", REPOSITORY),
      ("d=${HOME%/*}; rm -rf $d", REPOSITORY),
      ('d=$(cd ~ && pwd); rm -rf "$d"', REPOSITORY),
      ('d=$(realpath ~); rm -rf "$d"', REPOSITORY),
      ('D="$HOME/x"; rm -rf "$(dirname $D)"', REPOSITORY),
      ('D=$HOME/x; D=${D%/x}; rm -rf "$D"', REPOSITORY),
      ('D="$HOME/x y"; rm -rf ${D/x y/}', REPOSITORY),
      ('X="dist $HOME"; rm -rf ${X}', REPOSITORY),
      ('X="dist $HOME"; rm -rf "a"$X', REPOSITORY),
      ('X="dist $HOME"; rm -rf ${X#a}', REPOSITORY),
      ('X="dist $HOME"; ( rm -rf $X )', REPOSITORY),
      ('X="dist $HOME"; { rm -rf $X; }', REPOSITORY),
      ('X="dist $HOME"; rm -rf $X 2>/dev/null || true', REPOSITORY),
      ('X="dist $HOME"; rm -rf $X>/dev/null', REPOSITORY),
      ('X="dist $HOME"; y=$(rm -rf $X)', REPOSITORY),
      ('X="dist $HOME"; echo "$(rm -rf $X)"', REPOSITORY),
      ('X="dist $HOME"; time rm -rf $X & wait', REPOSITORY),
      ('X="dist $HOME"; trap "rm -rf $X" EXIT', REPOSITORY),
      ("X=\"dist $HOME\"; trap 'rm -rf $X' EXIT", REPOSITORY),
      ("trap 'rm -rf $X' EXIT; X=\"dist $HOME\"", REPOSITORY),
      ('clean() { rm -rf $X; }; X="dist $HOME"; clean', REPOSITORY),
      ('clean() { rm -rf $X; }; X="dist $HOME"; trap clean EXIT', REPOSITORY),
      ('X="dist $HOME"; case $1 in clean) rm -rf $X;; esac', REPOSITORY),
      ('if [ -n "$1" ]; then X=dist; else X=$HOME; fi; rm -rf "$X"', REPOSITORY),
      ('X="$HOME"; [ "$X" != / ] && rm -rf "$X"', REPOSITORY),
      ('X="$HOME"; [ -z "$X" ] && exit 1; rm -rf "$X"', REPOSITORY),
      ('X="$HOME"; : "${X:?}"; rm -rf "$X"', REPOSITORY),
      ("cd nope; find . -delete", HOME),
      ("pushd nope; rm -rf *", HOME),
      ("cd ~; cd nope; rm -rf ./*", REPOSITORY),
      ("cd ~\ncd nope\nrm -rf *", REPOSITORY),
      ("mkdir -p b; cd b; rm -rf *", HOME),
      ('X="dist $HOME"; rm -rf \\\n  $X', REPOSITORY),
      ('IFS=\':\'; P="dist:$HOME"; for d in $P; do rm -rf "$d"; done', REPOSITORY),
      ('IFS=:; set -- $(echo "dist:$HOME"); rm -rf "$2"', REPOSITORY),
      ('X="dist $HOME"; find $X -mindepth 1 -delete', REPOSITORY),
      ('X="dist $HOME"; npx rimraf $X', REPOSITORY),
      ('X="dist $HOME"; gio trash $X', REPOSITORY),
      (
        'M="$HOME"; mapfile -t A <<< "$M"; for x in "${A[@]}"; do rm -rf "$x"/*; done',
        REPOSITORY,
      ),
      (
        'f() { local X=$1; for d in "$*" ${X:-dist}; do rm -rf "$X"/*; done; }; f "${X%/*}"',  # noqa: E501
        REPOSITORY,
      ),
      ('f() { local X=$1; for d in a; do rm -rf "$X"/*; done; }; f ""', REPOSITORY),
      ('f() { local X=$1; rm -rf "$X"/*; }; f ""', REPOSITORY),
      ('f() { local X=$1; for d in "$*"; do rm -rf "$X"/*; done; }; f ""', REPOSITORY),
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", decide(command, cwd))

  def test_allows_values_that_stay_clear_of_a_home(self):
    for command, cwd in (
      ('X="build $HOME"; rm -rf "$X"', REPOSITORY),
      ('D="/Volumes/My Disk/tmp"; rm -rf "$D"', REPOSITORY),
      ('A=(dist build); rm -rf "${A[@]}"', REPOSITORY),
      ('A=(dist build); for d in "${A[@]}"; do rm -rf "$d"/*; done', REPOSITORY),
      ('A=("$HOME/.cache/a b" /tmp/x); rm -rf "${A[@]}"', REPOSITORY),
      ('clean() { rm -rf "${1:?}"/*; }; clean "$UNSET_DIR"', REPOSITORY),
      (
        'clean() { [ -n "$1" ] || return; rm -rf "$1"/*; }; clean "$UNSET_DIR"',
        REPOSITORY,
      ),
      (
        'clean() { [ -z "$1" ] && return 1; rm -rf "$1"/*; }; clean "$UNSET_DIR"',
        REPOSITORY,
      ),
      ("cd build && rm -rf *", HOME),
      ("cd build || exit 1; rm -rf *", HOME),
      ("cd build || { echo no; exit 1; }\nrm -rf *", HOME),
      ("set -e; cd build; rm -rf *", HOME),
      ("(cd build && ls); rm -rf build", HOME),
      ("if cd build; then rm -rf *; fi", HOME),
      ('for d in $(ls); do rm -rf "$d"; done', REPOSITORY),
      ("find . -name '*.log' | xargs rm -rf", REPOSITORY),
      ("git worktree list | awk '{print $1}' | xargs rm -rf", REPOSITORY),
      ('while read -r d; do rm -rf "$d"/*; done < list', REPOSITORY),
      ('cat list | while read -r d; do rm -rf "$d"; done', REPOSITORY),
      ("bash -c 'rm -rf \"$1\"/*' _ build", REPOSITORY),
      ("D=build bash -c 'rm -rf \"$D\"/*'", REPOSITORY),
      ("D=build; bash -c \"rm -rf '$D'/*\"", REPOSITORY),
      ('for d in ~/.cache/a ~/.cache/b; do rm -rf "$d"; done', REPOSITORY),
      ('echo "/"; while read -r d; do rm -rf "$d"; done < list', REPOSITORY),
      ("X='$HOME'; rm -rf \"$X\"", REPOSITORY),
      ('f=~/.cache/x/y; rm -rf "${f%/*}"', REPOSITORY),
      ('D=/tmp/x; out=$(rm -rf "$D"/* 2>&1)', REPOSITORY),
      ("find /tmp/x -type d -exec rm -rf {} ';'", REPOSITORY),
      ('A=($(ls -d build-*)); rm -rf "${A[@]}"', REPOSITORY),
      ('T=$(mktemp -d) && cd "$T" && ls; rm -rf "$T"', REPOSITORY),
      ("echo 'a|b' | grep '|' ; rm -rf build", REPOSITORY),
      ('D="my dir $HOME"; cd $D && rm -rf *', REPOSITORY),
      ("echo dist ~ | xargs -n 1 -I % rm -rf %", REPOSITORY),
      ("set -euo pipefail\ncd build\nrm -rf *", HOME),
      ("cd build && ls && rm -rf *", HOME),
      ('A=(); rm -rf "${A[@]}"', REPOSITORY),
      ('A=(); A+=(dist); rm -rf "${A[@]}"/*', REPOSITORY),
      ('A=(dist); [ ${#A[@]} -gt 0 ] && rm -rf "${A[@]}"', REPOSITORY),
      ('OPTS=(-r -f); rm "${OPTS[@]}" dist', REPOSITORY),
      ('for f in a b; do rm -rf "/tmp/x/$f"; done', REPOSITORY),
      ('for v in 1 2 3; do rm -rf "$HOME/.cache/v$v"; done', REPOSITORY),
      ('S=/tmp/scratch; for d in $S/a $S/b; do rm -rf "$d"/*; done', REPOSITORY),
      ('S=$HOME/x; bash -c "cd $S && rm -rf build"', REPOSITORY),
      ('rm -rf "$(cat path.txt)"', REPOSITORY),
      ('W=$(mktemp -d); trap "rm -rf $W" EXIT', REPOSITORY),
      ('W=$(mktemp -d) || exit 1; cd "$W"; rm -rf *', REPOSITORY),
      ("find ~/.cache/x -type d -name y -print0 | xargs -0 rm -rf", REPOSITORY),
      ("ls -d /tmp/x-* | xargs rm -rf", REPOSITORY),
      ("ls -t | tail -n +6 | xargs rm -rf", REPOSITORY),
      ('git ls-files -o | while read -r f; do rm -rf "$f"; done', REPOSITORY),
      ('clean() { rm -rf "$1"/*; }\nclean "$(mktemp -d)"', REPOSITORY),
      ('clean() { local d=${1:?}; rm -rf "$d"/*; }; clean "$X"', REPOSITORY),
      (
        'clean() { local d=$1; [ -n "$d" ] || return 1; rm -rf "$d"/*; }; clean "$X"',
        REPOSITORY,
      ),
      ("bash scripts/clean.sh ~", REPOSITORY),
      ('echo "$HOME" | bash scripts/x.sh; rm -rf build', REPOSITORY),
      ('echo "$HOME"; rm -rf build', REPOSITORY),
      ("printf '%s\\n' \"$HOME\" > f; xargs rm -rf < list", REPOSITORY),
      ('X=$HOME/.cache/z; [ -d "$X" ] && rm -rf "$X"', REPOSITORY),
      ('rm -rf "/tmp/a b"  /tmp/c', REPOSITORY),
      ("python3 -c \"print('$HOME')\"; rm -rf build", REPOSITORY),
      ('for h in a b; do ssh $h "rm -rf /tmp/x/$h"; done', REPOSITORY),
      ("(cd /tmp/x && rm -rf *)", REPOSITORY),
      ("cat > x.sh <<'EOF'\nX=\"a $HOME\"; rm -rf $X\nEOF\nchmod +x x.sh", REPOSITORY),
      ("git commit -m \"Refuse X='build ~'; rm -rf \\$X\"", REPOSITORY),
      ("rg 'rm -rf \\$X' . | head; grep -rn \"rm -rf $HOME\" docs", REPOSITORY),
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command, cwd), "")

  def test_blocks_what_real_shells_showed(self):
    # Found by comparing the guard with bash and zsh on random commands.
    for command in (
      'X+="$HOME $HOME/x"\n{ (rm -rf $X/*); }',
      '{ f() { local X=$1; rm -rf "$(echo "$X")"/*; }; f "${A[0]}"; }',
      '(f() { local X=$1; rm -rf "$*"; }; f "$HOME")',
      'y=$(f() { local X=$1; rm -rf "${X%/*}"; }; f "/tmp/a")',
      'f() { local X=$1; for d in "$*"; do rm -rf "$X"/*; done; }; f "${X%/*}"',
      '(Q=(rm -rf "$(dirname "$HOME/x")"); "${Q[@]}")',
      'while read -r d; do cd dist; rm -rf "$d"/..; done <<EOF\nx\n$X\nEOF',
      'while read -r d; do rm -rf "$d"/*; done <<< "$(git ls-files -o)"',
      '{ while read -r d; do rm -rf "$d"; done <<< $HOME; }',
      "while read -r d; do bash -c 'rm -rf $1' _ \"$d\"; done <<< $(echo dist ~)",
      'printf -v X "%s %s" ~ "$Y"; rm -rf "${X%/*}"',
      "IFS=:; bash -c 'rm -rf $1' _ ${NOPE:-dist $HOME}",
      'A=("/tmp/a" "$(echo "$X")"); rm -rf ${A[1]}/*',
      'A=("$X"); rm -rf "${A[@]}"/*',
      'X=dist; if [ -n "$X" ]; then read -r X <<< ""; rm -rf "$X"/*; fi',
      'X=dist; unset X; rm -rf "$X"/*',
      'cd nope && [ -z "$X" ] || rm -rf "$X"/*',
      "printf '%s\\n' \" $HOME \" | xargs -I{} rm -rf {}",
      'echo "$HOME" | { read -r X; eval "rm -rf \\"$(echo "$X")\\"/."; }',
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", decide(command))

  def test_blocks_what_the_review_found(self):
    for command in (
      # A `$(...)` prints nothing when what's in it fails.
      'D=$(cd build && pwd); rm -rf "$D"/*',
      'D=$(realpath ./build); rm -rf "$D"/*',
      'D=$(ls -d build* 2>/dev/null); rm -rf "$D"/*',
      'D=$([ -d build ] && echo build); rm -rf "$D"/*',
      'get() { if [ -d build ]; then echo build; fi; }; D=$(get); rm -rf "$D"/*',
      'log() { echo "$@" >&2; }\nD=$(log hi; git rev-parse HEAD)\nrm -rf "$D"/*',
      'D=$(echo no >&2; echo "$HOME"); rm -rf "$D"',
      'set -u; D=$(echo "$X"); rm -rf "$D"/*',
      "cd $(git rev-parse --show-toplevel) && rm -rf *",
      # Globs as broad as `*`.
      'rm -rf "$X"/*(N)',
      "rm -rf ~/*(DN)",
      "rm -rf ~/!(keep)",
      "rm -rf ~/^keep",
      "rm -rf $HOME*",
      'find ~ -maxdepth 1 -name ".*" -exec rm -rf {} \\;',
      "find ~ -maxdepth 1 -exec sh -c 'rm -rf \"$1\"' _ {} \\;",
      # Subshells and function bodies.
      "(rm -rf ~) 2>/dev/null",
      '(rm -rf "$HOME") 2>/dev/null || true',
      "x=$( (rm -rf ~) 2>&1 )",
      "( (cd ~ && rm -rf *) )",
      "time (rm -rf ~)",
      '(export HOME=$(mktemp -d); npm test); rm -rf "$HOME"',
      'T=$HOME; (T=/tmp/fake; ./x); rm -rf "$T"',
      '( [ -z "$X" ] && exit 1 ); rm -rf "$X"/*',
      '(set -u; echo "$Y"); rm -rf "$X"/*',
      'set -u; set +u; rm -rf "$X"/*',
      'clean() {\n  case "$1" in\n    all) rm -rf "$2" ;;\n  esac\n}\nclean all ~',
      'clean ()\n{\n  rm -rf "$1"/*\n}\nclean "$X"',
      'clean() ( cd "$1" && rm -rf * ); clean ~',
      'grep -r "main()" .; rm -rf "$1"/*',
      'case "$1" in\n  (a) echo hi ;;\n  (b) rm -rf ~ ;;\nesac',
      'case "$1" in (a) echo hi ;; (b) rm -rf ~ ;; esac',
      'case "$1" in\n  a) echo hi ;;\n  (*) rm -rf "$X"/* ;;\nesac',
      'case "$a;$b" in\n  (x) rm -rf ~ ;;\nesac',
      "case $x\nin\n  (a) rm -rf ~ ;;\nesac",
      'case "$1" in a) (rm -rf ~) ;; esac',
      "case $1 in\n  clean) (cd ~ && rm -rf *) ;;\nesac",
      "x=$(case $1 in a) rm -rf ~ ;; esac)",
      "echo case closed in; (rm -rf ~)",
      "case $x in esac; (rm -rf ~)",
      "f() { (rm -rf ~); }; f",
      "git log --grep function cleanup\nrm -rf ~",
      "echo checking if function cleanup\nrm -rf ~",
      "echo what to do f()\nrm -rf ~",
      "echo a b f()\nrm -rf ~",
      "popd; cd ~; popd; rm -rf *",
      "cd ~ && rm -rf !(Documents)",
      'set -u; rm -rf "${A[@]}"/*',
      'set -u; rm -rf "$@"/*',
      # Values.
      "bash -c 'rm -rf \"$0\"' ~",
      "rm -rf $X[1]/*",
      'D=$(cd $X; pwd); rm -rf "$D"',
      'X="build $HOME"; rm -rf $=X',
      'bash -s -- "$HOME" <<\'EOF\'\nrm -rf "$1"\nEOF',
      'cat <<EOF | xargs rm -rf\n"$HOME"\nEOF',
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", decide(command))
    for command in (
      '[ -n "${X:-}" ] && rm -rf "$X"/*',
      "rm -rf build/*(N) /tmp/x-*(N)",
      "(cd /tmp/x && rm -rf *) 2>/dev/null",
      '(X=$HOME; ls "$X"); X=build; rm -rf "$X"',
      'D=$(cd build && pwd); rm -rf "${D:?}"/*',
      'D=$(cd build && pwd) || exit; [ -n "$D" ] && rm -rf "$D"/*',
      'cd "$(git rev-parse --show-toplevel)" && rm -rf dist/*',
      'for d in $(ls -d build*); do rm -rf "$d"/*; done',
      "find . -name '.*.swp' -delete",
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command), "")

  def test_every_value_of_a_long_loop_gets_its_turn(self):
    lines = "\n".join(f"out/{n}" for n in range(250))
    for command in (
      f'while read -r d; do rm -rf "$d"; done <<EOF\n{lines}\n$HOME\nEOF',
      f"xargs -I{{}} rm -rf ~/x/{{}} <<'EOF'\n{lines}\n..\nEOF",
      "for a in {1..9} 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do echo $a; done\n" * 2
      + 'for d in build ..; do rm -rf "$HOME/x/$d"; done',
    ):
      with self.subTest(command=command[-60:]):
        self.assertIn("Blocked:", decide(command))

  def test_says_what_to_write_instead(self):
    self.assertIn("bash splits `$X`", decide('X="build $HOME"; rm -rf $X'))
    self.assertIn("`cd DIR && ...`", decide("cd nope; rm -rf *", HOME))

  def test_stays_fast(self):
    # The hook times out at 10 s, and then blocks nothing.
    loop = "for d in a b c d; do echo $d; done\n"
    for command in (
      f"cat > t <<'EOF'\n{loop * 20_000}EOF\nrm -rf build",
      f"{loop * 1000}rm -rf build",
      "rm -rf " + "$x " * 20_000,
      "for a in 1 2 3 4 5 6 7 8 9; do " * 8 + "rm -rf $a; " + "done; " * 8,
      "f() { g; g; }; g() { f; f; }; f; rm -rf build",
      "rm -rf " + "{a,b}" * 40,
    ):
      start = time.monotonic()
      self.assertEqual(decide(command), "", command[:80])
      self.assertLess(time.monotonic() - start, 5)
    # Nor may it run out of time in silence.
    value = "a" * 4000
    start = time.monotonic()
    slow = f"X={value}; rm -rf ${{X%*a*a*a*a*b}}"
    self.assertIn("couldn't read", decide(slow))
    self.assertLess(time.monotonic() - start, 9)


if __name__ == "__main__":
  unittest.main()
