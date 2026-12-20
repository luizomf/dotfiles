# Copyright (c) 2026 Otávio Miranda

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
FAKE_CURL = '#!/bin/sh\nprintf \'{"models":[{"name":"fixture-local:latest"}]}\'\n'


def write_fake_curl(scripts: Path) -> None:
  """Stand in for Ollama's /api/tags, listing only fixture-local."""
  curl = scripts / "curl"
  curl.write_text(FAKE_CURL, encoding="utf-8")
  curl.chmod(0o755)


class TestModelsTests(unittest.TestCase):
  def test_nested_failure_is_visible_and_does_not_skip_other_checks(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      home.mkdir()
      scripts = root / "scripts"
      scripts.mkdir()
      projects = root / "projects"
      daily = projects / "daily-paper/runners/run-pi-ephemeral.sh"
      daily.parent.mkdir(parents=True)
      launcher = scripts / "test_models"
      shutil.copyfile(REPOSITORY / "scripts/test_models", launcher)
      paths = root / "paths.sh"
      paths.write_text(
        f"export PROJECTS_DIR='{projects}'\nexport LOCAL_MODEL=fixture-local\n",
        encoding="utf-8",
      )
      fake_agent = (
        "#!/bin/sh\n"
        'if [ "$1" = run ] && [ "$2" = pi ]; then\n'
        '  printf "fixture persistent Pi has no login\\n" >&2\n'
        "  exit 23\n"
        "fi\n"
        "printf 'OK\\n'\n"
      )
      write_fake_curl(scripts)
      for name in ("claude", "pi", "sannux", "sannux_ephemeral", "sannux_agy_stdin"):
        executable = scripts / name
        executable.write_text(fake_agent, encoding="utf-8")
        executable.chmod(0o755)
      daily.write_text(fake_agent, encoding="utf-8")
      daily.chmod(0o755)
      for system in ("Linux", "Darwin"):
        with self.subTest(system=system):
          uname = scripts / "uname"
          uname.write_text(f"#!/bin/sh\necho {system}\n", encoding="utf-8")
          uname.chmod(0o755)
          # Safe: copied launcher, synthetic HOME/config, all runners fake.
          result = subprocess.run(  # noqa: S603
            ["/bin/bash", str(launcher)],
            env={
              **os.environ,
              "HOME": str(home),
              "OM_PATHS_FILE": str(paths),
              "PATH": f"{scripts}{os.pathsep}{os.environ['PATH']}",
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
          )
          self.assertNotEqual(result.returncode, 0)
          self.assertIn("FAIL: Pi persistent home /", result.stdout)
          self.assertIn("(exit 23)", result.stdout)
          self.assertIn("PASS: Daily Pi ephemeral home /", result.stdout)
          self.assertIn("PASS: Claude host / opus", result.stdout)
          self.assertIn("Failures: 1", result.stdout)
          # macOS has no secret-proxy sandbox for Sannux Claude: skipped.
          sannux_claude = "PASS: Claude ephemeral home / opus" in result.stdout
          self.assertEqual(sannux_claude, system == "Linux")
          self.assertEqual(
            "SKIP: Claude ephemeral and persistent home / opus" in result.stdout,
            system == "Darwin",
          )

  def test_missing_local_model_fails_once_and_skips_pi_checks(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      home.mkdir()
      scripts = root / "scripts"
      scripts.mkdir()
      projects = root / "projects"
      launcher = scripts / "test_models"
      shutil.copyfile(REPOSITORY / "scripts/test_models", launcher)
      paths = root / "paths.sh"
      # A shell left exporting a model Ollama no longer has (2026-12-20).
      paths.write_text(
        f"export PROJECTS_DIR='{projects}'\nexport LOCAL_MODEL=removed-model:30b\n",
        encoding="utf-8",
      )
      write_fake_curl(scripts)
      for name in ("claude", "pi", "sannux", "sannux_ephemeral", "sannux_agy_stdin"):
        executable = scripts / name
        executable.write_text("#!/bin/sh\nprintf 'OK\\n'\n", encoding="utf-8")
        executable.chmod(0o755)
      uname = scripts / "uname"
      uname.write_text("#!/bin/sh\necho Darwin\n", encoding="utf-8")
      uname.chmod(0o755)
      # Safe: copied launcher, synthetic HOME/config, all runners fake.
      result = subprocess.run(  # noqa: S603
        ["/bin/bash", str(launcher)],
        env={
          **os.environ,
          "HOME": str(home),
          "OM_PATHS_FILE": str(paths),
          "PATH": f"{scripts}{os.pathsep}{os.environ['PATH']}",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
      )
      self.assertNotEqual(result.returncode, 0)
      missing = "FAIL: LOCAL_MODEL=removed-model:30b is not installed"
      self.assertIn(missing, result.stdout)
      self.assertNotIn("/ Ollama / removed-model:30b (exit", result.stdout)
      self.assertNotIn("PASS: Pi host", result.stdout)
      self.assertIn("PASS: Claude host / opus", result.stdout)
      self.assertIn("Failures: 1", result.stdout)

  @unittest.skipIf(sys.platform.startswith("linux"), "Linux hosts always use host.env")
  def test_daily_smoke_is_skipped_without_host_config(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      home = root / "home"
      home.mkdir()
      scripts = root / "scripts"
      scripts.mkdir()
      (root / "config").mkdir()
      projects = root / "projects"
      daily = projects / "daily-paper/runners/run-pi-ephemeral.sh"
      daily.parent.mkdir(parents=True)
      launcher = scripts / "test_models"
      shutil.copyfile(REPOSITORY / "scripts/test_models", launcher)
      (root / "config/paths.sh").write_text(
        f"export PROJECTS_DIR='{projects}'\nexport LOCAL_MODEL=fixture-local\n",
        encoding="utf-8",
      )
      fake_agent = "#!/bin/sh\nprintf 'OK\\n'\n"
      write_fake_curl(scripts)
      for name in ("claude", "pi", "sannux", "sannux_ephemeral", "sannux_agy_stdin"):
        executable = scripts / name
        executable.write_text(fake_agent, encoding="utf-8")
        executable.chmod(0o755)
      daily.write_text("#!/bin/sh\nexit 66\n", encoding="utf-8")
      daily.chmod(0o755)
      env = {k: v for k, v in os.environ.items() if k != "OM_PATHS_FILE"}
      # Safe: copied launcher, synthetic HOME (no host.env), all runners fake.
      result = subprocess.run(  # noqa: S603
        ["/bin/bash", str(launcher)],
        env={**env, "HOME": str(home), "PATH": f"{scripts}{os.pathsep}{env['PATH']}"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
      )
      self.assertEqual(result.returncode, 0, result.stdout)
      self.assertIn("SKIP: Daily Pi ephemeral home /", result.stdout)
      self.assertIn("Failures: 0", result.stdout)


if __name__ == "__main__":
  unittest.main()
