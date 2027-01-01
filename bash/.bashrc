# shellcheck shell=bash
# shellcheck disable=SC1091
# vim: set filetype=bash :

# Every bash reads these two, `ssh HOST CMD` included: PATH and public variables.
. "$HOME/dotfiles/config/shell/env.sh"
. "$HOME/dotfiles/config/shell/path.sh"

# The rest is for somebody typing: stay quiet and quick otherwise. Apple's bash
# 3.2 is too old for it.
# An interactive one that stops here keeps no history: with bash's default of 500
# lines, saving would cut ~/.bash_history to that.
[[ $- == *i* ]] || return 0
if [[ ! -t 0 ]] || ((BASH_VERSINFO[0] < 5)); then
  unset HISTFILE
  return 0
fi

# The system's definitions (Fedora: completion, the colors of ls).
[[ $OSTYPE != linux* || ! -r /etc/bashrc ]] || . /etc/bashrc

. "$HOME/dotfiles/config/shell/private-env.sh"
. "$HOME/dotfiles/config/shell/exports.sh"
export SHELL=$BASH # what opens from here uses bash too

bind -f "$HOME/dotfiles/bash/inputrc"
shopt -s checkwinsize globstar cdspell autocd
. "$HOME/dotfiles/bash/config/history"
. "$HOME/dotfiles/bash/config/toolchains"
. "$HOME/dotfiles/bash/config/completions"

# Functions before aliases: bash expands an alias inside a function it is reading
# (the first time; reading again, or after the system's aliases, it still does).
. "$HOME/dotfiles/config/shell/functions.sh"
. "$HOME/dotfiles/config/shell/aliases.sh"
. "$HOME/dotfiles/bash/config/aliases"

set -o vi
# Ctrl+R, Ctrl+T, Alt+C (fzf 0.48 or newer)
if _om_fzf=$(fzf --bash 2> /dev/null); then eval "$_om_fzf"; fi
unset _om_fzf

. "$HOME/dotfiles/bash/config/prompt"
. "$HOME/dotfiles/bash/config/sofya"
. "$HOME/dotfiles/config/shell/title.sh"
