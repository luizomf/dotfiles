# Copyright (c) 2026 Otávio Miranda

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "openwork"


class OpenWorkTests(unittest.TestCase):
  def setUp(self):
    self.temporary = tempfile.TemporaryDirectory(prefix="openwork fixture ")
    self.addCleanup(self.temporary.cleanup)
    self.home = Path(self.temporary.name)
    self.projects = self.home / "projects"
    self.projects.mkdir()
    self.env = {
      **os.environ,
      "HOME": str(self.home),
      "PROJECTS_DIR": str(self.projects),
      "GIT_CONFIG_NOSYSTEM": "1",
      "GIT_CONFIG_GLOBAL": os.devnull,
      "GIT_AUTHOR_NAME": "t",
      "GIT_AUTHOR_EMAIL": "t@example.com",
      "GIT_COMMITTER_NAME": "t",
      "GIT_COMMITTER_EMAIL": "t@example.com",
    }

  def git(self, cwd: Path, *args: str) -> None:
    git = shutil.which("git")
    self.assertIsNotNone(git)
    subprocess.run(  # noqa: S603
      [str(git), "-c", "init.defaultBranch=main", *args],
      cwd=cwd,
      env=self.env,
      check=True,
      capture_output=True,
    )

  def repo(self, name: str, *, remote: bool = True) -> Path:
    path = self.projects / name
    if remote:
      bare = self.home / "remotes" / f"{name}.git"
      bare.mkdir(parents=True)
      self.git(bare, "init", "-q", "--bare")
      self.git(self.projects, "clone", "-q", str(bare), name)
    else:
      path.mkdir()
      self.git(path, "init", "-q")
    (path / "a").write_text("a\n")
    self.git(path, "add", "a")
    self.git(path, "commit", "-q", "-m", "a")
    if remote:
      self.git(path, "push", "-q", "origin", "main")
      self.git(path, "remote", "set-head", "origin", "main")
    return path

  def run_openwork(self, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(SCRIPT), *args],
      env=self.env,
      capture_output=True,
      text=True,
      check=False,
    )

  def test_clean_checkouts_print_nothing(self):
    self.repo("clean")
    self.repo("local-only", remote=False)
    result = self.run_openwork()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(result.stdout, "")

  def test_reports_each_kind_of_hanging_work(self):
    self.repo("clean")
    dirty = self.repo("dirty")
    (dirty / "new").write_text("x\n")
    stashed = self.repo("stashed")
    (stashed / "a").write_text("changed\n")
    self.git(stashed, "stash", "-q")
    branched = self.repo("branched")
    self.git(branched, "branch", "old-feature")
    unpushed = self.repo("unpushed")
    (unpushed / "a").write_text("b\n")
    self.git(unpushed, "commit", "-q", "-am", "b")
    switched = self.repo("switched")
    self.git(switched, "switch", "-q", "-c", "wip")
    result = self.run_openwork()
    self.assertEqual(result.returncode, 1, result.stderr)
    lines = dict(line.split(": ", 1) for line in result.stdout.splitlines())
    self.assertEqual(lines["~/projects/dirty"], "uncommitted 1")
    self.assertEqual(lines["~/projects/stashed"], "stash 1")
    self.assertEqual(lines["~/projects/branched"], "branches: old-feature")
    self.assertEqual(lines["~/projects/unpushed"], "unpushed 1")
    self.assertEqual(lines["~/projects/switched"], "on wip, branches: wip")
    self.assertNotIn("~/projects/clean", lines)

  def test_local_only_checkout_reports_no_unpushed(self):
    repo = self.repo("local-only", remote=False)
    (repo / "a").write_text("b\n")
    self.git(repo, "commit", "-q", "-am", "b")
    self.assertEqual(self.run_openwork().stdout, "")

  def test_unknown_option(self):
    self.assertEqual(self.run_openwork("--bogus").returncode, 2)


if __name__ == "__main__":
  unittest.main()
