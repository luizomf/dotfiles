# Copyright (c) 2026 Otávio Miranda

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
  from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[1]


class PullAllTests(unittest.TestCase):
  def setUp(self):
    self.temporary = tempfile.TemporaryDirectory(prefix="pullall fixture ")
    self.addCleanup(self.temporary.cleanup)
    self.home = Path(self.temporary.name)
    self.projects = self.home / "projects"
    self.projects.mkdir()
    self.bin = self.home / "bin"
    self.bin.mkdir()
    for name in ["mktemp", "find", "rm", "test", "cp"]:
      executable = shutil.which(name)
      self.assertIsNotNone(executable)
      (self.bin / name).symlink_to(str(executable))
    self.git = shutil.which("git")
    self.assertIsNotNone(self.git)
    self.timeout = shutil.which("gtimeout") or shutil.which("timeout")
    self.assertIsNotNone(self.timeout, "GNU coreutils timeout is required")
    timeout = self.bin / "timeout"
    timeout.write_text(
      f"#!{sys.executable}\n"
      "import os, pathlib, sys\n"
      "# Scale only the production deadline/grace, not process supervision, and\n"
      "# only for the repository that stalls: a loaded machine takes longer than\n"
      "# that over a real fetch. 2s: the shim must get to ignore TERM first.\n"
      "args = sys.argv[1:]\n"
      "stalled = os.environ.get('STALLED_REPO')\n"
      "if stalled and any(pathlib.Path(a).name == stalled for a in args):\n"
      " scaled = {'60s': '2s', '--kill-after=5s': '--kill-after=0.2s'}\n"
      " args = [scaled.get(a, a) for a in args]\n"
      f"os.execv({self.timeout!r}, [{self.timeout!r}, *args])\n"
    )
    timeout.chmod(0o755)
    self.env = {
      **os.environ,
      "HOME": str(self.home),
      "PROJECTS_DIR": str(self.projects),
      "PATH": str(self.bin),
      "GIT_CONFIG_NOSYSTEM": "1",
      "GIT_CONFIG_GLOBAL": os.devnull,
      "TMPDIR": str(self.home),
    }
    shim = self.bin / "git"
    shim.write_text(
      f"#!{sys.executable}\n"
      "import os, pathlib, signal, sys, time\n"
      "args = sys.argv[1:]\n"
      "moving = args[2:4] == ['read-tree', '-m']\n"
      "if os.environ.get('FAIL_FILE_MOVE') and moving:\n"
      " sys.exit(128)\n"
      "if os.environ.get('EDIT_AFTER_FILE_MOVE') and moving:\n"
      " import subprocess\n"
      f" code = subprocess.call([{self.git!r}, *args])\n"
      " with (pathlib.Path(args[1]) / 'c').open('a') as edited:\n"
      "  edited.write('edited meanwhile\\n')\n"
      " sys.exit(code)\n"
      "# RACE_BEFORE: git words; before the first call that has them all,\n"
      "# RACE_FILE (default c) is edited and committed (RACE_STAGE: staged).\n"
      "words = os.environ.get('RACE_BEFORE', '').split()\n"
      "raced = pathlib.Path(os.environ['HOME']) / 'raced'\n"
      "if words and all(w in args for w in words) and not raced.exists():\n"
      " import subprocess\n"
      " raced.touch()\n"
      " file = os.environ.get('RACE_FILE', 'c')\n"
      " (pathlib.Path(args[1]) / file).write_text('local work\\n')\n"
      " action = ['add'] if os.environ.get('RACE_STAGE') else [\n"
      "  '-c', 'user.name=x', '-c', 'user.email=x@example.invalid', 'commit',\n"
      "  '-qm', 'local work', '--']\n"
      f" subprocess.check_call([{self.git!r}, '-C', args[1], *action, file])\n"
      "# SLOW_GIT: seconds these take to start, as on a loaded machine.\n"
      "if args[2] in ('fetch', 'add', 'log', 'merge'):\n"
      " time.sleep(float(os.environ.get('SLOW_GIT', '0')))\n"
      "# A pull is `fetch --all`, then `merge`: real for fixture clones of a\n"
      "# local origin, faked for repositories whose remote is example.invalid.\n"
      "pulling = args[2] == 'fetch' and '--all' in args\n"
      "if pulling or args[2] == 'merge':\n"
      " config = pathlib.Path(args[1]) / '.git' / 'config'\n"
      " fake = 'example.invalid' in config.read_text()\n"
      "if args[2] == 'merge' and fake:\n"
      " sys.exit(0)\n"
      "if pulling:\n"
      " with (pathlib.Path(os.environ['HOME']) / 'pulls').open('a') as log:\n"
      "  log.write(pathlib.Path(args[1]).name + '\\n')\n"
      " if pathlib.Path(args[1]).name == os.environ.get('STALLED_REPO'):\n"
      "  if os.environ.get('IGNORE_TERM'):\n"
      "   signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
      "   child = os.fork()\n"
      "   role = 'parent' if child else 'child'\n"
      "   (pathlib.Path(os.environ['HOME']) / (role + '.pid')).write_text("
      "str(os.getpid()))\n"
      "  time.sleep(20)  # Bounded even before timeout support exists.\n"
      " if pathlib.Path(args[1]).name == 'failed':\n"
      "  sys.exit(17)\n"
      " if fake:\n"
      "  sys.exit(0)\n"
      f"os.execv({self.git!r}, [{self.git!r}, *args])\n"
    )
    shim.chmod(0o755)
    prline = self.bin / "prline"
    prline.write_text("#!/bin/sh\nexit 0\n")
    prline.chmod(0o755)
    self.repository(self.home / "dotfiles")

  def repository(self, path: Path, *, remote: bool = True) -> Path:
    git = self.git
    if git is None:
      self.fail("Git executable is unavailable")
    # Safe: git is resolved once from PATH and all arguments are fixture paths.
    subprocess.run(  # noqa: S603
      [git, "init", "-q", str(path)],
      env=self.env,
      check=True,
      capture_output=True,
    )
    if remote:
      subprocess.run(  # noqa: S603
        [
          git,
          "-C",
          str(path),
          "remote",
          "add",
          "origin",
          "https://example.invalid/r.git",
        ],
        env=self.env,
        check=True,
        capture_output=True,
      )
    return path

  def run_pullall(self, **env: str) -> subprocess.CompletedProcess[str]:
    # Safe: fixed Bash and repository script, with an isolated fixture environment.
    return subprocess.run(  # noqa: S603
      ["/bin/bash", str(ROOT / "scripts/pullall")],
      cwd=self.home,
      env={**self.env, **env},
      capture_output=True,
      text=True,
      timeout=120,  # only for a hang: a loaded machine is slow
      check=False,
    )

  def test_mixed_outcomes_are_reported_without_stopping_other_repositories(self):
    self.repository(self.projects / "failed")
    self.repository(self.projects / "updated")
    dirty = self.repository(self.projects / "dirty")
    (dirty / "work.txt").write_text("uncommitted work")
    (self.projects / "ordinary directory").mkdir()
    self.repository(self.projects / "local only", remote=False)
    broken = self.projects / "broken"
    broken.mkdir()
    (broken / ".git").write_text("gitdir: /nonexistent-fixture-git")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 1, result.stderr)
    summary = result.stdout.split("pullall summary:")[-1]
    self.assertIn(
      "2 updated, 1 dirty, 1 non-repository, 1 local-only, 2 failed", summary
    )
    for reason in ["pull", "inspection"]:
      self.assertIn("FAILED: " + reason, summary)
    self.assertIn(str(broken), summary)
    self.assertEqual(
      set((self.home / "pulls").read_text().splitlines()),
      {"dotfiles", "failed", "updated"},
    )
    self.assertEqual((dirty / "work.txt").read_text(), "uncommitted work")

  def test_a_copy_without_git_is_named_once_and_ordinary_folders_are_not(self):
    copy = self.projects / "copied"
    (copy / "sub").mkdir(parents=True)
    (copy / ".gitignore").write_text("target/\n")
    (copy / "sub" / ".gitignore").write_text("x\n")
    (self.projects / "ordinary").mkdir()
    nested = self.projects / "learn" / "nested copy"
    nested.mkdir(parents=True)
    (nested / ".gitignore").write_text("x\n")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    summary = result.stdout.split("pullall summary:")[-1]
    named = [
      line.split("(clone it here): ")[1]
      for line in summary.splitlines()
      if "(clone it here): " in line
    ]
    self.assertEqual(sorted(named), sorted([str(copy), str(nested)]))

  def test_organizational_directories_are_searched_only_one_level_deeper(self):
    self.repository(self.projects / "direct")
    self.repository(self.projects / "learn" / "nested repo")
    dirty = self.repository(self.projects / "other group" / "dirty")
    (dirty / "work.txt").write_text("keep me")
    self.repository(self.projects / "learn" / "deeper" / "too deep")
    parent = self.repository(self.projects / "parent")
    self.repository(parent / "must not pull")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      "3 updated, 2 dirty, 3 non-repository, 0 local-only, 0 failed", result.stdout
    )
    self.assertEqual(
      set((self.home / "pulls").read_text().splitlines()),
      {"dotfiles", "direct", "nested repo"},
    )

  def test_private_checkouts_are_pulled_only_when_present(self):
    (self.home / "sannux-data" / "docs").mkdir(parents=True)
    (self.home / "sannux-data" / "infra").mkdir(parents=True)
    (self.home / "sannux-data" / "agents").mkdir(parents=True)
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      "1 updated, 0 dirty, 0 non-repository, 0 local-only, 0 failed", result.stdout
    )
    self.repository(self.home / "sannux-data" / "docs")
    self.repository(self.home / "sannux-data" / "infra")
    self.repository(self.home / "sannux-data" / "agents")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      "4 updated, 0 dirty, 0 non-repository, 0 local-only, 0 failed", result.stdout
    )
    self.assertEqual(
      (self.home / "pulls").read_text().splitlines(),
      ["dotfiles", "dotfiles", "docs", "infra", "agents"],
    )

  def test_service_checkouts_are_pulled_but_not_nested_ones(self):
    services = self.home / "sannux-data" / "services"
    self.repository(services / "immich")
    (services / "plain").mkdir()
    self.repository(services / "native" / "upstream")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      "2 updated, 0 dirty, 0 non-repository, 0 local-only, 0 failed", result.stdout
    )
    self.assertEqual(
      (self.home / "pulls").read_text().splitlines(),
      ["dotfiles", "immich"],
    )

  def test_timed_out_pull_is_reported_and_remaining_repositories_continue(self):
    self.repository(self.projects / "updated")
    result = self.run_pullall(STALLED_REPO="dotfiles")
    self.assertEqual(result.returncode, 1, result.stderr)
    summary = result.stdout.split("pullall summary:")[-1]
    self.assertIn(
      "1 updated, 0 dirty, 0 non-repository, 0 local-only, 1 failed", summary
    )
    self.assertIn("FAILED: pull timeout", summary)
    self.assertIn(str(self.home / "dotfiles"), summary)
    self.assertIn("exit 124", summary)
    self.assertEqual(
      (self.home / "pulls").read_text().splitlines(), ["dotfiles", "updated"]
    )

  def test_stuck_pull_and_child_are_killed_before_continuing(self):
    self.repository(self.projects / "updated")
    result = self.run_pullall(STALLED_REPO="dotfiles", IGNORE_TERM="1")
    self.assertEqual(result.returncode, 1, result.stderr)
    summary = result.stdout.split("pullall summary:")[-1]
    self.assertIn("FAILED: pull timeout or SIGKILL", summary)
    self.assertIn(str(self.home / "dotfiles"), summary)
    self.assertIn("exit 137", summary)
    self.assertEqual(
      (self.home / "pulls").read_text().splitlines(), ["dotfiles", "updated"]
    )
    for role in ["parent", "child"]:
      pid = (self.home / (role + ".pid")).read_text()
      # Safe: ps is fixed and the PID was generated by the isolated fixture.
      process = subprocess.run(  # noqa: S603
        ["/bin/ps", "-p", pid, "-o", "stat="],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
      )
      self.assertIn(process.returncode, [0, 1], process.stderr)
      # An orphan zombie may briefly await OS reaping; it cannot run.
      self.assertTrue(
        not process.stdout.strip() or process.stdout.strip().startswith("Z"),
        process.stdout,
      )

  def test_a_slow_git_is_not_a_stalled_one(self):
    # Under load a real fetch took longer than the fixtures' short deadline.
    clone = self.history_clone("slow", behind=2)
    (clone / "a").write_text("3\n")
    result = self.run_pullall(SLOW_GIT="0.6")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("Fast-forwarded " + str(clone), result.stdout)
    self.assert_at_tip(clone)

  def test_gtimeout_fallback_keeps_deadline_when_timeout_is_incompatible(self):
    (self.bin / "timeout").rename(self.bin / "gtimeout")
    incompatible = self.bin / "timeout"
    incompatible.write_text("#!/bin/sh\nprintf 'not a GNU utility\\n'\nexit 0\n")
    incompatible.chmod(0o755)
    result = self.run_pullall(STALLED_REPO="dotfiles")
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: pull timeout after 60s", result.stdout)
    self.assertIn("exit 124", result.stdout)

  def test_missing_timeout_refuses_pulls_with_a_dependency_failure_summary(self):
    (self.bin / "timeout").unlink()
    result = self.run_pullall()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: GNU timeout/gtimeout required", result.stdout)
    self.assertFalse((self.home / "pulls").exists())

  def run_git(self, *args: str) -> str:
    git = self.git
    if git is None:
      self.fail("Git executable is unavailable")
    # Safe: git is resolved once from PATH and all arguments are fixture values.
    return subprocess.run(  # noqa: S603
      [git, *args],
      env={
        **self.env,
        "PATH": os.environ["PATH"],
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
      },
      check=True,
      capture_output=True,
      text=True,
    ).stdout.strip()

  def test_a_guard_decides_whether_a_fetched_upstream_comes_in(self):
    guard = self.home / "guard"
    for name, prepare in (("clean", "restore"), ("copied", "keep")):
      clone, _ = self.synced_ahead_of_push(name)
      if prepare == "restore":
        self.run_git("-C", str(clone), "stash", "-u")
      before = self.run_git("-C", str(clone), "rev-parse", "HEAD")
      self.run_git("-C", str(clone), "config", "pullall.guard", str(guard))
      guard.unlink(missing_ok=True)
      refusals = (None, "#!/bin/sh\necho 'not reviewed' >&2\nexit 1\n")
      for content in refusals:
        with self.subTest(name=name, guard=content):
          if content:
            guard.write_text(content)
            guard.chmod(0o755)
          result = self.run_pullall()
          self.assertEqual(result.returncode, 1, result.stdout)
          self.assertIn(
            "FAILED: refused by its pullall.guard: " + str(clone), result.stdout
          )
          self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), before)
      # It gets the repository, with the upstream already fetched.
      guard.write_text(
        "#!/bin/sh\nread -r _ </dev/null\n"
        '[ "$(git -C "$1" rev-parse "@{upstream}")" = "$2" ]\n'
      )
      with self.subTest(name=name, guard="accepts"):
        result = self.run_pullall()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), before)

  def test_only_the_checkouts_own_config_names_a_guard(self):
    config = self.home / "gitconfig"
    config.write_text("[pullall]\n  guard = /nonexistent\n")
    clone, _ = self.synced_ahead_of_push("clean")
    self.run_git("-C", str(clone), "stash", "-u")
    result = self.run_pullall(GIT_CONFIG_GLOBAL=str(config))
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

  def test_what_comes_in_is_the_commit_the_guard_judged(self):
    clone, _ = self.synced_ahead_of_push("clean")
    self.run_git("-C", str(clone), "stash", "-u")
    guard = self.home / "guard"
    # The upstream moves while the guard is still looking.
    guard.write_text(
      "#!/bin/sh\nset -e\n"
      'echo "$2" >"$HOME/judged"\n'
      'later=$(git -C "$1" -c user.name=x -c user.email=x@example.invalid'
      ' commit-tree "$2^{tree}" -p "$2" -m later)\n'
      'git -C "$1" update-ref refs/remotes/origin/main "$later"\n'
    )
    guard.chmod(0o755)
    self.run_git("-C", str(clone), "config", "pullall.guard", str(guard))
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    head = self.run_git("-C", str(clone), "rev-parse", "HEAD")
    self.assertEqual(head, (self.home / "judged").read_text().strip())

  def synced_ahead_of_push(self, name: str) -> tuple[Path, Path]:
    """A clone whose working tree got origin's next commit by file copy only."""
    origin = self.home / "origin.git"
    seed = self.home / "seed"
    if not origin.exists():
      self.run_git("init", "-q", "--bare", "-b", "main", str(origin))
      self.run_git("clone", "-q", str(origin), str(seed))
      (seed / "a.txt").write_text("v1\n")
      (seed / "gone.txt").write_text("deleted upstream\n")
      self.run_git("-C", str(seed), "add", "-A")
      self.run_git("-C", str(seed), "commit", "-qm", "v1")
      self.run_git("-C", str(seed), "push", "-q", "origin", "HEAD:main")
    clone = self.projects / name
    self.run_git("clone", "-q", "-b", "main", str(origin), str(clone))
    if (seed / "new.txt").exists():
      # Every clone starts at v1, before the commit it receives by copy.
      self.run_git("-C", str(clone), "reset", "-q", "--hard", "HEAD~1")
    if not (seed / "new.txt").exists():
      (seed / "a.txt").write_text("v2\n")
      (seed / "new.txt").write_text("new\n")
      (seed / "link").symlink_to("a.txt")
      (seed / "gone.txt").unlink()
      self.run_git("-C", str(seed), "add", "-A")
      self.run_git("-C", str(seed), "commit", "-qm", "v2")
      self.run_git("-C", str(seed), "push", "-q", "origin", "HEAD:main")
    # What a working-tree copy without deletions leaves: gone.txt stays.
    (clone / "a.txt").write_text("v2\n")
    (clone / "new.txt").write_text("new\n")
    (clone / "link").symlink_to("a.txt")
    (clone / "gone.txt").unlink()
    return clone, seed

  def test_dirty_checkout_matching_upstream_is_fast_forwarded(self):
    clone, seed = self.synced_ahead_of_push("synced")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("Fast-forwarded " + str(clone), result.stdout)
    self.assertIn(
      "2 updated, 0 dirty, 0 non-repository, 0 local-only, 0 failed", result.stdout
    )
    self.assertEqual(
      self.run_git("-C", str(clone), "rev-parse", "HEAD"),
      self.run_git("-C", str(seed), "rev-parse", "HEAD"),
    )
    self.assertEqual(self.run_git("-C", str(clone), "status", "--porcelain"), "")
    self.assertEqual(str((clone / "link").readlink()), "a.txt")
    self.assertIn("synced", (self.home / "pulls").read_text().splitlines())

  def test_dirty_checkout_differing_from_upstream_stays_skipped(self):
    cases: dict[str, Callable[[Path], object]] = {
      "edited": lambda c: (c / "a.txt").write_text("v2 plus local work\n"),
      "extra": lambda c: (c / "notes.txt").write_text("mine\n"),
      "link as file": lambda c: [
        (c / "link").unlink(),
        (c / "link").write_text("v2\n"),
      ],
      "ahead": lambda c: [
        (c / "local.txt").write_text("committed here\n"),
        self.run_git("-C", str(c), "add", "local.txt"),
        self.run_git("-C", str(c), "commit", "-qm", "local"),
        self.run_git("-C", str(c), "rm", "-q", "--cached", "local.txt"),
        self.run_git("-C", str(c), "commit", "-qm", "untrack"),
        (c / "local.txt").unlink(),
      ],
      "staged": lambda c: self.run_git("-C", str(c), "add", "new.txt"),
      "merging": lambda c: (c / ".git" / "MERGE_HEAD").write_text(
        self.run_git("-C", str(c), "rev-parse", "origin/main") + "\n"
      ),
    }
    clones: dict[str, tuple[Path, str, str]] = {}
    for name, change in cases.items():
      clone, _ = self.synced_ahead_of_push(name)
      self.run_git("-C", str(clone), "fetch", "-q")
      change(clone)
      clones[name] = (
        clone,
        self.run_git("-C", str(clone), "rev-parse", "HEAD"),
        self.run_git("-C", str(clone), "status", "--porcelain"),
      )
    # A refusal adds nothing to the object store: an untracked path the
    # upstream never had is refused before hashing, and the rest is hashed
    # into a throwaway store.
    unhashed = {
      name: sorted((clone / ".git" / "objects").rglob("*"))
      for name, (clone, _, _) in clones.items()
    }
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertNotIn("Fast-forwarded", result.stdout)
    self.assertIn(f"1 updated, {len(cases)} dirty", result.stdout)
    for name, (clone, head, status) in clones.items():
      with self.subTest(name):
        self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), head)
        self.assertEqual(
          self.run_git("-C", str(clone), "status", "--porcelain"), status
        )
    self.assertIn(
      f"Skipping {clones['extra'][0]} (local changes; never on the upstream: "
      "notes.txt)",
      result.stdout,
    )
    for name, objects in unhashed.items():
      with self.subTest(name, objects=True):
        self.assertEqual(
          sorted((clones[name][0] / ".git" / "objects").rglob("*")), objects
        )

  def test_local_work_on_top_of_upstream_is_skipped_without_writing_objects(self):
    clone, _ = self.synced_ahead_of_push("current")
    self.run_git("-C", str(clone), "fetch", "-q")
    self.run_git("-C", str(clone), "reset", "-q", "--hard", "origin/main")
    (clone / "a.txt").write_text("local work\n")
    objects = sorted((clone / ".git" / "objects").rglob("*"))
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("1 updated, 1 dirty", result.stdout)
    self.assertEqual((clone / "a.txt").read_text(), "local work\n")
    self.assertEqual(sorted((clone / ".git" / "objects").rglob("*")), objects)

  def history_clone(self, name: str, behind: int) -> Path:
    """A clone `behind` commits behind an origin with three commits.

    v1: a=1 b=1 c=1 gone=g; v2: a=2 b=2, gone deleted; v3: a=3 b=3 new=n.
    """
    origin = self.home / "history.git"
    if not origin.exists():
      seed = self.home / "history seed"
      self.run_git("init", "-q", "--bare", "-b", "main", str(origin))
      self.run_git("clone", "-q", str(origin), str(seed))
      for files, gone in [
        ({"a": "1", "b": "1", "c": "1", "gone": "g"}, None),
        ({"a": "2", "b": "2"}, "gone"),
        ({"a": "3", "b": "3", "new": "n"}, None),
      ]:
        for file, content in files.items():
          (seed / file).write_text(content + "\n")
        if gone:
          (seed / gone).unlink()
        self.run_git("-C", str(seed), "add", "-A")
        self.run_git("-C", str(seed), "commit", "-qm", "next")
      self.run_git("-C", str(seed), "push", "-q", "origin", "HEAD:main")
    clone = self.projects / name
    self.run_git("clone", "-q", "-b", "main", str(origin), str(clone))
    if behind:
      self.run_git("-C", str(clone), "reset", "-q", "--hard", f"HEAD~{behind}")
    return clone

  def assert_at_tip(self, clone: Path) -> None:
    self.assertEqual(
      self.run_git("-C", str(clone), "rev-parse", "HEAD"),
      self.run_git("-C", str(clone), "rev-parse", "origin/main"),
    )
    self.assertEqual(self.run_git("-C", str(clone), "status", "--porcelain"), "")

  def test_mixed_synced_versions_are_fast_forwarded(self):
    # Files copied from hosts at different commits, and a file deleted
    # upstream that a copy never deletes: all already on origin.
    lingering = self.history_clone("lingering", behind=2)
    deleted = self.history_clone("deleted", behind=2)
    for clone in [lingering, deleted]:
      (clone / "a").write_text("3\n")  # the tip
      (clone / "b").write_text("2\n")  # an intermediate commit
      (clone / "new").write_text("n\n")
    (deleted / "gone").unlink()
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("3 updated, 0 dirty", result.stdout)
    for clone in [lingering, deleted]:
      with self.subTest(clone.name):
        self.assertIn("Fast-forwarded " + str(clone), result.stdout)
        self.assert_at_tip(clone)
        self.assertFalse((clone / "gone").exists())
        self.assertEqual((clone / "b").read_text(), "3\n")
    # The old working tree stays reachable, and its id is printed.
    snapshot = result.stdout.split(str(lingering) + ":")[1].split("before: ")[1]
    snapshot = snapshot.split(")")[0]
    self.assertEqual(self.run_git("-C", str(lingering), "show", f"{snapshot}:b"), "2")
    self.assertIn(
      snapshot, self.run_git("-C", str(lingering), "reflog", "--format=%H").split()
    )

  def test_deleted_file_back_on_an_up_to_date_checkout_is_removed(self):
    resurrected = self.history_clone("resurrected", behind=0)
    (resurrected / "gone").write_text("g\n")
    rewritten = self.history_clone("rewritten", behind=0)
    (rewritten / "gone").write_text("mine\n")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("2 updated, 1 dirty", result.stdout)
    self.assert_at_tip(resurrected)
    self.assertFalse((resurrected / "gone").exists())
    self.assertEqual((rewritten / "gone").read_text(), "mine\n")
    self.assertIn(
      f"Skipping {rewritten} (local changes; not a version from the upstream: gone)",
      result.stdout,
    )

  def test_changes_that_are_not_upstream_versions_of_their_path_stay(self):
    cases: dict[str, tuple[int, Callable[[Path], object], str]] = {
      # A version older than HEAD is what a local revert looks like.
      "reverted": (1, lambda c: (c / "a").write_text("1\n"), "a"),
      # Content that only another path ever had.
      "other path": (2, lambda c: (c / "c").write_text("3\n"), "c"),
      # A deletion no commit makes.
      "deleted": (2, lambda c: (c / "c").unlink(), "c"),
      # Synced copies plus one real edit: nothing moves.
      "mixed": (
        2,
        lambda c: [(c / "a").write_text("3\n"), (c / "b").write_text("mine\n")],
        "b",
      ),
    }
    before: dict[str, tuple[Path, str, str]] = {}
    for name, (behind, change, _) in cases.items():
      clone = self.history_clone(name, behind)
      change(clone)
      before[name] = (
        clone,
        self.run_git("-C", str(clone), "rev-parse", "HEAD"),
        self.run_git("-C", str(clone), "status", "--porcelain"),
      )
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertNotIn("Fast-forwarded", result.stdout)
    self.assertIn(f"1 updated, {len(cases)} dirty", result.stdout)
    for name, (clone, head, status) in before.items():
      with self.subTest(name):
        self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), head)
        self.assertEqual(
          self.run_git("-C", str(clone), "status", "--porcelain"), status
        )
        self.assertIn(
          f"Skipping {clone} (local changes; not a version from the upstream: "
          f"{cases[name][2]})",
          result.stdout,
        )

  def test_failed_file_move_rolls_the_branch_back(self):
    clone = self.history_clone("rolled back", behind=2)
    (clone / "a").write_text("3\n")
    (clone / "new").write_text("n\n")
    head = self.run_git("-C", str(clone), "rev-parse", "HEAD")
    status = self.run_git("-C", str(clone), "status", "--porcelain")
    result = self.run_pullall(FAIL_FILE_MOVE="1")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      f"Skipping {clone} (local changes; git refused to move the files",
      result.stdout,
    )
    self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), head)
    self.assertEqual(self.run_git("-C", str(clone), "status", "--porcelain"), status)
    self.assertEqual((clone / "a").read_text(), "3\n")
    self.assertEqual((clone / "gone").read_text(), "g\n")

  def test_edit_during_the_move_is_kept_and_reported(self):
    clone = self.history_clone("edited meanwhile", behind=2)
    (clone / "a").write_text("3\n")
    result = self.run_pullall(EDIT_AFTER_FILE_MOVE="1")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      f"Skipping {clone} (local changes; at the upstream now, but files changed",
      result.stdout,
    )
    self.assertEqual(
      self.run_git("-C", str(clone), "rev-parse", "HEAD"),
      self.run_git("-C", str(clone), "rev-parse", "origin/main"),
    )
    self.assertEqual((clone / "c").read_text(), "1\nedited meanwhile\n")

  def work_during_the_run(self, name: str, before: str, **env: str) -> tuple[Path, str]:
    """Adopt a synced copy while `c` (or RACE_FILE) is committed or staged."""
    clone = self.history_clone(name, behind=2)
    (clone / "a").write_text("3\n")
    result = self.run_pullall(RACE_BEFORE=before, **env)
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertTrue((self.home / "raced").exists())
    self.assertNotIn("Fast-forwarded", result.stdout)
    file = env.get("RACE_FILE", "c")
    self.assertEqual((clone / file).read_text(), "local work\n")
    if "RACE_STAGE" not in env:
      # The commit is still the branch tip, with its file as committed.
      self.assertEqual(
        self.run_git("-C", str(clone), "log", "-1", "--format=%s"), "local work"
      )
      self.assertEqual(
        self.run_git("-C", str(clone), "show", f"HEAD:{file}"), "local work"
      )
    return clone, result.stdout

  def test_commit_made_while_hashing_stays_and_nothing_moves(self):
    clone, stdout = self.work_during_the_run("committed", "commit-tree")
    self.assertEqual(
      self.run_git("-C", str(clone), "rev-parse", "HEAD~1"),
      self.run_git("-C", str(clone), "rev-parse", "origin/main~2"),
    )
    self.assertEqual(self.run_git("-C", str(clone), "status", "--porcelain"), "M a")
    self.assertIn(
      f"Skipping {clone} (local changes; the branch moved while pullall ran)", stdout
    )

  def test_file_staged_while_hashing_stays_staged(self):
    clone, stdout = self.work_during_the_run(
      "staged late", "commit-tree", RACE_STAGE="1"
    )
    self.assertEqual(
      self.run_git("-C", str(clone), "rev-parse", "HEAD"),
      self.run_git("-C", str(clone), "rev-parse", "origin/main~2"),
    )
    self.assertEqual(
      self.run_git("-C", str(clone), "diff", "--cached", "--name-only"), "c"
    )
    self.assertIn(
      f"Skipping {clone} (local changes; something was staged while pullall ran)",
      stdout,
    )

  def test_commit_made_between_the_moves_stays_on_the_branch(self):
    # Its file is one the move leaves alone, so the files do reach the upstream.
    clone, stdout = self.work_during_the_run("late", "read-tree -m")
    self.assertIn(
      f"Skipping {clone} (local changes; files are at the upstream, but the branch "
      "moved while pullall ran",
      stdout,
    )

  def test_commit_made_between_the_moves_survives_the_rollback(self):
    # Its file is one the move would change, so Git refuses to move the files.
    clone, stdout = self.work_during_the_run("late b", "read-tree -m", RACE_FILE="b")
    self.assertIn(
      f"Skipping {clone} (local changes; git refused to move the files (one changed "
      "while pullall ran?); the branch moved too",
      stdout,
    )

  def ignoring_clone(self, name: str) -> Path:
    """A clone one commit behind an origin that then tracks ignored paths.

    v1: a=1 and a .gitignore for kept, log and dir/; v2: a=2, and the tracked
    file kept, directory log and file dir.
    """
    origin = self.home / "ignoring.git"
    if not origin.exists():
      seed = self.home / "ignoring seed"
      self.run_git("init", "-q", "--bare", "-b", "main", str(origin))
      self.run_git("clone", "-q", str(origin), str(seed))
      (seed / "a").write_text("1\n")
      (seed / ".gitignore").write_text("kept\nlog\ndir/\n")
      self.run_git("-C", str(seed), "add", "-A")
      self.run_git("-C", str(seed), "commit", "-qm", "v1")
      (seed / "a").write_text("2\n")
      (seed / "kept").write_text("upstream\n")
      (seed / "log").mkdir()
      (seed / "log" / "y").write_text("upstream\n")
      (seed / "dir").write_text("upstream\n")
      self.run_git("-C", str(seed), "add", "-f", "a", "kept", "log/y", "dir")
      self.run_git("-C", str(seed), "commit", "-qm", "v2")
      self.run_git("-C", str(seed), "push", "-q", "origin", "HEAD:main")
    clone = self.projects / name
    self.run_git("clone", "-q", "-b", "main", str(origin), str(clone))
    self.run_git("-C", str(clone), "reset", "-q", "--hard", "HEAD~1")
    (clone / "a").write_text("2\n")  # the synced copy that makes it dirty
    return clone

  def test_ignored_files_where_the_upstream_adds_paths_are_never_overwritten(self):
    # Git overwrites ignored files without asking; status never shows them.
    cases = {
      "file": "kept",
      "file for a directory": "log",
      "directory for a file": "dir/p",
    }
    clones: dict[str, tuple[Path, str]] = {}
    for name, path in cases.items():
      clone = self.ignoring_clone(name)
      (clone / path).parent.mkdir(exist_ok=True)
      (clone / path).write_text("mine\n")
      clones[name] = (clone, self.run_git("-C", str(clone), "rev-parse", "HEAD"))
    copied = self.ignoring_clone("copied")
    (copied / "kept").write_text("upstream\n")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    for name, (clone, head) in clones.items():
      path = cases[name]
      with self.subTest(name):
        self.assertEqual((clone / path).read_text(), "mine\n")
        self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), head)
        self.assertEqual(self.run_git("-C", str(clone), "status", "--porcelain"), "M a")
        self.assertIn(
          f"Skipping {clone} (local changes; not a version from the upstream: {path})",
          result.stdout,
        )
    # An ignored file that is itself a copy of the upstream's does not block.
    self.assertIn("Fast-forwarded " + str(copied), result.stdout)
    self.assertEqual(
      self.run_git("-C", str(copied), "rev-parse", "HEAD"),
      self.run_git("-C", str(copied), "rev-parse", "origin/main"),
    )
    self.assertEqual(self.run_git("-C", str(copied), "status", "--porcelain"), "")

  def test_clean_pull_never_overwrites_ignored_files(self):
    # A plain `git pull` replaces an ignored file the upstream starts tracking.
    cases = {
      "clean file": "kept",
      "clean file for a directory": "log",
      "clean directory for a file": "dir/p",
    }
    clones: dict[str, tuple[Path, str]] = {}
    for name, path in cases.items():
      clone = self.ignoring_clone(name)
      self.run_git("-C", str(clone), "checkout", "-q", "--", "a")
      (clone / path).parent.mkdir(exist_ok=True)
      (clone / path).write_text("mine\n")
      clones[name] = (clone, self.run_git("-C", str(clone), "rev-parse", "HEAD"))
    free = self.ignoring_clone("clean and free")
    self.run_git("-C", str(free), "checkout", "-q", "--", "a")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 1, result.stderr)
    for name, (clone, head) in clones.items():
      path = cases[name]
      with self.subTest(name):
        self.assertEqual((clone / path).read_text(), "mine\n")
        self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), head)
        self.assertIn(f"FAILED: pull: {clone}", result.stdout)
    self.assertEqual(
      self.run_git("-C", str(free), "rev-parse", "HEAD"),
      self.run_git("-C", str(free), "rev-parse", "origin/main"),
    )
    self.assertIn("3 failed", result.stdout)

  def test_submodule_moves_are_never_adopted(self):
    # The move would reach into a submodule (submodule.recurse), past the checks.
    source = self.home / "module source"
    self.run_git("init", "-q", "-b", "main", str(source))
    ids: list[str] = []
    for content in ["1", "2"]:
      (source / "s").write_text(content + "\n")
      self.run_git("-C", str(source), "add", "s")
      self.run_git("-C", str(source), "commit", "-qm", content)
      ids.append(self.run_git("-C", str(source), "rev-parse", "HEAD"))
    origin = self.home / "modules.git"
    seed = self.home / "modules seed"
    self.run_git("init", "-q", "--bare", "-b", "main", str(origin))
    self.run_git("clone", "-q", str(origin), str(seed))
    for content, commit in zip(["1", "2"], ids, strict=True):
      (seed / "a").write_text(content + "\n")
      self.run_git("-C", str(seed), "add", "a")
      self.run_git(
        "-C", str(seed), "update-index", "--add", "--cacheinfo", f"160000,{commit},sub"
      )
      self.run_git("-C", str(seed), "commit", "-qm", content)
    self.run_git("-C", str(seed), "push", "-q", "origin", "HEAD:main")
    clones: dict[str, tuple[Path, str]] = {}
    for name in ["moved upstream", "moved here too"]:
      clone = self.projects / name
      self.run_git("clone", "-q", "-b", "main", str(origin), str(clone))
      self.run_git("-C", str(clone), "reset", "-q", "--hard", "HEAD~1")
      (clone / "a").write_text("2\n")
      clones[name] = (clone, self.run_git("-C", str(clone), "rev-parse", "HEAD"))
    # A local checkout of the submodule at the commit the upstream moves it to.
    self.run_git("clone", "-q", str(source), str(clones["moved here too"][0] / "sub"))
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertNotIn("Fast-forwarded", result.stdout)
    for name, reason in [
      ("moved upstream", "the upstream moves a submodule: sub"),
      ("moved here too", "submodule or path with a newline: sub"),
    ]:
      clone, head = clones[name]
      with self.subTest(name):
        self.assertEqual(self.run_git("-C", str(clone), "rev-parse", "HEAD"), head)
        self.assertIn(f"Skipping {clone} (local changes; {reason})", result.stdout)

  def test_failed_fetch_and_too_many_untracked_files_are_skipped(self):
    offline = self.history_clone("offline", behind=2)
    (offline / "a").write_text("3\n")
    self.run_git(
      "-C", str(offline), "remote", "set-url", "origin", str(self.home / "no")
    )
    crowded = self.history_clone("crowded", behind=2)
    for number in range(1001):
      (crowded / f"untracked {number}").touch()
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertNotIn("Fast-forwarded", result.stdout)
    self.assertIn(f"Skipping {offline} (local changes; fetch failed)", result.stdout)
    self.assertIn(
      f"Skipping {crowded} (local changes; 1001 untracked files)", result.stdout
    )
    for clone in [offline, crowded]:
      self.assertEqual(
        self.run_git("-C", str(clone), "rev-parse", "HEAD"),
        self.run_git("-C", str(clone), "rev-parse", "origin/main~2"),
      )

  def test_clean_run_and_dirty_skips_are_successful(self):
    dirty = self.repository(self.projects / "dirty")
    (dirty / "work.txt").write_text("keep me")
    result = self.run_pullall()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn(
      "1 updated, 1 dirty, 0 non-repository, 0 local-only, 0 failed", result.stdout
    )

  def test_partial_enumeration_is_not_treated_as_a_complete_project_list(self):
    self.repository(self.projects / "unlisted")
    find = self.bin / "find"
    find.unlink()
    find.write_text("#!/bin/sh\nprintf '%s\\0' \"$PROJECTS_DIR/unlisted\"\nexit 22\n")
    find.chmod(0o755)
    result = self.run_pullall()
    self.assertEqual(result.returncode, 1, result.stderr)
    self.assertIn("FAILED: project enumeration", result.stdout)
    self.assertEqual((self.home / "pulls").read_text().splitlines(), ["dotfiles"])

  def test_setup_failures_still_summarize_completed_dotfiles_update(self):
    for env, failure in [
      ({"PROJECTS_DIR": ""}, "projects directory unavailable"),
      ({"TMPDIR": str(self.home / "missing")}, "repository list creation"),
    ]:
      with self.subTest(env=env):
        result = self.run_pullall(**env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("pullall summary: 1 updated", result.stdout)
        self.assertIn("FAILED: " + failure, result.stdout)


if __name__ == "__main__":
  unittest.main()
