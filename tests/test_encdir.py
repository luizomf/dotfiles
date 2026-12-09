# Copyright (c) 2026 Otávio Miranda

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
ENCDIR = REPOSITORY / "scripts" / "encdir"
PASSPHRASE = "test-only-passphrase"  # noqa: S105
GPG = shutil.which("gpg") or "gpg"
GPGCONF = shutil.which("gpgconf") or "gpgconf"
TAR = shutil.which("tar") or "tar"


@unittest.skipUnless(shutil.which("gpg"), "gpg not installed")
class EncdirTests(unittest.TestCase):
  def setUp(self) -> None:
    # Short path: gpg-agent's socket path has a length limit.
    self.root = Path(tempfile.mkdtemp(prefix="encd", dir="/tmp"))
    self.addCleanup(lambda: shutil.rmtree(self.root, ignore_errors=True))
    self.gnupg = self.root / "g"
    self.gnupg.mkdir(mode=0o700)
    self.trashed = self.root / "trashed"
    self.trashed.mkdir()
    bin_dir = self.root / "bin"
    bin_dir.mkdir()
    fake_trash = bin_dir / "trash"
    fake_trash.write_text(f'#!/bin/sh\nmv "$@" "{self.trashed}/"\n')
    fake_trash.chmod(0o755)
    self.cleared = self.root / "cleared"
    fake_pbcopy = bin_dir / "pbcopy"
    fake_pbcopy.write_text(f'#!/bin/sh\ncat >/dev/null; touch "{self.cleared}"\n')
    fake_pbcopy.chmod(0o755)
    self.env = {
      **os.environ,
      "GNUPGHOME": str(self.gnupg),
      "PATH": f"{bin_dir}:{os.environ['PATH']}",
      "ENCDIR_GPG_ARGS": (
        f"--batch --yes --pinentry-mode loopback --passphrase {PASSPHRASE}"
      ),
    }
    self.addCleanup(self.kill_agent)
    self.work = self.root / "work"
    self.src = self.work / "old"
    (self.src / "sub").mkdir(parents=True)
    (self.src / "a.txt").write_text("alpha\n")
    (self.src / "sub" / "b.txt").write_text("beta\n")

  def kill_agent(self) -> None:
    subprocess.run([GPGCONF, "--kill", "all"], env=self.env, check=False)  # noqa: S603

  def make_key(self) -> None:
    subprocess.run(  # noqa: S603
      [
        GPG,
        "--batch",
        "--passphrase",
        "",
        "--quick-gen-key",
        "Encdir Test <encdir@example.invalid>",
        "default",
        "default",
        "never",
      ],
      env=self.env,
      check=True,
      capture_output=True,
    )

  def encdir(self, arg: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(ENCDIR), arg],
      cwd=self.work,
      env=self.env,
      capture_output=True,
      text=True,
      stdin=subprocess.DEVNULL,
      check=False,
    )

  def decrypt(self, archive: Path, *gpg_args: str) -> Path:
    # Without a passphrase, cancel its prompt so gpg falls back to the key.
    gpg_args = gpg_args or ("--pinentry-mode", "cancel")
    out = self.root / "out"
    out.mkdir()
    plain = subprocess.run(  # noqa: S603
      [GPG, "--batch", "-d", *gpg_args, str(archive)],
      env=self.env,
      check=True,
      capture_output=True,
    ).stdout
    subprocess.run([TAR, "-xzf", "-", "-C", str(out)], input=plain, check=True)  # noqa: S603
    return out / "old"

  def test_encrypts_verifies_and_trashes(self):
    self.make_key()
    result = self.encdir("old/")  # trailing slash, as Tab completes it
    self.assertEqual(result.returncode, 0, result.stderr)
    archive = self.work / "old.tar.gz.gpg"
    self.assertTrue(archive.is_file())
    self.assertFalse(self.src.exists())
    self.assertTrue((self.trashed / "old" / "a.txt").is_file())
    restored = self.decrypt(archive)
    self.assertEqual((restored / "sub" / "b.txt").read_text(), "beta\n")
    self.assertTrue(self.cleared.exists(), "clipboard not cleared")

  def test_passphrase_alone_opens_it(self):
    self.make_key()
    self.assertEqual(self.encdir("old").returncode, 0)
    shutil.rmtree(self.gnupg / "private-keys-v1.d")
    self.kill_agent()
    restored = self.decrypt(
      self.work / "old.tar.gz.gpg",
      "--pinentry-mode",
      "loopback",
      "--passphrase",
      PASSPHRASE,
    )
    self.assertEqual((restored / "a.txt").read_text(), "alpha\n")

  def test_failed_encryption_keeps_original(self):
    # No key in the keyring: --default-recipient-self fails.
    result = self.encdir("old")
    self.assertNotEqual(result.returncode, 0)
    self.assertTrue((self.src / "a.txt").is_file())
    self.assertEqual(list(self.trashed.iterdir()), [])
    self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["old"])
    self.assertTrue(self.cleared.exists(), "clipboard not cleared on failure")

  def test_refuses_existing_output_and_dot(self):
    self.make_key()
    (self.work / "old.tar.gz.gpg").write_text("keep me")
    self.assertNotEqual(self.encdir("old").returncode, 0)
    self.assertEqual((self.work / "old.tar.gz.gpg").read_text(), "keep me")
    self.assertNotEqual(self.encdir(".").returncode, 0)
    self.assertTrue(self.src.is_dir())


if __name__ == "__main__":
  unittest.main()
