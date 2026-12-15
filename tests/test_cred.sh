#!/usr/bin/env bash
#
# Smoke test for scripts/cred against the real store of this host: the login
# Keychain on macOS (one throwaway item, removed at exit), systemd-creds in a
# temp CRED_DIR on Linux. Skips (exit 0) when the store isn't usable here,
# e.g. a locked Keychain over SSH. A random canary value must never appear in
# any output.

set -euo pipefail

ROOT=$(cd "${BASH_SOURCE[0]%/*}/.." && pwd)
CRED="$ROOT/scripts/cred"
TEMP=$(mktemp -d)
NAME="cred-smoke-$$-$RANDOM"
CANARY="canary$(od -An -tx1 -N12 /dev/urandom | tr -d ' \n')"
LOG="$TEMP/log"

cleanup() {
  "$CRED" rm "$NAME" >/dev/null 2>&1 || true
  if [[ "$(uname -s)" == Darwin ]]; then # items made below
    "$CRED" rm "$NAME-old" >/dev/null 2>&1 || true
    "$CRED" rm "$NAME-hex" >/dev/null 2>&1 || true
    /usr/bin/security delete-generic-password -a "$USER" -s "$NAME-old" >/dev/null 2>&1 || true
    /usr/bin/security delete-generic-password -a smoke-acct -s "$NAME-hex" >/dev/null 2>&1 || true
  fi
  rm -rf "$TEMP"
}
trap cleanup EXIT

if [[ "$(uname -s)" == Linux ]]; then
  export CRED_DIR="$TEMP/store"
  if ! printf x | /usr/bin/systemd-creds --user encrypt --name=probe - "$TEMP/probe" >/dev/null 2>&1; then
    echo "skip: systemd-creds --user doesn't work here"
    exit 0
  fi
fi

sha() { if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi | cut -c1-64; }
logged() { tee -a "$LOG"; } # stdout goes to the canary check too
fail() {
  echo "FAIL: $*" >&2
  exit 1
}
# run_ok/run_fails CMD...: run cred, logging all output.
run_ok() { "$CRED" "$@" >>"$LOG" 2>&1 || fail "cred $1 should succeed"; }
run_fails() { if "$CRED" "$@" >>"$LOG" 2>&1; then fail "cred $1 should fail"; fi; }

# set, from stdin
if ! printf '%s\n' "$CANARY" | "$CRED" set "$NAME" >>"$LOG" 2>&1; then
  if [[ "$(uname -s)" == Darwin ]]; then
    echo "skip: can't write the login Keychain here (locked? helper missing? run cred setup from the GUI session)"
    exit 0
  fi
  fail "cred set"
fi
grep -qx "$NAME" < <("$CRED" list 2>>"$LOG" | logged) || fail "list should show $NAME"

# run: the child gets the value (compared by hash, inside the child)
want=$(printf '%s' "$CANARY" | sha)
# shellcheck disable=SC2016 # expanded by the child shell
got=$("$CRED" run "SMOKE_V=$NAME" -- sh -c 'printf %s "$SMOKE_V" | { sha256sum 2>/dev/null || shasum -a 256; } | cut -c1-64' 2>>"$LOG" | logged)
[[ "$got" == "$want" ]] || fail "run should export the stored value"
# ... and only the child: the caller's environment is unchanged.
[[ -z "${SMOKE_V:-}" ]] || fail "run leaked into the caller"
# stored_hash: the hash of what run exports for NAME now
# shellcheck disable=SC2016 # expanded by the child shell
stored_hash() { "$CRED" run "SMOKE_V=$NAME" -- sh -c 'printf %s "$SMOKE_V" | { sha256sum 2>/dev/null || shasum -a 256; } | cut -c1-64' 2>>"$LOG" | logged; }

# The child gets the caller's umask, not cred's 077.
[[ "$(umask 022 && "$CRED" run "SMOKE_V=$NAME" -- sh -c umask 2>>"$LOG")" == *022 ]] || fail "run should restore the caller's umask"

# xtrace never shows a value: bash -x, or SHELLOPTS=xtrace in the environment.
bash -x "$CRED" run "SMOKE_V=$NAME" -- true >>"$LOG" 2>&1 || fail "run under bash -x"
printf '%s' "$CANARY" | bash -x "$CRED" set "$NAME" >>"$LOG" 2>&1 || fail "set under bash -x"
printf '%s' "$CANARY" | env SHELLOPTS=xtrace "$CRED" set "$NAME" >>"$LOG" 2>&1 || fail "set under SHELLOPTS=xtrace"
env SHELLOPTS=xtrace "$CRED" run "SMOKE_V=$NAME" -- true >>"$LOG" 2>&1 || fail "run under SHELLOPTS=xtrace"
[[ "$(stored_hash)" == "$want" ]] || fail "value changed under xtrace"

# secret-proxy's own names are off limits.
run_fails run "V=secret-proxy_$NAME" -- true

if [[ "$(uname -s)" == Darwin ]]; then
  # Any bytes but NUL, long values included, read back whole.
  long=$(printf "$CANARY%.0s" $(seq 1 400))$'\t\303\251"\\end' # ~14 KB, tab, accent, quote, backslash
  printf '%s' "$long" | "$CRED" set "$NAME" >>"$LOG" 2>&1 || fail "a long value on macOS"
  [[ "$(stored_hash)" == "$(printf '%s' "$long" | sha)" ]] || fail "a long value should read back whole"
  printf '%s' "$CANARY" | "$CRED" set "$NAME" >>"$LOG" 2>&1 || fail "set back"
  # The item is the helper's (service cred:NAME), so security can't print it:
  # its plain name is unknown to security, and no item with that name exists.
  /usr/bin/security find-generic-password -a "$USER" -s "$NAME" >/dev/null 2>&1 && fail "an item under the plain name exists"
  /usr/bin/security find-generic-password -a "$USER" -s "cred:$NAME" >/dev/null 2>&1 || fail "the item should be service cred:$NAME"
  # Until a Mac is migrated, run falls back to an old item security made.
  /usr/bin/security add-generic-password -a "$USER" -s "$NAME-old" -w "$CANARY-old" >/dev/null 2>&1 || fail "make an old item"
  [[ "$("$CRED" run "SMOKE_V=$NAME-old,SMOKE_W=$NAME" -- sh -c 'printf %s "$SMOKE_V$SMOKE_W" | shasum -a 256 | cut -c1-64' 2>>"$LOG")" == "$(printf '%s' "$CANARY-old$CANARY" | sha)" ]] || fail "run should read an unmigrated old item next to a new one"
  /usr/bin/security delete-generic-password -a "$USER" -s "$NAME-old" >/dev/null 2>&1
  # migrate: an old item that security made is copied, then dropped.
  /usr/bin/security add-generic-password -a "$USER" -s "$NAME-old" -w "$CANARY-old" >/dev/null 2>&1 || fail "make an old item"
  run_ok migrate "$NAME-old"
  [[ "$("$CRED" run "SMOKE_V=$NAME-old" -- sh -c 'printf %s "$SMOKE_V" | shasum -a 256 | cut -c1-64' 2>>"$LOG")" == "$(printf '%s' "$CANARY-old" | sha)" ]] || fail "migrate should copy the value"
  /usr/bin/security find-generic-password -a "$USER" -s "$NAME-old" >/dev/null 2>&1 || fail "migrate should keep the old item"
  run_fails migrate "$NAME-old" # already copied
  run_ok migrate -drop "$NAME-old"
  /usr/bin/security find-generic-password -a "$USER" -s "$NAME-old" >/dev/null 2>&1 && fail "migrate -drop should delete the old item"
  run_ok rm "$NAME-old"
  # ... under another account, and a value security shows as hex.
  /usr/bin/security add-generic-password -a "smoke-acct" -s "$NAME-hex" -w $'not\001text' >/dev/null 2>&1 || fail "make a hex item"
  run_ok migrate "$NAME-hex" smoke-acct
  [[ "$("$CRED" run "SMOKE_V=$NAME-hex" -- sh -c 'printf %s "$SMOKE_V" | shasum -a 256 | cut -c1-64' 2>>"$LOG")" == "$(printf 'not\001text' | sha)" ]] || fail "migrate should copy a hex value as bytes"
  run_ok migrate -drop "$NAME-hex" smoke-acct
  run_ok rm "$NAME-hex"
else
  # A long value is fine here.
  long=$(printf "$CANARY%.0s" $(seq 1 400)) # 14400 bytes
  printf '%s' "$long" | "$CRED" set "$NAME" >>"$LOG" 2>&1 || fail "a long value on Linux"
  [[ "$(stored_hash)" == "$(printf '%s' "$long" | sha)" ]] || fail "a long value should read back whole"
  printf '%s' "$CANARY" | "$CRED" set "$NAME" >>"$LOG" 2>&1 || fail "set back"
  # Each file is bound to its name: a copy under another name doesn't decrypt.
  cp "$CRED_DIR/$NAME.cred" "$CRED_DIR/$NAME-copy.cred"
  run_fails run "V=$NAME-copy" -- touch "$TEMP/started"
  [[ ! -e "$TEMP/started" ]] || fail "a renamed file decrypted under the new name"
  rm -f "$CRED_DIR/$NAME-copy.cred"
fi

# run fails closed: a missing name (alone or next to a good one) starts nothing
run_fails run "SMOKE_V=$NAME-missing" -- touch "$TEMP/started"
run_fails run "SMOKE_V=$NAME,OTHER=$NAME-missing" -- touch "$TEMP/started"
[[ ! -e "$TEMP/started" ]] || fail "run started the command despite a missing secret"
run_fails run "SMOKE_V=$NAME" # no -- COMMAND
run_fails run "bad-var=$NAME" -- true

# refusals never echo a value given in the wrong place
run_fails set "$NAME" "$CANARY"
run_fails set "$CANARY$CANARY"   # key-shaped NAME
run_fails run "V=$CANARY$CANARY" -- true
run_fails get "$NAME"
printf '' | "$CRED" set "$NAME-empty" >>"$LOG" 2>&1 && fail "empty value should be refused"

if [[ "$(uname -s)" == Linux ]]; then
  file="$CRED_DIR/$NAME.cred"
  [[ "$(stat -c %a "$file")" == 600 ]] || fail "store file should be mode 600"
  grep -q "^LoadCredentialEncrypted=$NAME:$file\$" < <("$CRED" unit "$NAME" 2>>"$LOG" | logged) || fail "unit line"
  # The unit line works in a real transient user service.
  if command -v systemd-run >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
    # shellcheck disable=SC2016 # expanded by the service's shell
    got=$(systemd-run --user --quiet --wait --pipe -p "LoadCredentialEncrypted=$NAME:$file" \
      sh -c 'sha256sum <"$CREDENTIALS_DIRECTORY/'"$NAME"'" | cut -c1-64' 2>>"$LOG")
    [[ "$got" == "$want" ]] || fail "LoadCredentialEncrypted should yield the stored value"
  fi
fi

# The no-echo prompt on a terminal: typed twice, stored, never echoed.
if CANARY=$CANARY python3 -I - "$CRED" "$NAME" >>"$LOG" 2>&1 <<'PY'
import os, pty, sys
cred, name = sys.argv[1:]
value = os.environ.pop("CANARY") + "-typed"
pid, fd = pty.fork()
if pid == 0:
    os.execv(cred, [cred, "set", name])
out = b""
for prompt in (b"(not shown): ", b"Again: "):  # answer each prompt once it shows
    while prompt not in out:
        out += os.read(fd, 1024)
    os.write(fd, value.encode() + b"\n")
while True:
    try:
        chunk = os.read(fd, 1024)
    except OSError:
        break
    if not chunk:
        break
    out += chunk
_, status = os.waitpid(pid, 0)
sys.stdout.write(out.decode(errors="replace"))
sys.exit(os.waitstatus_to_exitcode(status))
PY
then :; else fail "set from the terminal prompt"; fi
want=$(printf '%s' "$CANARY-typed" | sha)
# shellcheck disable=SC2016 # expanded by the child shell
got=$("$CRED" run "SMOKE_V=$NAME" -- sh -c 'printf %s "$SMOKE_V" | { sha256sum 2>/dev/null || shasum -a 256; } | cut -c1-64' 2>>"$LOG" | logged)
[[ "$got" == "$want" ]] || fail "the typed value should be stored"

run_ok rm "$NAME"
run_fails rm "$NAME"
if grep -qx "$NAME" < <("$CRED" list 2>>"$LOG" | logged); then fail "rm should remove $NAME"; fi

if [[ "$(uname -s)" == Darwin ]]; then
  # Over SSH a failed set never passes on an older helper's "remove it" advice:
  # the Keychain is locked there and the item is fine.
  printf '#!/bin/sh\necho "remove it, then set it again" >&2\nexit 1\n' >"$TEMP/old-helper"
  chmod +x "$TEMP/old-helper"
  out=$(printf x | SSH_CONNECTION="1 2 3 4" CRED_KEYCHAIN_HELPER="$TEMP/old-helper" "$CRED" set "$NAME" 2>&1) &&
    fail "set should fail when the helper does"
  [[ "$out" == *"delete nothing"* && "$out" != *"remove it"* ]] || fail "over SSH set should say delete nothing: $out"
fi

if grep -qF "$CANARY" "$LOG"; then fail "the value appeared in cred's output"; fi
echo "ok: cred smoke ($(uname -s))"
