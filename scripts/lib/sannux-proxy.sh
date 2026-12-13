# shellcheck shell=bash
#
# sannux-proxy.sh — sourced by sannux_ephemeral and the sannux wrapper.
#
# On Linux, a Sannux claude-code container runs in a secret-proxy sandbox:
# no network but the sandbox's proxy socket, and an env file from
# `secret-proxy env -sandbox NAME` whose CLAUDE_CODE_OAUTH_TOKEN is the
# proxy's placeholder. The proxy swaps the real token into the Authorization
# header toward api.anthropic.com only, so the container never holds it; the
# template's .env holds a placeholder too. The sandbox needs a grant like
# "CLAUDE_CODE_OAUTH_TOKEN=<proxy secret name>" in secret-proxy's config.
#
# sannux_proxy_setup TEMPLATE TEMPLATE_DIR exports COMPOSE_FILE (the template's
# compose.yml plus sannux-proxy.override.yml) and the paths the override
# reads. It does nothing for other templates, when COMPOSE_FILE is already set
# (a caller with its own sandbox), or off Linux (Docker Desktop can't connect
# to a sandbox socket; there the container gets the .env value). It fails
# closed: without the socket, or without the placeholder in the env file, it
# returns 1 and the caller must not start the container.
#
#   SANNUX_SANDBOX   sandbox name (default sannux)
#   SANNUX_PROXY=0   skip the sandbox; the container gets the .env value
#                    (a rollback, once a real token is back in .env)
#
# Shells (--entrypoint bash) skip the bridge, so they get no network.

sannux_proxy_override="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/sannux-proxy.override.yml"

sannux_proxy_setup() {
  local template="${1:?Set the Sannux template name}"
  local template_dir="${2:?Set the template directory}"
  [[ "$template" == claude-code && -z "${COMPOSE_FILE:-}" ]] || return 0
  [[ "$(uname -s)" == Linux ]] || return 0
  if [[ "${SANNUX_PROXY:-1}" == 0 ]]; then
    printf 'sannux: SANNUX_PROXY=0: %s runs without the secret-proxy sandbox.\n' \
      "$template" >&2
    return 0
  fi

  local sandbox="${SANNUX_SANDBOX:-sannux}"
  if [[ ! "$sandbox" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
    printf 'sannux: invalid SANNUX_SANDBOX: %s\n' "$sandbox" >&2
    return 1
  fi
  # Absolute paths: queue jobs and Omnews runners have no interactive PATH.
  local bin="$HOME/.local/bin/secret-proxy"
  local dir="${SANNUX_PROXY_RUN_DIR:-/run/user/$(id -u)/secret-proxy}/$sandbox"
  # A symlink (an install that links the build) is fine: mount its target.
  if [[ -L "$bin" ]]; then
    bin="$(readlink -f -- "$bin")" || bin="$HOME/.local/bin/secret-proxy"
  fi
  if [[ ! -f "$bin" || ! -x "$bin" ]]; then
    printf 'sannux: secret-proxy sandbox: no executable secret-proxy at %s\n' \
      "$HOME/.local/bin/secret-proxy" >&2
    return 1
  fi
  local file
  for file in "$dir/bundle.pem" "$sannux_proxy_override"; do
    if [[ ! -f "$file" || -L "$file" || ! -r "$file" ]]; then
      printf 'sannux: secret-proxy sandbox: missing readable file: %s\n' "$file" >&2
      return 1
    fi
  done
  if [[ ! -S "$dir/proxy.sock" ]]; then
    printf 'sannux: no secret-proxy socket for sandbox %s (in its config?): %s\n' \
      "$sandbox" "$dir/proxy.sock" >&2
    return 1
  fi

  # Placeholders and paths only, no secret values; rewritten on every run.
  local state="$HOME/.local/state/sannux-proxy"
  mkdir -p "$state" && chmod 0700 "$state" || return 1
  local env_file="$state/$sandbox.env" tmp
  tmp="$(umask 077 && mktemp "$env_file.XXXXXX")" || return 1
  if ! "$bin" env -sandbox "$sandbox" >"$tmp"; then
    rm -f -- "$tmp"
    printf 'sannux: secret-proxy env -sandbox %s failed.\n' "$sandbox" >&2
    return 1
  fi
  # Without the grant, the .env value would reach the container unnoticed.
  if ! grep -q '^CLAUDE_CODE_OAUTH_TOKEN=sk-ant-proxymanaged' "$tmp"; then
    rm -f -- "$tmp"
    printf 'sannux: sandbox %s grants no CLAUDE_CODE_OAUTH_TOKEN placeholder; add one to its secrets in secret-proxy config.\n' \
      "$sandbox" >&2
    return 1
  fi
  mv -f -- "$tmp" "$env_file"

  export SANNUX_PROXY_ENV_FILE="$env_file"
  export SANNUX_PROXY_SANDBOX_DIR="$dir"
  export SANNUX_PROXY_BIN="$bin"
  export COMPOSE_FILE="${template_dir%/}/compose.yml:$sannux_proxy_override"
}
