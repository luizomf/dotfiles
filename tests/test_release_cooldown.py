# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import platform
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/release_cooldown"
SOURCE = REPO / "config/release-cooldown"

# Stands in for npm: `config get/set` on $HOME/.npmrc, nothing else.
FAKE_NPM = """#!/usr/bin/env bash
rc="$HOME/.npmrc"
case "$1 $2" in
  "config get") grep "^$3=" "$rc" 2>/dev/null | cut -d= -f2 || true ;;
  "config set")
    key=${3%%=*}
    { grep -v "^$key=" "$rc" 2>/dev/null || true; echo "$3"; } > "$rc.new"
    mv "$rc.new" "$rc" ;;
  *) exit 9 ;;
esac
"""


class ReleaseCooldownTests(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.home = Path(temporary.name).resolve()
    bin_dir = self.home / "bin"
    bin_dir.mkdir()
    npm = bin_dir / "npm"
    npm.write_text(FAKE_NPM)
    npm.chmod(0o755)
    self.env = {
      "HOME": str(self.home),
      "PATH": f"{bin_dir}:/usr/bin:/bin",
    }
    if platform.system() == "Darwin":
      self.pnpm = self.home / "Library/Preferences/pnpm/config.yaml"
    else:
      self.pnpm = self.home / ".config/pnpm/config.yaml"

  def run_script(self, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(SCRIPT), *args],
      env=self.env,
      capture_output=True,
      text=True,
      check=False,
    )

  def test_apply_sets_every_manager_and_check_passes(self):
    applied = self.run_script("apply")
    self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
    uv = self.home / ".config/uv/uv.toml"
    self.assertEqual(uv.readlink(), SOURCE / "uv.toml")
    self.assertEqual((self.home / ".bunfig.toml").readlink(), SOURCE / "bunfig.toml")
    self.assertEqual((self.home / ".npmrc").read_text(), "min-release-age=7\n")
    self.assertEqual(self.pnpm.read_text(), "minimumReleaseAge: 10080\n")

    checked = self.run_script("check")
    self.assertEqual(checked.returncode, 0, checked.stdout)
    self.assertNotIn("DRIFT", checked.stdout)

  def test_apply_is_idempotent_and_keeps_other_settings(self):
    (self.home / ".npmrc").write_text("//registry.example/:_authToken=x\n")
    self.pnpm.parent.mkdir(parents=True)
    self.pnpm.write_text("storeDir: /tmp/store\nminimumReleaseAge: 60\n")
    self.run_script("apply")
    second = self.run_script("apply")
    self.assertEqual(second.returncode, 0, second.stdout)
    self.assertNotIn(" set ", second.stdout)
    self.assertEqual(
      (self.home / ".npmrc").read_text(),
      "//registry.example/:_authToken=x\nmin-release-age=7\n",
    )
    self.assertEqual(
      self.pnpm.read_text(), "storeDir: /tmp/store\nminimumReleaseAge: 10080\n"
    )

  def test_apply_leaves_a_foreign_uv_config_alone(self):
    uv = self.home / ".config/uv/uv.toml"
    uv.parent.mkdir(parents=True)
    uv.write_text('index-url = "https://example.test"\n')
    result = self.run_script("apply")
    self.assertEqual(result.returncode, 1)
    self.assertIn("merge", result.stdout)
    self.assertFalse(uv.is_symlink())
    self.assertEqual(uv.read_text(), 'index-url = "https://example.test"\n')

  def test_xdg_config_home_moves_uv_bun_and_pnpm(self):
    xdg = self.home / "xdg"
    self.env["XDG_CONFIG_HOME"] = str(xdg)
    self.assertEqual(self.run_script("apply").returncode, 0)
    self.assertTrue((xdg / "uv/uv.toml").is_symlink())
    self.assertTrue((xdg / ".bunfig.toml").is_symlink())
    self.assertTrue((xdg / "pnpm/config.yaml").is_file())

  def test_pnpm_config_link_stays_a_link_and_quoted_keys_go(self):
    real = self.home / "pnpm-real.yaml"
    real.write_text('"minimumReleaseAge": 1\nstoreDir: /tmp/store\n')
    self.pnpm.parent.mkdir(parents=True)
    self.pnpm.symlink_to(real)
    self.assertEqual(self.run_script("apply").returncode, 0)
    self.assertTrue(self.pnpm.is_symlink())
    self.assertEqual(
      real.read_text(), "storeDir: /tmp/store\nminimumReleaseAge: 10080\n"
    )

  def test_check_reports_a_dangling_uv_link(self):
    self.run_script("apply")
    uv = self.home / ".config/uv/uv.toml"
    uv.unlink()
    uv.symlink_to(self.home / "missing" / "uv.toml")
    result = self.run_script("check")
    self.assertEqual(result.returncode, 1)
    self.assertIn("uv    DRIFT", result.stdout)

  def test_check_reports_drift_and_exempt_uv_tools(self):
    self.run_script("apply")
    (self.home / ".npmrc").write_text("min-release-age=0\n")
    receipt = self.home / ".local/share/uv/tools/ruff/uv-receipt.toml"
    receipt.parent.mkdir(parents=True)
    receipt.write_text(
      '[tool]\nrequirements = [{ name = "ruff" }]\n\n'
      "[tool.options]\nexclude-newer-package = { ruff = false }\n"
    )
    result = self.run_script("check")
    self.assertEqual(result.returncode, 1)
    self.assertIn("min-release-age is 0, want 7", result.stdout)
    self.assertIn("tool ruff skips the cooldown", result.stdout)

  def test_source_files_hold_seven_days(self):
    self.assertIn('exclude-newer = "7 days"', (SOURCE / "uv.toml").read_text())
    self.assertIn("minimumReleaseAge = 604800", (SOURCE / "bunfig.toml").read_text())

  def test_install_applies_it_after_the_mason_bootstrap(self):
    # Mason installs exact npm versions; the cooldown would refuse fresh ones.
    source = (REPO / "install.sh").read_text()
    apply = source.index('scripts/release_cooldown" apply')
    self.assertGreater(apply, source.index("settings.tooling').bootstrap()"))
    # Outside the slice test_install_platform runs, which uses the real HOME.
    self.assertGreater(apply, source.index('loginfo "Verificando a instalação..."'))


if __name__ == "__main__":
  unittest.main()
