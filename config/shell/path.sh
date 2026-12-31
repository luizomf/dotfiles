# shellcheck shell=sh
# The one PATH policy, in plain sh so that zsh and bash can both source it.
# Every shell gets the same commands in the same order, a terminal, `zsh -c` and
# `ssh HOST CMD` alike (scripts/shell_parity checks it). Add directories here,
# not in a startup file. Sourcing it again changes nothing.
#
# Order: ours, what the caller put before the system's (a virtualenv, a test's
# fakes), the toolchains, the system's, then the rest.
# It runs at every shell's start: builtins only, no subprocess.

# Stable link to nvm's default version, for shells and services that never load
# nvm (SSH commands, queue jobs, units): ~/.local/share/nvm-default/bin.
_om_nvm=${NVM_DIR:-$HOME/.nvm}
_om_link=$HOME/.local/share/nvm-default

# Repoint the link after `nvm alias default`. Follows alias files (lts/* ->
# lts/<name> -> v24.24.0) to an exact or prefix version ("24.24.0", "24");
# anything else (node) keeps the link.
_om_alias=default
for _om_i in 1 2 3; do
  [ -r "$_om_nvm/alias/$_om_alias" ] || break
  read -r _om_alias <"$_om_nvm/alias/$_om_alias" || [ -n "$_om_alias" ] || break
done
if [ "$_om_alias" != default ]; then
  _om_alias=${_om_alias#v} _om_found='' _om_best=-1
  if [ -d "$_om_nvm/versions/node/v$_om_alias" ]; then
    _om_found=$_om_nvm/versions/node/v$_om_alias
  else
    for _om_i in "$_om_nvm/versions/node/v$_om_alias".*; do
      [ -d "$_om_i" ] || continue
      _om_rest=${_om_i##*/v} _om_rest=${_om_rest#*.} # MINOR.PATCH
      case ${_om_rest%%.*}${_om_rest##*.} in *[!0-9]*) continue ;; esac
      _om_rest=$((${_om_rest%%.*} * 100000 + ${_om_rest##*.}))
      if [ "$_om_rest" -gt "$_om_best" ]; then
        _om_best=$_om_rest _om_found=$_om_i
      fi
    done
  fi
  # shellcheck disable=SC3013 # -ef is in POSIX.1-2024, and in dash, bash and zsh
  if [ -n "$_om_found" ] && ! [ "$_om_link" -ef "$_om_found" ]; then
    command mkdir -p "${_om_link%/*}" && command ln -sfn "$_om_found" "$_om_link"
  fi
fi

# Keep an active or inherited nvm Node, else nvm's default, ahead of local,
# Homebrew and system Node.
_om_ours=$HOME/dotfiles/scripts
if [ -n "${NVM_BIN:-}" ] && [ -x "$NVM_BIN/node" ]; then
  _om_ours=$_om_ours:$NVM_BIN
elif [ -x "$_om_link/bin/node" ]; then
  _om_ours=$_om_ours:$_om_link/bin
fi
_om_ours=$_om_ours:$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.docker/bin

_om_tools=$HOME/Library/pnpm:$HOME/.antigravity/antigravity/bin:$HOME/.bun/bin
_om_tools=$_om_tools:$HOME/.pyenv/shims
[ ! -d "$HOME/.pyenv/bin" ] || _om_tools=$_om_tools:$HOME/.pyenv/bin
_om_native_first=''
# shellcheck disable=SC3028 # zsh and bash set it; sh asks uname
case ${OSTYPE:-$(uname | tr '[:upper:]' '[:lower:]')} in
  darwin*)
    _om_tools=$_om_tools:/opt/homebrew/bin:/opt/homebrew/sbin
    # Keg-only formulae, when installed: Homebrew links them nowhere else.
    for _om_i in sqlite curl mysql-client libpq; do
      [ ! -d "/opt/homebrew/opt/$_om_i/bin" ] ||
        _om_tools=$_om_tools:/opt/homebrew/opt/$_om_i/bin
    done
    _om_system=/usr/local/bin # where macOS's path_helper puts it
    _om_last=/opt/homebrew/opt/rustup/bin
    ;;
  *)
    _om_system=''
    # Homebrew only adds what the system lacks: its dependencies bring their own
    # findmnt, openssl, perl and a hundred more, which don't know this machine.
    _om_last=/home/linuxbrew/.linuxbrew/bin:/home/linuxbrew/.linuxbrew/sbin:/usr/local/bin
    # LFS keeps its own Python and Node too, ahead of pyenv's and the rest.
    if [ -r /etc/lfs-release ]; then
      _om_native_first=1
    elif [ -r /etc/os-release ]; then
      while IFS='=' read -r _om_i _om_rest; do
        [ "$_om_i" = ID ] || continue
        case $_om_rest in
          lfs | lebasix | [\"\']lfs[\"\'] | [\"\']lebasix[\"\']) _om_native_first=1 ;;
        esac
        break # a shell reads it byte by byte: stop at the line that counts
      done </etc/os-release
    fi
    ;;
esac

# What PATH had besides those, split at the first system directory.
_om_before='' _om_at=before
_om_known=:$_om_ours:$_om_tools:$_om_last:/usr/local/bin:$_om_link/bin:
_om_rest=$PATH:
while [ -n "$_om_rest" ]; do
  _om_i=${_om_rest%%:*} _om_rest=${_om_rest#*:}
  case $_om_i in
    '') continue ;;
    /usr/local/bin | /usr/local/sbin | /usr/bin | /usr/sbin | /bin | /sbin | /System/*) _om_at=system ;;
  esac
  case $_om_known in *":$_om_i:"*) continue ;; esac
  _om_known=$_om_known$_om_i:
  if [ "$_om_at" = before ]; then
    _om_before=$_om_before:$_om_i
  else
    _om_system=${_om_system:+$_om_system:}$_om_i
  fi
done

if [ -n "$_om_native_first" ]; then
  PATH=$_om_ours$_om_before:$_om_system:$_om_tools:$_om_last
else
  PATH=$_om_ours$_om_before:$_om_tools:$_om_system:$_om_last
fi
export PATH
unset _om_nvm _om_link _om_alias _om_i _om_found _om_best _om_rest _om_ours \
  _om_tools _om_native_first _om_system _om_last _om_before _om_at _om_known
