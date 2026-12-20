# Copyright (c) 2026 Otávio Miranda
"""Inline Python must not import from the caller's directory.

`python3 -c`, `python3 -m` and Python read from stdin put the working directory
first on sys.path, so they run with `-I` (before `-c`/`-m`/`-`). An interpreter
named by a variable (`"$PY"`, `$python_bin`, `"${PYTHON:-python3}"`) counts.

`uv run` also reads a project, environment and configuration from the working
directory, so it runs as `cd / && uv run ...`, or with `--project`/`--directory`
before its command. That value is an absolute path, `~`, or a variable whose
default and last assignment in the file are not relative: a relative word (`.`,
`p`), a positional parameter (`"$1"`, `"$@"`), `$PWD` or `$(pwd)` is flagged,
and so is a command substitution written as the value itself (assign it to a
variable first). Its command is `python -I ...`; uv's own `-m`/`--module`, `-`
(stdin) or any other command is flagged.

A line that needs the working directory on purpose ends with a comment
`# python-cwd-ok: <reason>`.

Shell is matched word by word, not parsed, and single-quoted text is checked
again as a command of its own (`alias`, `sh -c`, `ssh`, tmux `run-shell`): text
that only mentions an interpreter can be flagged; rewrite it or add the pragma.
Files with a Python shebang and `.py` files are not scanned: they start
interpreters from argument lists (`sys.executable` with a script path, bq's
`-I -c` version probe), which review covers.

The pre-commit hook runs this against the working tree, which matches the
commit: `scripts/check_staged` runs first and refuses a staged file with
unstaged edits, and `git commit <paths>` commits those paths' working-tree
content. A manual `run_tests --staged` skips that check.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKIPPED_SUFFIXES = {".py", ".pyi", ".md", ".lua", ".json", ".lock", ".toml"}
PRUNED_DIRECTORIES = {".git", ".venv", ".scratch", "node_modules", "__pycache__"}

PRAGMA = re.compile(r"#\s*python-cwd-ok:\s*\S")
TOKEN = re.compile(
  r"(?P<op>[0-9]*>>?(?:&[0-9-])?|&>>?|<<<|<<-?|<|\|\||\||&&|&|;;?|\(|\)|`)"
  r"|(?P<word>(?:[^\s;&|()<>`'\\]|\\.|'[^']*(?:'|$))+)"
)
REDIRECTION = re.compile(r"[0-9]*>|&>|<")
COMMAND_END = {"|", "||", "&&", "&", ";", ";;", "(", ")", "`"}
VARIABLE = re.compile(
  r"\$(?:\{(?P<braced>[A-Za-z_]\w*)(?::?[-=+?](?P<default>(?:[^{}]|\{[^{}]*\})*))?\}"
  r"|(?P<plain>[A-Za-z_]\w*))"
)
PYTHON_WORD = re.compile(r"(?:\S*/)?python(?:3(?:\.\d+)?)?")
PYTHON_NAME = re.compile(r"(?i)python|(?:^|_)py\d*(?:_|$)")
UV_WORD = re.compile(r"(?:\S*/)?uv")
UV_NAME = re.compile(r"(?i)(?:^|_)uv(?:_|$)")
SINGLE_QUOTED = re.compile(r"'([^']*)(?:'|$)")
SAFE_CD = re.compile(r"(?:^|[\s;&|(])cd[ \t]+/[ \t]*&&[ \t]*(?:exec[ \t]+)?$")
ASSIGNMENT = re.compile(
  r"(?:^|[\s;&|(])(?:(?:export|readonly|local|declare(?:[ \t]+-\w+)*)[ \t]+)?"
  r"(?P<name>[A-Za-z_]\w*)=(?P<value>\S*)"
)

PYTHON_VALUE_OPTIONS = {"--check-hash-based-pycs"}
UV_VALUE_OPTIONS = {
  "--extra",
  "--no-extra",
  "--group",
  "--no-group",
  "--only-group",
  "--no-editable-package",
  "--env-file",
  "-w",
  "--with",
  "--with-editable",
  "--with-requirements",
  "--package",
  "--python-platform",
  "--index",
  "--default-index",
  "-i",
  "--index-url",
  "--extra-index-url",
  "-f",
  "--find-links",
  "--index-strategy",
  "--keyring-provider",
  "-P",
  "--upgrade-package",
  "--upgrade-group",
  "--resolution",
  "--prerelease",
  "--prerelease-package",
  "--fork-strategy",
  "--exclude-newer",
  "--exclude-newer-package",
  "--no-sources-package",
  "--reinstall-package",
  "--link-mode",
  "-C",
  "--config-setting",
  "--config-settings-package",
  "--no-build-isolation-package",
  "--no-build-package",
  "--no-binary-package",
  "--cache-dir",
  "--refresh-package",
  "-p",
  "--python",
  "--color",
  "--tls-ca-store",
  "--allow-insecure-host",
  "--directory",
  "--project",
  "--config-file",
}


def logical_lines(text: str) -> list[tuple[int, str]]:
  """Join backslash-continued lines, keeping each command's first line number."""
  lines: list[tuple[int, str]] = []
  start = 0
  parts: list[str] = []
  for number, line in enumerate(text.splitlines(), 1):
    if not parts:
      start = number
    if line.endswith("\\"):
      parts.append(line[:-1])
      continue
    parts.append(line)
    lines.append((start, " ".join(parts)))
    parts = []
  if parts:
    lines.append((start, " ".join(parts)))
  return lines


def split_comment(line: str) -> tuple[str, str]:
  """Split a line at the first `#` that starts a word outside quotes."""
  quote = ""
  escaped = False
  for index, character in enumerate(line):
    if escaped:
      escaped = False
    elif quote == "'":
      quote = "" if character == "'" else quote
    elif character == "\\":
      escaped = True
    elif quote:
      quote = "" if character == '"' else quote
    elif character in "'\"":
      quote = character
    elif character == "#" and (index == 0 or line[index - 1] in " \t;&|()"):
      return line[:index], line[index:]
  return line, ""


class Token:
  def __init__(self, text: str, start: int, *, operator: bool) -> None:
    self.text = text
    self.start = start
    self.operator = operator
    self.word = "" if operator else text.replace('"', "").replace("'", "")


def tokens(code: str) -> list[Token]:
  return [
    Token(match.group(), match.start(), operator=match.group("op") is not None)
    for match in TOKEN.finditer(code)
  ]


def names_program(word: str, program: re.Pattern[str], name: re.Pattern[str]) -> bool:
  """Whether a word runs the program, literally or through a variable."""
  if program.fullmatch(word):
    return True
  variable = VARIABLE.fullmatch(word)
  if not variable:
    return False
  default = variable.group("default")
  if default and program.fullmatch(default):
    return True
  return bool(name.search(variable.group("braced") or variable.group("plain")))


def command_arguments(items: list[Token], start: int) -> tuple[list[str], bool]:
  """Words up to the end of the command, without redirections.

  Also says whether the command reads stdin from a redirection.
  """
  words: list[str] = []
  stdin = False
  index = start
  while index < len(items):
    item = items[index]
    index += 1
    if not item.operator:
      words.append(item.word)
    elif item.text in COMMAND_END:
      break
    elif REDIRECTION.match(item.text):
      stdin = stdin or item.text.startswith("<")
      if "&" not in item.text[1:]:
        index += 1
  return words, stdin


def short_options(argument: str) -> tuple[bool, bool, bool]:
  """Read one short-option cluster: (program follows, -I seen, value follows)."""
  isolated = False
  for position, flag in enumerate(argument[1:], 1):
    if flag == "I":
      isolated = True
    elif flag in "cm":
      return True, isolated, False
    elif flag in "WX":
      return False, isolated, position == len(argument) - 1
  return False, isolated, False


def python_mode(arguments: list[str]) -> tuple[str, bool]:
  """Classify interpreter arguments as "inline", "script" or "none" (REPL/stdin).

  Also says whether `-I` comes before the program.
  """
  isolated = False
  index = 0
  while index < len(arguments):
    argument = arguments[index]
    index += 1
    if argument == "-":
      return "inline", isolated
    if not argument.startswith("-") or argument == "--":
      return "script", isolated
    if argument.startswith("--"):
      takes_value = argument in PYTHON_VALUE_OPTIONS
    else:
      inline, cluster_isolated, takes_value = short_options(argument)
      isolated = isolated or cluster_isolated
      if inline:
        return "inline", isolated
    if takes_value:
      index += 1
  return "none", isolated


def python_problem(items: list[Token]) -> bool:
  for index, item in enumerate(items):
    if item.operator or not names_program(item.word, PYTHON_WORD, PYTHON_NAME):
      continue
    arguments, stdin = command_arguments(items, index + 1)
    mode, isolated = python_mode(arguments)
    piped = index > 0 and items[index - 1].text == "|"
    if (mode == "inline" or (mode == "none" and (stdin or piped))) and not isolated:
      return True
  return False


class Assignments:
  """Last assignment of each variable before a line, to tell absolute values."""

  def __init__(self, lines: list[tuple[int, str]]) -> None:
    self.values: dict[str, list[tuple[int, str]]] = {}
    for number, line in lines:
      for match in ASSIGNMENT.finditer(split_comment(line)[0]):
        value = match.group("value").replace('"', "").replace("'", "")
        self.values.setdefault(match.group("name"), []).append((number, value))

  def last(self, name: str, before: int) -> tuple[int, str] | None:
    earlier = [item for item in self.values.get(name, []) if item[0] < before]
    return earlier[-1] if earlier else None

  def relative(self, value: str, line: int, depth: int = 0) -> bool:
    """Whether a --project value may resolve against the working directory."""
    if value.startswith(("/", "~")):
      return False
    if re.match(r"\$(?:\{?[0-9@*#]|\{?PWD\b|\(\s*pwd\b)|`\s*pwd\b", value):
      return True
    variable = VARIABLE.match(value)
    if not variable or variable.start() != 0:
      return not value.startswith("$(")
    default = variable.group("default")
    if default is not None and self.relative(default, line, depth + 1):
      return True
    name = variable.group("braced") or variable.group("plain")
    assigned = self.last(name, line)
    if assigned is None or depth > 5:  # noqa: PLR2004 (assignment chains are short)
      return False
    return self.relative(assigned[1], assigned[0], depth + 1)


def uv_run_options(arguments: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
  """Split `uv run` arguments into its options (with values) and its command.

  uv's own module mode (`-m`, `--module`) comes back as the command `-m`.
  """
  options: list[tuple[str, str]] = []
  position = 0
  while position < len(arguments):
    argument = arguments[position]
    position += 1
    if argument == "--":
      return options, arguments[position:]
    if argument == "-" or not argument.startswith("-"):
      return options, arguments[position - 1 :]
    option, equals, value = argument.partition("=")
    if option == "--module" or (not option.startswith("--") and "m" in option[1:]):
      return options, ["-m"]
    if option in UV_VALUE_OPTIONS and not equals and position < len(arguments):
      value = arguments[position]
      position += 1
    options.append((option, value))
  return options, []


def uv_problem(
  code: str, items: list[Token], line: int, assignments: Assignments
) -> bool:
  for index, item in enumerate(items):
    if item.operator or not names_program(item.word, UV_WORD, UV_NAME):
      continue
    # uv takes global options before its subcommand: `uv -q run`.
    options, rest = uv_run_options(command_arguments(items, index + 1)[0])
    if rest[:1] != ["run"]:
      continue
    run_options, command = uv_run_options(rest[1:])
    discovered = bool(SAFE_CD.search(code[: item.start])) or any(
      option in {"--project", "--directory"} and not assignments.relative(value, line)
      for option, value in options + run_options
    )
    if not discovered or not command:
      return True
    if not names_program(command[0], PYTHON_WORD, PYTHON_NAME):
      return True
    if not python_mode(command[1:])[1]:
      return True
  return False


def problems(text: str) -> list[int]:
  found: list[int] = []
  lines = logical_lines(text)
  assignments = Assignments(lines)
  for number, line in lines:
    code, comment = split_comment(line)
    if PRAGMA.match(comment):
      continue
    commands = [code, *SINGLE_QUOTED.findall(code)]
    if any(
      python_problem(items) or uv_problem(command, items, number, assignments)
      for command in commands
      for items in [tokens(command)]
    ):
      found.append(number)
  return found


def tracked_names(root: Path) -> list[str] | None:
  """Tracked paths of a Git checkout, or None outside one."""
  environment = {
    key: value for key, value in os.environ.items() if not key.startswith("GIT_")
  }
  try:
    result = subprocess.run(
      ["git", "ls-files", "-z"],  # noqa: S607 (fixed git command)
      cwd=root,
      capture_output=True,
      check=True,
      env=environment,
    )
  except (OSError, subprocess.CalledProcessError):
    return None
  return [name for name in result.stdout.decode().split("\0") if name]


def walked_names(root: Path) -> list[str]:
  names: list[str] = []
  for directory, subdirectories, files in os.walk(root):
    subdirectories[:] = sorted(set(subdirectories) - PRUNED_DIRECTORIES)
    base = Path(directory).relative_to(root)
    names.extend((base / name).as_posix() for name in sorted(files))
  return names


def checked_files(root: Path = REPOSITORY) -> list[Path]:
  names = tracked_names(root)
  files: list[Path] = []
  for name in walked_names(root) if names is None else names:
    path = root / name
    if name.startswith("tests/") or path.suffix in SKIPPED_SUFFIXES:
      continue
    if path.is_symlink() or not path.is_file():
      continue
    try:
      text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
      continue
    if text.startswith("#!") and "python" in text.split("\n", 1)[0]:
      continue
    files.append(path)
  return files


class InlinePythonRepositoryTests(unittest.TestCase):
  def test_repository_has_no_cwd_imports(self) -> None:
    offenders = [
      f"{path.relative_to(REPOSITORY)}:{number}"
      for path in checked_files()
      for number in problems(path.read_text(encoding="utf-8"))
    ]
    self.assertEqual(
      offenders,
      [],
      "inline Python or uv run reads the caller's directory: use python3 -I, "
      "and run uv with an absolute --project or after cd / "
      "(see tests/test_inline_python.py)",
    )

  def test_files_outside_a_checkout_are_walked(self) -> None:
    with tempfile.TemporaryDirectory() as directory:
      root = Path(directory)
      (root / "scripts").mkdir()
      (root / "scripts/tool").write_text("python3 -c pass\n", encoding="utf-8")
      (root / ".venv").mkdir()
      (root / ".venv/activate").write_text("python3 -c pass\n", encoding="utf-8")
      (root / "tool.py").write_text("print(1)\n", encoding="utf-8")
      self.assertIsNone(tracked_names(root))
      self.assertEqual(checked_files(root), [root / "scripts/tool"])


class InlinePythonMatcherTests(unittest.TestCase):
  def assert_flagged(self, *lines: str) -> None:
    for line in lines:
      with self.subTest(line=line):
        self.assertEqual(problems(line), [1])

  def assert_clean(self, *lines: str) -> None:
    for line in lines:
      with self.subTest(line=line):
        self.assertEqual(problems(line), [])

  def test_inline_python_without_isolation_is_flagged(self) -> None:
    self.assert_flagged(
      "python3 -c 'import json'",
      'x="$(python3 -c \'print(1)\' "$a")"',
      "omqueue job inspect x --json | python3 -c 'import json'",
      "python3 - \"$file\" <<'PY'",
      "python -m rich.markdown -",
      "/usr/bin/python3 -c pass",
      "python3 -B -c pass",
      "python3 <<'PY'",
      "python3 < code.py",
      "printf x | python3",
      "printf x | python3 2>/dev/null",
      "python3 -c pass -I",
      "python3 -cI pass",
      "exec uv run --project /p python -m tool",
      "alias serve='python3 -m http.server'",
      "sh -c 'python3 -c pass'",
      "ssh host 'uv run --with x python -m y'",
      "tmux run-shell 'python3 -c pass'",
    )

  def test_isolated_inline_python_is_clean(self) -> None:
    self.assert_clean(
      "python3 -I -c 'import json'",
      "python3 -I - \"$file\" <<'PY'",
      "python3 -Ic pass",
      "exec uv run --project /p python -I -m tool",
      "python3 script.py --flag",
      "python3 script.py < input",
      'python3 "$HOME/script.py"',
      "display-popup -E /usr/bin/python3",
      "command -v python3 >/dev/null 2>&1",
      "# Test: python3 -m unittest tests.test_x",
      "python3 -m unittest x  # python-cwd-ok: runs from the repository root",
      "alias serve='python3 -I -m http.server'",
      "sh -c 'python3 -I -c pass'",
      "ssh host 'cd / && uv run --with x python -I -m y'",
      "tmux run-shell 'python3 -I -c pass'",
    )

  def test_options_with_values_are_consumed(self) -> None:
    self.assert_flagged(
      "python3 -W ignore -c pass",
      "python3 -X utf8 -m tool",
      "python3 -Wignore -c pass",
      "python3 --check-hash-based-pycs never -c pass",
    )
    self.assert_clean(
      "python3 -W ignore -I -c pass",
      "python3 -X utf8 -I -m tool",
      "python3 -W ignore script.py",
    )

  def test_interpreter_in_a_variable(self) -> None:
    self.assert_flagged(
      '"$PY" -c pass',
      '"$python_bin" -c pass',
      '"${PYTHON:-python3}" -c pass',
      "$PYTHON -m tool",
      '"${interpreter:-/usr/bin/python3}" -m tool',
    )
    self.assert_clean(
      '"$PY" -I -c pass',
      '"${PYTHON:-python3}" -I -m tool',
      '"$copy" -c pass',
      '"$python_bin" script.py',
      'PATH="${PYENV_ROOT}/bin:${PATH}"',
    )

  def test_continued_lines_are_joined(self) -> None:
    self.assertEqual(problems("ok\npython3 \\\n  -c pass\n"), [2])
    self.assertEqual(problems('"$UV_BIN" run --with x python - \\\n  a <<x\n'), [1])

  def test_pragma_is_a_trailing_comment_with_a_reason(self) -> None:
    self.assert_flagged(
      "python3 -m tool  # python-cwd-ok:",
      "python3 -m tool  # python-cwd-ok:   ",
      'echo "# python-cwd-ok: quoted" && python3 -m tool',
      "python3 -m tool  # see python-cwd-ok: not first",
      "python3 -m tool # python-cwd-ok",
    )
    self.assert_clean(
      "python3 -m tool #python-cwd-ok: repository root",
      "python3 -m tool;# python-cwd-ok: repository root",
    )

  def test_uv_run_must_not_discover_from_the_working_directory(self) -> None:
    self.assert_flagged(
      'uv run --with "rich" python -I -m rich.markdown -',
      "uv run --no-project --with x python -I -c pass",
      '"$UV_BIN" run --quiet --with boto3 python -I -',
      'cd / && cd "$d" && uv run --no-project python -I -c pass',
      "cd /; uv run --no-project python -I -c pass",
      "uv run python -I -c pass --project /p",
    )
    self.assert_clean(
      '(cd / && uv run --no-project --with "rich==1" python -I -m rich.markdown)',
      "(cd / && \"$UV_BIN\" run --no-project --with 'boto3>=1.40,<2' python -I -",
      "cd / && exec uv run --no-project python -I -c pass",
      "uv run --project /p --locked python -I -m tool",
      "uv run --project=/p python -I -m tool",
      "uv run --directory /p python -I -c pass",
      'uv run --project "$HOME/p" python -I -c pass',
      "uv run --project ~/p python -I -c pass",
      "uv sync --project p",
    )

  def test_uv_run_own_module_and_stdin_modes_are_flagged(self) -> None:
    self.assert_flagged(
      "uv run --project /p -m tool",
      "uv run --project /p --module tool",
      "uv run --project /p -",
      "uv run --project /p -qm tool",
      "(cd / && uv run --no-project -m tool)",
      "uv run --project /p tool",
      "uv run --project /p",
      "uv run --project /p python",
      "uv run --project /p python script.py",
      "printf x | uv run --project /p python",
      "uv -q run --project /p -m tool",
      '"$UV_BIN" --no-config run --project /p -',
      "uv --project /p run python -m tool",
    )
    self.assert_clean(
      "uv run --project /p -- python -I -m tool",
      "uv run --project /p -q python -I -m tool",
      'uv run --project /p --python 3.12 "$PY" -I -c pass',
      "uv --project /p run python -I -m tool",
      "uv -q run --project /p python -I script.py",
    )

  def test_uv_project_must_be_absolute(self) -> None:
    self.assert_flagged(
      "uv run --project . python -I -m tool",
      "uv run --project p python -I -m tool",
      "uv run --project ./p python -I -m tool",
      'uv run --project "$1" python -I -m tool',
      'uv run --project "${1}" python -I -m tool',
      'uv run --project "$PWD" python -I -m tool',
      'uv run --project "$(pwd)" python -I -m tool',
      "uv run --project=. python -I -m tool",
      "uv run --directory sub python -I -m tool",
      'uv run --project "${DIR:-.}" python -I -m tool',
      'uv run --project "$(cd "$d" && pwd -P)" python -I -m tool',
    )
    self.assertEqual(
      problems('d="${DIR:-.}"\nuv run --project "$d" python -I -m tool\n'), [2]
    )
    self.assertEqual(
      problems('dir="$1"\nuv run --project "$dir" python -I -m tool\n'), [2]
    )
    self.assertEqual(
      problems('dir=p\nuv run --project "$dir/x" python -I -m tool\n'), [2]
    )
    self.assert_clean(
      'uv run --project "$EDGETTS_DIR" --locked python -I -m edgetts',
      'uv run --project "${DIR:-$HOME/p}" python -I -m tool',
    )
    self.assertEqual(
      problems(
        'export DIR="${DIR:-${PROJECTS_DIR}/p}"\n'
        'uv run --project "$DIR" python -I -m tool\n'
      ),
      [],
    )
    self.assertEqual(
      problems(
        'dir="$1"\ndir="$(cd -- "$dir" && pwd -P)"\n'
        'uv run --project "$dir" python -I -m tool\n'
      ),
      [],
    )
    self.assertEqual(
      problems(
        'readonly root="$HOME/p"\nexport sub="${root}/x"\n'
        'uv run --project "$sub" python -I -m tool\n'
      ),
      [],
    )


if __name__ == "__main__":
  unittest.main()
