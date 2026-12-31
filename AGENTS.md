# Dotfiles

> **Public repository.** Code, commits, issues and PRs here are public: keep
> secrets, credentials, private IPs or paths, host names, and personal context
> out of them.

Personal dotfiles, bootstrap automation, and standalone utilities for macOS,
Ubuntu, and Fedora/Asahi: not a unified application or framework.

## Layout

- `scripts/`: standalone commands, on PATH. A script's header or `--help` holds
  its details.
- `docs/`: only cross-repo contracts, safety boundaries, and gotchas the code
  can't tell; `README.md` covers installation for humans. Fix affected docs when
  behavior changes.
- `config/paths.sh` owns shared host paths (`OM_PATHS_FILE` overrides it). Use
  `$HOME` and those variables, not machine-specific absolute paths.
- `scripts/agent_delete_guard`: the agent-harness PreToolUse hook that blocks
  recursive deletes reaching `/` or a home directory, reading the command as
  bash and as zsh would. The user's harness settings wire it in, so edits take
  effect immediately; `sannux_ephemeral` copies it, one file, into every Sannux
  `claude-code` run.
- `scripts/agent_command_guard`: its sibling hook, wired the same way (not into
  Sannux runs): blocks commands that print secret values, broad `git add` or
  `git commit` in shared checkouts, `gh` writes outside the owner's repos or
  around a repo's own `just gh-post` scan, a `gh pr merge --delete-branch` that
  would delete unpushed commits, and kills that reach past what the agent
  started (pid 1, `-P 1`, a pid that some lookup found, `killall`, a generic
  `pkill -f` or `pkill node`, `tmux kill-server`, a `pkill` or `pgrep` option
  after the pattern, which macOS reads as more patterns). It loads its shell
  parser from `agent_delete_guard`.
- `scripts/agent_alert`: a hook of Claude Code's `UserPromptSubmit`, `Stop` and
  `Notification`: a sound and the terminal's bell when a long turn ends, or a
  question waits, and nobody is looking.
- `.scratch/`: ignored scratch space.

## Live checkout

Deployed configs and scripts are symlinks into this checkout, and every host
pulls `main`, so a saved edit is live at once. Check a change's consumers
(callers, arguments, defaults, environment variables) before changing them.

Validate with tests and isolated checks. `install.sh`, host sync, uploads, SSH,
queue jobs, and live reloads act on real machines: run them when the task needs
that effect, not to test a change.

Personal Pi configuration lives outside this repository.

## Checks

- Tests: `scripts/run_tests PATH...` runs the tests covering those paths; plain
  `scripts/run_tests` runs all of them (minutes).
- The pre-commit hook (enabled by `scripts/setup_git_hooks`) runs
  `scripts/check_staged`, then the tests for the staged files. It refuses a file
  with both staged and unstaged edits.
- Python: `uv run --locked ruff check --no-fix`, `ruff format --check`, and
  `pyright` on the touched files ([development tools](docs/development.md)).
  `.venv` is for development only, never a runtime dependency of installed
  scripts. Register new extensionless Python commands in both discovery lists in
  `pyproject.toml`.
- Format with the existing settings: `pyproject.toml` (Python),
  `.prettierrc.json`, `.stylua.toml`.

## Delivery

Commit to `main` and push. Stage your own files by name: `commit_dotfiles` runs
`git add .` and is the owner's hand tool.
