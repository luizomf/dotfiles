# Minimal setup for every Zsh. Later login/interactive files can overwrite it.
# Global profiles reset/reorder PATH on Alpine/macOS, so reapply the shared PATH
# in .zprofile and after interactive toolchain initialization as well.
source "$HOME/dotfiles/zsh/config/env"
source "$HOME/dotfiles/zsh/config/path"

# A command string (`zsh -c`, which is also what `ssh HOST CMD` runs) reads an
# unmatched `*` and a word like `====` as plain text, as sh does. By default zsh
# stops the whole line there: `grep --include=*.md` over ssh never ran. Script
# files keep zsh's defaults, and prompts what zsh/config/config sets.
[[ -z ${ZSH_EXECUTION_STRING-} ]] || setopt NO_NOMATCH NO_EQUALS
