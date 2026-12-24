# Copyright (c) 2026 Otávio Miranda
"""scripts/mac_settings against fake defaults, mdutil and sudo: no Mac changes."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/mac_settings"
SHARED = ROOT / "config/macos-settings.list"

DEFAULTS = """\
import os, plistlib, sys
from pathlib import Path
args = sys.argv[1:]
host = args[0] == "-currentHost" and bool(args.pop(0))
action, domain = args[:2]
path = Path(os.environ["STORE"], ("host:" if host else "") + domain.replace("/", "_"))
data = plistlib.loads(path.read_bytes()) if path.exists() else {}
if action == "export":
  sys.stdout.buffer.write(plistlib.dumps(data))
  sys.exit(0)
if domain == os.environ.get("REFUSED"):
  sys.exit(0)
if action == "write":
  data[args[2]] = plistlib.loads(b"<plist>" + args[3].encode() + b"</plist>")
elif action == "delete":
  del data[args[2]]
path.write_bytes(plistlib.dumps(data))
system = Path(domain + ".plist")
if system.is_absolute() and system.exists():
  system.chmod(0o600)  # as sudo defaults does
"""

MDUTIL = """\
#!/bin/sh
case "$1" in
  -s) echo "$2:"; cat "$STORE/index" ;;
  -a) [ "$3" = on ] && word=enabled || word=disabled
    echo "Indexing $word." >"$STORE/index" ;;
esac
"""


class MacSettingsTests(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    base = Path(tmp.name).resolve()
    self.home, self.store, bin_dir = base / "home", base / "store", base / "bin"
    for folder in (self.home, self.store, bin_dir):
      folder.mkdir()
    (base / "defaults.py").write_text(DEFAULTS)
    fakes = {
      "defaults": f'#!/bin/sh\nexec "{sys.executable}" -I "{base}/defaults.py" "$@"\n',
      "mdutil": MDUTIL,
      "sudo": '#!/bin/sh\necho "$@" >>"$STORE/sudo"\nexec "$@"\n',
    }
    for name, text in fakes.items():
      (bin_dir / name).write_text(text)
      (bin_dir / name).chmod(0o755)
    self.list = base / "test.list"
    self.env = {
      **os.environ,
      "HOME": str(self.home),
      "STORE": str(self.store),
      "PATH": f"{bin_dir}:{os.environ['PATH']}",
      "MAC_SETTINGS_TEST": "1",
    }

  def put(self, domain: str, values: dict[str, Any]) -> None:
    (self.store / domain).write_bytes(plistlib.dumps(values))

  def get(self, domain: str) -> dict[str, Any]:
    return plistlib.loads((self.store / domain).read_bytes())

  def run_script(self, *args: str, status: int = 0) -> str:
    result = subprocess.run(  # noqa: S603
      [sys.executable, "-I", str(SCRIPT), *args],
      env=self.env,
      capture_output=True,
      text=True,
      check=False,
    )
    self.assertEqual(result.returncode, status, result.stdout + result.stderr)
    return result.stdout + result.stderr

  def apply(self, text: str, status: int = 0) -> str:
    self.list.write_text(text)
    return self.run_script("apply", str(self.list), status=status)

  def backups(self) -> list[Path]:
    return sorted((self.home / ".local/state/mac-settings").glob("*.list"))

  def test_writes_each_type_and_keeps_the_rest(self):
    self.put("app", {"mine": "kept", "rules": ["old"], "same": 1})
    self.apply(
      "app on bool true\napp size float 0.1\napp 'two words' string '-x <&> 10'\n"
      "app count int 3\napp rules has a\napp rules has b\napp same bool true\n"
      "host:app here int 18\n"
    )
    app = self.get("app")
    self.assertEqual(app["rules"], ["old", "a", "b"])
    self.assertEqual(app["two words"], "-x <&> 10")
    self.assertEqual(repr(app["on"]), "True")
    self.assertEqual((app["size"], app["count"], app["mine"]), (0.1, 3, "kept"))
    self.assertEqual(repr(app["same"]), "1", "it already matched: no write")
    self.assertEqual(self.get("host:app"), {"here": 18})

  def test_a_nested_key_leaves_its_neighbours(self):
    hotkeys = {
      "28": {"enabled": True, "value": {"parameters": [51, 20, 1179648]}},
      "64": {"enabled": True},
    }
    self.put("keys", {"Hot": hotkeys})
    self.apply("keys Hot>28>enabled bool false\nkeys Hot>184>enabled bool false\n")
    hotkeys["28"]["enabled"] = False
    self.assertEqual(self.get("keys"), {"Hot": {**hotkeys, "184": {"enabled": False}}})

  def test_the_backup_puts_everything_back(self):
    before = {
      "text": "line one\nline 'two' <&>",
      "rules": ["old"],
      "n": {"a": {"b": 1.5, "c": b"\x00data"}},
      "day": "10",
    }
    self.put("app", before)
    (self.store / "index").write_text("Indexing enabled.\n")
    self.apply(
      "app text string x\napp rules has new\napp n>a>b float 2\napp n>a>new int 1\n"
      "app fresh int 1\napp day string 11\n@spotlight-index / bool false\n"
    )
    self.assertNotEqual(self.get("app"), before)
    self.assertIn("disabled", (self.store / "index").read_text())
    (backup,) = self.backups()
    self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
    self.run_script("apply", str(backup))
    self.assertEqual(self.get("app"), before)
    self.assertIn("enabled", (self.store / "index").read_text())

  def test_a_refused_write_is_reported_with_its_place(self):
    self.env["REFUSED"] = "locked"
    out = self.apply(
      "[Accessibility > Zoom]\nlocked zoom bool true  # zoom\nfree a int 1\n", status=1
    )
    self.assertIn("1 changed", out)
    refused = out.partition("macOS refused 1")[2]
    self.assertIn("Accessibility > Zoom", refused)
    self.assertNotIn("free a", refused)

  def test_only_system_settings_use_sudo(self):
    self.apply("app a int 1\n")
    self.assertFalse((self.store / "sudo").exists(), "nothing else asks")
    self.apply("/Library/Preferences/up auto bool false\n")
    self.assertIn("defaults write", (self.store / "sudo").read_text())

  def test_a_system_file_keeps_its_permissions(self):
    system = self.store / "Crash Reporter.plist"
    system.touch()
    system.chmod(0o664)
    self.apply(f"'{system.with_suffix('')}' AutoSubmit bool false\n")
    self.assertEqual(system.stat().st_mode & 0o777, 0o664)

  def test_check_changes_nothing_and_knows_macos_defaults(self):
    self.list.write_text("")
    shared = self.run_script("check", status=1)
    self.assertIn("settings differ", shared)
    self.assertNotIn("closeViewZoomMode", shared, "unset is macOS's own default")
    self.assertEqual(list(self.store.iterdir()), [])
    self.assertEqual(self.backups(), [])

  def test_the_local_file_wins(self):
    local = self.home / ".config/mac-settings.list"
    local.parent.mkdir()
    local.write_text("com.apple.dock autohide skip\ncom.apple.dock tilesize float 30\n")
    self.put("com.apple.dock", {"tilesize": 30})
    out = self.run_script("check", status=1)
    self.assertNotIn("com.apple.dock autohide)", out)
    self.assertNotIn("com.apple.dock tilesize)", out)
    self.assertIn("com.apple.dock orientation)", out)

  def test_a_number_kept_as_text_still_matches(self):
    self.put("app", {"idle": "0", "word": "x"})
    self.assertIn("1 changed", self.apply("app idle int 0\napp word int 0\n"))
    self.assertEqual(self.get("app"), {"idle": "0", "word": 0})

  def test_a_broken_list_stops_before_any_write(self):
    for line in ("app b bool yes", "app b number 1", "app b int", "app a int 2"):
      with self.subTest(line=line):
        self.assertIn(":2:", self.apply(f"app a int 1\n{line}\n", status=2))
        self.assertFalse((self.store / "app").exists())

  def test_the_shared_list_applies_once_and_holds_nothing_private(self):
    (self.store / "index").write_text("Indexing enabled.\n")
    self.run_script("apply")
    self.assertIn("\n0 of ", self.run_script("check"))
    self.assertIn("Nothing to change", self.run_script("apply"))
    # A closed loopback port names nobody's host: the one address that may show.
    shared = SHARED.read_text().replace("//127.0.0.1:", "//loopback:")
    self.assertNotRegex(shared, r"/Users/|/home/|gdrive|@\w+\.|\d+\.\d+\.\d+")


if __name__ == "__main__":
  unittest.main()
