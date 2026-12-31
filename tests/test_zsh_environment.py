# Copyright (c) 2026 Otávio Miranda
"""Isolated Zsh startup checks; no private env or toolchain startup files."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ZSH = shutil.which("zsh")


@unittest.skipUnless(ZSH, "zsh is required")
class ZshEnvironmentTests(unittest.TestCase):
  def setUp(self) -> None:
    # The files find each other at ~/dotfiles, whatever this checkout is called.
    temporary = tempfile.TemporaryDirectory()
    self.addCleanup(temporary.cleanup)
    self.home = temporary.name
    (Path(self.home) / "dotfiles").symlink_to(REPO, target_is_directory=True)

  def test_startup_modes_preserve_shared_paths_and_defaults(self):
    with tempfile.TemporaryDirectory() as temporary:
      home = Path(temporary)
      (home / "dotfiles").symlink_to(REPO, target_is_directory=True)
      (home / ".zshenv").write_text('source "$HOME/dotfiles/zsh/.zshenv"\n')
      (home / ".zshrc").write_text(
        "typeset -A ZSH_HIGHLIGHT_STYLES\n"
        "OSTYPE=test\n"
        "uname() { print Test; }\n"
        "pyenv() { return 0; }\n"
        'source "$HOME/dotfiles/zsh/config/exports"\n'
      )
      node = home / "inherited-node/node"
      node.parent.mkdir()
      node.write_text("#!/bin/sh\nexit 0\n")
      node.chmod(0o700)
      for mode in ("-dc", "-dic", "-dlc", "-dlic", "-c", "-ic", "-lc", "-lic"):
        # Disabled globals: simulate Alpine's reset. Otherwise exercise the
        # real system startup files, still with an isolated user home.
        reset = "PATH=/usr/bin:/bin\n" if "d" in mode else ""
        (home / ".zprofile").write_text(
          reset + 'source "$HOME/dotfiles/zsh/.zprofile"\n'
        )
        with self.subTest(mode=mode):
          # Only repository-owned startup files and synthetic inputs execute.
          result = subprocess.run(  # noqa: S603
            [
              str(ZSH),
              mode,
              "print -l -- $path; print -- ENV:$LOCAL_MODEL:$MODEL:$OLLAMA_TIMEOUT_MS",
            ],
            env={
              "HOME": str(home),
              "PATH": "/usr/bin:/bin",
              "TERM": "dumb",
              "NVM_BIN": str(node.parent),
              "LOCAL_MODEL": "test-model",
              "MODEL": "old-model",
              "OLLAMA_TIMEOUT_MS": "321",
            },
            text=True,
            capture_output=True,
            check=True,
          )
          paths = result.stdout.splitlines()
          self.assertEqual(paths[-1], "ENV:test-model:test-model:321")
          for directory in (
            "dotfiles/scripts",
            ".local/bin",
            ".docker/bin",
            ".cargo/bin",
          ):
            self.assertEqual(paths.count(str(home / directory)), 1)
          self.assertEqual(
            paths[0:3],
            [
              str(home / "dotfiles/scripts"),
              str(node.parent),
              str(home / ".local/bin"),
            ],
          )
          self.assertLess(
            paths.index(str(home / ".docker/bin")), paths.index("/usr/bin")
          )

  def test_missing_locale_gets_utf8_in_every_startup_mode(self):
    available = subprocess.run(
      ["locale", "-a"],  # noqa: S607 - resolved through the isolated system PATH
      env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
      text=True,
      capture_output=True,
      check=True,
    ).stdout.splitlines()
    if not set(available).intersection(
      {"C.UTF-8", "C.utf8", "en_US.UTF-8", "en_US.utf8"}
    ):
      self.skipTest("No supported UTF-8 fallback is installed")
    for mode in ("-dc", "-dic", "-dlc", "-dlic"):
      with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
        home = Path(temporary)
        (home / "dotfiles").symlink_to(REPO, target_is_directory=True)
        (home / ".zshenv").write_text('source "$HOME/dotfiles/zsh/.zshenv"\n')
        result = subprocess.run(  # noqa: S603
          [str(ZSH), mode, 'locale charmap; s="é"; print -- ${#s}:${LC_ALL-unset}'],
          env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "dumb"},
          text=True,
          capture_output=True,
          check=True,
        )
        self.assertEqual(result.stdout.splitlines(), ["UTF-8", "1:unset"])

  def test_locale_fallback_preserves_choices_and_requires_installed_locale(self):
    cases: tuple[tuple[dict[str, str], str, str], ...] = (
      ({}, "C\\nen_US.UTF-8", "en_US.UTF-8||"),
      ({}, "C\\nPOSIX", "||"),
      ({"LANG": "C"}, "C\\nC.utf8", "C||"),
      ({"LANG": "pt_BR.UTF-8"}, "C\\nC.utf8", "pt_BR.UTF-8||"),
      ({"LC_ALL": "C"}, "C\\nC.utf8", "|C|"),
      ({"LC_CTYPE": "UTF-8"}, "C\\nC.utf8", "||UTF-8"),
      ({"LANG": "", "LC_ALL": ""}, "C\\nen_US.UTF-8", "en_US.UTF-8||"),
    )
    for overrides, available, expected in cases:
      with self.subTest(overrides=overrides, available=available):
        result = subprocess.run(  # noqa: S603
          [
            str(ZSH),
            "-dfc",
            (
              'locale() { [[ "$1" == -a ]] && printf "%b\\n" "$AVAILABLE"; }; '
              f'source "{REPO}/zsh/config/env"; '
              'print -r -- "$LANG|$LC_ALL|$LC_CTYPE"'
            ),
          ],
          env={
            "HOME": self.home,
            "PATH": "/usr/bin:/bin",
            "AVAILABLE": available,
            **overrides,
          },
          capture_output=True,
          text=True,
          check=True,
        )
        self.assertEqual(result.stdout.strip(), expected)

  def test_locale_preference_among_usable_candidates(self):
    environment = {"HOME": self.home, "PATH": "/usr/bin:/bin"}
    usable = subprocess.run(  # noqa: S603
      [
        str(ZSH),
        "-dfc",
        (
          "for candidate in C.UTF-8 C.utf8 en_US.UTF-8 en_US.utf8; do "
          '(export LANG=$candidate; s="é"; [[ ${#s} == 1 ]]) && '
          'print -r -- "$candidate"; done; true'
        ),
      ],
      env=environment,
      capture_output=True,
      text=True,
      check=True,
    ).stdout.splitlines()
    result = subprocess.run(  # noqa: S603
      [
        str(ZSH),
        "-dfc",
        # Reverse advertisement order: preference belongs to the fallback policy.
        (
          "locale() { print -l en_US.utf8 en_US.UTF-8 C.utf8 C.UTF-8; }; "
          f'source "{REPO}/zsh/config/env"; print -r -- "$LANG"'
        ),
      ],
      env=environment,
      capture_output=True,
      text=True,
      check=True,
    )
    self.assertEqual(result.stdout.strip(), usable[0] if usable else "")

  def test_advertised_locale_must_work_in_zsh_itself(self):
    # The locale executable can use a different libc from Zsh. On systems where
    # C.utf8 is unavailable to Zsh, the old list-only selection miscounts UTF-8.
    result = subprocess.run(  # noqa: S603
      [
        str(ZSH),
        "-dfc",
        (
          "locale() { print -l C C.utf8 en_US.UTF-8; }; "
          f'source "{REPO}/zsh/config/env"; '
          's="\u276f"; print -r -- "${#s}:${LC_ALL-unset}"'
        ),
      ],
      env={"HOME": self.home, "PATH": "/usr/bin:/bin"},
      capture_output=True,
      text=True,
      check=True,
    )
    self.assertEqual(result.stdout.strip(), "1:unset")

  def test_env_loader_skips_backups(self):
    with tempfile.TemporaryDirectory() as temporary:
      home = Path(temporary)
      config = home / "dotfiles/zsh/config"
      config.mkdir(parents=True)
      for name in ("config", "functions", "exports", "aliases", "keybinds"):
        (config / name).write_text("")
      (home / "dotfiles/config").mkdir()
      (home / "dotfiles/config/shell").symlink_to(REPO / "config/shell")
      env = home / ".env"
      env.mkdir()
      (env / ".env.proxy").write_text("LOADED=new\n")
      (env / ".env.r2").write_text("ALSO=yes\n")
      for backup in (".env.proxy.bak-20261217", ".env.proxy.old", ".env.proxy~"):
        (env / backup).write_text("LOADED=backup\n")
      result = subprocess.run(  # noqa: S603
        [
          str(ZSH),
          "-df",
          "-c",
          f'source "{REPO}/zsh/config/use_this_to_load"; print -r -- "$LOADED$ALSO"',
        ],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "dumb"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
      )
      self.assertEqual(result.returncode, 0, result.stderr)
      self.assertEqual(result.stdout, b"newyes\n")

  def test_startup_title_requires_interactive_terminal_input_and_output(self):
    for interactive, input_tty, output_tty in (
      (True, False, False),
      (True, True, False),
      (True, False, True),
      (True, True, True),
      (False, True, True),
    ):
      with (
        self.subTest(interactive=interactive, input=input_tty, output=output_tty),
        tempfile.TemporaryDirectory() as temporary,
      ):
        home = Path(temporary)
        config = home / "dotfiles/zsh/config"
        config.mkdir(parents=True)
        for name in ("config", "functions", "exports", "aliases", "keybinds"):
          (config / name).write_text("LOADED_CONFIG=yes\n")
        (home / "dotfiles/config").mkdir()
        (home / "dotfiles/config/shell").symlink_to(REPO / "config/shell")
        (home / ".env").write_text("LOADED_ENV=yes\n")
        title = home / "dotfiles/scripts/title"
        title.parent.mkdir()
        title.write_text('#!/bin/sh\nprintf called > "$HOME/title-called"\n')
        title.chmod(0o700)
        master, slave = os.openpty()
        try:
          result = subprocess.run(  # noqa: S603
            [
              str(ZSH),
              "-dfi" if interactive else "-df",
              "+m",
              "-c",
              (
                f'source "{REPO}/zsh/config/use_this_to_load"; '
                "[[ $LOADED_CONFIG == yes && $LOADED_ENV == yes ]]"
              ),
            ],
            env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "xterm"},
            stdin=slave if input_tty else subprocess.DEVNULL,
            stdout=slave if output_tty else subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
          )
          self.assertEqual(result.returncode, 0, result.stderr)
          self.assertEqual(result.stderr, b"")
          self.assertEqual(
            (home / "title-called").exists(), interactive and input_tty and output_tty
          )
        finally:
          os.close(slave)
          os.close(master)

  def test_fzf_startup_requires_interactive_terminal_input_and_output(self):
    for interactive, input_tty, output_tty in (
      (True, False, False),
      (True, True, False),
      (True, False, True),
      (True, True, True),
      (False, True, True),
    ):
      with (
        self.subTest(interactive=interactive, input=input_tty, output=output_tty),
        tempfile.TemporaryDirectory() as temporary,
      ):
        home = Path(temporary)
        (home / "dotfiles").symlink_to(REPO, target_is_directory=True)
        # Reproduce fzf's completion/key-binding option save/restore, without
        # requiring an installed fzf or executing a real user startup file.
        (home / ".fzf.zsh").write_text(
          'print called > "$HOME/fzf-called"\n'
          "zmodload zsh/parameter\n"
          "for part in completion key_bindings; do\n"
          '  saved_options="options=(${(j: :)${(kv)options[@]}})"\n'
          "  builtin emulate zsh\n"
          '  eval "$saved_options"\n'
          "done\n"
        )
        master, slave = os.openpty()
        try:
          result = subprocess.run(  # noqa: S603
            [
              str(ZSH),
              "-dfi" if interactive else "-df",
              "+m",
              "-c",
              (
                "typeset -A ZSH_HIGHLIGHT_STYLES; OSTYPE=test; "
                "uname() { print Test; }; pyenv() { return 0; }; "
                'source "$HOME/dotfiles/zsh/config/exports"; '
                '[[ $EDITOR == nvim && $path[1] == "$HOME/dotfiles/scripts" ]]'
              ),
            ],
            env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "xterm"},
            stdin=slave if input_tty else subprocess.DEVNULL,
            stdout=slave if output_tty else subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
          )
          self.assertEqual(result.returncode, 0, result.stderr)
          self.assertEqual(result.stderr, b"")
          self.assertEqual(
            (home / "fzf-called").exists(), interactive and input_tty and output_tty
          )
        finally:
          os.close(slave)
          os.close(master)

  def paths(self, platform: str, inherited: str, home: str = "/nonexistent"):
    result = subprocess.run(  # noqa: S603
      [
        str(ZSH),
        "-dfc",
        f'OSTYPE={platform}; source "{REPO}/config/shell/path.sh"; print -l -- $path',
      ],
      env={"HOME": home, "PATH": inherited},
      capture_output=True,
      text=True,
      check=True,
    )
    return result.stdout.splitlines()

  def assert_order(self, paths: list[str], *directories: str) -> None:
    self.assertEqual([p for p in paths if p in directories], list(directories))

  def test_a_callers_directory_precedes_toolchains_and_they_the_system(self):
    bare, venv = "/usr/bin:/bin", "/example/venv/bin"
    for platform, brew in (
      ("darwin-test", "/opt/homebrew/bin"),
      ("linux-test", "/home/linuxbrew/.linuxbrew/bin"),
    ):
      for inherited in (f"{venv}:{bare}", f"{brew}:{venv}:/usr/local/bin:{bare}"):
        with self.subTest(platform=platform, inherited=inherited):
          paths = self.paths(platform, inherited)
          ours, shims = "/nonexistent/.local/bin", "/nonexistent/.pyenv/shims"
          # On Linux, Homebrew's own findmnt or openssl would hide the system's.
          linux = platform == "linux-test"
          last = ("/usr/bin", brew) if linux else (brew, "/usr/bin")
          self.assert_order(paths, ours, venv, shims, *last)
          local = paths.index("/usr/local/bin")
          self.assertEqual(local < paths.index("/usr/bin"), platform == "darwin-test")

  def test_every_shell_reads_the_shared_files_alike(self):
    """Plain sh: bash and dash can source what zsh does."""
    script = '. "$F/env.sh"; . "$F/path.sh"; . "$F/path.sh"; echo "$PATH"; '
    script += 'echo "$PNPM_HOME $LEAK_REQUIRE"; set | grep -c "^_om_"'
    outputs: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as temporary:
      (Path(temporary) / "dotfiles").symlink_to(REPO, target_is_directory=True)
      for shell in ("bash", "dash", "zsh"):
        found = shutil.which(shell)
        if found is None:
          continue
        flags = ["-dfc", f"emulate -R sh -c '{script}'"]
        result = subprocess.run(  # noqa: S603
          [found, *(flags if shell == "zsh" else ["-c", script])],
          env={
            "HOME": temporary,
            "PATH": "/example/bin:/usr/bin:/bin",
            "F": str(REPO / "config/shell"),
          },
          capture_output=True,
          text=True,
          check=False,
        )
        self.assertEqual(result.stderr, "", shell)
        outputs[shell] = result.stdout
    self.assertEqual(len(set(outputs.values())), 1, outputs)
    self.assertTrue(outputs["zsh"].endswith("\n0\n"), outputs["zsh"])

  def test_nvm_default_link_follows_alias_and_leads_path_without_nvm(self):
    with tempfile.TemporaryDirectory() as temporary:
      home = Path(temporary)
      (home / "dotfiles").symlink_to(REPO, target_is_directory=True)
      (home / ".zshenv").write_text('source "$HOME/dotfiles/zsh/.zshenv"\n')
      (home / ".zprofile").write_text('source "$HOME/dotfiles/zsh/.zprofile"\n')
      versions = home / ".nvm/versions/node"
      for version in ("v24.2.0", "v24.10.0", "v22.1.0"):
        node = versions / version / "bin/node"
        node.parent.mkdir(parents=True)
        node.write_text("#!/bin/sh\nexit 0\n")
        node.chmod(0o700)
      alias = home / ".nvm/alias/default"
      alias.parent.mkdir(parents=True)
      link = home / ".local/share/nvm-default"
      (home / ".nvm/alias/lts").mkdir()
      (home / ".nvm/alias/lts/*").write_text("lts/iron\n")
      (home / ".nvm/alias/lts/iron").write_text("v24.2.0\n")
      # Exact, prefix (numeric highest), v-prefixed without newline, an alias
      # chain (lts/* -> lts/iron), then one without a file (node): keeps link.
      for content, expected in (
        ("24.2.0\n", "v24.2.0"),
        ("24\n", "v24.10.0"),
        ("v22.1.0", "v22.1.0"),
        ("lts/*\n", "v24.2.0"),
        ("node\n", "v24.2.0"),
      ):
        alias.write_text(content)
        for mode in ("-c", "-lc"):
          with self.subTest(alias=content, mode=mode):
            result = subprocess.run(  # noqa: S603
              [str(ZSH), mode, "print -l -- $path"],
              env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "dumb"},
              text=True,
              capture_output=True,
              check=True,
            )
            self.assertEqual(link.resolve(), (versions / expected).resolve())
            paths = result.stdout.splitlines()
            self.assertEqual(
              paths[0:2], [str(home / "dotfiles/scripts"), str(link / "bin")]
            )
            self.assertLess(paths.index(str(link / "bin")), paths.index("/usr/bin"))

  def test_lfs_keeps_native_tools_ahead_of_pyenv_and_brew(self):
    brew = "/home/linuxbrew/.linuxbrew/bin"
    policy = (REPO / "config/shell/path.sh").read_text()
    for os_id in ("lfs", "lebasix", '"lebasix"', "'lebasix'", "marker", "fedora"):
      with self.subTest(os_id=os_id), tempfile.TemporaryDirectory() as temporary:
        home = Path(temporary)
        release, marker = home / "os-release", home / "lfs-release"
        release.write_text(f"NAME=x\nID={os_id}\nID_LIKE=lfs\n")
        if os_id == "marker":
          marker.touch()
        script = policy.replace("/etc/lfs-release", str(marker))
        script = script.replace("/etc/os-release", str(release))
        result = subprocess.run(  # noqa: S603
          [str(ZSH), "-dfc", "OSTYPE=linux-test\n" + script + "\nprint -l -- $path"],
          env={"HOME": str(home), "PATH": f"{brew}:/usr/bin:/bin"},
          capture_output=True,
          text=True,
          check=True,
        )
        paths = result.stdout.splitlines()
        shims = str(home / ".pyenv/shims")
        first = (shims, "/usr/bin") if os_id == "fedora" else ("/usr/bin", shims)
        self.assert_order(paths, *first, brew)
        self.assertEqual(paths[0], str(home / "dotfiles/scripts"))

  def test_mac_reaches_kegs_that_homebrew_links_nowhere(self):
    paths = self.paths("darwin-test", "/usr/bin:/bin")
    self.assert_order(
      paths, "/nonexistent/.cargo/bin", "/usr/bin", "/opt/homebrew/opt/rustup/bin"
    )
    self.assertNotIn("/home/linuxbrew/.linuxbrew/bin", paths)

  def test_only_a_command_string_reads_globs_and_equals_as_text(self):
    line = "echo --include=*.nope; echo ====; [ a == a ] && echo after"
    with tempfile.TemporaryDirectory() as temporary:
      home = Path(temporary)
      (home / "dotfiles").symlink_to(REPO, target_is_directory=True)
      (home / ".zshenv").symlink_to(REPO / "zsh/.zshenv")
      script = home / "script.zsh"
      script.write_text(line + "\n")

      def run(*arguments: str, text: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
          [str(ZSH), *arguments],
          env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "dumb"},
          cwd=home,
          input=text,
          capture_output=True,
          text=True,
          check=False,
        )

      # With and without the system's own startup files.
      for mode in ("-c", "-lc", "-ic", "-lic", "-dc", "-dlc"):
        with self.subTest(mode=mode):
          result = run(mode, line)
          self.assertEqual(
            result.stdout.splitlines()[-3:], ["--include=*.nope", "====", "after"]
          )
          self.assertNotIn("not found", result.stderr)
      # A file, and lines on stdin, keep zsh's own reading.
      for arguments, text in ((("script.zsh",), ""), (("-s",), line + "\n")):
        with self.subTest(arguments=arguments):
          self.assertIn("no matches found", run(*arguments, text=text).stderr)
      # A prompt has no command string: nothing is set for it here.
      prompt = run("-i", text="set -o | grep -E '^no(nomatch|equals)'\n")
      self.assertRegex(prompt.stdout, r"nonomatch +off")
      self.assertRegex(prompt.stdout, r"noequals +off")

  def test_path_can_be_reapplied_without_duplicates(self):
    # The sourced path is the repository-owned config, not external input.
    result = subprocess.run(  # noqa: S603
      [
        str(ZSH),
        "-dfc",
        (
          f'source "{REPO}/zsh/config/path" && first=$PATH && '
          f'source "{REPO}/zsh/config/path" && [[ $first == $PATH ]]'
        ),
      ],
      env={"HOME": self.home, "PATH": "/usr/bin:/bin"},
      capture_output=True,
      text=True,
      check=False,
    )
    self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
  unittest.main()
