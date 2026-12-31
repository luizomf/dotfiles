# shellcheck shell=bash
# What a person at a prompt needs in zsh and in bash alike: editor and pickers.
# What a command may need too belongs in env.sh.

export EDITOR="nvim"
export VISUAL="nvim"

export SSH_TERM="xterm-256color"

# gpg asks for passphrases on this terminal, also when data comes on stdin
# shellcheck disable=SC2155 # without a terminal, tty says so and that is fine
export GPG_TTY=$(tty)

export FZF_DEFAULT_COMMAND='fd --type f --strip-cwd-prefix --hidden --follow --exclude .git'
export FZF_DEFAULT_OPTS='--color=fg:#eae8ff,fg+:#6bccff,bg:#141418,bg+:#242428
  --color=hl:#f0f0ff,hl+:#ffffff,info:#6bccff,marker:#6bccff
  --color=prompt:#f0f0ff,spinner:#6bccff,pointer:#6bccff,header:#6bccff
  --color=gutter:#1c1c1f,border:#2c2c2f,separator:#2c2c2f,scrollbar:#6bccff
  --color=label:#6bccff,query:#ffffff
  --border="rounded" --border-label="tmux" --border-label-pos="0"
  --preview-window="border-rounded"
  --padding="0" --margin="0" --prompt="> " --marker="> "
  --pointer="◆" --separator="─" --scrollbar="│" --layout="reverse"'

export FZF_FILE_LIMIT=1000
export FZF_FILE_DEPTH=8

export FZF_RG_LIMIT=100
export FZF_RG_DEPTH=8
export FZF_RG_MAX_FILESIZE=1M
