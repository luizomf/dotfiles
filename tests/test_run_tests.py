# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
# Under the pre-commit hook these point at the real repository's index.
GIT_LOCAL_VARIABLES = subprocess.run(
  ["git", "rev-parse", "--local-env-vars"],  # noqa: S607
  capture_output=True,
  text=True,
  check=True,
).stdout.split()
CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in GIT_LOCAL_VARIABLES}

PASSING_PY = """import unittest
class Passing(unittest.TestCase):
  def test_ok(self):
    open("ran-{name}", "w").close()
"""
FAILING_PY = """import unittest
class Failing(unittest.TestCase):
  def test_fail(self):
    self.fail("python regression")
"""


class RunTestsTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name)
    (self.root / "scripts").mkdir()
    (self.root / "tests").mkdir()
    shutil.copy2(REPOSITORY / "scripts/run_tests", self.root / "scripts/run_tests")
    (self.root / "tests/__init__.py").write_text("")
    self.git("init", "-q")

  def git(self, *args: str) -> None:
    # Safe: fixed git executable and test-supplied literals.
    subprocess.run(  # noqa: S603
      ["git", *args],  # noqa: S607
      cwd=self.root,
      env=CLEAN_ENV,
      check=True,
    )

  def write(self, relative: str, text: str) -> None:
    (self.root / relative).write_text(text)

  def run_tests(
    self, *args: str, env: dict[str, str] | None = None
  ) -> subprocess.CompletedProcess[str]:
    # Safe: the copied repository script with test-supplied literals.
    return subprocess.run(  # noqa: S603
      [str(self.root / "scripts/run_tests"), *args],
      cwd=self.root,
      env=env or CLEAN_ENV,
      capture_output=True,
      text=True,
      check=False,
      timeout=60,
    )

  def test_path_selects_only_tests_naming_it(self) -> None:
    self.write(
      "tests/test_foo.py",
      '# covers "scripts" / "foo"\n' + PASSING_PY.format(name="foo"),
    )
    self.write("tests/test_food.py", "# scripts/food\n" + FAILING_PY)
    self.write("tests/test_other.sh", "exit 1\n")

    result = self.run_tests("scripts/foo")

    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    self.assertTrue((self.root / "ran-foo").exists())

  def test_top_level_files_select_tests_by_name_only(self) -> None:
    self.write("tests/test_install_platform.py", PASSING_PY.format(name="install"))
    self.write("tests/test_sync.py", '# ROOT / "install.sh"\n' + FAILING_PY)

    result = self.run_tests("install.sh")

    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    self.assertTrue((self.root / "ran-install").exists())

  def test_each_kind_of_failure_fails_the_run(self) -> None:
    self.write("tests/test_py.py", "# scripts/tool\n" + FAILING_PY)
    self.write("tests/test_sh.sh", "# scripts/tool\nexit 3\n")
    cases = ["tests/test_py.py", "tests/test_sh.sh"]
    if shutil.which("nvim"):
      self.write("tests/test_lua.lua", '-- scripts/tool\nerror("lua regression")\n')
      cases.append("tests/test_lua.lua")
    for case in cases:
      with self.subTest(case=case):
        result = self.run_tests(case)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
          case if case.endswith((".sh", ".lua")) else "Python", result.stderr
        )
    self.assertEqual(self.run_tests("scripts/tool").returncode, 1)

  def test_staged_files_select_tests_and_nothing_staged_runs_nothing(self) -> None:
    self.write("tests/test_bar.py", "# scripts/bar\n" + FAILING_PY)
    self.write("scripts/bar", "")

    self.assertEqual(self.run_tests("--staged").returncode, 0)
    self.git("add", "scripts/bar")
    result = self.run_tests("--staged")
    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
    self.assertIn("python regression", result.stderr)

  def test_fixture_repositories_cannot_write_the_hook_index(self) -> None:
    self.write(
      "tests/test_git.sh",
      "git init -q fixture && cd fixture && touch leaked && git add leaked\n",
    )
    git_dir = self.root / ".git"
    hook_env = {
      **CLEAN_ENV,
      "GIT_DIR": str(git_dir),
      "GIT_INDEX_FILE": str(git_dir / "index"),
    }

    result = self.run_tests("tests/test_git.sh", env=hook_env)

    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    listed = subprocess.run(
      ["git", "ls-files"],  # noqa: S607
      cwd=self.root,
      env=CLEAN_ENV,
      capture_output=True,
      text=True,
      check=True,
    )
    self.assertNotIn("leaked", listed.stdout)

  def test_secret_store_smoke_runs_only_in_full_runs(self) -> None:
    self.write("tests/test_cred.sh", "# scripts/cred\ntouch ran-cred\n")

    self.assertEqual(self.run_tests("scripts/cred").returncode, 0)
    self.assertFalse((self.root / "ran-cred").exists())
    result = self.run_tests()
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    self.assertTrue((self.root / "ran-cred").exists())

  def test_repository_lints_run_with_any_selection(self) -> None:
    self.write("tests/test_inline_python.py", PASSING_PY.format(name="lint"))

    result = self.run_tests("scripts/unrelated")

    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    self.assertTrue((self.root / "ran-lint").exists())


if __name__ == "__main__":
  unittest.main()
