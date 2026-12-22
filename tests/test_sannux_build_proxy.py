# Copyright (c) 2026 Otávio Miranda
"""Linux Sannux image builds go through a secret-proxy sandbox, failing closed.

Covers scripts/lib/sannux-build-proxy.sh through the scripts/sannux wrapper's
`build` and `rebuild`, with fake docker, just, uname, flock and secret-proxy.
"""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]
SANNUX = REPOSITORY / "scripts" / "sannux"
OVERRIDE = REPOSITORY / "scripts" / "lib" / "sannux-build-proxy.override.yml"
LIBRARY = REPOSITORY / "scripts" / "lib" / "sannux-build-proxy.sh"
CACHED = "sannux-buildkit-sannux-build"  # the kept builder of the default sandbox
GC = "--oci-worker-gc --oci-worker-gc-keepstorage=1000,30000,10000"

# Records argv and the variables the build reads; FAIL_ON makes the call whose
# argv starts with it fail, JUST_STATUS sets just's exit status.
RECORDER = textwrap.dedent(
  """\
  #!/usr/bin/env python3
  import json, os, sys
  if sys.argv[1:3] == ["context", "inspect"]:
      sys.exit(0)
  if sys.argv[1:3] == ["image", "inspect"]:
      sys.exit(0 if os.environ.get("IMAGE_PRESENT", "1") == "1" else 1)
  if sys.argv[1:3] == ["volume", "inspect"]:
      sys.exit(0 if os.environ.get("VOLUME_PRESENT", "0") == "1" else 1)
  if sys.argv[1:3] == ["ps", "--all"]:  # the orphan sweep
      print(os.environ.get("CONTAINERS", ""))
      sys.exit(0)
  keys = ("COMPOSE_FILE", "BUILDX_BUILDER", "SANNUX_BUILD_PROXY_URL")
  with open(os.environ["CALL_LOG"], "a", encoding="utf-8") as handle:
      record = {"argv": sys.argv, **{k: os.environ.get(k) for k in keys}}
      handle.write(json.dumps(record) + "\\n")
  fail = os.environ.get("FAIL_ON", "").split()
  if fail and sys.argv[1:1 + len(fail)] == fail:
      sys.exit(1)
  if os.path.basename(sys.argv[0]) == "just":
      sys.exit(int(os.environ.get("JUST_STATUS", "0")))
  """
)


class SannuxBuildProxyTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name)
    self.home = self.root / "home"
    self.projects = self.root / "projects"
    (self.home / ".local/bin").mkdir(parents=True)
    (self.projects / "sannux/templates/pi").mkdir(parents=True)
    (self.projects / "sannux/justfile").write_text("")
    # AF_UNIX paths are short: keep the run dir in /tmp.
    self.run_dir = Path(tempfile.mkdtemp(prefix="sb", dir="/tmp"))
    self.addCleanup(subprocess.run, ["rm", "-rf", str(self.run_dir)], check=False)
    self.log = self.root / "calls.jsonl"
    self.bin = self.root / "bin"
    self.bin.mkdir()
    for name in ("docker", "just", "flock"):
      self.executable(self.bin / name, RECORDER)
    self.uname("Linux")
    self.proxy()
    self.sandbox("sannux-build")

  def executable(self, path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)

  def uname(self, system: str) -> None:
    self.executable(self.bin / "uname", f"#!/bin/sh\necho {system}\n")

  def proxy(self, *used_by: str) -> None:
    """A fake `secret-proxy list`: one secret per USED BY value given."""
    rows = "".join(
      f"echo 'TOKEN{i}  api.example  Authorization  stored  -  {users}'\n"
      for i, users in enumerate(used_by)
    )
    self.executable(
      self.home / ".local/bin/secret-proxy",
      '#!/bin/sh\n[ "$1" = list ] || exit 9\n'
      "echo 'NAME  HOSTS  WHERE  VALUE  LAST USE  USED BY'\n" + rows,
    )

  def sandbox(self, name: str) -> None:
    directory = self.run_dir / name
    directory.mkdir()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    self.addCleanup(sock.close)
    sock.bind(str(directory / "proxy.sock"))

  def build(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(SANNUX), *(args or ("rebuild", "pi"))],
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
      env={
        "PATH": f"{self.bin}:/usr/bin:/bin",
        "HOME": str(self.home),
        "PROJECTS_DIR": str(self.projects),
        "CALL_LOG": str(self.log),
        "SANNUX_PROXY_RUN_DIR": str(self.run_dir),
        "SANNUX_BUILD_LOCK_DIR": str(self.run_dir),
        **env,
      },
    )

  def calls(self) -> list[dict[str, Any]]:
    if not self.log.exists():
      return []
    return [json.loads(line) for line in self.log.read_text().splitlines()]

  def docker_calls(self) -> list[list[str]]:
    return [c["argv"][1:] for c in self.calls() if c["argv"][0].endswith("docker")]

  def just_calls(self) -> list[dict[str, Any]]:
    return [c for c in self.calls() if c["argv"][0].endswith("just")]

  def flock_calls(self) -> list[list[str]]:
    return [c["argv"][1:] for c in self.calls() if c["argv"][0].endswith("flock")]

  def bridge_run(self) -> list[str]:
    (run,) = [c for c in self.docker_calls() if c[:2] == ["run", "--detach"]]
    return run

  def reset(self, **env: str) -> subprocess.CompletedProcess[str]:
    """Sources the library, as sannux_update does, and empties the cache."""
    return subprocess.run(  # noqa: S603
      ["/usr/bin/env", "bash", "-c", f'source "{LIBRARY}"; sannux_build_proxy_reset'],
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
      env={
        "PATH": f"{self.bin}:/usr/bin:/bin",
        "HOME": str(self.home),
        "CALL_LOG": str(self.log),
        "SANNUX_BUILD_LOCK_DIR": str(self.run_dir),
        **env,
      },
    )

  def test_build_runs_in_the_sandbox_and_cleans_up(self) -> None:
    for recipe in ("rebuild", "build"):
      with self.subTest(recipe=recipe):
        self.log.unlink(missing_ok=True)
        result = self.build(recipe, "pi")
        self.assertEqual(result.returncode, 0, result.stderr)
        docker = self.docker_calls()
        run = self.bridge_run()
        self.assertIn("--network", run)
        self.assertEqual(run[run.index("--network") + 1], "none")
        self.assertIn(f"{self.run_dir}/sannux-build:/run/secret-proxy:ro", run)
        self.assertEqual(run[-1], "bridge")
        bridge = run[run.index("--name") + 1]
        create = docker[docker.index(run) + 1]
        self.assertEqual(create[:2], ["buildx", "create"])
        builder = create[create.index("--name") + 1]
        self.assertEqual(builder, CACHED)
        self.assertEqual(bridge, f"{builder}-bridge")
        self.assertIn(f"network=container:{bridge}", create)
        self.assertIn("env.HTTPS_PROXY=http://127.0.0.1:3128", create)
        self.assertEqual(create[create.index("--buildkitd-flags") + 1], GC)
        (just,) = self.just_calls()
        self.assertEqual(just["argv"][-2:], [recipe, "pi"])
        self.assertEqual(just["BUILDX_BUILDER"], builder)
        self.assertEqual(just["SANNUX_BUILD_PROXY_URL"], "http://127.0.0.1:3128")
        self.assertEqual(
          just["COMPOSE_FILE"],
          f"{self.projects}/sannux/templates/pi/compose.yml:{OVERRIDE}",
        )
        # The containers go after the build; the cache volume stays.
        after = docker[docker.index(create) + 1 :]
        self.assertIn(["buildx", "rm", "--keep-state", "--force", builder], after)
        self.assertIn(["rm", "--force", f"buildx_buildkit_{builder}0"], after)
        self.assertIn(["rm", "--force", bridge], after)
        self.assertFalse([c for c in docker if c[:2] == ["volume", "rm"]])
        self.assertIn("sannux-build", result.stderr)
        # One build per sandbox at a time: it took the lock before any container.
        self.assertEqual(len(self.flock_calls()), 1)
        self.assertEqual(self.flock_calls()[0], ["-n", "9"])

  def test_leftovers_of_a_killed_build_go_before_the_next_one(self) -> None:
    self.assertEqual(self.build().returncode, 0)
    docker = self.docker_calls()
    before = docker[: docker.index(self.bridge_run())]
    self.assertIn(["buildx", "rm", "--keep-state", "--force", CACHED], before)
    self.assertIn(["rm", "--force", f"{CACHED}-bridge"], before)

  def test_a_build_that_waits_too_long_for_the_lock_stops(self) -> None:
    result = self.build(FAIL_ON="-n")  # busy: the bounded wait runs
    self.assertEqual(result.returncode, 0, result.stderr)  # the fake wait succeeds
    self.assertEqual(self.flock_calls()[1], ["-w", "3600", "9"])
    self.log.unlink()
    self.executable(self.bin / "flock", "#!/bin/sh\nexit 1\n")
    result = self.build()
    self.assertEqual(result.returncode, 69)
    self.assertIn("held the lock too long", result.stderr)
    self.assertEqual(self.docker_calls(), [])
    self.assertEqual(self.just_calls(), [])

  def test_a_throwaway_builder_on_request(self) -> None:
    result = self.build(SANNUX_BUILD_CACHE="0")
    self.assertEqual(result.returncode, 0, result.stderr)
    docker = self.docker_calls()
    (create,) = [c for c in docker if c[:2] == ["buildx", "create"]]
    builder = create[create.index("--name") + 1]
    self.assertRegex(builder, r"^sannux-build-[0-9]+-[0-9]+$")
    self.assertNotIn("--buildkitd-flags", create)
    self.assertIn(["buildx", "rm", "--force", builder], docker)
    self.assertEqual(self.flock_calls(), [])

  def test_reset_empties_the_kept_cache(self) -> None:
    result = self.reset()
    self.assertEqual(result.returncode, 0, result.stderr)
    docker = self.docker_calls()
    self.assertIn(["buildx", "rm", "--force", CACHED], docker)
    self.assertIn(
      ["volume", "rm", "--force", f"buildx_buildkit_{CACHED}0_state"], docker
    )
    self.assertEqual(self.flock_calls(), [["-w", "3600", "9"]])
    # A volume still there afterwards fails it: the caller won't trust the cache.
    self.assertEqual(self.reset(VOLUME_PRESENT="1").returncode, 1)
    # Nothing to empty where builds are unconfined.
    self.log.unlink()
    self.assertEqual(self.reset(SANNUX_BUILD_PROXY="0").returncode, 0)
    self.assertEqual(self.calls(), [])
    self.assertEqual(self.reset(SANNUX_BUILD_SANDBOX="../x").returncode, 1)
    self.assertEqual(self.calls(), [])

  def test_fails_closed_without_the_socket_or_with_a_grant(self) -> None:
    (self.run_dir / "sannux-build/proxy.sock").unlink()
    result = self.build()
    self.assertEqual(result.returncode, 69)
    self.assertIn("no secret-proxy socket", result.stderr)
    self.assertEqual(self.calls(), [])

    self.sandbox("sannux-build-2")
    (self.run_dir / "sannux-build").rmdir()
    (self.run_dir / "sannux-build-2").rename(self.run_dir / "sannux-build")
    # Any grant, minted or signing ones included (no placeholder to spot).
    for used_by in ("host,sannux-build", "sannux-build"):
      with self.subTest(used_by=used_by):
        self.proxy("host,sannux", used_by)
        result = self.build()
        self.assertEqual(result.returncode, 69)
        self.assertIn("is granted a secret", result.stderr)
        self.assertEqual(self.calls(), [])
    # A sandbox whose name only starts the same is someone else's.
    self.proxy("sannux-build-x,host")
    self.assertEqual(self.build().returncode, 0)
    self.log.unlink()

    # `list` failing fails the build.
    self.executable(self.home / ".local/bin/secret-proxy", "#!/bin/sh\nexit 3\n")
    result = self.build()
    self.assertEqual(result.returncode, 69)
    self.assertEqual(self.calls(), [])
    self.proxy()

    result = self.build(SANNUX_BUILD_SANDBOX="../x")
    self.assertEqual(result.returncode, 69)
    self.assertEqual(self.calls(), [])

  def test_a_builder_that_fails_to_start_stops_the_build(self) -> None:
    result = self.build(FAIL_ON="buildx create")
    self.assertEqual(result.returncode, 69)
    self.assertEqual(self.just_calls(), [])
    bridge = self.bridge_run()
    name = bridge[bridge.index("--name") + 1]
    self.assertIn(["rm", "--force", name], self.docker_calls())
    # A kept cache BuildKit couldn't start on goes too.
    volume = f"buildx_buildkit_{CACHED}0_state"
    self.assertIn(["volume", "rm", "--force", volume], self.docker_calls())

  def test_a_failed_build_still_cleans_up_and_keeps_its_status(self) -> None:
    result = self.build(JUST_STATUS="3")
    self.assertEqual(result.returncode, 3)
    self.assertEqual(
      [c[:2] for c in self.docker_calls()][-3:],
      [["buildx", "rm"], ["rm", "--force"], ["rm", "--force"]],
    )

  def test_unconfined_only_off_linux_or_on_request(self) -> None:
    cases: tuple[tuple[dict[str, str], str, str], ...] = (
      ({}, "Darwin", "not Linux"),
      ({"SANNUX_BUILD_PROXY": "0"}, "Linux", "SANNUX_BUILD_PROXY=0"),
      (
        {"SANNUX_BUILD_PROXY": "0", "COMPOSE_FILE": "x.yml"},
        "Linux",
        "SANNUX_BUILD_PROXY=0",
      ),
    )
    for env, system, warning in cases:
      with self.subTest(env=env, system=system):
        self.log.unlink(missing_ok=True)
        self.uname(system)
        result = self.build(**env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.docker_calls(), [])
        (just,) = self.just_calls()
        self.assertIsNone(just["BUILDX_BUILDER"])
        self.assertIn(warning, result.stderr)

  def test_an_inherited_builder_or_compose_file_fails_closed(self) -> None:
    for env in ({"COMPOSE_FILE": "x.yml"}, {"BUILDX_BUILDER": "default"}):
      with self.subTest(env=env):
        result = self.build(**env)
        self.assertEqual(result.returncode, 69)
        self.assertIn("SANNUX_BUILD_PROXY=0", result.stderr)
        self.assertEqual(self.calls(), [])

  def test_runs_never_build_a_missing_image_themselves(self) -> None:
    for args in (
      ("run", "pi"),
      ("shell", "pi"),
      ("up", "pi"),
      ("compose", "pi", "run", "agent"),
    ):
      with self.subTest(args=args):
        result = self.build(*args, IMAGE_PRESENT="0")
        self.assertEqual(result.returncode, 69)
        self.assertIn("sannux build pi", result.stderr)
        self.assertEqual(self.just_calls(), [])
    # Present, or not Linux, or opted out: the run goes on.
    self.assertEqual(self.build("run", "pi").returncode, 0)
    self.assertEqual(
      self.build("compose", "pi", "down", IMAGE_PRESENT="0").returncode, 0
    )
    self.assertEqual(
      self.build("run", "pi", IMAGE_PRESENT="0", SANNUX_BUILD_PROXY="0").returncode, 0
    )
    self.uname("Darwin")
    self.assertEqual(self.build("run", "pi", IMAGE_PRESENT="0").returncode, 0)

  def test_compose_builds_are_refused(self) -> None:
    for args in (("compose", "pi", "build"), ("compose", "pi", "up", "--build")):
      with self.subTest(args=args):
        result = self.build(*args)
        self.assertEqual(result.returncode, 69)
        self.assertIn("sannux build pi", result.stderr)
        self.assertEqual(self.just_calls(), [])
    self.assertEqual(
      self.build("compose", "pi", "build", SANNUX_BUILD_PROXY="0").returncode, 0
    )

  def test_orphans_of_dead_runs_are_swept(self) -> None:
    dead = "sannux-build-999999-1"
    alive = f"sannux-build-{os.getpid()}-2"
    containers = "\n".join((f"{dead}-bridge", f"buildx_buildkit_{alive}0", "unrelated"))
    result = self.build(CONTAINERS=containers)
    self.assertEqual(result.returncode, 0, result.stderr)
    docker = self.docker_calls()
    self.assertIn(["buildx", "rm", "--force", dead], docker)
    self.assertIn(["rm", "--force", f"{dead}-bridge"], docker)
    self.assertNotIn(["buildx", "rm", "--force", alive], docker)


if __name__ == "__main__":
  unittest.main()
