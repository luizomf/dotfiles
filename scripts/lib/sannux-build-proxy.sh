# shellcheck shell=bash
#
# sannux-build-proxy.sh — sourced by the sannux wrapper for `build` and
# `rebuild`.
#
# On Linux, a Sannux image build runs in a secret-proxy sandbox (default
# sannux-build): its RUN steps (apt, vendor installers, `npm install -g` with
# every package's postinstall script) and BuildKit's own image pulls reach only
# the hosts that sandbox allows, through its proxy socket. Nothing else gets
# out: no DNS, no direct dial. A hijacked package can't beacon to, or fetch a
# second stage from, an arbitrary host during the build. Limits: the allowed
# hosts themselves (GitHub, npm, Docker Hub, GCS) serve anyone's content and
# take uploads to an attacker's account; and a package that just plants itself
# in the image runs later, at `sannux run`, with that run's network.
#
# How: a sidecar container with no network serves the sandbox socket on its
# loopback (`secret-proxy bridge`, 127.0.0.1:3128), and a throwaway buildx
# builder (docker-container driver) joins that network namespace, so BuildKit
# and every RUN step see only loopback and the proxy. Compose builds through
# it (BUILDX_BUILDER), with the proxy as build args
# (sannux-build-proxy.override.yml; BuildKit's predefined proxy args stay out
# of the image history). sannux_build_proxy_down removes both, with the
# builder's cache, so nothing accumulates between rebuilds.
#
# The sandbox must be granted no secret (`secret-proxy list`'s USED BY): with
# none, the proxy tunnels every connection untouched, so the build needs no
# CA and no install script can use a credential. Allowed hosts live in
# secret-proxy's config (profile `installs` plus the build's own extras); a
# refused one shows in `secret-proxy log -sandbox NAME`.
#
#   SANNUX_BUILD_SANDBOX   sandbox name (default sannux-build)
#   SANNUX_BUILD_PROXY=0   build on Docker's default network, unconfined (warned)
#
# Off Linux (Docker Desktop can't mount a host socket) it builds unconfined,
# with a note. It fails closed: without the socket, with a granted secret, or
# when the sidecar or builder won't start, it returns 1 and the caller must
# not build. sannux_build_proxy_require_image keeps Compose from building a
# missing image on its own (unconfined) when a run starts.

sannux_build_proxy_override="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/sannux-build-proxy.override.yml"
# Any image runs the sidecar: only the mounted static secret-proxy binary runs
# in it. Pinned like the templates' base, so it is already in the image store.
sannux_build_proxy_image="debian:trixie-slim@sha256:62bd423aeee912639ca8ee681c2b762cb3e25137e0a92b20be455898a9f034ad"
# BuildKit runs privileged: pinned by digest, never a floating tag the host
# re-pulls on every build. Bump: `docker pull moby/buildkit:buildx-stable-1`,
# then its RepoDigests and `buildkitd --version`.
sannux_build_proxy_buildkit="moby/buildkit:v0.35.2@sha256:806a47f64ca083ba5729962932a9a5221cce2caf09948e20e671161835091f0c"
sannux_build_proxy_names=()

sannux_build_proxy_unconfined() {
  [[ "$(uname -s)" != Linux || "${SANNUX_BUILD_PROXY:-1}" == 0 ]]
}

# sannux_build_proxy_require_image TEMPLATE: on Linux, fail when the
# template's image is missing, so `compose run`/`up` never builds it
# themselves on Docker's default network.
sannux_build_proxy_require_image() {
  local template="${1:?Set the Sannux template name}"
  sannux_build_proxy_unconfined && return 0
  docker image inspect "sannux/${template}:latest" >/dev/null 2>&1 && return 0
  printf 'sannux: no image sannux/%s:latest; build it first (through the build sandbox): sannux build %s\n' \
    "$template" "$template" >&2
  return 1
}

# Removes builders and bridges left by a run that died before its cleanup
# (SIGKILL, reboot): their names carry the PID of the run that made them.
sannux_build_proxy_sweep() {
  local name pid
  while IFS= read -r name; do
    pid="${name#sannux-build-}"
    pid="${pid%%-*}"
    [[ "$pid" =~ ^[0-9]+$ ]] || continue
    kill -0 "$pid" 2>/dev/null && continue
    docker buildx rm --force "$name" >/dev/null 2>&1 || true
    docker rm --force "$name-bridge" >/dev/null 2>&1 || true
  done < <(docker ps --all --format '{{.Names}}' 2>/dev/null |
    sed -nE -e 's/^(sannux-build-[0-9]+-[0-9]+)-bridge$/\1/p' \
      -e 's/^buildx_buildkit_(sannux-build-[0-9]+-[0-9]+)0$/\1/p' | sort -u)
}

sannux_build_proxy_up() {
  local template_dir="${1:?Set the template directory}"
  if [[ "$(uname -s)" != Linux ]]; then
    printf 'sannux: not Linux: this build reaches any host (Docker Desktop has no secret-proxy sandbox).\n' >&2
    return 0
  fi
  if [[ "${SANNUX_BUILD_PROXY:-1}" == 0 ]]; then
    printf 'sannux: SANNUX_BUILD_PROXY=0: this build reaches any host (no secret-proxy sandbox).\n' >&2
    return 0
  fi

  local sandbox="${SANNUX_BUILD_SANDBOX:-sannux-build}"
  if [[ ! "$sandbox" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
    printf 'sannux: invalid SANNUX_BUILD_SANDBOX: %s\n' "$sandbox" >&2
    return 1
  fi
  local bin="$HOME/.local/bin/secret-proxy"
  local dir="${SANNUX_PROXY_RUN_DIR:-/run/user/$(id -u)/secret-proxy}/$sandbox"
  if [[ -L "$bin" ]]; then
    bin="$(readlink -f -- "$bin")" || bin="$HOME/.local/bin/secret-proxy"
  fi
  if [[ ! -f "$bin" || ! -x "$bin" ]]; then
    printf 'sannux: build sandbox: no executable secret-proxy at %s\n' \
      "$HOME/.local/bin/secret-proxy" >&2
    return 1
  fi
  if [[ ! -S "$dir/proxy.sock" ]]; then
    printf 'sannux: no secret-proxy socket for build sandbox %s (in its config?): %s\n' \
      "$sandbox" "$dir/proxy.sock" >&2
    return 1
  fi
  if [[ ! -f "$sannux_build_proxy_override" ]]; then
    printf 'sannux: build sandbox: missing %s\n' "$sannux_build_proxy_override" >&2
    return 1
  fi
  # A grant would put a credential in reach of every install script (minted
  # and signing ones leave no placeholder in the environment to spot), so read
  # the grants themselves: the last column of `list` names who may use each.
  local users
  if ! users="$("$bin" list | awk 'NR > 1 { print $NF }')"; then
    printf 'sannux: secret-proxy list failed.\n' >&2
    return 1
  fi
  if tr ',' '\n' <<<"$users" | grep -qxF -- "$sandbox"; then
    printf 'sannux: build sandbox %s is granted a secret; a build sandbox must be granted none (secret-proxy config).\n' \
      "$sandbox" >&2
    return 1
  fi

  sannux_build_proxy_sweep
  local name="sannux-build-$$-${RANDOM}"
  sannux_build_proxy_names=("$name")
  if ! docker run --detach --name "$name-bridge" --network none --restart no \
    --volume "$dir:/run/secret-proxy:ro" \
    --volume "$bin:/usr/local/bin/secret-proxy:ro" \
    --entrypoint /usr/local/bin/secret-proxy \
    "$sannux_build_proxy_image" bridge >/dev/null; then
    printf 'sannux: build sandbox: the bridge container did not start.\n' >&2
    sannux_build_proxy_down
    return 1
  fi
  local proxy=http://127.0.0.1:3128
  if ! docker buildx create --name "$name" --driver docker-container \
    --driver-opt "image=$sannux_build_proxy_buildkit" \
    --driver-opt "network=container:$name-bridge" \
    --driver-opt "env.HTTPS_PROXY=$proxy" --driver-opt "env.HTTP_PROXY=$proxy" \
    --driver-opt "env.https_proxy=$proxy" --driver-opt "env.http_proxy=$proxy" \
    --driver-opt default-load=true >/dev/null ||
    ! docker buildx inspect --bootstrap "$name" >/dev/null; then
    printf 'sannux: build sandbox: the buildx builder did not start.\n' >&2
    sannux_build_proxy_down
    return 1
  fi
  printf 'sannux: building through secret-proxy sandbox %s (log: secret-proxy log -sandbox %s).\n' \
    "$sandbox" "$sandbox" >&2

  export BUILDX_BUILDER="$name"
  export SANNUX_BUILD_PROXY_URL="$proxy"
  export COMPOSE_FILE="${template_dir%/}/compose.yml:$sannux_build_proxy_override"
}

# Removes the builder (its cache volume included) and the bridge container.
sannux_build_proxy_down() {
  local name
  for name in ${sannux_build_proxy_names[@]+"${sannux_build_proxy_names[@]}"}; do
    docker buildx rm --force "$name" >/dev/null 2>&1 || true
    docker rm --force "$name-bridge" >/dev/null 2>&1 || true
  done
  sannux_build_proxy_names=()
}
