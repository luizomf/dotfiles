# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import platform
import shutil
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

# Stands in for cargo: only `--version`, failing like a rustup shim with no
# toolchain when FAKE_CARGO_VERSION is empty.
FAKE_CARGO = """#!/usr/bin/env bash
[[ "$1" == --version && -n "$FAKE_CARGO_VERSION" ]] || exit 1
echo "cargo $FAKE_CARGO_VERSION (0000000 2026-01-01)"
"""

CARGO_TABLE = '[registry]\nglobal-min-publish-age = "7 days"\n'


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
    self.cargo = bin_dir / "cargo"
    self.cargo.write_text(FAKE_CARGO)
    self.cargo.chmod(0o755)
    self.cargo_config = self.home / ".cargo/config.toml"
    self.env = {
      "HOME": str(self.home),
      "PATH": f"{bin_dir}:/usr/bin:/bin",
      "FAKE_CARGO_VERSION": "1.100.1",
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
    self.assertEqual(self.cargo_config.read_text(), CARGO_TABLE)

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

  def test_cargo_keeps_other_settings(self):
    self.cargo_config.parent.mkdir()
    cases = {
      "[build]\njobs = 4": "[build]\njobs = 4\n\n" + CARGO_TABLE,
      '[registry] # mine\ndefault = "x"\n\n[build]\njobs = 4\n': (
        '[registry] # mine\nglobal-min-publish-age = "7 days"\n'
        'default = "x"\n\n[build]\njobs = 4\n'
      ),
      '[registry]\n"global-min-publish-age" = "0"\n': CARGO_TABLE,
    }
    for before, after in cases.items():
      with self.subTest(before=before):
        self.cargo_config.write_text(before)
        self.assertEqual(self.run_script("apply").returncode, 0)
        self.assertEqual(self.cargo_config.read_text(), after)
        second = self.run_script("apply")
        self.assertRegex(second.stdout, r"cargo +ok")
        self.assertEqual(self.cargo_config.read_text(), after)

  def test_cargo_leaves_a_shape_it_cannot_edit(self):
    self.cargo_config.parent.mkdir()
    for before in ('registry.default = "x"\n', 'registry = { default = "x" }\n'):
      with self.subTest(before=before):
        self.cargo_config.write_text(before)
        result = self.run_script("apply")
        self.assertEqual(result.returncode, 1)
        self.assertRegex(result.stdout, r"cargo +DRIFT .*by hand")
        self.assertEqual(self.cargo_config.read_text(), before)
    self.cargo_config.write_text('registry.global-min-publish-age = "7 days"\n')
    self.assertEqual(self.run_script("apply").returncode, 0)

  def test_cargo_check_reports_drift(self):
    self.run_script("apply")
    self.cargo_config.write_text('[registry]\nglobal-min-publish-age = "1 day"\n')
    result = self.run_script("check")
    self.assertEqual(result.returncode, 1)
    self.assertRegex(result.stdout, r"cargo +DRIFT .*1 day")

  def test_cargo_home_and_the_legacy_config_file_are_respected(self):
    cargo_home = self.home / "elsewhere"
    self.env["CARGO_HOME"] = str(cargo_home)
    self.assertEqual(self.run_script("apply").returncode, 0)
    self.assertEqual((cargo_home / "config.toml").read_text(), CARGO_TABLE)
    self.assertFalse(self.cargo_config.exists())
    # Cargo reads `config` and ignores `config.toml` when both exist.
    (cargo_home / "config").write_text("")
    self.assertEqual(self.run_script("check").returncode, 1)
    self.assertEqual(self.run_script("apply").returncode, 0)
    self.assertIn(CARGO_TABLE, (cargo_home / "config").read_text())

  def test_check_fails_when_cargo_is_too_old_to_honor_it(self):
    for version, ignored in (("1.90.0", True), ("1.100.1", False), ("2.0.0", False)):
      with self.subTest(version=version):
        self.env["FAKE_CARGO_VERSION"] = version
        self.assertEqual(self.run_script("apply").returncode, 0)
        result = self.run_script("check")
        self.assertEqual(result.returncode, int(ignored), result.stdout)
        self.assertEqual("no effect" in result.stdout, ignored, result.stdout)

  def test_a_shim_without_toolchain_still_gets_the_setting(self):
    self.env["FAKE_CARGO_VERSION"] = ""
    result = self.run_script("apply")
    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    self.assertRegex(result.stdout, r"cargo +set .*version unknown")
    self.assertEqual(self.cargo_config.read_text(), CARGO_TABLE)

  def test_rustup_answers_when_cargo_is_not_on_path(self):
    real = self.home / "toolchain-cargo"
    self.cargo.rename(real)
    rustup = self.cargo.with_name("rustup")
    rustup.write_text(f"#!/usr/bin/env bash\necho '{real}'\n")
    rustup.chmod(0o755)
    self.env["FAKE_CARGO_VERSION"] = "1.90.0"
    result = self.run_script("apply")
    self.assertRegex(result.stdout, r"cargo +set .*1\.90\.0")

  def test_missing_cargo_is_skipped(self):
    if any(shutil.which(tool, path="/usr/bin:/bin") for tool in ("cargo", "rustup")):
      self.skipTest("this system has its own cargo")
    self.cargo.unlink()
    for command in ("apply", "check"):
      result = self.run_script(command)
      self.assertEqual(result.returncode, 0, result.stdout)
      self.assertRegex(result.stdout, r"cargo +skip")
    self.assertFalse(self.cargo_config.exists())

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
