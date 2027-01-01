# Zsh environment ownership

Zsh reads the global file before the personal file at each stage:

1. `.zshenv`: every Zsh invocation, including non-interactive SSH commands.
2. `.zprofile`: login shells.
3. `.zshrc`: interactive shells.
4. `.zlogin`: login shells, after the other stages.

A value set in `.zshenv` is not necessarily final: Alpine's `/etc/profile`
resets PATH, macOS's `path_helper` reorders it, and interactive toolchain setup
changes it again.

## Where to edit

A command gets the same environment as a terminal: the same tools, in the same
versions, whether typed at a prompt (of the login shell, bash or zsh), run by
`zsh -c` or, with bash, `bash -lc`, or sent by `ssh HOST CMD`. So PATH and
exported variables live in `config/shell`, which every shell reads, and
`scripts/shell_parity` fails when the two drift (`updateall` runs it;
`shell_parity HOST` checks another machine over SSH).

- **`config/shell/path.sh`**: the single PATH policy, in plain sh so that Bash
  can source it too. Order: dotfiles scripts, an active nvm Node, local
  binaries, Cargo/Docker, what the caller had put before the system's
  directories (a virtualenv), pnpm, Bun, pyenv and Homebrew, then the system.
  Linux From Scratch keeps its native tools before Homebrew's. App-bundled Node
  links in `~/.local/bin` cannot shadow nvm: without an active nvm (SSH
  commands, `zsh -c`), nvm's default takes that slot through
  `~/.local/share/nvm-default`, a link repointed after `nvm alias default`. `bq`
  jobs and service configs use that path too, so a Node upgrade needs no edits
  there. `zsh/config/path` sources it from `.zshenv`, `.zprofile`, and the end
  of toolchain setup in `config/exports`; repeating it changes nothing.
- **`config/shell/env.sh`**: the public variables a command may need, also plain
  sh: locale, `OLLAMA_*` and `LOCAL_MODEL` (`MODEL` follows `LOCAL_MODEL`),
  toolchain homes, build flags. No credential lookups or toolchain
  initialization here. `zsh/config/env` sources it.
- **`zsh/.zshenv`** also makes a command string (`zsh -c`, `ssh HOST CMD`) read
  an unmatched `*` and a word like `====` as plain text, as sh does; script
  files keep Zsh's defaults.
- **`config/shell/exports.sh`**: editor and pickers, for a person at a prompt in
  zsh or bash. **`config/shell/aliases.sh`**, **`functions.sh`**,
  **`completions.sh`** (what Tab offers for our commands, loaded by each shell's
  `completions`) and **`title.sh`**: what both shells offer.
- **`zsh/config/exports`**: what only a person at a zsh prompt needs: colors,
  completions, and the shell functions of Homebrew, pyenv and nvm.
- **`bash/`**: `.bashrc` gives any bash `env.sh` and `path.sh`, and stops there
  unless somebody is typing. `inputrc` is loaded by bash alone, not linked, so
  other readline programs keep their keys.
- **`config/paths.sh`**: shared host directories such as `PROJECTS_DIR`, not the
  executable PATH.
- **`~/.env/.env.*`**: private service configuration, sourced by
  `config/shell/private-env.sh` for somebody typing (a single legacy `~/.env`
  file also works). Do not move these files or their Keychain lookups into
  `.zshenv`. Only `.env.NAME` loads: a backup there (`.env.x.bak`, `.env.x~`) is
  skipped.

The Docker Desktop block in `.zprofile` stays; the shared PATH is applied after
it. None of this reaches GUI applications, services, or containers, and running
shells keep their environment until reopened.

## History, in zsh and bash

`scripts/history_sync` (run by `updateall`) merges `~/.zsh_history` and
`~/.bash_history_shared` of every host into the two files here, dates and
commands of several lines included. Each host writes its own files when it runs
the sync, after copying them to `~/.zsh_history_bkp`. Shells may go on typing
during it: it holds zsh's own lock, and carries over what a bash was still
writing.

- **zsh's file** gets what was typed in bash; its own entries stay as they are.
- **bash's file** gets the last use of each command, as zsh saves its own
  (`HIST_SAVE_NO_DUPS`). It isn't `~/.bash_history` because any bash started
  without `bash/config/history` cuts that one to 500 lines.
- **Limits:** the merge has none, and each shell then applies its own, so keep
  1,000,000 in `zsh/config/config` and `bash/config/history` on every host: a
  shell with a lower limit trims the merged history.

## Forgetting history entries

An entry deleted by hand comes back from any host that still has it.

- **A value typed by mistake**, such as a password: `history_sync --forget`. It
  asks for the text without showing it, takes every command containing it out of
  both files on every host that is on, removes the backups there, and reads
  everything again to check. It names what it can't clean, such as the old
  `~/.bash_history`. What it keeps, in `~/.history_forgotten`, is the time of
  each command and 16 bits of its hash, so that a host that was off doesn't
  bring it back. An open zsh still offers the command until it closes; bash
  drops it at its next prompt. Other copies (disk backups, terminal scrollback,
  hosts that only receive from `synchosts`) are out of reach: change the
  password too.
- **A name to never record**: a plain substring in `scripts/history_forget`, one
  per line, never a secret value, since the file is public. The sync drops every
  whole command containing one before writing locally and before `synchosts`
  pushes the result, and both shells stop recording new ones (`HISTORY_IGNORE`,
  `HISTIGNORE`). Each host cleans its own files the next time it runs the sync.

## Terminal-only startup

`config/shell/title.sh` (zsh and bash) requests a window title through
`scripts/title`, and zsh's `config/exports` sources `~/.fzf.zsh`, only when both
stdin and stdout are terminals. Forced-interactive commands with pipes, such as
`ssh host 'zsh -l -i +m -c ...'`, still load the environment and config. Without
the guard, fzf's scripts print `(eval):1: can't change option: zle` there.

## Checks

```sh
python3 -m unittest tests.test_zsh_environment tests.test_bash_environment tests.test_shell_parity
shell_parity
```

Covers each startup mode in temporary homes, PATH priority and deduplication,
public defaults and overrides, and the terminal-only title and fzf guards. It
does not load private env files or real toolchains.
