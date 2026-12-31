# shellcheck shell=bash
# shellcheck disable=SC1091
# vim: set filetype=bash :

# The environment every shell shares, for scripts too: on login macOS puts /bin
# before Homebrew.
. "$HOME/dotfiles/config/shell/env.sh"
. "$HOME/dotfiles/config/shell/path.sh"

# Apple's own bash (3.2): somebody typing moves on to the new one.
if ((BASH_VERSINFO[0] < 5)) && [[ $- == *i* && -t 0 && -z ${BASH_EXECUTION_STRING-} && -x /opt/homebrew/bin/bash ]]; then
  exec /opt/homebrew/bin/bash -l
fi

. "$HOME/.bashrc"
