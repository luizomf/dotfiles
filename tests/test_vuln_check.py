# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts/vuln_check"

FAKE_NPM = """#!/usr/bin/env bash
cat <<'JSON'
{"dependencies": {"prettier": {"version": "3.0.0"}, "npm": {"version": "12.0.0"}}}
JSON
"""
FAKE_UV = """#!/usr/bin/env bash
printf 'ruff v0.1.0\\n- ruff\\nmypy v2.0.0\\n- mypy\\n'
"""


def vuln(
  ident: str, ecosystem: str, name: str, fixed: str, level: str
) -> dict[str, Any]:
  return {
    "id": ident,
    "aliases": [],
    "database_specific": {"severity": level},
    "affected": [
      {
        "package": {"ecosystem": ecosystem, "name": name},
        "ranges": [{"events": [{"introduced": "0"}, {"fixed": fixed}]}],
      }
    ],
  }


VULNS: dict[str, dict[str, Any]] = {
  "GHSA-ruff": vuln("GHSA-ruff", "PyPI", "ruff", "0.2.0", "HIGH"),
  "GHSA-nofix": {**vuln("GHSA-nofix", "npm", "npm", "9.0.0", "LOW"), "affected": []},
  "GHSA-old": vuln("GHSA-old", "npm", "prettier", "2.0.0", "LOW"),
}
# What the OSV batch endpoint answers, per query in order: npm packages first.
BATCH = {"prettier": ["GHSA-old"], "npm": ["GHSA-nofix"], "ruff": ["GHSA-ruff"]}


class Osv(BaseHTTPRequestHandler):
  def reply(self, body: dict[str, Any]) -> None:
    data = json.dumps(body).encode()
    self.send_response(200)
    self.send_header("Content-Length", str(len(data)))
    self.end_headers()
    self.wfile.write(data)

  def do_POST(self):
    size = int(self.headers["Content-Length"])
    queries = json.loads(self.rfile.read(size))["queries"]
    results = [
      {"vulns": [{"id": i} for i in BATCH.get(q["package"]["name"], [])]}
      for q in queries
    ]
    self.reply({"results": results})

  def do_GET(self):
    self.reply(VULNS[self.path.rsplit("/", 1)[1]])

  def log_message(self, format: str, *args: object) -> None:  # noqa: A002
    pass


class VulnCheckTests(unittest.TestCase):
  def run_script(
    self, url: str, *, tools: bool = True
  ) -> subprocess.CompletedProcess[str]:
    with tempfile.TemporaryDirectory() as temporary:
      root = Path(temporary)
      if tools:
        for name, body in (("npm", FAKE_NPM), ("uv", FAKE_UV)):
          (root / name).write_text(body)
          (root / name).chmod(0o755)
      return subprocess.run(  # noqa: S603
        ["/usr/bin/env", "python3", "-I", str(SCRIPT)],
        env={"PATH": f"{root}:/usr/bin:/bin", "VULN_CHECK_OSV_URL": url},
        capture_output=True,
        text=True,
        check=False,
      )

  def test_reports_only_findings_with_a_newer_fix(self):
    server = HTTPServer(("127.0.0.1", 0), Osv)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    self.addCleanup(server.server_close)
    self.addCleanup(server.shutdown)
    result = self.run_script(f"http://127.0.0.1:{server.server_port}")
    self.assertEqual(result.returncode, 0, result.stderr)
    # prettier 3.0.0 is past its 2.0.0 fix and npm has no fix: neither shows.
    self.assertEqual(
      result.stdout,
      "vuln_check: ruff 0.1.0 -> fixed in 0.2.0 [HIGH] https://osv.dev/GHSA-ruff\n",
    )

  def test_fails_open_when_the_network_is_down(self):
    result = self.run_script("http://127.0.0.1:9")
    self.assertEqual(result.returncode, 0)
    self.assertEqual(result.stdout, "")
    self.assertIn("skipped", result.stderr)

  def test_is_silent_without_npm_or_uv(self):
    result = self.run_script("http://127.0.0.1:9", tools=False)
    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


if __name__ == "__main__":
  unittest.main()
