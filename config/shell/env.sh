# shellcheck shell=sh
# Public defaults for every shell, non-interactive SSH commands included, in
# plain sh so that zsh and bash can both source it. Private ~/.env files and
# credential lookups stay in the interactive loader: a job or an `ssh HOST CMD`
# must not hold them. Editor, prompt and colors stay there too.
# shellcheck disable=SC1091
. "$HOME/dotfiles/config/paths.sh"

# Zsh does not read /etc/profile. Supply a UTF-8 default for bare sessions,
# including SSH commands, but preserve explicit locale choices (even C).
# Never set LC_ALL: callers must remain able to override individual categories.
if [ -z "${LANG:-}" ] && [ -z "${LC_ALL:-}" ] && [ -z "${LC_CTYPE:-}" ]; then
  _om_probe='❯'
  _om_locales="
$(locale -a 2>/dev/null)
"
  for _om_i in C.UTF-8 C.utf8 en_US.UTF-8 en_US.utf8; do
    # A native locale command and a packaged shell may use different libc data.
    # Accept only a locale that this shell can actually use for multibyte text.
    case $_om_locales in
      *"
$_om_i
"*)
        # shellcheck disable=SC2030 # only this probe sees it
        if (export LANG="$_om_i"; [ "${#_om_probe}" = 1 ]); then
          # shellcheck disable=SC2031
          export LANG="$_om_i"
          break
        fi
        ;;
    esac
  done
  unset _om_probe _om_locales _om_i
fi

# Hugging Face's Python libraries: no usage data. Not DO_NOT_TRACK, which would
# cover it too: scripts/telemetry_off says what that breaks in Claude Code.
export HF_HUB_DISABLE_TELEMETRY=1

export OLLAMA_HOST="${OLLAMA_HOST:-m4128.local:11434}"
export OLLAMA_TIMEOUT_MS="${OLLAMA_TIMEOUT_MS:-10000}"
export OLLAMA_LOAD_TIMEOUT="${OLLAMA_LOAD_TIMEOUT:-10m}"
export OLLAMA_KEEP_ALIVE="${OLLAMA_KEEP_ALIVE:-10m}"
export LOCAL_MODEL="${LOCAL_MODEL:-inkling-2-mini:latest}"
export LOCAL_MODEL_REASONING="${LOCAL_MODEL_REASONING:-high}"
# Preserve the existing contract: MODEL follows LOCAL_MODEL.
export MODEL="${LOCAL_MODEL}"

# Where the toolchains live and what builds need, the same for a terminal and
# for a command: a build works in both or in neither.
export PYENV_ROOT="$HOME/.pyenv"
export BUN_INSTALL="$HOME/.bun"
export PNPM_HOME="$HOME/Library/pnpm"
if [ -d /opt/homebrew/bin ]; then
  export HOMEBREW_PREFIX=/opt/homebrew
  export HOMEBREW_CELLAR=/opt/homebrew/Cellar
  export HOMEBREW_REPOSITORY=/opt/homebrew
  # These native-build overrides belong to Apple Silicon Homebrew only.
  # Linux keeps its inherited flags and distro-provided library discovery.
  case :${PKG_CONFIG_PATH:-}: in
    *:/opt/homebrew/opt/sqlite/lib/pkgconfig:*) ;;
    *) export PKG_CONFIG_PATH="/opt/homebrew/opt/sqlite/lib/pkgconfig:/opt/homebrew/opt/curl/lib/pkgconfig:${PKG_CONFIG_PATH:-}" ;;
  esac
  export LDFLAGS="${LDFLAGS--L/opt/homebrew/lib -L/opt/homebrew/opt/openssl/lib -L/opt/homebrew/opt/openssl@3/lib -L/opt/homebrew/opt/curl/lib -L/opt/homebrew/opt/mysql-client/lib -L/opt/homebrew/opt/libpq/lib -L/opt/homebrew/opt/sqlite/lib}"
  export CPPFLAGS="${CPPFLAGS--I/opt/homebrew/include -I/opt/homebrew/opt/openssl/include -I/opt/homebrew/opt/openssl@3/include -I/opt/homebrew/opt/curl/include -I/opt/homebrew/opt/mysql-client/include -I/opt/homebrew/opt/libpq/include -I/opt/homebrew/opt/sqlite/include}"
  # Start the lazy tmux server through launchd so terminal-app updates don't
  # cut its Local Network access (see tmux/README.md).
  export TMUX_LAZY_LAUNCHD=1
elif [ -d /home/linuxbrew/.linuxbrew/bin ]; then
  export HOMEBREW_PREFIX=/home/linuxbrew/.linuxbrew
  export HOMEBREW_CELLAR=/home/linuxbrew/.linuxbrew/Cellar
  export HOMEBREW_REPOSITORY=/home/linuxbrew/.linuxbrew/Homebrew
fi

export TABSIZE=2
export BAT_STYLE="${BAT_STYLE-header}"
export BAT_THEME="${BAT_THEME-ansi}"
export KOKORO_VOICES_PT="${KOKORO_VOICES_PT-pf_dora,af_heart,if_sara,ff_siwis,ef_dora,pm_santa}"
export KOKORO_VOICES_EN="${KOKORO_VOICES_EN-bf_emma,af_heart,af_bella,bf_isabella,ff_siwis,if_sara}"
# secret-proxy: `just check` fails instead of skipping when the private
# leak deny list (.leak-denylist, outside git) is missing.
export LEAK_REQUIRE="${LEAK_REQUIRE-1}"
