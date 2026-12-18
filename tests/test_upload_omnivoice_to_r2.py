# Copyright (c) 2026 Otávio Miranda

import ast
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/upload_omnivoice_to_r2"


class UploadOmnivoiceToR2KeyTests(unittest.TestCase):
  """The R2 pair comes from secret-proxy's placeholders; a host without the
  binding gets the command that binds it, not a bare 'variable is empty'."""

  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    base = Path(self.tmp.name).resolve()
    self.base = base
    env_file = base / "r2.env"
    env_file.write_text(
      "export R2_ENDPOINT=https://account.r2.example.invalid\n"
      "export R2_BUCKET=bucket\n"
      "export R2_PUBLIC_BASE_URL=https://example.invalid\n"
    )
    (base / "posts").mkdir()
    self.env = {
      **{
        k: v
        for k, v in os.environ.items()
        if k not in ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "OM_PATHS_FILE")
      },
      "OMNIVOICE_ENV_FILE": str(env_file),
      "POSTS_ROOT": str(base / "posts"),
      "NODE_BIN": "/bin/sh",
      "FFPROBE_BIN": "/bin/sh",
      "SECRET_PROXY_BIN": str(base / "missing-secret-proxy"),
    }

  def run_check(self):
    return subprocess.run(  # noqa: S603 (the script under test)
      [SCRIPT, "--check", "some-post"],
      env=self.env,
      capture_output=True,
      text=True,
      check=False,
    )

  def fake_proxy(self, body: str) -> None:
    proxy = self.base / "secret-proxy"
    proxy.write_text(f'#!/bin/sh\n[ "$1" = env ] || exit 2\n{body}')
    proxy.chmod(0o755)
    self.env["SECRET_PROXY_BIN"] = str(proxy)

  def test_no_binding_names_the_fix(self):
    result = self.run_check()
    self.assertEqual(result.returncode, 78, result.stderr)
    self.assertIn("R2_ACCESS_KEY_ID is not set", result.stderr)
    self.assertIn("secret-proxy add -sigv4 R2_SECRET_ACCESS_KEY", result.stderr)

  def test_proxy_without_the_pair_names_the_fix(self):
    self.fake_proxy("echo 'export HTTPS_PROXY=http://127.0.0.1:9'\n")
    result = self.run_check()
    self.assertEqual(result.returncode, 78, result.stderr)
    self.assertIn("secret-proxy add -sigv4", result.stderr)

  def test_bound_pair_passes_the_key_stage(self):
    self.fake_proxy(
      "echo 'export R2_ACCESS_KEY_ID=proxymanagedid'\n"
      "echo 'export R2_SECRET_ACCESS_KEY=proxymanagedsecret'\n"
    )
    result = self.run_check()
    # Past the keys, it stops at the missing post (66), not at a key (78).
    self.assertEqual(result.returncode, 66, result.stderr)
    self.assertIn("Expected exactly one local post", result.stderr)


class StoredSha256Tests(unittest.TestCase):
  """Through secret-proxy, R2's x-amz-meta-sha256 comes back as
  X-Amz-Meta-Sha256 and botocore keeps that case: the "already uploaded" and
  post-upload checks must read the key in any case."""

  def test_reads_metadata_key_in_any_case(self):
    block = re.search(r"<<'PY'\n(.*?)\nPY\n", SCRIPT.read_text(), re.DOTALL)
    assert block
    tree = ast.parse(block[1])
    func = next(
      n
      for n in tree.body
      if isinstance(n, ast.FunctionDef) and n.name == "stored_sha256"
    )
    scope: dict[str, object] = {}
    exec(compile(ast.Module([func], []), str(SCRIPT), "exec"), scope)  # noqa: S102
    stored = scope["stored_sha256"]
    assert callable(stored)
    for key in ("sha256", "Sha256", "SHA256"):
      self.assertEqual(stored({"Metadata": {key: "abc"}}), "abc")
    self.assertIsNone(stored({}))


if __name__ == "__main__":
  unittest.main()
