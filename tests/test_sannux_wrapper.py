# Copyright (c) 2026 Otávio Miranda
"""The sannux wrapper refuses a remote Docker endpoint before running just."""

import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]


class SannuxWrapperTests(unittest.TestCase):
  def test_runs_only_against_local_docker(self):
    for context_host, docker_host, runs in (
      ("unix:///var/run/docker.sock", "", True),
      ("ssh://kvm4", "", False),
      ("unix:///var/run/docker.sock", "tcp://10.0.0.1:2375", False),
      ("unix:///var/run/docker.sock", "unix:///tmp/docker.sock", True),
      ("", "", True),  # no Docker CLI answer: just/compose report it themselves
    ):
      with (
        self.subTest(context=context_host, docker_host=docker_host),
        tempfile.TemporaryDirectory() as temporary,
      ):
        root = Path(temporary)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        projects = root / "projects"
        (projects / "sannux").mkdir(parents=True)
        (projects / "sannux/justfile").write_text("")
        ran = root / "just-ran"
        for name, body in {
          "docker": f'[ -n "{context_host}" ] && echo "{context_host}"',
          "just": f'touch "{ran}"',
        }.items():
          executable = bin_dir / name
          executable.write_text(f"#!/bin/sh\n{body}\n")
          executable.chmod(0o755)
        env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "PROJECTS_DIR": str(projects)}
        if docker_host:
          env["DOCKER_HOST"] = docker_host
        result = subprocess.run(  # noqa: S603
          ["/bin/bash", str(REPOSITORY / "scripts/sannux"), "ping"],
          env=env,
          capture_output=True,
          text=True,
          check=False,
        )
        self.assertEqual(ran.exists(), runs, result.stderr)
        self.assertEqual(result.returncode == 0, runs, result.stderr)
        if not runs:
          self.assertIn("docker context use", result.stderr)

  def test_help_names_the_templates_whatever_docker_says(self):
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      (root / "sannux/templates/an-agent").mkdir(parents=True)
      (root / "sannux/justfile").write_text("")
      just = root / "just"
      just.write_text('#!/bin/sh\necho "just $*"\n')
      just.chmod(0o755)
      result = subprocess.run(  # noqa: S603
        ["/bin/bash", str(REPOSITORY / "scripts/sannux"), "--help"],
        env={
          "PATH": f"{root}:/usr/bin:/bin",
          "PROJECTS_DIR": str(root),
          "DOCKER_HOST": "tcp://10.0.0.1:2375",
        },
        capture_output=True,
        text=True,
        check=False,
      )
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("an-agent", result.stdout)
    self.assertTrue(result.stdout.rstrip().endswith("--list"), result.stdout)


if __name__ == "__main__":
  unittest.main()
