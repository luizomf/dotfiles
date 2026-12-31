# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import functools
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPOSITORY = Path(__file__).resolve().parents[1]
GUARD = REPOSITORY / "scripts/agent_command_guard"
# It loads its shell parser from scripts/agent_delete_guard, so a change there
# runs these tests too.
NAMES = (
  "grep -oE '^(export )?[A-Za-z_][A-Za-z0-9_]*='"  # the names-only filter it teaches
)


def decide(
  command: str = "",
  cwd: Path = REPOSITORY,
  env: dict[str, str] | None = None,
  file_path: str = "",
) -> str:
  """Return the deny reason, or "" when the hook lets the call run."""
  tool_input = {"command": command} if command else {"file_path": file_path}
  # Safe: runs the guard itself, which only reads the command.
  result = subprocess.run(  # noqa: S603
    [sys.executable, str(GUARD)],
    input=json.dumps({"tool_input": tool_input, "cwd": str(cwd)}),
    env={**os.environ, **(env or {})},
    capture_output=True,
    text=True,
    check=True,
  )
  if not result.stdout.strip():
    return ""
  output = json.loads(result.stdout)["hookSpecificOutput"]
  assert output["permissionDecision"] == "deny"
  return output["permissionDecisionReason"]


@functools.cache
def load_guard() -> Any:  # noqa: ANN401
  """The guard as a module, to judge many commands or env file lines fast."""
  sys.dont_write_bytecode = True
  loader = importlib.machinery.SourceFileLoader("agent_command_guard", str(GUARD))
  spec = importlib.util.spec_from_loader(loader.name, loader)
  assert spec is not None
  module = importlib.util.module_from_spec(spec)
  sys.modules[loader.name] = module
  loader.exec_module(module)
  return module


def setUpModule() -> None:
  """An `ssh` that reaches nothing. Under FAKE_HOST it is a host whose home is
  that directory: it runs the command there."""
  temporary = tempfile.TemporaryDirectory(prefix="agent guard ssh ")
  unittest.addModuleCleanup(temporary.cleanup)
  ssh = Path(temporary.name) / "ssh"
  ssh.write_text(
    '#!/bin/sh\n[ -n "$FAKE_HOST" ] || exit 255\n'
    'echo "$@" >>"$FAKE_HOST/asked"\n'
    'for last; do :; done; cd "$FAKE_HOST" && HOME=$FAKE_HOST exec sh -c "$last"\n'
  )
  ssh.chmod(0o755)
  path = os.pathsep.join((temporary.name, os.environ["PATH"]))
  patch = mock.patch.dict(os.environ, PATH=path)
  patch.start()
  unittest.addModuleCleanup(patch.stop)


class KillTestCase(unittest.TestCase):
  def judge(self, command: str, platform: str = "darwin") -> str:
    """The deny reason if this ran on `platform`, or ""."""
    with mock.patch.object(sys, "platform", platform):
      return load_guard().judge(command, REPOSITORY) or ""

  def assert_judged_whole(self, command: str, platform: str = "darwin") -> None:
    """The guard read all of the command. A rule that crashes lets everything
    through, so "" may mean either; a kill added at the end tells them apart."""
    self.assertIn(
      "`killall canary`", self.judge(f"{command}\nkillall canary", platform)
    )

  def assert_allowed(self, command: str, platform: str = "darwin") -> None:
    self.assertEqual(self.judge(command, platform), "")
    self.assert_judged_whole(command, platform)


class SecretTests(unittest.TestCase):
  def test_blocks_commands_that_print_secret_values(self):
    for command in (
      "env",
      "env -u FAKE_NAME",
      "printenv",
      "printenv FAKE_API_KEY",
      "printenv | grep -i proxy",
      "env | grep TOKEN",
      "env | sort",
      "sudo env",
      "rtk env",
      "export",
      "export -p",
      "declare -px",
      "set",
      "declare -p FAKE_TOKEN",
      'echo "$FAKE_API_KEY"',
      "echo ${FAKE_TOKEN}",
      'printf "%s\\n" "${FAKE_SECRET:0:8}"',
      "security find-generic-password -a me -s fake -w",
      "security find-internet-password -s example.com -w | head -1",
      "security find-generic-password -s fake -g >/dev/null",
      "systemd-creds --user decrypt --name=fake_NAME ~/.config/fake/creds/NAME -",
      "systemd-creds decrypt /etc/fake.cred",
      "tmux show-environment",
      "tmux showenv -g",
      "tmux show-environment -g FAKE_TOKEN",
      "docker inspect web",
      "docker volume inspect data",
      "docker volume inspect -f '{{json .Options}}' data",
      "docker volume inspect -f '{{.Options.o}}' data",
      "docker inspect --type volume data",
      "ssh m4128 'docker volume inspect immich_nas-uploads'",
      "docker container inspect web",
      "podman inspect web",
      "docker inspect -f '{{json .Config}}' web",
      "docker inspect --format='{{.Config.Env}}' web",
      "docker compose config",
      "docker exec web printenv FAKE_API_KEY",
      "docker exec -it -u root web env",
      "ssh host 'printenv FAKE_TOKEN'",
      "ssh -p 2222 host cat .env",
      "bash -c 'cat .env'",
      "cat .env",
      "cat ./app/.env.local",
      "cat prod.env",
      "less .env",
      "head -n 5 .env",
      "tail .env.production",
      "grep KEY .env",
      "rg TOKEN .env",
      "diff .env .env.example",
      "cat < .env",
      "cat ~/.codex/auth.json",
      "jq . ~/.pi/agent/auth.json",
      "jq -r .token auth.json",
      "cat ~/.config/gh/hosts.yml",
      "cat /etc/fedora-network.cred",
      "sudo cat /etc/credstore/app",
      "cat ~/.netrc",
      "cat ~/.ssh/id_ed25519",
      "cd /tmp && cat .env",
      "grep THRESHOLD guard.env",
      "env 2>&1",
      "env 2>/dev/null | sort",
      "sudo env 2>&1",
      "env </dev/null",
      'echo "$(cat .env)"',
      'echo "token=$(printenv FAKE_TOKEN)"',
      'echo "$(security find-generic-password -s fake -w)"',
      "sed -n 1,5p .env",
      "awk '{print}' .env",
      "sort .env",
      "cut -d= -f2- .env",
      "base64 .env",
      "cat ./.env*",
      "env | sed -n 1,50p",
      "env | awk -F= '{print $2}'",
      "env | cut -d= -f2",
      "printenv FAKE_TOKEN | cut -c1-8",
      "security find-generic-password -s fake -w | tr -d '\\n'",
      "docker inspect web | jq .",
      "docker inspect -f '{{.Config}}' web",
      "cut -d= -f1 ~/.config/gh/hosts.yml",
      "gh auth token",
      "gh auth status --show-token",
      "cred run FAKE_TOKEN -- printenv FAKE_TOKEN",
      "cred-keychain run FAKE_TOKEN=x -- printenv FAKE_TOKEN",
      "cred run FAKE_TOKEN -- env",
      "docker compose exec web env",
      "docker compose -f compose.prod.yml config",
      "docker compose run --rm web env",
      "cat ~/.claude/.credentials.json",
      "ssh host bash <<'EOF'\ncat /srv/app/.env\nEOF",
      "ssh host -- printenv FAKE_TOKEN",
      "ssh user@host -p 2222 'cat .env'",
      "cat .env > /dev/stderr",
      "{ echo head; security find-generic-password -s x -w; }",
      "(cat .env; echo) | sort",
      "{ env; } 2>/dev/null",
      '{ cat .env; grep -E "(a|b)" x >/dev/null; }',
      "grep -E '^PORT=|^' .env",
      'D=$(dirname "$(realpath x)"); echo "$(cat .env)"',
      "grep -A99 '^PORT=' .env",
      "grep --context=99 '^PORT=' .env",
      "env | grep -A200 '^HOME='",
      "grep -E 'FAKE_VERSION|^' .env",
      "grep 'FAKE_VERSION\\|' .env",
      "grep -E '(FAKE_VERSION)?' .env",
      "grep -E 'DB_HOST|DB_USER|' .env",
      "time (cat .env)",
      "time { cat .env; }",
      "grep -oE '^[A-Z_]+|[^=]+$' .env",
      "grep -oP '^\\D*' .env",
      "cut -d' ' -f1 --output-delimiter== .env",
      "awk -F= '{print $1}' OFS== FS=: .env",
      "sed 's/=.*//;N;s/x/y/' .env",
      "sed --expression=p 's/=.*//' .env",
      "env | grep -E '^HOME=|.'",
      "grep '^PORT=\\|TOKEN' .env",
      "(cat .env; echo x >/dev/null)",
      "( (cat .env) )",
      "grep -o '^[[:print:]]*' .env",
      "grep -o '^[ -~]*' .env",
      "grep DATABASE_URL .env",
      "cut -d= -f1 --complement .env",
      "awk -F= '{print $1} END{print}' .env",
      "printenv PGPASSWORD",
      "grep -vE 'PASSWORD|SECRET|KEY' .env",
      "grep -i immich .env",
      "grep -E 'FAKE_TOKEN|URL' .env",
      "env | grep -i omnews",
      "docker exec web env | grep -i -E 'signup|invit'",
      "ls; cat .env",
      "echo hi\ncat .env",
    ):
      with self.subTest(command=command):
        self.assertTrue(decide(command).startswith("Blocked"), command)

  def test_lets_through_what_shows_no_value(self):
    for command in (
      "awk 'BEGIN{for (k in ENVIRON) print k}'",
      "ssh host \"awk 'BEGIN{for (k in ENVIRON) print k}'\"",
      f"env | {NAMES}",
      "env | grep -oE '^[A-Za-z_][A-Za-z0-9_]*='",
      "env | grep -oE '^\\w+='",
      "env | grep -oE '^[_0-9][A-Z]*='",
      f"env | {NAMES} | sort | grep -i proxy",
      f"{NAMES} .env",
      f"cat .env | {NAMES}",
      f"tmux show-environment | {NAMES}",
      f"docker inspect -f '{{{{range .Config.Env}}}}{{{{println .}}}}' web | {NAMES}",
      "env -u FAKE_NAME some-command --flag",
      "env FAKE_VAR=1 some-command",
      "env -i PATH=/usr/bin true",
      "command -v env",
      "which printenv",
      "printenv PATH",
      "printenv HOME SHELL",
      "env | wc -l",
      "env > /tmp/env.txt",
      "printenv | grep -c TOKEN",
      "env | grep -q FAKE_TOKEN && echo yes",
      "export FAKE_VAR=1",
      "export PATH=$HOME/bin:$PATH",
      "declare -A map",
      "set -euo pipefail",
      'echo "$PATH"',
      'echo "$SSH_AUTH_SOCK"',
      'echo "${#FAKE_API_KEY}"',
      'echo "${FAKE_API_KEY:+set}"',
      'echo "$TOKENIZERS_PARALLELISM"',
      '[ -n "$FAKE_API_KEY" ] && echo set',
      'printf "%s" "$FAKE_TOKEN" | cred set FAKE_TOKEN',
      'printf "%s" "$FAKE_TOKEN" | wc -c',
      'echo "export FAKE_TOKEN=$FAKE_TOKEN" >> ~/.scratch-profile',
      "secret-proxy check FAKE_API_KEY",
      "cred run FAKE_TOKEN -- some-command",
      "cred list",
      'curl -H "Authorization: Bearer $FAKE_API_KEY" https://example.com',
      'TOKEN=$(security find-generic-password -a "$USER" -s fake -w) some-command',
      "security find-generic-password -s fake >/dev/null && echo found",
      "security find-generic-password -s fake -w | wc -c",
      "security find-generic-password -s fake -w > /dev/null",
      "systemd-creds --user decrypt --name=fake_NAME fake.cred - | wc -c",
      "systemd-creds --user decrypt fake.cred /run/user/1000/fake.out",
      "systemd-creds --user encrypt --name=fake - fake.cred",
      "tmux show-environment -g TERM",
      "docker inspect -f '{{.State.Status}}' web",
      "docker volume inspect -f '{{.Name}} {{.Options.device}}' data",
      "docker volume ls",
      "docker inspect --format '{{json .State}}' web",
      "docker compose config --services",
      "docker compose config -q",
      "docker exec web ls /app",
      "docker ps",
      "ssh host uptime",
      "cat .env.example",
      "cat .env.sample .env.template",
      "cat example.env",
      "grep -c . .env",
      "grep -l FAKE_TOKEN .env",
      "wc -l .env",
      "jq keys ~/.codex/auth.json",
      "jq 'paths | map(tostring) | join(\".\")' auth.json",
      "set -a; . ./.env; set +a; some-command",
      "cat inventory/hosts.yml",
      "cat ~/.ssh/id_ed25519.pub",
      "cat /etc/hosts",
      "cat README.md",
      "grep -n '^IMMICH_VERSION=' .env",
      "grep '^PORT=' .env",
      "env | grep '^HOME='",
      "grep -o '^[A-Z_]*=' .env",
      "grep -oE '^[A-Z_]+=' .env",
      "sed -i.bak 's/^PORT=.*/PORT=8080/' .env",
      "{ printf 'PASS='; security find-generic-password -s x -w; } | ssh h 'cat >f'",
      '{ echo head; echo "$(security find-generic-password -s x -w)"; } > out.csv',
      'v=$(security find-generic-password -s x -w); echo "t=$(date +%T)"',
      "(printenv FAKE_TOKEN; echo) | wc -c",
      '{ cat .env; echo "(x)"; } >/dev/null',
      "grep '^export PORT=' x.env",
      "if true; then cat .env; fi > /dev/null",
      "for i in 1 2; do cat .env; done > /dev/null",
      "{ { cat .env; }; } > /dev/null",
      'echo "$API_KEY_FILE $TOKEN_URL $CREDENTIALS_DIRECTORY"',
      "docker inspect --type network bridge",
      "cat /etc/accreditation.txt",
      "gh auth status",
      'echo "$(date)"',
      "grep -E '^(UPLOAD_LOCATION|DB_DATA_LOCATION)' .env",
      "grep -rn inkling ~/.config/*.env",
      "env | grep -o '^IMMICH[A-Z_]*'",
      "tmux show-environment | grep OMXTERM_PANE",
      'for pass in 1 2; do echo "run $pass"; done',
      'for key in a b; do echo "${key}"; done',
      'git commit -m "guard: block cat .env and printenv KEY" -- scripts/x',
      "cat > notes.txt <<'EOF'\ncat .env\nprintenv FAKE_TOKEN\nEOF",
      "python3 - <<'EOF'\nprint('env')\nEOF",
      "grep -rn 'printenv' scripts",
      "echo 'unbalanced",
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command), "", command)

  def test_name_filters_that_print_a_multi_line_value_block(self):
    # They print whole any line without `=`: the rest of a PEM key (dotfiles#44).
    for command in (
      "env | cut -d= -f1",
      "env | cut -d= -f1 | sort",
      "env | cut -d= -f1 | grep -i proxy",
      "printenv | cut -d= -f1",
      "tmux show-environment | cut -d= -f1",
      "ssh host 'env | cut -d= -f1'",
      "cut -d= -f1 .env",
      "cat .env | cut -d= -f1",
      "sed 's/=.*//' .env",
      "awk -F= '{print $1}' .env",
      "env | sed 's/=.*//'",
      "env | awk -F= '{print $1}'",
      "sed 's/=.*/=<redacted>/' .env",
      "head -5 .env | sed 's/=.*/=…/'",
      "sed -n 's/=.*//p' .env",
      "grep -Eo '^[^#=]*=' host.env",
      "docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' web | cut -d= -f1",
      "grep -oE '^[^=]+' .env",
      "grep -oE '^[A-Za-z0-9_+/]+' .env",
      "env | grep -oE '^[A-Za-z_]+'",
      "env | grep -oE '^[0-Z]*='",
      "env | grep -oE '^ABC[a-][0-Z]*'",
    ):
      with self.subTest(command=command):
        self.assertTrue(decide(command).startswith("Blocked"), command)

  def test_the_hinted_ways_to_list_names_show_no_value(self):
    # Run what the messages say, on a value with several lines.
    pem = "-----BEGIN KEY-----\nZmFrZQ+/abcDEF\nc2VjcmV0\n-----END KEY-----"
    env = {"PATH": os.environ["PATH"], "FAKE_KEY": pem, "FAKE_PORT": "80"}
    reason = decide("env")
    from_env = re.search(r"Names only: `(.+?)`", reason)
    from_file = re.search(r"Its names: `(.+?) FILE`", decide("cat .env"))
    if from_env is None or from_file is None:
      self.fail(reason)
    with tempfile.TemporaryDirectory() as tmp:
      path = Path(tmp) / "fake.env"
      path.write_text(f'export FAKE_PORT=80\nFAKE_KEY="{pem}"\n', encoding="utf-8")
      for command in (from_env[1], f"{from_file[1]} {path}"):
        with self.subTest(command=command):
          self.assertEqual(decide(command), "")
          # Safe: the guard's own hint, run on this test's dummy values.
          out = subprocess.run(  # noqa: S603
            ["/bin/bash", "-c", command],
            env=env,
            capture_output=True,
            text=True,
            check=True,
          ).stdout
          names = {
            line.removeprefix("export ").rstrip("=") for line in out.splitlines()
          }
          self.assertLessEqual({"FAKE_KEY", "FAKE_PORT"}, names)
          self.assertFalse([n for n in names if not re.fullmatch(r"\w+", n)])
          self.assertNotIn("c2VjcmV0", out)

  def test_messages_teach_the_safe_alternative(self):
    reason = decide("printenv FAKE_API_KEY")
    self.assertIn("for (k in ENVIRON) print k", reason)
    self.assertIn("secret-proxy check NAME", reason)
    self.assertIn("cred run NAME -- COMMAND", reason)
    self.assertIn(f"{NAMES} FILE", decide("cat .env"))
    self.assertIn("$(security", decide("security find-generic-password -s x -w"))

  def test_read_tool_on_credential_files(self):
    self.assertIn("Blocked", decide(file_path=str(Path.home() / ".codex/auth.json")))
    self.assertIn("Blocked", decide(file_path="/srv/app/.env"))
    self.assertEqual(decide(file_path="/srv/app/.env.example"), "")
    self.assertEqual(decide(file_path=str(GUARD)), "")


# Fake credential material, built here so no real-looking secret sits in git.
NOISE = "".join(
  chr(65 + (i * 7) % 26) + chr(97 + (i * 5) % 26) + str(i % 10) for i in range(16)
)


class VariableCommandTests(unittest.TestCase):
  """bash splits an unquoted variable, so one can hold a whole command."""

  def test_reads_the_command_a_variable_holds(self):
    for command in (
      'C="printenv FAKE_API_KEY"; $C',
      "C=printenv; $C FAKE_API_KEY",
      'C="printenv FAKE_API_KEY"; eval "$C"',
      'C="printenv FAKE_API_KEY"; bash -c "$C"',
      'A=(printenv FAKE_API_KEY); "${A[@]}"',
      'case "$1" in\n  (a) echo hi ;;\n  (b) printenv FAKE_API_KEY ;;\nesac',
      "echo usage: function NAME\nprintenv FAKE_API_KEY",
      'F="notes.md auth.json"; cat $F',
      'F=(notes.md auth.json); cat "${F[@]}"',
      'K="kill -9 1"; $K',
      'K="kill -9"; sudo $K 1',
      "K=(kill -9 1)\n${K[@]}",
      'X="-f node"; pkill $X',
      "if true; then K=killall; $K node; fi",
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", decide(command))

  def test_shows_names_and_never_a_value(self):
    with mock.patch.dict(os.environ, {"FAKE_API_KEY": "hunter2"}):
      reason = decide('X="$FAKE_API_KEY x"; C="echo $FAKE_API_KEY"; $C $X')
    self.assertIn("Blocked:", reason)
    self.assertNotIn("hunter2", reason)

  def test_allows_ordinary_variables(self):
    for command in (
      'G="git status"; $G --short',
      'F="a.py b.py"; cat $F',
      'M="kill -9 1"; echo "$M"',
      'M="use printenv FAKE_API_KEY"; git commit -m "$M" -- a.py',
      "P=4242; kill $P",
      'P=$(pgrep -f "scripts/drill -F"); kill ${(f)P}',
      'P=($(pgrep -f "scripts/drill -F")); kill "${P[@]}"',
      "for K in a b; do $K 1; done",
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command), "")


class EnvFileContentTests(unittest.TestCase):
  """Env files are judged by their settings, read in-process, never printed."""

  guard: Any = None

  @classmethod
  def setUpClass(cls) -> None:
    cls.guard = load_guard()

  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    self.dir = Path(self.tmp.name)

  def write(self, name: str, text: str) -> Path:
    path = self.dir / name
    path.write_text(text)
    return path

  def test_harmless_lines(self):
    for line in (
      "# fake host settings",
      "# configuração do host",
      "export APP_HOST=box",
      "APP_PORT=8080",
      'APP_ROOT="${HOME}/app"',
      "ARCHIVE_ID=0123456789abcdef0123456789abcdef",
      "GIT_COMMIT=0123456789abcdef0123456789abcdef01234567",
      ': "${CACHE_DIR:=/tmp/cache}"',
      "export APP_HOST APP_PORT",
      "TZ=America/Sao_Paulo",
      "SSH_AUTH_SOCK=/tmp/agent.sock",
      "PASSWORD_FILE=/run/secrets/db",
      "host: box",
      "MAX_TOKENS=4096",
      "TMUX_SESSION=main",
      "AUTH_ENABLED=true",
      "AUTH_METHOD=oidc",
      "SESSION_TIMEOUT=3600",
      "GPIO_PIN_COUNT=17",
      "OPENAI_API_KEY=proxymanaged",
      "FAKE_API_KEY=",
      "FAKE_API_KEY=${OTHER_KEY}",
      'FAKE_API_KEY="$(security find-generic-password -s fake -w)"',
      "LANG=sk_SK.UTF-8",
      "REGION=ASIA",
      "PKG=sk-learn",
      "MODEL=claude-sonnet-4-5-20250929",
      "HOST=my-nas-01.tail1234.ts.net",
      "S3_BUCKET=my-backups-2024-homelab-01",
      "WALLPAPER=IMG_20240101_123456789.jpg",
      "IMAGE=ghcr.io/x/y@sha256:" + "0123456789abcdef" * 4,
      "COMPASS_HEADING=north",
      '[ -x "$HOME/.local/bin/secret-proxy" ] && eval x',
      'echo "basic setup done"',
      "# ANTHROPIC_API_KEY=sk-ant-...",
      "FAKE_API_KEY=<your key here>",
      "# Database password is read from the keychain",
      "DESCRIPTION=Password reset service",
      "TITLE=Bearer of good news",
      "TOKENIZER=cl100k_base",
      "FTP_PASSIVE=true",
      "PASSENGER_APP_ENV=production",
      "HOTKEY=ctrl+a",
      "MAX_CONTEXT_TOKENS=1000000",
      "OTP_ENABLED=false",
      "PATH=/opt/hf_cache_directory_models/bin",
      "ZONE=ASIA_PACIFIC_SOUTHEAST_1",
      "PKG=sk-learn-contrib-extras-2",
      "LINK=https://example.com/docs?page=2",
      "CERT_SHA256=" + ":".join(f"{i * 37 % 256:02X}" for i in range(32)),
    ):
      with self.subTest(line=line):
        self.assertFalse(self.guard.secret_line(line))

  def test_secret_lines(self):
    for line in (
      "FAKE_API_KEY=x",
      "export FAKE_TOKEN=x",
      ': "${FAKE_PASSWORD:=x}"',
      "OPENAI=sk-" + NOISE[:20],
      "GH=ghp_" + NOISE[:20],
      f"BLOB={NOISE}",
      f"NEUTRAL={NOISE[:12]}/{NOISE[12:24]}+x",
      "DB=postgres://user:fakepass@db/app",
      'MULTI="first line',
      "DB_PWD=x",
      "ADMIN_PW=x",
      "X_SALT=x",
      "KEY=x",
      "DBPASS=x",
      "ROOTPW=x",
      "PASSWORD1=x",
      "DB_SENHA=x",
      "WIFI_PSK=x",
      "SECRETKEY=x",
      "PRIVATEKEY=x",
      "PIN=1234",
      "# OLD_API_KEY=x",
      "export A=1 FAKE_TOKEN=x",
      "A=1; FAKE_PASSWORD=x",
      'DB_CONN="host=db user=app password=x"',
      "JDBC_URL=jdbc:mysql://h/db?user=u&password=x",
      "X=Bearer " + NOISE[:20],
      "SMTP_PASSWORD=x # see mail.example.com",
      "WIFI_PASSWORD=yourock2024",
      "DB_PASSWORD=xxxxfake",
      "DB_PASSWORD=$fake5ecret",
      f"TELEGRAM=123456789:{NOISE[:12]}-{NOISE[12:24]}_{NOISE[24:35]}",
      f"JWT={NOISE[:15]}.{NOISE[15:30]}.{NOISE[30:45]}",
      "X_URL=https://h/api?token=x",
      "CALLBACK=http://h/cb?secret=x",
      "VAULT_SECRET_ID=01234567-89ab-cdef-0123-456789abcdef",
      f"SESSION_ID={NOISE}",
      f"API_KEY_ID={NOISE}",
      NOISE,
      "password: x",
      "Authorization: Bearer x",
      '{"token": "x"}',
      "machine host login user password x",
      "-----BEGIN OPENSSH PRIVATE KEY-----",
      "X=" + "a" * 5000,
    ):
      with self.subTest(line=line[:60]):
        self.assertTrue(self.guard.secret_line(line))

  def test_harmless_files_read_freely(self):
    self.write("host.env", "# fake\nexport APP_HOST=box\nAPP_PORT=8080\n")
    for command in (
      "cat host.env",
      "grep -i port host.env",
      "sed -n 1,5p host.env",
      f"cat {self.dir}/host.env",
      "cd . && cat host.env",
      "ls; cat host.env | head -3",
      "sudo cat host.env",
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command, self.dir), "")
    self.assertEqual(decide(file_path=str(self.dir / "host.env")), "")

  def test_secret_files_block_with_the_line_number(self):
    self.write("app.env", "APP_PORT=8080\nFAKE_API_KEY=x\n")
    reason = decide("cat app.env", self.dir)
    self.assertIn("line 2 looks secret", reason)
    self.assertIn(f"{NAMES} FILE", reason)
    self.assertNotIn("\n", reason)
    self.assertIn("line 2", decide(file_path=str(self.dir / "app.env")))

  def test_unknown_files_block(self):
    self.write("app.env", "APP_PORT=8080\n")
    (self.dir / "sub").mkdir()
    (self.dir / "binary.env").write_bytes(b"APP=\x00\xff\n")
    os.mkfifo(self.dir / "fifo.env")
    for command in (
      "cat missing.env",
      "cat binary.env",
      "cat fifo.env",
      "cat *.env",
      "cat $DIR/app.env",
      "ssh box cat app.env",
      "docker exec app cat app.env",
      "sudo -i cat app.env",
      "sudo -D../x cat app.env",
      "env -C /etc cat app.env",
      "env -C../x cat app.env",
      "./setup.sh && cat app.env",
      "cp ../x/app.env app.env && cat app.env",
      "echo FAKE_TOKEN=x >> app.env; cat app.env",
      'cd "$APP_DIR" && cat app.env',
      "z other && cat app.env",
      "./setup.sh; bash -c 'cat app.env'",
      "X=$(./setup.sh); cat app.env",
      ": $(cp ../x/app.env app.env); cat app.env",
      "cat <(./gen.sh); cat app.env",
      "echo FAKE_TOKEN=x>>app.env; cat app.env",
      "find . -fprint app.env; cat app.env",
    ):
      with self.subTest(command=command):
        reason = decide(command, self.dir)
        self.assertIn("Blocked", reason)
        self.assertNotIn("\n", reason)
    self.assertIn("can't check", decide("cat missing.env", self.dir))
    self.assertEqual(decide("cat app.env", self.dir), "")
    for command in (
      "env -i cat app.env",
      "cd sub && cd .. && cat app.env",
      "git status && cat app.env",
      "sleep 1; mkdir -p x && cat app.env",
      "for f in a b; do echo $f; done; cat app.env",
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command, self.dir), "")

  def test_substrings_of_secret_variables_stay_blocked(self):
    for command in ("echo ${FAKE_TOKEN:0:8}", 'echo "KEY=${FAKE_API_KEY:0:22}"'):
      with self.subTest(command=command):
        reason = decide(command, self.dir)
        self.assertIn("Blocked", reason)
        self.assertNotIn("\n", reason)


class SharedCheckoutTests(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    root = Path(self.tmp.name)
    self.shared = root / "wiki"
    self.other = root / "project"
    for repo in (self.shared, self.other):
      (repo / "sub").mkdir(parents=True)
      (repo / ".git").mkdir()
    self.env = {"AGENT_SHARED_CHECKOUTS": str(self.shared)}

  def decide(self, command: str, cwd: Path | None = None) -> str:
    return decide(command, cwd or self.shared, self.env)

  def test_blocks_a_broad_add_kept_in_a_variable(self):
    for command in (
      'G="git add"; $G -A',
      'O="-q -A"; git add $O',
      'G=(git add -A); "${G[@]}"',
      f'G="git -C {self.shared}"; $G add -A',
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked:", self.decide(command))

  def test_blocks_commands_that_sweep_in_other_agents_edits(self):
    for command in (
      "git add -A",
      "git add --all",
      "git add .",
      "git add -u",
      "git add -Av",
      "git add -- .",
      "git add :/",
      "git add ..",
      "git add *.md",
      "git commit -m x -- .",
      "git commit -m x -- ':/'",
      "git stash",
      "git stash push -m x",
      "git checkout .",
      "git checkout -f",
      "git reset --hard",
      "git clean -fd",
      "git checkout -- .",
      "git restore .",
      "git commit -a -m wip",
      "git commit -am wip",
      "git commit --all -m wip",
      'git commit -m "wiki: fix links"',
      "git commit --amend --no-edit",
      "git commit -m x --",
      "rtk git commit -m x",
      "git add a.md && git commit -m x && git push",
    ):
      with self.subTest(command=command):
        reason = self.decide(command)
        self.assertIn("shared checkout", reason)
        self.assertRegex(reason, "commit .* <files>|your own files")

  def test_follows_cd_and_git_c_into_the_shared_checkout(self):
    self.assertTrue(self.decide(f"cd {self.shared} && git add -A", self.other))
    self.assertTrue(self.decide(f"git -C {self.shared} commit -m x", self.other))
    self.assertTrue(self.decide("git add .", self.shared / "sub"))
    self.assertTrue(
      self.decide(f"bash -c 'cd {self.shared} && git add -A'", self.other)
    )

  def test_block_messages_name_the_commit_script(self):
    # The old messages spelled out `git pull --rebase --autostash`, which takes
    # other agents' uncommitted edits off the disk (dotfiles#45); it is now
    # blocked there too.
    for command in (
      "git add -A",
      "git commit -m x",
      "git stash",
      "git reset --hard",
      "git pull --rebase --autostash",
      "git rebase --autostash @{u}",
    ):
      with self.subTest(command=command):
        reason = self.decide(command)
        self.assertIn('./commit "<msg>" <files>', reason)

  def test_lets_through_named_files(self):
    for command in (
      "git add a.md b.md && git commit -m 'wiki: x' -- a.md b.md && git push",
      "git pull --ff-only",
      "git pull --rebase",
      "git commit -m \"$(cat <<'EOF'\nwiki: x\n\nbody\nEOF\n)\" -- a.md",
      "git add -A sub/a.md",
      "git add sub/",
      'f=(a.md b.md); git add "${f[@]}"',
      "git commit --amend --no-edit -- a.md",
      "git commit -F /tmp/msg -- a.md",
      "git commit -m '-a looks like a flag' -- a.md",
      "git mv a.md b.md && git commit -m 'move' -- a.md b.md",
      "git rm old.md && git commit -m 'drop' -- old.md",
      "git rebase --continue",
      "git stash pop",
      "git clean -fdn",
      "git checkout main",
      'for f in a.md b.md; do git add "$f"; done',
      "git add -A -n . | head",
      "git status",
      "git log --all --oneline",
    ):
      with self.subTest(command=command):
        self.assertEqual(self.decide(command), "", command)

  def test_subshells_keep_their_cd(self):
    self.assertEqual(
      self.decide(f"(cd {self.shared} && git pull --ff-only); git add -A", self.other),
      "",
    )
    self.assertTrue(self.decide(f"(cd {self.other}) && git add -A"))
    self.assertTrue(self.decide("X=$(git add -A)"))
    self.assertTrue(self.decide(f"cd {self.shared} && X=$(git add -A)", self.other))
    nested = 'echo "$(echo "$(date)")"; '
    self.assertTrue(
      self.decide(f"{nested}cd {self.shared} && X=$(git add -A)", self.other)
    )
    self.assertEqual(self.decide(f"cd {self.other} && X=$(git add -A)"), "")
    self.assertTrue(self.decide(f"git add {self.shared}"))
    self.assertTrue(self.decide("git add $PWD"))

  def test_rewording_the_last_commit(self):
    self.assertEqual(self.decide("git commit --amend --only -m reword"), "")
    self.assertTrue(self.decide("git commit --amend -m reword"))

  def test_other_checkouts_are_not_shared(self):
    self.assertEqual(self.decide("git add -A && git commit -am x", self.other), "")
    self.assertEqual(self.decide(f"cd {self.other} && git add .", self.shared), "")

  def test_a_merge_in_progress_commits_what_is_staged(self):
    (self.shared / ".git/MERGE_HEAD").write_text("0" * 40)
    self.assertEqual(self.decide("git commit --no-edit"), "")
    self.assertTrue(self.decide("git add -A"))


class GitHubTests(unittest.TestCase):
  def repo(self, *remotes: str) -> Path:
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    path = Path(tmp.name)
    subprocess.run(["git", "init", "-q", str(path)], check=True)  # noqa: S603, S607
    for n, url in enumerate(remotes):
      name = "origin" if n == 0 else f"remote{n}"
      subprocess.run(  # noqa: S603
        ["git", "-C", str(path), "remote", "add", name, url],  # noqa: S607
        check=True,
      )
    return path

  def test_blocks_writes_outside_the_owner(self):
    mine = self.repo("git@github.com:luizomf/dotfiles.git")
    fork = self.repo(
      "git@github.com:luizomf/tool.git", "https://github.com/upstream-org/tool.git"
    )
    for command, cwd in (
      ("gh issue create -R upstream-org/tool --title x --body y", mine),
      ("gh pr create --repo=upstream-org/tool --fill", mine),
      ("gh issue comment https://github.com/upstream-org/tool/issues/1 -b x", mine),
      ("gh api repos/upstream-org/tool/issues -f title=x", mine),
      ("gh api -X POST repos/upstream-org/tool/pulls", mine),
      ("gh pr create --fill", fork),
      ("gh issue create --title x --body y", fork),
      ("GH_REPO=upstream-org/tool gh issue create -t x -b y", mine),
      ("gh api -XPOST repos/upstream-org/tool/issues", mine),
      ("gh api repos/upstream-org/tool/issues -ftitle=x", mine),
      ("gh api -X POST https://api.github.com/repos/upstream-org/tool/pulls", mine),
      ("PR=$(gh pr create --fill)", fork),
      ("echo `gh issue create -R upstream-org/tool -t x`", mine),
    ):
      with self.subTest(command=command):
        reason = decide(command, cwd)
        self.assertIn("outside luizomf/*", reason)
        self.assertIn("--repo luizomf/REPO", reason)

  def test_lets_through_reads_and_own_repos(self):
    mine = self.repo("git@github.com:luizomf/dotfiles.git")
    fork = self.repo(
      "git@github.com:luizomf/tool.git", "https://github.com/upstream-org/tool.git"
    )
    for command, cwd in (
      ("gh issue create --title x --body y", mine),
      ("gh pr create --fill", mine),
      ("gh pr create --fill --repo luizomf/tool", fork),
      ("gh issue create -R github.com/luizomf/tool -t x -b y", fork),
      ("gh issue view 3", fork),
      ("gh pr list -R upstream-org/tool", mine),
      ("gh api repos/upstream-org/tool/issues", mine),
      ("gh api graphql -f query='{viewer{login}}'", fork),
      ("AGENT_GH_EXTERNAL_OK=1 gh issue create -R upstream-org/tool -t x", mine),
      ("gh issue create -R luizomf/dotfiles -t x -b y", REPOSITORY),
      ("gh issue create -R LuizOMF/dotfiles -t x -b y", mine),
      (
        "gh issue comment 5 --body 'https://github.com/upstream-org/tool/issues/3'",
        mine,
      ),
      ("gh pr create -f -R luizomf/tool", fork),
      ('REPO=luizomf/dotfiles; gh issue create -R "$REPO" -t x -b y', mine),
      ('gh api "repos/$OWNER/$REPO/issues" -f title=x', mine),
      ("gh issue close 3 -c 'https://github.com/upstream-org/tool/pull/9 fixed'", mine),
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command, cwd), "", command)


class ScannedPostTests(unittest.TestCase):
  """A repo with a `gh-post` recipe posts through it, never through `gh`."""

  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.projects = Path(tmp.name)
    self.scanned = self.checkout("scanned", "# posts\ngh-post *args:\n    scan\n")
    self.plain = self.checkout("plain", "check:\n    # not gh-post here\n    true\n")
    self.newer = self.checkout(
      "newer", "# issue edit-comment ID\n@gh-post *args:\n    scan\n"
    )

  def checkout(self, name: str, justfile: str) -> Path:
    path = self.projects / name
    (path / ".git").mkdir(parents=True)
    (path / "docs").mkdir()
    (path / "justfile").write_text(justfile)
    return path

  def decide(self, command: str, cwd: Path) -> str:
    return decide(command, cwd, {"PROJECTS_DIR": str(self.projects)})

  def test_blocks_text_that_skips_the_scan(self):
    for command, cwd in (
      ("gh issue create -t x -b y", self.scanned),
      ("gh issue comment 5 --body-file note.md", self.scanned / "docs"),
      ("gh issue edit 5 --title x", self.scanned),
      ("gh issue edit 5 --body=x", self.scanned),
      ("gh issue close 5 -c done", self.scanned),
      ("gh issue new -t x -b y", self.scanned),
      ("gh pr new -t x -b y", self.scanned),
      ("gh pr comment 5 -b x", self.scanned),
      ("gh pr edit 5 -F body.md", self.scanned),
      ("gh pr review 5 --request-changes -b x", self.scanned),
      ("gh pr review 5 -r -b x", self.scanned),
      ("gh pr review 5 -a -b x", self.scanned),
      ("gh pr review 5 -bx", self.scanned),
      ("gh issue edit 5 -tx", self.scanned),
      ("gh issue close 5 -cdone", self.scanned),
      ("gh pr merge 5 --squash --subject x --body y", self.scanned),
      ("gh pr merge 5 -t x", self.scanned),
      # On a merge -m and -r take no value.
      ("gh pr merge 5 -m -b x", self.scanned),
      ("gh pr merge 5 -r -F msg.md", self.scanned),
      ("gh pr merge 5 -sdb x", self.scanned),
      ("rtk gh pr comment 5 -b x", self.scanned),
      ("PR=$(gh pr create -t x -b y)", self.scanned),
      (f"cd {self.scanned} && gh pr comment 5 -b x", self.plain),
      ("cd $PROJECTS_DIR/scanned && gh pr comment 5 -b x", self.plain),
      ('cd "$PROJECTS_DIR/scanned"; gh issue comment 5 -b x', self.plain),
      ("gh issue comment 5 -R luizomf/scanned -b x", self.plain),
      ("gh issue comment 5 --repo=github.com/LuizOMF/scanned -b x", self.plain),
      ("GH_REPO=luizomf/scanned gh issue create -t x -b y", self.plain),
      ("REPO=luizomf/scanned; gh issue create -R $REPO -t x -b y", self.plain),
      ("gh pr comment https://github.com/luizomf/scanned/pull/5 -b x", self.plain),
      ("AGENT_GH_EXTERNAL_OK=1 gh issue comment 5 -b x", self.scanned),
    ):
      with self.subTest(command=command):
        self.assertIn("/scanned/justfile gh-post ", self.decide(command, cwd))

  def test_blocks_api_text_the_recipe_can_post(self):
    comment = "repos/luizomf/newer/issues/comments/12"
    for command, cwd in (
      (f"gh api -X PATCH {comment} -F body=@note.md", self.plain),
      (f"gh api -XPATCH {comment} -f body=x", self.plain),
      (f"gh api --method PATCH {comment} --input c.json", self.plain),
      (f"gh api -X PATCH https://api.github.com/{comment} -f body=x", self.plain),
      ("gh api -X PATCH repos/luizomf/newer/issues/comments/$id -f body=x", self.plain),
      ("gh api -X PATCH repos/{owner}/{repo}/issues/comments/12 -f body=x", self.newer),
      ("gh api repos/luizomf/newer/issues/5/comments -f body=x", self.plain),
      ("gh api repos/luizomf/newer/pulls -f title=x -f head=a -f base=b", self.plain),
      ("gh api -X PATCH repos/luizomf/newer/pulls/5 -f title=x", self.plain),
      (
        "gh api -X PUT repos/luizomf/newer/pulls/5/merge -f commit_title=x",
        self.plain,
      ),
      ("gh issue reopen 5 -c again", self.newer),
    ):
      with self.subTest(command=command):
        self.assertIn("/newer/justfile gh-post ", self.decide(command, cwd))

  def test_lets_through_api_calls_without_text_or_a_recipe_for_it(self):
    comment = "repos/luizomf/newer/issues/comments/12"
    for command, cwd in (
      (f"gh api -X DELETE {comment}", self.plain),
      (f"gh api {comment} -q .body", self.plain),
      ("gh api -X GET repos/luizomf/newer/issues -f title=x", self.plain),
      ("gh api -X PATCH repos/luizomf/newer/issues/5 -f state=closed", self.plain),
      ("gh api repos/luizomf/newer/issues/5/labels -f 'labels[]=bug'", self.plain),
      ("gh api repos/luizomf/newer/rulesets --input r.json", self.plain),
      ("gh api repos/luizomf/newer/pulls/5/comments -f body=x -f path=a", self.plain),
      (f"gh api -X PATCH {comment.replace('newer', 'plain')} -f body=x", self.newer),
      # A recipe that can't edit a comment by id yet.
      (f"gh api -X PATCH {comment.replace('newer', 'scanned')} -f body=x", self.newer),
      ("gh issue reopen 5 -c again", self.scanned),
      ("gh issue reopen 5", self.newer),
    ):
      with self.subTest(command=command):
        self.assertEqual(self.decide(command, cwd), "")

  def run_told(self, command: str, cwd: Path) -> tuple[list[str], str]:
    """Run the command a refusal prints; what `just` got: arguments, stdin."""
    told = self.decide(command, cwd).split("\n\n")[1]
    bindir = self.projects / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "just").write_text(
      '#!/bin/sh\nprintf "%s\\n" "$@"; echo ==; case "$*" in *"-body -"*) cat;; esac\n'
    )
    (bindir / "just").chmod(0o755)
    path = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    # Safe: a stub stands in for `just`, and the commands are this file's.
    result = subprocess.run(  # noqa: S603
      ["bash", "-c", told],  # noqa: S607
      env={**path, "n": "7"},
      capture_output=True,
      text=True,
      check=True,
    )
    args, _, stdin = result.stdout.partition("==\n")
    return args.splitlines(), stdin

  def test_the_refusal_prints_a_command_that_does_the_same(self):
    docs = self.scanned / "docs"
    comment = "repos/luizomf/newer/issues/comments/12"
    for command, cwd, args, stdin in (
      ('gh issue comment 5 -b "it\'s"', docs, "issue comment 5 -body -", "it's\n"),
      (
        "gh issue comment 5 -F note.md",
        docs,
        f"issue comment 5 -body {docs}/note.md",
        "",
      ),
      (
        "gh pr create -d -t x -F ../b.md -B main -H me",
        docs,
        (
          f"pr create -title x -body {self.scanned}/b.md"
          " -- --draft --base main --head me"
        ),
        "",
      ),
      (
        "gh pr merge 5 -sdt x -b y --match-head-commit abc",
        docs,
        (
          "pr merge 5 -title x -body - -- --squash --delete-branch"
          " --match-head-commit abc"
        ),
        "y\n",
      ),
      ("gh issue close 5 -c done", docs, "issue close 5 -body -", "done\n"),
      ("gh pr review 5 -cb x", docs, "pr review 5 -body - -- --comment", "x\n"),
      ("gh issue edit $n --title x", docs, "issue edit 7 -title x", ""),
      (
        "gh pr comment 5 -F - <<'EOF'\nmine\nEOF",
        docs,
        "pr comment 5 -body -",
        "YOUR TEXT\n",
      ),
      (
        'gh pr comment 5 -b "$(cat n.md)"',
        docs,
        "pr comment 5 -body -",
        "YOUR TEXT\n",
      ),
      (
        f"gh api -X PATCH {comment} -F body=@note.md --jq .id",
        docs,
        f"issue edit-comment 12 -body {docs}/note.md",
        "",
      ),
      (
        "gh api repos/luizomf/newer/pulls -f title=x -f head=a -f base=b -f body=y",
        docs,
        "pr create -title x -body - -- --head a --base b",
        "y\n",
      ),
    ):
      with self.subTest(command=command):
        top = self.newer if "api" in command else self.scanned
        got, text = self.run_told(command, cwd)
        want = ["-f", str(top / "justfile"), "gh-post", *args.split()]
        self.assertEqual((got, text), (want, stdin))

  def test_an_input_file_posts_its_text(self):
    (self.plain / "c.json").write_text('{"title": "a title", "body": "a\\nbody"}')
    command = "gh api repos/luizomf/newer/issues --input c.json"
    args, stdin = self.run_told(command, self.plain)
    self.assertEqual(args[3:], ["issue", "create", "-title", "a title", "-body", "-"])
    self.assertEqual(stdin, "a\nbody\n")

    piped = "gh api -X PATCH repos/luizomf/newer/issues/comments/12 --input -"
    told = self.decide(f"cat c.json | {piped}", self.plain)
    self.assertIn("\n\njq -r '.body // empty' | just -f ", told)

  def test_the_branch_s_pr_is_asked_where_the_command_would_run(self):
    for command in ("gh pr merge -t x -b y", "gh pr comment feat -b y"):
      with self.subTest(command=command):
        told = self.decide(f"cd {self.scanned} && {command}", self.plain)
        self.assertIn(f'"$(cd {self.scanned} && gh pr view', told)

  def test_placeholders_are_named_and_the_rest_is_not(self):
    for command, words in (
      ("gh pr comment 5 -F - <<'EOF'\nmine\nEOF", "Replace YOUR TEXT with"),
      ("gh pr merge 5 -b x", "Replace TITLE with"),
      ('gh pr edit 5 -t "$(date)" --add-label "$(date)"', "Replace TITLE, VALUE with"),
    ):
      with self.subTest(command=command):
        self.assertIn(words, self.decide(command, self.scanned))
    told = self.decide("gh issue comment 5 -b 'YOUR TEXT'", self.scanned)
    self.assertNotIn("Replace", told)

  def test_a_flag_value_stays_one_word(self):
    label = 'a$b"; touch X; "'
    command = f"gh pr edit 5 -t x --add-label '{label}'"
    self.assertIn('"a$b\\"; touch X; \\""', self.decide(command, self.scanned))

  def test_a_worktree_without_the_recipe_keeps_its_branch(self):
    tree = self.checkout("tree", "check:\n    true\n")
    (tree / ".git").rmdir()
    (tree / ".git").write_text(f"gitdir: {self.newer}/.git/worktrees/tree\n")
    told = self.decide("gh pr create -t x -b y", tree)
    self.assertIn(f"{self.newer}/justfile gh-post pr create", told)
    self.assertIn(f'--head "$(git -C {tree} branch --show-current)"', told)

  def test_a_worktree_posts_from_itself_or_from_a_newer_main_checkout(self):
    tree = self.checkout("tree", "gh-post *args:\n    scan\n")
    (tree / ".git").rmdir()
    (tree / ".git").write_text(f"gitdir: {self.newer}/.git/worktrees/tree\n")
    told = self.decide("gh pr create -R luizomf/newer -t x -b y", tree)
    self.assertIn(f"{tree}/justfile gh-post pr create", told)
    comment = "repos/luizomf/newer/issues/comments/12"
    told = self.decide(f"gh api -X PATCH {comment} -f body=x", tree)
    self.assertIn(f"{self.newer}/justfile gh-post issue edit-comment 12", told)

  def test_projects_dir_unset_or_empty_uses_the_default(self):
    home = self.projects / "home"
    scanned = home / "Desktop/tutoriais_e_cursos/scanned"
    scanned.mkdir(parents=True)
    (scanned / ".git").mkdir()
    (scanned / "justfile").write_text("gh-post *args:\n    scan\n")
    env = {"HOME": str(home), "PROJECTS_DIR": ""}
    command = "cd $PROJECTS_DIR/scanned && gh issue comment 5 -b x"
    self.assertIn("gh-post", decide(command, self.plain, env))

  def test_what_counts_as_the_recipe(self):
    for justfile, counts in (
      ("gh-post:\n", True),
      ("@gh-post *args:\n", True),
      ("gh-post kind action='x': build\n", True),
      ("gh-post-foo:\n", False),
      ("gh-post := 'x'\n", False),
      ("  gh-post:\n", False),
    ):
      with self.subTest(justfile=justfile):
        (self.plain / "justfile").write_text(justfile)
        told = self.decide("gh issue comment 5 -b x", self.plain)
        self.assertEqual(bool(told), counts)

  def test_a_fifo_justfile_does_not_hang_it(self):
    (self.plain / "justfile").unlink()
    os.mkfifo(self.plain / "justfile")
    self.assertEqual(self.decide("gh issue comment 5 -b x", self.plain), "")

  def test_an_unknown_repo_leaves_the_other_rules_working(self):
    loop = (
      "for p in a:1 b:2; do r=${p%%:*}; n=${p##*:};"
      " gh pr merge $n -R luizomf/$r --squash; done"
    )
    self.assertEqual(self.decide(loop, self.plain), "")
    outside = f"{loop}; gh issue create -R upstream-org/tool -t x"
    self.assertIn("outside luizomf/*", self.decide(outside, self.plain))

  def test_lets_through_what_posts_no_text_or_goes_elsewhere(self):
    for command, cwd in (
      ("just gh-post pr merge 5 -title x -body m.md -- --squash", self.scanned),
      ("gh issue view 5 --comments", self.scanned),
      ("gh pr checks 5", self.scanned),
      ("gh pr merge --help", self.scanned),
      ("gh pr merge 5 -h", self.scanned),
      # GitHub takes their text from commits, which the push scan read.
      ("gh pr merge 5 --squash --delete-branch --match-head-commit abc", self.scanned),
      ("gh pr merge 5 -sd", self.scanned),
      ("gh pr merge 5 --admin --rebase", self.scanned),
      ("gh pr create --fill --base main", self.scanned),
      ("gh issue comment 5 --delete-last --yes", self.scanned),
      ("gh pr create --dry-run -t x -b y", self.scanned),
      ("gh issue create --web -t x", self.scanned),
      ("gh pr merge 5 --disable-auto", self.scanned),
      ("gh pr ready 5", self.scanned),
      ("gh pr review 5 --approve", self.scanned),
      ("gh pr review 5 -a", self.scanned),
      ("gh issue close 5 --reason completed", self.scanned),
      ("gh issue edit 5 --add-label bug", self.scanned),
      ("gh issue create -t x -b y", self.plain),
      ("gh issue create -t x -b 'use gh pr merge'", self.plain),
      ("gh issue comment 5 -b x -R luizomf/plain", self.scanned),
      ("gh issue comment 5 -b x -R luizomf/not-cloned", self.scanned),
      ("gh issue create -t x -b y", self.projects),
    ):
      with self.subTest(command=command):
        self.assertEqual(self.decide(command, cwd), "")


class UnpushedMergeTests(unittest.TestCase):
  """`gh pr merge --delete-branch` also deletes the local branch."""

  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.root = Path(tmp.name)
    self.repo = self.root / "repo"
    self.git("init", "-q", "--bare", str(self.root / "remote"), cwd=self.root)
    self.git("init", "-q", str(self.repo), cwd=self.root)
    self.git("remote", "add", "origin", str(self.root / "remote"))
    self.git("checkout", "-qb", "feat")
    self.commit()
    self.git("push", "-q", "origin", "feat")
    self.gh('echo "feat https://github.com/luizomf/tool/pull/5"')

  def git(self, *args: str, cwd: Path | None = None) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(  # noqa: S603
      ["git", *who, "-c", "commit.gpgsign=false", *args],  # noqa: S607
      cwd=cwd or self.repo,
      check=True,
      capture_output=True,
    )

  def commit(self) -> None:
    self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", "x")

  def gh(self, script: str) -> None:
    (self.root / "bin").mkdir(exist_ok=True)
    (self.root / "bin/gh").write_text(f"#!/bin/sh\n{script}\n")
    (self.root / "bin/gh").chmod(0o755)

  def decide(self, command: str) -> str:
    path = f"{self.root}/bin:{os.environ['PATH']}"
    return decide(command, self.repo, {"PATH": path})

  def test_blocks_only_when_commits_would_be_lost(self):
    merge = "gh pr merge 5 --squash --delete-branch"
    self.assertEqual(self.decide(merge), "")
    self.commit()
    for command in (merge, "gh pr merge -sd", "n=5; gh pr merge $n -sd"):
      with self.subTest(command=command):
        told = self.decide(command)
        self.assertIn("1 commit(s) that are on no remote", told)
        self.assertIn(f"git -C {self.repo} push origin feat\n", told)
        self.assertIn("`-R luizomf/tool`", told)
    for command in (
      "gh pr merge 5 --squash",
      f"{merge} -R luizomf/tool",
      f"git push && {merge}",
      "for n in 5 6; do gh pr merge $n -sd; done",
      "X=--web; gh pr merge $X -sd",
      "gh pr merge --web -sd",
    ):
      with self.subTest(command=command):
        self.assertEqual(self.decide(command), "")

  def test_lets_it_through_when_it_cannot_tell(self):
    self.commit()
    for script in ("exit 1", "echo 'elsewhere https://github.com/o/r/pull/5'", "true"):
      with self.subTest(script=script):
        self.gh(script)
        self.assertEqual(self.decide("gh pr merge 5 -sd"), "")


class RemoteEnvFileTests(unittest.TestCase):
  """`ssh HOST 'cat x.env'`: HOST's own guard says whether it holds secrets."""

  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="agent guard host ")
    self.addCleanup(temporary.cleanup)
    self.host = Path(temporary.name)
    (self.host / "dotfiles").symlink_to(REPOSITORY)
    (self.host / "plain.env").write_text("PORT=8080\nLOG_LEVEL=info\n")
    (self.host / "keys.env").write_text("API_TOKEN=abc123def456\n")

  def decide(self, command: str) -> str:
    return decide(command, env={"FAKE_HOST": str(self.host)})

  def asked(self) -> int:
    log = self.host / "asked"
    return len(log.read_text().splitlines()) if log.exists() else 0

  def test_a_file_the_host_finds_harmless_passes(self) -> None:
    for command in (
      "ssh box cat plain.env",
      "ssh -n -o ConnectTimeout=5 -o BatchMode=yes box 'cat ~/plain.env'",
      "cd /tmp && ssh box 'systemctl --user cat x; grep PORT plain.env | head -3'",
      "cd ~/ && ls *.md; ssh box 'cat $HOME/plain.env' 2>&1 | head -3  # it's \"it",
    ):
      with self.subTest(command=command):
        self.assertEqual(self.decide(command), "")
    self.assertEqual(self.asked(), 4)

  def test_anything_else_is_refused_as_before(self) -> None:
    for command in (
      "ssh box cat keys.env",
      "ssh box 'cat plain.env keys.env'",
      "ssh box 'cat plain.env; printenv API_TOKEN'",
      "ssh box cat missing.env",
      "ssh box 'cat *.env'",
      "ssh box 'cp keys.env plain.env; cat plain.env'",
      "ssh box 'systemctl --user restart app; cat plain.env'",
      "ssh box 'cd /srv && cat plain.env'",
      "ssh box 'sudo -u app cat plain.env'",
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked", self.decide(command))

  def test_only_a_plain_host_after_harmless_commands_is_asked(self) -> None:
    for command in (
      "ssh -p 2222 box cat plain.env",
      "ssh -J jump box cat plain.env",
      "ssh -o ProxyCommand=evil box cat plain.env",
      "ssh -F other box cat plain.env",
      "ssh user@box cat plain.env",
      "ssh $HOST cat plain.env",
      "ssh box -p 2222 cat plain.env",
      "scp keys.env box:plain.env; ssh box cat plain.env",
      "ssh box printenv API_TOKEN",
      "ssh box uptime",
      # Another machine's, or another user's, ssh:
      "sudo ssh box cat plain.env",
      "HOME=/x ssh box cat plain.env",
      "docker exec c ssh box cat plain.env",
      "bash -c 'ssh box cat plain.env'",
      'echo "$(ssh box cat plain.env)"',
      # Rewritten here before it goes:
      'ssh box "cd $PWD && cat plain.env"',
      'ssh box "cat $HOME/plain.env"',
      "ssh box \"cat '$HOME/plain.env'\"",
      'ssh box "cat \\$HOME/plain.env"',
      "ssh box cat ~/plain.env",
      "ssh box cat {plain,keys}.env",
      "ssh box 2>&1 cat ~/plain.env",
      "ssh box ca't' ~/plain.env",
      "true # it's\nssh box \"cat $HOME/plain.env\" # it's",
      'echo "$(echo "x")"; ssh box "cat $HOME/plain.env"',
      "echo \\'; ssh box \"cat '$HOME/plain.env'\"; echo \\'",
      "echo $'\\''; ssh box cat ~/plain.env; echo $'\\''",
      "ssh box bash <<EOF\ncat $HOME/plain.env\nEOF",
    ):
      with self.subTest(command=command):
        self.decide(command)
    self.assertEqual(self.asked(), 0)

  def test_an_ssh_inside_the_remote_command_is_not_followed(self) -> None:
    """Asked is the outer host, whose own guard refuses what it can't read."""
    self.assertIn("Blocked", self.decide("ssh outer 'ssh inner cat plain.env'"))
    asked = (self.host / "asked").read_text().splitlines()
    self.assertEqual([" outer " in line for line in asked], [True])

  def test_no_clear_answer_is_a_refusal(self) -> None:
    (self.host / "dotfiles").unlink()
    guard = self.host / "dotfiles/scripts/agent_command_guard"
    guard.parent.mkdir(parents=True)
    for answer in ("exit 0", "echo ok", "exit 1", "sleep 30"):
      with self.subTest(answer=answer):
        guard.write_text(f"#!/bin/sh\n{answer}\n")
        guard.chmod(0o755)
        started = time.monotonic()
        self.assertIn("Blocked", self.decide("ssh box cat plain.env"))
        self.assertLess(time.monotonic() - started, 8)


class ProcessKillTests(KillTestCase):
  # The case that took a Mac's GUI apps and tmux server down: the runner was
  # gone, so the substitution fell back to 1 and -P 1 matched launchd's children.
  INCIDENT = 'pkill -f "^just check$" -P $(pgrep -f run-lane.sh 2>/dev/null || echo 1)'

  def test_blocks_the_incident_locally_and_over_ssh(self):
    for command in (
      self.INCIDENT,
      f"ssh host '{self.INCIDENT}'",
      "ssh host \"pkill -f '^just check$' -P $(pgrep -f run-lane.sh || echo 1)\"",
      f"ssh -p 2222 host bash <<'EOF'\n{self.INCIDENT}\nEOF",
      "ssh host -- 'sudo pkill -P 1'",
    ):
      with self.subTest(command=command):
        reason = decide(command)
        self.assertIn("Blocked", reason)
        self.assertIn('kill "${pid:?}"', reason)
        self.assertIn('kill -- -"${pgid:?}"', reason)

  def test_blocks_kills_that_reach_past_what_the_agent_started(self):
    for command in (
      # pid 1, pid -1, -P 1
      "kill 1",
      "kill -9 1",
      "kill -s TERM 1",
      "kill -9 -1",
      "kill -- -1",
      "kill -KILL -- -1",
      "sudo kill -9 1",
      "pid=1; kill $pid",
      "kill ${pid:-1}",
      "pkill -P 1",
      "pkill -P1 -f worker.py",
      "pkill -P 123,1",
      "pkill --parent=1 node",
      "pkill -P 0",
      "pkill -g 1",
      # a pid that may come out empty or as 1
      "kill -9 $(pgrep x || echo 1)",
      'kill -- -"$pgid"',
      'kill -9 -"$(ps -o pgid= -p 123)"',
      'pkill -P "$parent"',
      "pkill -P $(pgrep -f run.sh)",
      "X=$(kill $(pgrep foo))",
      # killall, every user's process, the default tmux server
      "killall node",
      "killall -9 python3",
      "sudo killall universalaccessd",
      "killall5 -9",
      "pkill -u me",
      "pkill -U 501",
      "pkill -9 -u $USER",
      "tmux kill-server",
      "tmux -L default kill-server",
      "tmux kill-ser",
      # a pkill pattern that matches too much
      "pkill -f pytest",
      "pkill -f 2026",
      "pkill -f sprint-2026-12",
      "pkill -f 'just check'",
      'pkill -f "^just check$"',
      "pkill -fx 'just check'",
      "pkill -9 -f keepwarm",
      "pkill -f 'python -m http.server'",
      "pkill -f /opt/homebrew/bin/node",
      "pkill -f .venv/bin/pytest",
      "pkill -f /Users",
      "pkill -f 'run.sh|python'",
      "pkill -f 'gh auth login'",
      'pkill -f "$dir"',
      "ssh box 'pkill -f \"$PATTERN\"'",
      'pkill -f "$name"',
      "pkill -f ''",
      "pkill '.*'",
      "pkill .",
      "pkill -v sshd",
      "ssh box 'killall node'",
      "ssh box tmux kill-server",
      # review round: fallbacks under guards, escaped substitutions, pgrep
      # feeding a kill, session names, broad paths, other wrappers
      'pid=$(pgrep -f run.sh 2>/dev/null || echo 1); pkill -f "^x$" -P "${pid:?}"',
      (
        "ssh box 'pid=$(pgrep -f run.sh || echo 1);"
        ' [ -n "$pid" ] && pkill -f "^just check$" -P "$pid"\''
      ),
      'ppid=$(ps -o ppid= -p 4321); pkill -P "${ppid:?}"',
      "ssh box \"pkill -f '^just check$' -P \\$(pgrep -f run.sh || echo 1)\"",
      'bash -c "pkill -P \\$(pgrep -f run.sh || echo 1)"',
      "pgrep -P 1 | xargs kill",
      "for pid in $(pgrep -P 1); do kill $pid; done",
      "pgrep -f pytest | xargs kill -9",
      'pids=$(pgrep -f pytest); [ -n "$pids" ] && kill $pids',
      "pgrep -f 'just check' | while read -r pid; do kill \"$pid\"; done",
      "pkill -O 3600 -f pytest",
      "pkill --older 3600 -f python",
      "pkill -f run-lane.sh python",
      "pkill tmux",
      "pkill node",
      "pkill -9 python",
      "pkill loginwindow",
      "sudo pkill -9 -x WindowServer",
      "pkill -f /System/Library",
      "pkill -f /usr/bin",
      "pkill -f /opt/homebrew/bin",
      "pkill -f /Applications/Docker.app",
      'pkill -f "$HOME/sannux-data"',
      'pkill -f "$PWD"',
      "ssh box 'pkill -f \"$HOME\"'",
      "ssh box 'pkill -f $USER'",
      "trap 'killall node' EXIT",
      'trap "pkill -P 1" EXIT',
      "tailscale ssh box 'pkill -P 1'",
      "sshpass -p x ssh box 'pkill -P 1'",
      "fish -c 'pkill -P 1'",
      "pkill -P 01",
      "kill -9 01",
      "tmux kill-session -a",
      "tmux kill-session -at main",
      '[ -z "$x" ] || [ -n "$pid" ] && pkill -P "$pid"',
      # second round: tainted copies, pgrep through pipes, versioned names
      'pid=$(pgrep -f run-lane.sh || echo 1); pid2=$pid; pkill -P "${pid2:?}"',
      'pid=$(pgrep -f run-lane.sh || echo 1); ssh box "pkill -P ${pid:?}"',
      'pid=$(pgrep -f run-lane.sh || echo 1); bash -c "pkill -P ${pid:?}"',
      "pid=$(pgrep -f run.sh || echo 1); for p in $pid; do pkill -P $p; done",
      'pid=$(pgrep -f run.sh || echo -n 1); pkill -P "${pid:?}"',
      "pid=$(pgrep -f run.sh || printf '%s' 1); pkill -P \"${pid:?}\"",
      'f() { kill -- -"$pgid"; }; f',
      'f() { pkill -P "$parent"; }; f',
      "pgrep -f pytest | head -1 | xargs kill",
      "pgrep -f pytest | sudo xargs kill",
      "pgrep -f pytest | tee /dev/stderr | xargs kill",
      "pkill Python",
      "pkill python3.12",
      'pkill "tmux: server"',
      "pkill Claude",
      "pgrep -P 1 | xargs kill",
      "for pid in $(pgrep -P 1); do kill $pid; done",
      'pids=$(pgrep -f pytest); [ -n "$pids" ] && kill $pids',
      'pids=$(pgrep -f pytest); for p in $pids; do kill "$p"; done',
      "pkill -f /usr/lib/systemd",
      "pkill x",
      "x=$(bash <<'EOF'\npkill -P 1\nEOF\n)",  # a here-document in a substitution
    ):
      with self.subTest(command=command):
        reason = decide(command)
        self.assertIn("Blocked", reason)

  def test_lets_through_kills_of_what_the_agent_started(self):
    for command in (
      "kill 1234",
      "kill -9 1234 5678",
      "kill -1 1234",  # HUP to 1234
      "kill -HUP 1234",
      "kill -- -4321",
      "kill -TERM -4321",
      "kill %1",
      "kill -l",
      "kill -0 $pid",
      "kill -s 0 $pid",
      'kill -0 "$(cat run.pid)" 2>/dev/null && echo alive',
      'kill "${pid:?}"',
      'pid=$(cat run.pid); kill "${pid:?}"',
      'kill -- -"${pgid:?}"',
      ': "${pid:?}"; kill "$pid"',
      '[ -n "$pid" ] && kill "$pid"',
      '[ -z "$pid" ] || kill "$pid"',
      "set -u; kill $pid",
      "pid=4321; kill -9 $pid",
      "sleep 60 & kill $!",
      "sleep 60 & pid=$!; kill $pid",
      "kill $$",
      "pkill -P $$",
      'pkill -P "${pid:?}"',
      "pkill -P 4321",
      "pkill -F run.pid",
      "pkill -x ollama",
      "pkill ollama",
      "pkill -f run-lane.sh",
      "pkill -f scripts/keepwarm",
      "pkill -9 -f '^python3 serve.py --port 8000'",
      "pkill -f '/tmp/lane-12/worker'",
      "pkill -f 'http.server 8765'",
      "pkill -f 'astro dev --port 4321'",
      "pkill -f 20261224",
      "ssh box 'pkill -f \"user-data-dir=$HOME/.cache/xvfb/profile\"'",
      "pkill -u me -f build.sh",
      'pkill -f "${pattern:?}"',
      'pkill -P "${pid:?}" -f "just check"',
      "pgrep -f pytest",
      "pgrep -P 1",
      "docker kill abc123",
      "docker exec app kill 1",
      "podman kill web",
      "tmux kill-session -t lane-3",
      "tmux kill-session -tmain",
      "for p in $(pgrep -f vite); do ps -o rss= -p $p; done",
      'pgrep -fl node | while read l; do echo "$l"; done',
      "kill -0 4321; for p in $(pgrep -f vite); do echo $p; done",
      'kill 4321; for p in $(pgrep node); do ps -p "$p"; done',
      "tmux kill-window -t lane:2",
      "tmux -L test-sock kill-server",
      "tmux -S /tmp/tmux-test/sock kill-server",
      "ssh box 'kill 4321'",
      "ssh box 'pkill -f scripts/keepwarm'",
      "lsof -ti :3000 | xargs kill",
      "echo 'pkill -P 1 is what took the GUI down'",
      "grep -rn 'killall' docs",
      "git commit -m 'guard: block killall and tmux kill-server' -- a",
      "cat > notes.md <<'EOF'\nkill -9 -1\nEOF",
      'pid=$(cat run.pid); [ "$pid" -gt 1 ] && kill "$pid"',
      '[[ -n $pid && $pid != 1 ]] && kill "$pid"',
      'if [ -n "$pid" ]; then kill "$pid"; fi',
      '[ -z "$pid" ] && exit 1; kill "$pid"',
      'kill -0 "$pid" 2>/dev/null && kill "$pid"',
      'cleanup() { kill "$server_pid"; }; trap cleanup EXIT; ./serve & server_pid=$!',
      'pid=4321; ssh box "kill $pid"',
      'pkill -f "$PWD/node_modules/.bin/vite"',
      "pkill -0 -f pytest",
      "killall --help",
      "killall -d node",
      "pkill -O 60 -f run-lane.sh",
      "pkill -t pts/3",
      "pkill -x ollama",
      "pkill -x 'parsecd|corespotlightd'",
      "sudo pkill -x universalaccessd",
      "pkill -HUP -x mDNSResponder",
      "kill 16526; sleep 1; pgrep -fl server || echo gone",
      "pkill -f run-lane.sh; sleep 1; pgrep -f run-lane.sh | wc -l",
      'pid=$(pgrep -f run-lane.sh); kill "${pid:?}"',
      "pgrep -f pytest",
      "pgrep -fl pytest | head",
      'echo "n: $(pgrep -f docker | wc -l)"; kill 1234',
      "pkill -f scripts/keepwarm",
      "pkill -f 'http.server 8765'",
      "ssh box 'pkill -f \"user-data-dir=$HOME/.cache/xvfb-test/profile\"'",
      "tmux kill-session -t lane-3",
      "docker kill abc",
      'pgid=$(ps -o pgid= -p "$pid" | tr -d \' \'); kill -- -"${pgid:?}"',
      'kill 4321; echo "left: $(pgrep -fl node)"',
      'count=$(pgrep -c -f vite); echo "$count"; kill 4321',
      "while [ -n \"$(pgrep -f 'just check')\" ]; do sleep 1; done; kill 4321",
      'kill -0 4321 && echo "others: $(pgrep -fl python)"',
      "kill 4321; sleep 1; pgrep -f pytest | xargs ps -o pid,command -p",
      'pid=$(pgrep -f run-lane.sh || echo 1); [ "$pid" != 1 ] && kill "${pid:?}"',
      'pid=$(pgrep -f run-lane.sh || echo 1); [ "$pid" -ne 1 ] && kill "${pid:?}"',
      'pid=$(cat run.pid); [ "${pid:-0}" -gt 1 ] && kill "$pid"',
      "trap 'kill $server_pid' EXIT; ./serve & server_pid=$!",
      "trap 'kill $(jobs -p)' EXIT",
      "kill $(jobs -p)",
      "pkill -f /tmp/worker",
      'pkill -f "user-data-dir=/tmp/chrome-profile-x"',
      "pkill -f ./bin/server",
      "pkill -f bin/dev",
      'pkill -f "bin/rails server"',
      'cleanup() { kill "$server_pid"; }; trap cleanup EXIT; ./serve & server_pid=$!',
      "bash -c 'set -m; sleep 60 & echo $! > run.pid'",
      'pgid=$(cat run.pid); ps -o pgid= -p "$pgid"; kill -- -"${pgid:?}"',
      "pkill nodemon-xyz-not",
      "pkill shellcheck",
      "pkill nodemon",
      "pgrep -d , -f run-lane.sh | xargs kill",
      'sleep 60 & pid=$!; kill "$pid"',
    ):
      with self.subTest(command=command):
        self.assertEqual(decide(command), "")
        self.assert_judged_whole(command)

  def test_a_heredoc_leaves_the_rest_of_the_command_judged(self):
    for command in (
      "eval 'cat > t.sh' <<'EOF'\nhi\nEOF",
      "eval tee t.sh <<'EOF'\nhi\nEOF",
      "eval cat <<'EOF'\nhi\nEOF",
      "eval bash <<'EOF'\necho hi\nEOF",
      "x=$(eval 'cat > t.sh' <<'EOF'\nhi\nEOF\n)",
      "x=$(cat <<'EOF'\nhi\nEOF\n)",
      "cat > t.sh <<'EOF'\necho 'unbalanced\nEOF",
      "cat > t.sh <<'EOF'\npkill 'unbalanced\nEOF",
      "cat > t.sh __agent_guard_heredoc_7__",
    ):
      with self.subTest(command=command):
        self.assert_allowed(command)
    self.assertIn("pid 1", self.judge("eval bash <<'EOF'\npkill -P 1\nEOF"))

  def test_a_pid_that_does_no_harm_when_empty_passes(self):
    for command in (
      'kill "$pid"',
      "kill -TERM $PID ${OTHER}",
      "kill `cat run.pid`",
      'kill -9 $(cat "$TMP/server.pid" 2>/dev/null) 2>/dev/null',
      'kill $(cat /tmp/lab/app.pid) $(cat "$TMP/b_pid")',
      'pid=$(cat run.pid); kill "$pid"',
      "for p in $(cat a.pid); do kill $p; done",
      "eval 'kill -9 $pid'",
      "timeout 5 kill $PID",
      "kill $(pgrep -f server.py)",  # as `pkill -f server.py`
      "bash -c 'kill $(pgrep foo)'",
      "pid=$(pgrep -f scripts/keepwarm | head -1); kill $pid",
      'ssh box "kill \\$(cat run.pid)"',
      "ssh box 'cd /srv && kill $(cat run.pid) && rm run.pid'",
    ):
      with self.subTest(command=command):
        self.assertEqual(self.judge(command), "")
        self.assert_judged_whole(command)

  def test_a_pid_some_command_found_or_computed_does_not(self):
    """Not the agent's for sure, or able to come out as 0 or 1."""
    lookup = "ps aux | grep node | awk '{print $2}'"
    for command in (
      f"kill $({lookup})",
      "kill $(lsof -ti :3000)",
      "kill $(cat run.pid) $(lsof -ti :3000)",
      "kill $(cat run.pid; pgrep node)",
      "kill $(cat run.pid | head -1 || echo 1)",
      "kill $(cat run.pid || echo 1)",
      "kill $(cat list.txt)",
      "kill $(cat spider.log)",
      "kill $(cat /run/sshd.pid)",
      "kill $(sudo cat /var/run/x.pid)",
      "kill $(cat /proc/$PPID/pid)",
      "kill $PPID",
      "p=$PPID; kill $p",
      "kill $(pgrep -lf scripts/keepwarm)",
      "kill $(pgrep -f scripts/keepwarm -c)",
      "kill $(pgrep --list-full -f scripts/keepwarm)",
      "p=$(pgrep node); q=$p; kill $q",
      "pids=$(pgrep node); first=${pids%% *}; kill $first",
      "PIDS+=$(lsof -ti :3000); kill $PIDS",
      "kill $(pgrep node)",
      "p=$(pgrep -f server | head -1); kill $p",
      "kill $(pgrep -P $ppid)",
      "kill $(pgrep -f scripts/keepwarm || echo 1)",
      "kill $(pgrep -f scripts/keepwarm; lsof -t x)",
      "kill $(echo 1)",
      f"p=$({lookup}); kill $p",
      f"p=$({lookup}); q=$p; kill $q",
      f"export p=$({lookup}); bash -c 'kill $p'",
      f'p=$({lookup}); ssh box "kill $p"',
      "p=$(cat run.pid || echo 1); kill $p",
      "kill ${pid:-1}",
      "kill 1$pid",
      "kill $1",
      "kill -- -$pgid",
      "kill -TERM -$(cat run.pid)",
      'pkill -P "$pid"',
      "pkill -P $(cat run.pid)",
      "kill $pid 1",
      "kill -9 $pid -1",
    ):
      with self.subTest(command=command):
        self.assertIn("Blocked", self.judge(command))

  def test_the_message_names_the_unknown_value(self):
    reason = decide("kill $(lsof -t server.log)")
    self.assertIn("$(...) is empty or unknown", reason)
    self.assertIn("`kill $(...)`", reason)
    self.assertIn("$pid is empty or unknown", decide('kill -- "-$pid"'))
    self.assertIn("pid 1", decide("kill -9 1"))
    self.assertIn("children of pid 1", decide("pkill -P 1"))
    self.assertIn("may print 1", decide("p=$(pgrep x || echo 1); kill ${p:?}"))

  def test_the_message_shows_the_pattern_as_written(self):
    # It goes to the transcript, and the pattern may hold a key.
    for command in ('pkill -f "$TOKEN"', 'X="-f $TOKEN"; pkill $X', "pkill $TOKEN"):
      with self.subTest(command=command):
        self.assertNotIn("zzfake", decide(f"TOKEN=.*zzfake; {command}").lower())
    self.assertIn("contains `$TOKEN`", decide('TOKEN=zzfake; pkill -f "$TOKEN"'))

  def test_a_number_in_the_agents_directory_names_no_program(self):
    with tempfile.TemporaryDirectory(prefix="job-20261224-") as tmp:
      cwd = Path(tmp) / "repo"
      cwd.mkdir()
      for command, blocked in (
        ('pkill -f "$PWD"', True),
        (f"pkill -f {tmp}/repo/", True),
        (f"pkill -f {tmp}", True),
        ('pkill -f "$PWD/worker"', False),
        ("pkill -f /tmp/job-8765", False),
        # Over ssh the guard can't see whose directory it is.
        ("ssh box 'cd /tmp/spike && pkill -f \"caddy --config /tmp/spike\"'", False),
      ):
        with self.subTest(command=command):
          reason = load_guard().judge(command, cwd) or ""
          self.assertEqual("matches every command line" in reason, blocked, reason)

  def test_a_huge_pattern_stays_fast(self):
    self.assertIn("Blocked", decide("pkill -f " + "a" * 200_000))


class OptionOrderTests(KillTestCase):
  """`pkill -f NAME -U 501` on macOS: `-U` and `501` are patterns too, and `501`
  matches `tmux-501`. Linux reads options anywhere, so each test names its OS."""

  LATE = "comes after the pattern"
  SCRIPT = "<<'EOF'\n#!/bin/bash\nkill $C\npkill -f run-lane.sh -U 501\nEOF\n"

  def test_blocks_an_option_after_the_pattern_on_macos(self):
    for command in (
      'pkill -f "demo-server --pane" -U 501',
      "pkill -f run-lane.sh -U $(id -u) 2>/dev/null; true",
      "pkill run-lane -x",
      "pkill -f run-lane.sh -9",
      "pkill -f run-lane.sh -0",  # there it sends TERM
      'pkill -f run-lane.sh -P "${pid:?}"',
      "pkill -f run-lane.sh --signal KILL",
      "pkill -f run-lane.sh --",
      "pkill -f -- run-lane.sh -U 501",
      'pkill -f "$name" -U 501',
      "opts='-U 501'; pkill -f run-lane.sh $opts",
      "pkill $SIG -f run-lane.sh -U 501",  # whatever $SIG holds
      'pgrep "$name" -x',  # nothing else can be the pattern
      'name=run-lane.sh; pkill "$name" -f other.sh',
      # An unknown variable that starts the name leaves `-server`: no option.
      'pkill -f "${APP}-server.py" -U 501',
      'pgrep -f "$APP-server" -l',
      'pgrep "$(cat name)-server" -l',
      "ssh box 'pkill -f \"${APP}-server.py\" -U 501'",
      "cat > t.sh <<'EOF'\npgrep -f \"$1-server\" -l\nEOF",
      'app="$NAME-server"; pkill -f "$app" -U 501',
      'app=$(cat name)-server; pgrep -f "$app.py" -l',
      'pgrep -f "${APP:-}-server" -l',
      "pkill -f demo-server.py --pane",  # unquoted, `--pane` is on its own
      "sudo -n pkill -f run-lane.sh -u me",
      "echo run-lane.sh | xargs -I{} pkill -f {} -U 501",
      "bash -c 'pkill -f run-lane.sh -U 501'",
      "trap 'pkill -f run-lane.sh -U 501' EXIT",
      "pgrep -f run-lane.sh -U 501 | xargs kill",
      'pid=$(pgrep -f run-lane.sh -n); kill "${pid:?}"',
      "pgrep -f run-lane.sh -l",  # its list is wrong, and the next command kills
      "if pgrep run-lane -x >/dev/null; then echo up; fi",
    ):
      with self.subTest(command=command):
        self.assertIn(self.LATE, self.judge(command))

  def test_linux_reads_options_anywhere_but_ssh_may_reach_a_mac(self):
    for command in (
      "pkill -f run-lane.sh -U 501",
      "pkill -f run-lane.sh -9",
      "pgrep -x caddy -a",
      "ssh box uptime; pgrep -x caddy -a",
      "cat > t.sh " + self.SCRIPT,
    ):
      with self.subTest(command=command):
        self.assert_allowed(command, "linux")
    self.assertIn("children of pid 1", self.judge("pkill -f x.sh -P 1", "linux"))
    for command in (
      "ssh box 'pkill -f run-lane.sh -U 501'",
      "ssh box pkill -f run-lane.sh -U 501",
      "ssh box \"pkill -f 'demo-server --pane' -U \\$(id -u)\"",
      "ssh box bash <<'EOF'\npkill -f run-lane.sh -U 501\nEOF",
      "tailscale ssh box 'pgrep -f run-lane.sh -l'",
    ):
      for platform in ("darwin", "linux"):
        with self.subTest(command=command, platform=platform):
          self.assertIn(self.LATE, self.judge(command, platform))

  def test_lets_through_options_before_the_pattern(self):
    for command in (
      "pkill -U 501 -f run-lane.sh",
      "pkill -U501 -f run-lane.sh",
      "pkill -9 -U $(id -u) -f run-lane.sh || true",
      'pkill -"$sig" -U 501 -f run-lane.sh',
      "pkill -$s -U 501 -f run-lane.sh",
      "opts='-U 501'; pgrep $opts -f run-lane.sh",
      "pgrep $unknown -f run-lane.sh",  # it may hold options
      'opts="-U $uid"; pgrep $opts -f "$APP-server"',
      "opts='-U 501'; pgrep -f $opts run-lane.sh",
      "opts='-U 501'; pgrep $opts -l",
      'pgrep ${U:+-U "$U"} -f "$APP-server"',
      "cat > t.sh <<'EOF'\nopts='-U 501'\npgrep $opts -f run-lane.sh\nEOF",
      "pkill -f run-lane.sh 2>/dev/null",
      "pkill -f run-lane.sh >/dev/null 2>&1; true",
      "pkill -f run-lane.sh &>/dev/null",
      "pkill -f run-lane.sh & wait -n",
      "pkill -f run-lane.sh  # not -U 501 here",
      "pkill -f 'run-lane.sh --pane -U 501'",
      "pkill -f -- '--port 8765'",
      "ssh box 'pkill -U 501 -f run-lane.sh' | tail -5",
      "ssh box pgrep -f run-lane.sh | grep -v x",
      "sudo -u me pgrep -U 501 -f run-lane.sh",
      "pgrep -f run-lane.sh | xargs -r kill -9",
      "pgrep -f run-lane.sh | xargs ps -o pid,command -p",
      "pgrep -d ' ' -f run-lane.sh | xargs kill",
      "pgrep --delimiter ' ' -f run-lane.sh | xargs kill",
      "if ! pgrep -qf run-lane.sh; then ls -l; fi",
      "(pgrep -f run-lane.sh) && ls -l",
      "docker exec app pgrep run -l",  # a container is Linux
      "man pkill -f name -U 501",
      "grep -rn 'pkill -f name -U 501' docs",
      "git commit -m 'never pkill -f name -U 501' -- notes.md",
      "git commit -m \"$(cat <<'EOF'\npkill -f name -U 501\nEOF\n)\" -- notes.md",
    ):
      with self.subTest(command=command):
        self.assert_allowed(command)

  def test_reads_the_order_in_a_shell_script_it_writes(self):
    double_quoted = self.SCRIPT.replace("'", '"')
    for command in (
      f"cat > t.sh {self.SCRIPT}",
      f"cat >> t.sh {self.SCRIPT}bash t.sh",
      f"tee /tmp/t.bash {self.SCRIPT}",
      f'cat > "$f" {self.SCRIPT}',  # known by its `#!` line
      "cat > stop <<-'EOF'\n\t#!/bin/sh\n\tpkill -f run-lane.sh -U 501\n\tEOF",
      f"ssh box 'cd /tmp && cat > t.sh {double_quoted}bash t.sh'",
      "cat > t.sh <<'EOF'\nssh box 'pkill -f run-lane.sh -U 501'\nEOF",
    ):
      with self.subTest(command=command):
        self.assertIn(self.LATE, self.judge(command))

  def test_a_written_file_is_otherwise_left_alone(self):
    late = "pkill -f run-lane.sh -U 501"
    for command in (
      f"cat > notes.md <<'EOF'\n{late}\nEOF",
      f"cat > t.py <<'EOF'\n#!/usr/bin/env python3\n{late}\nEOF",
    ):
      with self.subTest(command=command):
        self.assert_allowed(command)
    for body in (
      f"# {late}\necho '{late}'",
      # Only the order: a script's values are known when it runs.
      'kill "$1"\npkill -f "$NAME"\ntmux kill-server\nkillall node',
      "for p in $(pgrep -f pytest); do kill $p; done",
      # A variable before the options may hold options too.
      'pkill $SIG -f "$pat"',
      'pkill ${SIG:+-$SIG} -f "$pat"',
      'pgrep $PGREP_OPTS -f "$1"',
      "pkill $SIG $MORE -f run-lane.sh",
      'exec pgrep ${1:+-u "$1"} -f run-lane.sh',
      'pgrep "$@"',
    ):
      with self.subTest(body=body):
        self.assert_allowed(f"cat > t.sh <<'EOF'\n{body}\nEOF")
        read_whole = f"cat > t.sh <<'EOF'\n{body}\n{late}\nEOF"
        self.assertIn(self.LATE, self.judge(read_whole))

  def test_a_big_written_script_stays_fast(self):
    # The hook times out at 10 s, and then blocks nothing.
    late = "pkill -f run-lane.sh -U 501\n"
    line = "pgrep -U 501 -f run-lane.sh | while read -r p; do echo $p; done\n"
    many = f"cat > t.sh <<'EOF'\n{line * 1000}EOF\n"
    for command in (
      f"cat > t.sh <<'EOF'\n{'echo hi; ' * 200_000}\nEOF",
      f"cat > t.sh <<'EOF'\n{line * 20_000}EOF",
      many * 20,
      "pgrep ${x:+" + "-f a " * 20_000,
      "pgrep " + "$x " * 20_000 + "-U 501",
    ):
      start = time.monotonic()
      self.assert_allowed(command)
      self.assertLess(time.monotonic() - start, 5)
    self.assertIn(self.LATE, self.judge(f"cat > t.sh <<'EOF'\n{line * 1000}{late}EOF"))

  def test_the_message_says_how_to_write_it(self):
    reason = self.judge("pgrep -f run-lane.sh -U 501")
    self.assertIn("`-U` comes after the pattern", reason)
    self.assertIn("`pgrep -U 501 -f NAME`", reason)
    self.assertIn("record its pid when you start it", reason)

  def test_the_hook_itself_refuses_it(self):
    self.assertIn(self.LATE, decide("ssh box 'pkill -f run-lane.sh -U 501'"))


class HookTests(unittest.TestCase):
  def test_bad_input_passes(self):
    for payload in ("", "not json", "[]", '{"tool_input": 3}', '{"tool_input": {}}'):
      result = subprocess.run(  # noqa: S603
        [sys.executable, str(GUARD)],
        input=payload,
        capture_output=True,
        text=True,
        check=True,
      )
      self.assertEqual(result.stdout, "")

  def test_codex_argv_commands(self):
    result = subprocess.run(  # noqa: S603
      [sys.executable, str(GUARD)],
      input=json.dumps(
        {"tool_input": {"command": ["bash", "-lc", "printenv FAKE_TOKEN"]}}
      ),
      capture_output=True,
      text=True,
      check=True,
    )
    self.assertIn("Blocked", result.stdout)

  def test_codex_workdir_moves_the_cwd(self):
    with tempfile.TemporaryDirectory() as tmp:
      (Path(tmp) / "sub").mkdir()
      (Path(tmp) / "sub/app.env").write_text("FAKE_API_KEY=x\n")
      (Path(tmp) / "app.env").write_text("APP_PORT=1\n")
      call = {
        "tool_input": {"command": ["bash", "-lc", "cat app.env"], "workdir": "sub"},
        "cwd": tmp,
      }
      result = subprocess.run(  # noqa: S603
        [sys.executable, str(GUARD)],
        input=json.dumps(call),
        capture_output=True,
        text=True,
        check=True,
      )
    self.assertIn("line 1 looks secret", result.stdout)


if __name__ == "__main__":
  unittest.main()
