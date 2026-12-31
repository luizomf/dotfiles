# shellcheck shell=bash
# Load local service configuration, including hidden .env.* files.
load_local_env() {
  local env_file env_name
  if [[ -n "${ZSH_VERSION:-}" ]]; then
    setopt localoptions nullglob
  fi

  # Preserve compatibility with hosts that still use a single ~/.env file.
  if [[ -f "${HOME}/.env" ]]; then
    # shellcheck disable=SC1091
    source "${HOME}/.env"
  elif [[ -d "${HOME}/.env" ]]; then
    for env_file in "${HOME}"/.env/.env.*; do
      [[ -f "$env_file" ]] || continue
      # Only .env.NAME: a backup beside its file (.env.proxy.bak-DATE, .old,
      # an editor's ~) would load after it and undo its edit (2026-12-17).
      env_name="${env_file##*/}"
      [[ "${env_name#.env.}" == *[.~]* ]] && continue
      # shellcheck disable=SC1090
      source "$env_file"
    done
  fi
}
load_local_env
unset -f load_local_env
