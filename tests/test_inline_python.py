# Copyright (c) 2026 Otávio Miranda
"""Inline Python must not import from the caller's directory.

`python3 -c`, `python3 -m` and Python read from stdin put the working directory
first on sys.path, so they run with `-I`. `uv run` also reads a project,
environment and configuration from the working directory, so it runs with
`--project`/`--directory` or after `cd /`. A line that needs the working
directory on purpose says so with a trailing `# python-cwd-ok: <reason>`.
"""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
PRAGMA = "python-cwd-ok:"
SKIPPED_SUFFIXES = {".py", ".pyi", ".md", ".lua", ".json", ".lock", ".toml"}

PYTHON = re.compile(
  r"(?<![\w.-])python(?:3(?:\.\d+)?)?(?![\w.-])\"?"
  r"(?P<options>(?:[ \t]+-[A-Za-z]*(?![\w$/'\"-]))*)"
  r"(?P<rest>[ \t]*.?)"
)
UV_RUN = re.compile(r"(?:\buv|\$\{?UV_BIN\}?)\"?[ \t]+run\b(?P<rest>.*)")
SAFE_CD = re.compile(r"\bcd[ \t]+/[ \t]*(?:&&|;)")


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


def python_problem(line: str) -> bool:
  for match in PYTHON.finditer(line):
    options = match.group("options").split()
    rest = match.group("rest").strip()
    inline = any(option == "-" or option.endswith(("c", "m")) for option in options)
    from_stdin = not options and rest.startswith("<")
    piped = (
      not options
      and rest in {"", ";", "|", ")", "&"}
      and line[: match.start()].rstrip().endswith("|")
    )
    isolated = any("I" in option for option in options if option != "-")
    if (inline or from_stdin or piped) and not isolated:
      return True
  return False


def uv_problem(line: str) -> bool:
  for match in UV_RUN.finditer(line):
    arguments = match.group("rest")
    if re.search(r"--(?:project|directory)\b", arguments):
      continue
    if SAFE_CD.search(line[: match.start()]):
      continue
    return True
  return False


def problems(text: str) -> list[int]:
  found: list[int] = []
  for number, line in logical_lines(text):
    if line.lstrip().startswith("#") or PRAGMA in line:
      continue
    if python_problem(line) or uv_problem(line):
      found.append(number)
  return found


def checked_files() -> list[Path]:
  tracked = (
    subprocess.run(
      ["git", "ls-files", "-z"],  # noqa: S607 (fixed git command)
      cwd=REPOSITORY,
      capture_output=True,
      check=True,
    )
    .stdout.decode()
    .split("\0")
  )
  files: list[Path] = []
  for name in filter(None, tracked):
    path = REPOSITORY / name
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
      "and run uv with --project or after cd / (see tests/test_inline_python.py)",
    )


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
      "printf x | python3",
      "exec uv run --project p python -m tool",
    )

  def test_isolated_inline_python_is_clean(self) -> None:
    self.assert_clean(
      "python3 -I -c 'import json'",
      "python3 -I - \"$file\" <<'PY'",
      "python3 -Ic pass",
      "exec uv run --project p python -I -m tool",
      "python3 script.py --flag",
      'python3 "$HOME/script.py"',
      "display-popup -E /usr/bin/python3",
      "# Test: python3 -m unittest tests.test_x",
      "python3 -m unittest x  # python-cwd-ok: runs from the repository root",
    )

  def test_continued_lines_are_joined(self) -> None:
    self.assertEqual(problems("ok\npython3 \\\n  -c pass\n"), [2])
    self.assertEqual(problems('"$UV_BIN" run --with x python - \\\n  a <<x\n'), [1])

  def test_uv_run_must_not_discover_from_the_working_directory(self) -> None:
    self.assert_flagged(
      'uv run --with "rich" python -I -m rich.markdown -',
      "uv run --no-project --with x python -I -c pass",
      '"$UV_BIN" run --quiet --with boto3 python -I -',
    )
    self.assert_clean(
      "(cd / && uv run --no-project --with x python -I -m rich.markdown)",
      '(cd / && "$UV_BIN" run --no-project --with boto3 python -I -',
      "uv run --project /p --locked python -I -m tool",
      "uv run --directory /p python -I -c pass",
      "uv sync --project p",
    )


if __name__ == "__main__":
  unittest.main()
