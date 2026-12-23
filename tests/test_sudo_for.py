# Copyright (c) 2026 Otávio Miranda

import calendar
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/sudo_for"
USER = "tester"


class SudoForTests(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    base = Path(self.tmp.name).resolve()
    self.dir = base / "sudoers.d"
    self.dir.mkdir()
    self.own = self.dir / USER
    self.own.write_text(f"{USER} ALL=(ALL) NOPASSWD: /usr/bin/true\n")
    bin_dir = base / "bin"
    bin_dir.mkdir()
    # Fake sudo runs the command as the caller, or wants a password (-n fails);
    # fake visudo can be told to fail.
    (bin_dir / "sudo").write_text(
      '#!/bin/sh\nif [ "$1" = -n ]; then shift; '
      '[ -z "$FAKE_SUDO_LOCKED" ] || exit 1; fi\nexec "$@"\n'
    )
    (bin_dir / "visudo").write_text(
      '#!/bin/sh\n[ -n "$FAKE_VISUDO_FAIL" ] && exit 1\nexit 0\n'
    )
    for name in ("sudo", "visudo"):
      (bin_dir / name).chmod(0o755)
    self.env = {
      **os.environ,
      "PATH": f"{bin_dir}:{os.environ['PATH']}",
      "SUDO_FOR_DIR": str(self.dir),
      "SUDO_FOR_OWNER": f"{os.getuid()}:{os.getgid()}",
      "USER": USER,
    }
    self.grant = self.dir / f"zz-sudo-for-{USER}"

  def run_script(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(SCRIPT), *args],
      env={**self.env, **env},
      capture_output=True,
      text=True,
      check=False,
    )

  def wait_gone(self, path: Path, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
      if not path.exists():
        return True
      time.sleep(0.1)
    return not path.exists()

  def test_grants_then_expires_without_touching_own_file(self):
    result = self.run_script("1s")
    self.assertEqual(result.returncode, 0, result.stderr)
    rule = rf"\n{USER} ALL=\(ALL\) NOTAFTER=\d{{14}}Z NOPASSWD: ALL\n"
    self.assertRegex(self.grant.read_text(), rule)
    self.assertTrue(self.wait_gone(self.grant, 5))
    self.assertEqual(
      self.own.read_text(), f"{USER} ALL=(ALL) NOPASSWD: /usr/bin/true\n"
    )

  def test_rerun_extends_and_old_timer_does_not_cut_it(self):
    self.assertEqual(self.run_script("1s").returncode, 0)
    self.assertEqual(self.run_script("4s").returncode, 0)
    time.sleep(2)
    self.assertTrue(self.grant.exists())
    self.assertTrue(self.wait_gone(self.grant, 5))

  def test_revoke_removes_now(self):
    self.assertEqual(self.run_script("1m").returncode, 0)
    result = self.run_script("--revoke")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertFalse(self.grant.exists())
    self.assertTrue(self.own.exists())

  def test_invalid_validation_installs_nothing(self):
    result = self.run_script("1m", FAKE_VISUDO_FAIL="1")
    self.assertNotEqual(result.returncode, 0)
    self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [USER])

  def test_rejects_bad_duration(self):
    for bad in ("", "abc", "0", "5x", "-3m"):
      result = self.run_script(bad)
      self.assertNotEqual(result.returncode, 0, bad)
    self.assertFalse(self.grant.exists())

  def test_grant_carries_notafter_in_utc(self):
    # sudo itself ends the grant at expiry, so a reboot that kills the
    # timer can't leave it in place (dotfiles#37).
    start = time.time()
    self.assertEqual(self.run_script("1h", TZ="America/Sao_Paulo").returncode, 0)
    stamp = re.search(r"NOTAFTER=(\d{14})Z", self.grant.read_text())
    if stamp is None:
      self.fail(f"no NOTAFTER in {self.grant.read_text()!r}")
    end = calendar.timegm(time.strptime(stamp.group(1), "%Y%m%d%H%M%S"))
    self.assertLessEqual(abs(end - (start + 3600)), 5)
    self.run_script("--revoke")

  @unittest.skipUnless(shutil.which("visudo"), "no visudo")
  def test_real_visudo_accepts_the_grant(self):
    visudo = shutil.which("visudo")
    real = Path(self.tmp.name) / "bin" / "visudo"
    real.write_text(f'#!/bin/sh\nexec {visudo} "$@"\n')
    self.assertEqual(self.run_script("1m").returncode, 0)
    self.assertTrue(self.grant.exists())
    self.run_script("--revoke")

  def write_grant(self, notafter: str = "") -> None:
    rule = f"NOTAFTER={notafter} NOPASSWD: ALL" if notafter else "NOPASSWD: ALL"
    self.grant.write_text(
      f"# expires 2026-01-01 10:00:00 token 1-2-3\n{USER} ALL=(ALL) {rule}\n"
    )

  def test_status_says_expired(self):
    self.write_grant("20260101130000Z")
    out = self.run_script("--status").stdout
    self.assertIn("Expired grant", out)
    self.assertIn("2026-01-01 10:00:00", out)

  def test_status_flags_grant_without_notafter(self):
    self.write_grant()
    self.assertIn("does not enforce", self.run_script("--status").stdout)

  def test_status_without_a_grant_never_asks_a_password(self):
    result = self.run_script("status", FAKE_SUDO_LOCKED="1")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("No temporary grant", result.stdout)

  def test_a_mistake_is_named_and_help_succeeds(self):
    result = self.run_script("10min")
    self.assertEqual(result.returncode, 2)
    self.assertIn("10min", result.stderr)
    self.assertEqual(self.run_script("--help").returncode, 0)

  def test_status_reports_grant(self):
    self.assertEqual(self.run_script("--status").stdout.strip(), "No temporary grant.")
    self.run_script("1m")
    out = self.run_script("--status").stdout
    self.assertIn("Temporary grant", out)
    self.assertNotIn("does not enforce", out)
    self.run_script("--revoke")


if __name__ == "__main__":
  unittest.main()
