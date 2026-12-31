# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]
SANNUX_UPDATE = REPOSITORY / "scripts" / "sannux_update"
BUILD_LIBRARY = REPOSITORY / "scripts" / "lib" / "sannux-build-proxy.sh"


def serve(posts: list[tuple[str, str]], contexts: list[dict[str, Any]]) -> HTTPServer:
  class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
      body = self.rfile.read(int(self.headers["Content-Length"]))
      message = json.loads(body)
      posts.append((str(message["title"]), str(message["body"])))
      contexts.append(message.get("context") or {})
      self.send_response(201)
      self.send_header("Content-Length", "0")
      self.end_headers()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
      pass

  server = HTTPServer(("127.0.0.1", 0), Handler)
  threading.Thread(target=server.serve_forever, daemon=True).start()
  return server


class SannuxUpdateTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    root = Path(temporary.name)
    self.root = root
    self.home = root / "home"
    self.scripts = root / "scripts"
    self.projects = root / "projects"
    self.home.mkdir()
    self.projects.mkdir()
    (root / "config").mkdir()
    self.scripts.mkdir()
    shutil.copy(SANNUX_UPDATE, self.scripts / "sannux_update")
    (self.scripts / "lib").mkdir()
    shutil.copy(BUILD_LIBRARY, self.scripts / "lib" / "sannux-build-proxy.sh")
    (root / "config" / "paths.sh").write_text(f"export PROJECTS_DIR={self.projects}\n")

    self.stub("test_models", "echo 'PASS: one'; echo 'FAIL: two'; exit 1")
    # Rollback images differ from latest, so an image alert has a rollback command.
    self.stub(
      "docker",
      textwrap.dedent("""\
        case "$*" in
          *:rollback) echo sha-old ;;
          *:latest) echo sha-new ;;
        esac"""),
    )

  def stub(self, name: str, body: str) -> None:
    path = self.scripts / name
    path.write_text(f"#!/usr/bin/env bash\n{textwrap.dedent(body)}\n")
    path.chmod(0o755)

  def run_update(self, extra_env: dict[str, str] | None = None) -> tuple[str, str]:
    posts: list[tuple[str, str]] = []
    self.contexts: list[dict[str, Any]] = []
    inbox = serve(posts, self.contexts)
    self.addCleanup(inbox.server_close)
    self.addCleanup(inbox.shutdown)
    env = {
      **os.environ,
      "HOME": str(self.home),
      "OM_PATHS_FILE": str(self.root / "config" / "paths.sh"),
      "SANNUX_UPDATE_INBOX": f"http://127.0.0.1:{inbox.server_port}",
      "XDG_STATE_HOME": str(self.root / "state"),
      "TMPDIR": str(self.root),
      **(extra_env or {}),
    }
    result = subprocess.run(  # noqa: S603
      [
        "/usr/bin/env",
        "bash",
        str(self.scripts / "sannux_update"),
        "--checks-only",
        "agy",
      ],
      env=env,
      capture_output=True,
      text=True,
      timeout=60,
      check=False,
    )
    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
    self.assertEqual(len(posts), 1, result.stdout + result.stderr)
    return posts[0]

  def test_a_failure_posts_one_alert_with_the_rollback_and_the_output(self) -> None:
    title, body = self.run_update()

    self.assertIn("test_models (exit 1)", title)
    self.assertIn("docker tag sannux/agy:rollback sannux/agy:latest", body)
    # The step output goes to context, one line per item (infra#11).
    step_output: list[str] = self.contexts[0]["step_output"]
    self.assertEqual(step_output, ["== test_models (exit 1)", "FAIL: two"])
    self.assertNotIn(step_output[0], body)
    self.assertTrue(body.rstrip().endswith("`context.step_output`)"), body)

  def test_without_arguments_linux_updates_only_the_images_it_has(self) -> None:
    everything = ("agy", "pi", "claude-code")
    for system, images, templates in (
      ("Linux", "sannux/pi:latest", ("pi",)),
      ("Linux", "", ()),
      ("Darwin", "", everything),
    ):
      with self.subTest(system=system, images=images):
        calls = self.root / "calls.log"
        calls.write_text("")
        self.stub("uname", f"echo {system}")
        self.stub("flock", "exit 0")
        self.stub("test_models", f"echo test_models >> {calls}")
        self.stub("sannux", f'echo "sannux $*" >> {calls}')
        self.stub(
          "docker",
          textwrap.dedent(f"""\
            [ "$1 $2" = "image inspect" ] || exit 0
            for image; do :; done
            [ "$image" = "{images}" ] && echo sha || exit 1"""),
        )
        result = subprocess.run(  # noqa: S603
          ["/usr/bin/env", "bash", str(self.scripts / "sannux_update")],
          env={
            **os.environ,
            "PATH": f"{self.scripts}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "OM_PATHS_FILE": str(self.root / "config" / "paths.sh"),
            "SANNUX_UPDATE_INBOX": "none",
            "XDG_STATE_HOME": str(self.root / "state"),
            "TMPDIR": str(self.root),
          },
          capture_output=True,
          text=True,
          timeout=60,
          check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        ran = [line for line in calls.read_text().splitlines() if " build" not in line]
        steps = [f"sannux setup {t}" for t in templates]
        self.assertEqual([line for line in ran if "setup" in line], steps)
        self.assertEqual("test_models" in ran, bool(templates))
        self.assertEqual("nothing to update" in result.stdout, not templates)

  def test_docker_down_posts_one_clear_alert_and_touches_nothing(self) -> None:
    self.stub("docker", 'case "$1" in info) exit 1 ;; esac\ntouch "$0.used"')
    self.stub("sannux", f"touch {self.root}/sannux-ran")

    title, body = self.run_update({"SANNUX_UPDATE_DOCKER_WAIT": "0"})

    self.assertIn("Docker isn't running", title)
    self.assertIn("sannux_update", body)
    self.assertNotIn("docker tag", body)
    self.assertNotIn("roll back", body.lower())
    self.assertFalse((self.root / "sannux-ran").exists())
    self.assertFalse((self.scripts / "docker.used").exists())
    pinned = self.root / "state" / "sannux-update" / "pinned"
    self.assertEqual(list(pinned.iterdir()), [])

  def run_builds(self, system: str, *, volume_left: bool = False) -> tuple[str, str]:
    """A full update of agy, passing; returns the sannux calls and the output."""
    calls = self.root / "calls.log"
    self.stub("test_models", "exit 0")
    self.stub("uname", f"echo {system}")
    self.stub("flock", "exit 0")
    self.stub("sannux", f'echo "sannux $*" >> {calls}')
    self.stub(
      "docker",
      textwrap.dedent(f"""\
        echo "docker $*" >> {calls}
        case "$*" in
          "volume inspect"*) exit {0 if volume_left else 1} ;;
          *:rollback) echo sha-old ;;
          *:latest) echo sha-new ;;
        esac"""),
    )
    result = subprocess.run(  # noqa: S603
      ["/usr/bin/env", "bash", str(self.scripts / "sannux_update"), "agy"],
      env={
        **os.environ,
        "PATH": f"{self.scripts}:{os.environ['PATH']}",
        "HOME": str(self.home),
        "OM_PATHS_FILE": str(self.root / "config" / "paths.sh"),
        "SANNUX_UPDATE_INBOX": "none",
        "XDG_STATE_HOME": str(self.root / "state"),
        "SANNUX_BUILD_LOCK_DIR": str(self.root),
        "TMPDIR": str(self.root),
      },
      capture_output=True,
      text=True,
      timeout=60,
      check=False,
    )
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    return calls.read_text(), result.stdout

  def test_sandboxed_builds_share_steps_from_an_emptied_cache(self) -> None:
    calls, _ = self.run_builds("Linux")
    lines = calls.splitlines()
    volume = (
      "docker volume rm --force buildx_buildkit_sannux-buildkit-sannux-build0_state"
    )
    build = lines.index("sannux build agy")
    # Emptied before the first build and after the last.
    self.assertIn(volume, lines[:build])
    self.assertIn(volume, lines[build:])
    self.assertNotIn("sannux rebuild agy", lines)

  def test_no_cache_builds_where_the_cache_cant_be_emptied(self) -> None:
    for system, volume_left in (("Darwin", False), ("Linux", True)):
      with self.subTest(system=system, volume_left=volume_left):
        calls, out = self.run_builds(system, volume_left=volume_left)
        self.assertIn("sannux rebuild agy", calls.splitlines())
        self.assertNotIn("sannux build agy", calls.splitlines())
        if volume_left:
          self.assertIn("could not be emptied", out)
        (self.root / "calls.log").unlink()


if __name__ == "__main__":
  unittest.main()
