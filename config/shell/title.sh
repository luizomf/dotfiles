# shellcheck shell=bash
# Names the window after the folder, in zsh and bash. Forced-interactive commands
# can have pipes instead of a terminal: nothing then.
if [[ $- == *i* && -t 0 && -t 1 && -f $HOME/dotfiles/scripts/title ]]; then
  _om_title=${PWD##*/}
  if [[ -n ${TMUX:-} && -n ${TMUX_PANE:-} ]]; then
    # A busy restore must not hold the prompt waiting for a tmux title reply.
    # Manual invocations of scripts/title remain synchronous and report errors.
    ("$HOME/dotfiles/scripts/title" "${_om_title:-/}" < /dev/null > /dev/null 2>&1 &)
  else
    "$HOME/dotfiles/scripts/title" "${_om_title:-/}"
  fi
  unset _om_title
fi
