# Copyright (c) 2026 Otávio Miranda

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).resolve().parents[1]
GUARD = REPOSITORY / "scripts/agent_command_guard"
# It loads its shell parser from scripts/agent_delete_guard, so a change there
# runs these tests too.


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
      "env | cut -d= -f1",
      "env | cut -d= -f1 | sort",
      "env | cut -d= -f1 | grep -i proxy",
      "printenv | cut -d= -f1",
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
      "tmux show-environment | cut -d= -f1",
      "tmux show-environment -g TERM",
      "docker inspect -f '{{.State.Status}}' web",
      "docker volume inspect -f '{{.Name}} {{.Options.device}}' data",
      "docker volume ls",
      "docker inspect --format '{{json .State}}' web",
      "docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' web | cut -d= -f1",
      "docker compose config --services",
      "docker compose config -q",
      "docker exec web ls /app",
      "docker ps",
      "ssh host uptime",
      "ssh host 'env | cut -d= -f1'",
      "cat .env.example",
      "cat .env.sample .env.template",
      "cat example.env",
      "cut -d= -f1 .env",
      "grep -c . .env",
      "grep -l FAKE_TOKEN .env",
      "wc -l .env",
      "jq keys ~/.codex/auth.json",
      "jq 'paths | map(tostring) | join(\".\")' auth.json",
      "cat .env | cut -d= -f1",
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
      "grep -Eo '^[^#=]*=' host.env",
      "cut -d= -f1 .env",
      "sed 's/=.*//' .env",
      "awk -F= '{print $1}' .env",
      "env | sed 's/=.*//'",
      "env | awk -F= '{print $1}'",
      "sed -i.bak 's/^PORT=.*/PORT=8080/' .env",
      "sed 's/=.*/=<redacted>/' .env",
      "head -5 .env | sed 's/=.*/=…/'",
      "{ printf 'PASS='; security find-generic-password -s x -w; } | ssh h 'cat >f'",
      '{ echo head; echo "$(security find-generic-password -s x -w)"; } > out.csv',
      'v=$(security find-generic-password -s x -w); echo "t=$(date +%T)"',
      "(printenv FAKE_TOKEN; echo) | wc -c",
      "sed -n 's/=.*//p' .env",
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

  def test_messages_teach_the_safe_alternative(self):
    reason = decide("printenv FAKE_API_KEY")
    self.assertIn("env | cut -d= -f1", reason)
    self.assertIn("secret-proxy check NAME", reason)
    self.assertIn("cred run NAME -- COMMAND", reason)
    self.assertIn("cut -d= -f1 FILE", decide("cat .env"))
    self.assertIn("$(security", decide("security find-generic-password -s x -w"))

  def test_read_tool_on_credential_files(self):
    self.assertIn("Blocked", decide(file_path=str(Path.home() / ".codex/auth.json")))
    self.assertIn("Blocked", decide(file_path="/srv/app/.env"))
    self.assertEqual(decide(file_path="/srv/app/.env.example"), "")
    self.assertEqual(decide(file_path=str(GUARD)), "")


def load_guard() -> Any:  # noqa: ANN401
  """The guard as a module, to judge many env file lines fast."""
  sys.dont_write_bytecode = True
  loader = importlib.machinery.SourceFileLoader("agent_command_guard", str(GUARD))
  spec = importlib.util.spec_from_loader(loader.name, loader)
  assert spec is not None
  module = importlib.util.module_from_spec(spec)
  sys.modules[loader.name] = module
  loader.exec_module(module)
  return module


# Fake credential material, built here so no real-looking secret sits in git.
NOISE = "".join(
  chr(65 + (i * 7) % 26) + chr(97 + (i * 5) % 26) + str(i % 10) for i in range(16)
)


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
    self.assertIn("cut -d= -f1 FILE", reason)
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
        self.assertRegex(reason, "-- <files>|your own files")

  def test_follows_cd_and_git_c_into_the_shared_checkout(self):
    self.assertTrue(self.decide(f"cd {self.shared} && git add -A", self.other))
    self.assertTrue(self.decide(f"git -C {self.shared} commit -m x", self.other))
    self.assertTrue(self.decide("git add .", self.shared / "sub"))
    self.assertTrue(
      self.decide(f"bash -c 'cd {self.shared} && git add -A'", self.other)
    )

  def test_lets_through_named_files(self):
    for command in (
      (
        "git add a.md b.md && git commit -m 'wiki: x' -- a.md b.md"
        " && git pull --rebase --autostash && git push"
      ),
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
      "git pull --rebase --autostash",
      "git log --all --oneline",
    ):
      with self.subTest(command=command):
        self.assertEqual(self.decide(command), "", command)

  def test_subshells_keep_their_cd(self):
    self.assertEqual(
      self.decide(
        f"(cd {self.shared} && git pull --rebase --autostash); git add -A", self.other
      ),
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
