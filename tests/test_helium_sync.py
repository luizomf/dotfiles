# Copyright (c) 2026 Otávio Miranda
"""scripts/helium-sync between two fake homes, over a fake ssh: no real profile."""

from __future__ import annotations

import fcntl
import json
import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
HERE, PEER = "m132", "m4128"
PROFILE = "Library/Application Support/net.imput.helium"


class HeliumSyncTests(unittest.TestCase):
  def setUp(self):
    temporary = tempfile.TemporaryDirectory(prefix="helium sync ")
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    source = (ROOT / "scripts/helium-sync").read_text(encoding="utf-8")
    for real, fake in {
      "socket.gethostname()": 'os.environ["FAKE_HOST"]',
      'Path("/Applications/Helium.app")': 'Path.home() / "Helium.app"',
      '"/usr/bin/python3"': repr(sys.executable),
    }.items():
      self.assertEqual(source.count(real), 1, real)
      source = source.replace(real, fake)
    self.script = self.root / "helium-sync"
    self.script.write_text(source, encoding="utf-8")
    ssh = self.root / "bin/ssh"
    ssh.parent.mkdir()
    ssh.write_text(
      "#!/bin/sh\n"
      'while [ "$1" = -o ]; do shift 2; done\n'
      f'HOME={shlex.quote(str(self.root))}/"$1" exec /bin/sh -c "$2"\n'
    )
    ssh.chmod(0o755)
    for host in (HERE, PEER):
      (self.root / host / PROFILE / "Default").mkdir(parents=True)
      self.set_version(host, "1.0")
      self.write(host, "Local State", {"session_id": host})
      self.write(
        host,
        "Default/Preferences",
        {
          "profile": {"creation_time": f"created on {host}"},
          "browser": {"window_placement": {"left": host}},
          "account_info": f"private to {host}",
          "helium": {"browser": {"zen_mode": False}, "completed_onboarding": host},
        },
      )

  def set_version(self, host: str, version: str) -> None:
    contents = self.root / host / "Helium.app/Contents"
    contents.mkdir(parents=True, exist_ok=True)
    with (contents / "Info.plist").open("wb") as output:
      plistlib.dump({"CFBundleShortVersionString": version}, output)

  def path(self, host: str, file: str = "Default/Preferences") -> Path:
    return self.root / host / PROFILE / file

  def read(self, host: str, file: str = "Default/Preferences") -> dict[str, Any]:
    return json.loads(self.path(host, file).read_text(encoding="utf-8"))

  def write(self, host: str, file: str, content: dict[str, Any]) -> None:
    self.path(host, file).write_text(json.dumps(content), encoding="utf-8")

  def choose(self, host: str, **settings: Any) -> None:  # noqa: ANN401
    """Change helium.browser settings; None puts one back to its default."""
    content = self.read(host)
    browser = content.setdefault("helium", {}).setdefault("browser", {})
    for name, value in settings.items():
      browser[name] = value
      if value is None:
        del browser[name]
    self.write(host, "Default/Preferences", content)

  def chosen(self, host: str) -> dict[str, Any]:
    return self.read(host).get("helium", {}).get("browser", {})

  def open_helium(
    self, host: str, *, starting: bool = False
  ) -> subprocess.Popen[bytes]:
    """A Helium with the profile's lock, or one from the app that has none yet."""
    program = self.root / "Helium"
    if starting:
      program = self.root / host / "Helium.app/Contents/MacOS/Helium"
      program.parent.mkdir(exist_ok=True)
    if not program.exists():
      program.symlink_to("/bin/sleep")
    process = subprocess.Popen([program, "60"])  # noqa: S603
    self.addCleanup(process.wait)
    self.addCleanup(process.kill)
    if not starting:
      self.path(host, "SingletonLock").symlink_to(f"{host}-{process.pid}")
    return process

  def run_sync(
    self,
    *arguments: str,
    host: str = HERE,
    status: int = 0,
    script: Path | None = None,
  ) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(  # noqa: S603
      [sys.executable, script or self.script, *arguments],
      env={
        **os.environ,
        "HOME": str(self.root / host),
        "FAKE_HOST": f"{host}.local",
        "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
      },
      capture_output=True,
      text=True,
      check=False,
    )
    self.assertEqual(result.returncode, status, result.stdout + result.stderr)
    return result

  def test_first_sync_with_differences_asks_who_wins(self):
    self.choose(HERE, zen_mode=True)
    before = self.path(PEER).read_bytes()
    self.assertIn("--from m132", self.run_sync(status=1).stderr)
    self.assertEqual(self.path(PEER).read_bytes(), before)
    self.run_sync("--from", HERE)
    self.assertEqual(self.chosen(PEER), {"zen_mode": True})

  def test_carries_changes_both_ways_and_nothing_else(self):
    self.run_sync()
    self.choose(HERE, zen_mode=True)
    self.choose(PEER, layout=2)
    self.run_sync()
    for host in (HERE, PEER):
      content = self.read(host)
      self.assertEqual(self.chosen(host), {"zen_mode": True, "layout": 2})
      self.assertEqual(content["browser"]["window_placement"]["left"], host)
      self.assertEqual(content["account_info"], f"private to {host}")
      self.assertEqual(content["helium"]["completed_onboarding"], host)
      self.assertEqual(self.path(host).stat().st_mode & 0o777, 0o600)
    self.assertIn("the same", self.run_sync(host=PEER).stdout)

  def test_a_setting_put_back_to_default_travels(self):
    self.choose(HERE, layout=2)
    self.run_sync("--from", HERE)
    self.choose(PEER, layout=None)
    self.run_sync()
    self.assertNotIn("layout", self.chosen(HERE))

  def test_site_names_with_dots_and_local_state_travel(self):
    self.run_sync()
    content = self.read(PEER)
    zoom = {"x": {"example.com": {"zoom_level": 1.5}}}
    content["partition"] = {"per_host_zoom_levels": zoom}
    self.write(PEER, "Default/Preferences", content)
    self.write(
      PEER, "Local State", {"session_id": PEER, "helium": {"browser": {"density": 1}}}
    )
    self.run_sync()
    self.assertEqual(self.read(HERE)["partition"]["per_host_zoom_levels"], zoom)
    self.assertEqual(
      self.read(HERE, "Local State"),
      {"session_id": HERE, "helium": {"browser": {"density": 1}}},
    )

  def test_open_helium_is_read_not_written_and_catches_up_later(self):
    self.run_sync()
    process = self.open_helium(HERE)
    self.choose(HERE, zen_mode=True)
    self.choose(PEER, layout=2)
    before = self.path(HERE).read_bytes()
    result = self.run_sync()
    self.assertIn("Still due: Helium is open on m132", result.stdout)
    self.assertEqual(self.path(HERE).read_bytes(), before)
    self.assertEqual(self.chosen(PEER), {"zen_mode": True, "layout": 2})
    # Killed, Helium leaves its lock behind: that one must not count as open.
    process.kill()
    process.wait()
    self.run_sync(host=PEER)
    self.assertEqual(self.chosen(HERE), {"zen_mode": True, "layout": 2})

  def test_a_helium_that_is_starting_has_no_lock_and_is_not_written(self):
    self.run_sync()
    process = self.open_helium(PEER, starting=True)
    self.choose(HERE, zen_mode=True)
    before = self.path(PEER).read_bytes()
    self.assertIn("Still due: Helium is open on m4128", self.run_sync().stdout)
    self.assertEqual(self.path(PEER).read_bytes(), before)
    process.kill()
    process.wait()
    self.run_sync()
    self.assertEqual(self.chosen(PEER), {"zen_mode": True})

  def test_a_second_run_on_a_mac_writes_nothing_there(self):
    self.run_sync()
    self.choose(HERE, zen_mode=True)
    before = self.path(PEER).read_bytes()
    for host in (PEER, HERE):
      lock = self.root / host / ".local/state/helium-sync/lock"
      with lock.open("w") as other_run:
        fcntl.flock(other_run, fcntl.LOCK_EX)
        output = self.run_sync().stdout
      self.assertIn("helium-sync is running on " + host, output)
      self.assertEqual(self.path(PEER).read_bytes(), before)
    self.run_sync()
    self.assertEqual(self.chosen(PEER), {"zen_mode": True})
    leftovers = [p.name for p in self.root.rglob("*.helium-sync")]
    self.assertEqual(leftovers, [])

  def test_conflict_goes_to_the_caller_and_stays_decided_while_due(self):
    self.run_sync()
    self.choose(HERE, layout=1)
    self.choose(PEER, layout=2)
    process = self.open_helium(HERE)
    self.assertIn("both changed it: m4128 wins", self.run_sync(host=PEER).stdout)
    self.assertEqual(self.chosen(HERE)["layout"], 1)
    process.kill()
    process.wait()
    # Run from the side that lost: the decision holds.
    self.run_sync(host=HERE)
    self.assertEqual(self.chosen(HERE)["layout"], 2)
    self.assertEqual(self.chosen(PEER)["layout"], 2)

  def test_shortcuts_wait_for_the_same_version(self):
    self.run_sync()
    self.set_version(HERE, "1.1")
    shortcuts = {"34092": {"added": ["Meta+KeyF"]}}
    self.choose(HERE, custom_accelerators=shortcuts, zen_mode=True)
    self.assertIn("Shortcuts due on m4128", self.run_sync().stdout)
    self.assertEqual(self.chosen(PEER), {"zen_mode": True})
    self.set_version(PEER, "1.1")
    self.run_sync()
    self.assertEqual(self.chosen(PEER)["custom_accelerators"], shortcuts)

  def test_a_new_profile_does_not_spread_its_defaults(self):
    self.choose(HERE, layout=2)
    self.run_sync("--from", HERE)
    self.write(PEER, "Default/Preferences", {"profile": {"creation_time": "new"}})
    self.assertIn("new Helium profile", self.run_sync(status=1).stderr)
    self.assertEqual(self.chosen(HERE)["layout"], 2)
    self.run_sync("--from", HERE)
    self.assertEqual(self.chosen(PEER)["layout"], 2)

  def test_a_profile_that_lost_its_settings_does_not_spread_the_loss(self):
    # Like his profile: the layout branch is half of what travels, sites aside.
    many = {f"show_{number}": True for number in range(8)}
    self.choose(HERE, **many)
    content = self.read(HERE)
    content["webkit"] = {"webprefs": {"fonts": {str(n): "x" for n in range(9)}}}
    sites = {f"{n}.example": {"zoom_level": 2, "last_modified": "1"} for n in range(9)}
    content["partition"] = {"per_host_zoom_levels": {"x": sites}}
    self.write(HERE, "Default/Preferences", content)
    self.run_sync("--from", HERE)
    # Clearing every site's zoom is something he does: it travels.
    content = self.read(PEER)
    del content["partition"]
    self.write(PEER, "Default/Preferences", content)
    self.run_sync()
    self.assertNotIn("partition", self.read(HERE))
    # Reset in place: the same profile id, the layout branch gone.
    del content["helium"]
    self.write(PEER, "Default/Preferences", content)
    self.assertIn("m4128 lost 9 of its 18 settings", self.run_sync(status=1).stderr)
    self.assertEqual(self.chosen(HERE), {"zen_mode": False, **many})
    self.run_sync("--from", HERE)
    self.assertEqual(self.chosen(PEER), {"zen_mode": False, **many})

  def test_text_values_and_site_names_are_not_printed(self):
    self.run_sync()
    self.choose(HERE, resolver="https://dns.example/private-id", layout=2)
    content = self.read(HERE)
    zoom = {"x": {"private-id.example": {"zoom_level": 1.5}}}
    content["partition"] = {"per_host_zoom_levels": zoom}
    self.write(HERE, "Default/Preferences", content)
    for arguments in (["--dry-run"], []):
      result = self.run_sync(*arguments)
      self.assertIn("layout: default -> 2", result.stdout)
      self.assertIn("resolver: default -> (set)", result.stdout)
      self.assertIn("per_host_zoom_levels.(a site): default -> 1.5", result.stdout)
      self.assertNotIn("private-id", result.stdout + result.stderr)
    self.assertEqual(self.chosen(PEER)["resolver"], "https://dns.example/private-id")

  def test_dry_run_writes_nothing(self):
    self.run_sync()
    self.choose(HERE, zen_mode=True)
    files = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
    self.assertIn("zen_mode: false -> true", self.run_sync("--dry-run").stdout)
    after = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
    self.assertEqual(after, files)

  def test_printed_undo_restores_the_files(self):
    self.run_sync()
    before = self.path(PEER).read_bytes()
    self.choose(HERE, zen_mode=True)
    output = self.run_sync().stdout
    self.assertNotEqual(self.path(PEER).read_bytes(), before)
    undo = next(line for line in output.splitlines() if "cp -R" in line)
    subprocess.run(["/bin/sh", "-c", undo], check=True)  # noqa: S603
    self.assertEqual(self.path(PEER).read_bytes(), before)

  def test_unreachable_peer_fails_and_a_mac_without_helium_does_not(self):
    (self.root / "bin/ssh").write_text("#!/bin/sh\necho no route >&2\nexit 255\n")
    self.assertIn("m4128: no route", self.run_sync(status=1).stderr)
    self.path(HERE).unlink()
    self.run_sync(status=1)

  def test_a_peer_that_stops_answering_fails_the_run_instead_of_hanging_it(self):
    (self.root / "bin/ssh").write_text("#!/bin/sh\nexec sleep 30\n")
    source = self.script.read_text(encoding="utf-8")
    self.assertEqual(source.count("TIMEOUT = 60"), 1)
    impatient = self.root / "helium-sync-impatient"
    impatient.write_text(
      source.replace("TIMEOUT = 60", "TIMEOUT = 1"), encoding="utf-8"
    )
    result = self.run_sync(status=1, script=impatient)
    self.assertIn("m4128: no answer in 1 seconds", result.stderr)

  def test_nothing_happens_without_a_profile(self):
    self.path(PEER).unlink()
    self.assertIn("No Helium profile on m4128", self.run_sync().stdout)


if __name__ == "__main__":
  unittest.main()
