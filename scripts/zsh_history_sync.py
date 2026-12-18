#!/usr/bin/env python3.14
# Copyright (c) 2026 Luiz Otávio Miranda
"""Merge the zsh history of every known host into the local history file.

Hosts that are offline are skipped, never fatal: their entries simply arrive on
a later run. The local history is always part of the merge, so the result is a
superset of what is already on disk, minus the entries matching the forget list
(`zsh_history_forget`, next to this script), which never survive a sync.
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
  from collections.abc import Iterator, Sequence

HOME = Path.home()
CURR_ZSH_HISTORY = HOME / ".zsh_history"
BKP_ZSH_HISTORY_DIR = HOME / ".zsh_history_bkp"
KEEP_BACKUPS = 10

HOST_RUNNER = Path(__file__).resolve().with_name("run_all_hosts")
REMOTE_HISTORY_PATH = "~/.zsh_history"
HOST_LIST_TIMEOUT = 5
SSH_READ_TIMEOUT = 120

FORGET_LIST = Path(__file__).resolve().with_name("zsh_history_forget")

ENTRY_START = b": "
META_SPLITTER = b":"
CMD_SPLITTER = b";"
CONTINUATION = b"\\"
NEWLINE = b"\n"


@dataclass(slots=True, frozen=True, kw_only=True)
class ZshHistoryEntry:
  timestamp: int
  duration: bytes
  command: bytes
  raw: bytes = field(compare=False)


def split_entries(raw_bytes: bytes) -> Iterator[bytes]:
  """Yield one raw record per history entry.

  zsh writes an embedded newline as a backslash glued to that newline, and
  protects a literal trailing backslash by appending a space. So a line
  ending in a backslash is always the continuation of the current entry,
  even when the next line starts like a new one.
  """
  current = b""
  continuing = False

  for line in raw_bytes.splitlines(keepends=True):
    if not continuing and line.startswith(ENTRY_START):
      if current:
        yield current
      current = line
    else:
      current += line

    continuing = line.rstrip(b"\r\n").endswith(CONTINUATION)

  if current:
    yield current


def parse_entry(raw_entry: bytes) -> ZshHistoryEntry | None:
  """Parse a raw record, or return None when it is not a history entry.

  Anything an ssh session may prepend to the stream (banners, MOTD, warnings)
  lands here as garbage and is dropped instead of aborting the whole sync.
  """
  if not raw_entry.startswith(ENTRY_START):
    return None

  meta, found_cmd, command = raw_entry[len(ENTRY_START) :].partition(CMD_SPLITTER)
  if not found_cmd:
    return None

  timestamp, found_meta, duration = meta.partition(META_SPLITTER)
  if not found_meta or not timestamp.strip().isdigit():
    return None

  return ZshHistoryEntry(
    timestamp=int(timestamp),
    duration=duration.strip(),
    command=command.rstrip(b"\r\n"),
    raw=raw_entry if raw_entry.endswith(NEWLINE) else raw_entry + NEWLINE,
  )


def history_to_entries(raw_bytes: bytes) -> set[ZshHistoryEntry]:
  entries: set[ZshHistoryEntry] = set()

  for raw_entry in split_entries(raw_bytes):
    entry = parse_entry(raw_entry)
    if entry is not None:
      entries.add(entry)

  return entries


def load_forget_patterns(path: Path = FORGET_LIST) -> list[bytes]:
  """Read the plain-substring patterns; a missing file forgets nothing."""
  try:
    lines = path.read_bytes().splitlines()
  except FileNotFoundError:
    return []
  return [line.strip() for line in lines if line.strip() and not line.startswith(b"#")]


def drop_forgotten(
  entries: set[ZshHistoryEntry], patterns: Sequence[bytes]
) -> set[ZshHistoryEntry]:
  """Drop whole entries (continuation lines included) containing a pattern."""
  if not patterns:
    return entries
  return {e for e in entries if not any(p in e.raw for p in patterns)}


def sort_entries(entries: set[ZshHistoryEntry]) -> Sequence[ZshHistoryEntry]:
  """Sort chronologically, breaking ties so the output is reproducible."""
  return sorted(entries, key=lambda e: (e.timestamp, e.command, e.duration))


def list_hosts(additional_hosts: Sequence[str]) -> list[str]:
  """Use the shared fleet and alias validation before touching history."""
  command = [str(HOST_RUNNER), "--list"]
  if additional_hosts:
    command.extend(["--additional-hosts", *additional_hosts])
  # Fixed local runner, literal argv; the runner validates additional SSH aliases.
  result = subprocess.run(  # noqa: S603
    command, check=True, capture_output=True, text=True, timeout=HOST_LIST_TIMEOUT
  )
  return result.stdout.splitlines()


def read_remote_history(host: str) -> bytes | None:
  """Return the host's raw history, or None when it cannot be read."""
  try:
    # The runner validates host aliases; the remote command is fixed, not user text.
    out = subprocess.run(  # noqa: S603
      [
        str(HOST_RUNNER),
        "--host",
        host,
        "--capture",
        f"cat {REMOTE_HISTORY_PATH}",
      ],
      check=False,
      capture_output=True,
      timeout=SSH_READ_TIMEOUT,
    )
  except (subprocess.TimeoutExpired, OSError) as err:
    print(f"  {host}: skipped ({type(err).__name__})")
    return None

  if out.returncode != 0:
    stderr_lines = out.stderr.decode(errors="replace").strip().splitlines()
    reason = stderr_lines[-1] if stderr_lines else f"exit {out.returncode}"
    print(f"  {host}: skipped ({reason})")
    return None

  return out.stdout


def is_local_host(host: str) -> bool:
  """Every machine shares this host list, so each one finds itself in it."""
  return (
    host.partition(".")[0].lower() == socket.gethostname().partition(".")[0].lower()
  )


def collect_entries(
  local_entries: set[ZshHistoryEntry], hosts: Sequence[str]
) -> set[ZshHistoryEntry]:
  all_entries = set(local_entries)

  for host in hosts:
    if is_local_host(host):
      print(f"  {host}: skipped (this machine)")
      continue

    raw_bytes = read_remote_history(host)
    if raw_bytes is None:
      continue

    host_entries = history_to_entries(raw_bytes)
    new_entries = host_entries - all_entries
    all_entries |= host_entries
    print(f"  {host}: {len(host_entries)} entries, {len(new_entries)} new")

  return all_entries


def backup_history(curr_history_path: Path) -> Path:
  BKP_ZSH_HISTORY_DIR.mkdir(exist_ok=True)

  # Two syncs within the same second must not overwrite each other's backup.
  stamp = time.strftime("%Y%m%d-%H%M%S")
  backup_path = BKP_ZSH_HISTORY_DIR / f"zsh_history-{stamp}"
  collision = 0
  while backup_path.exists():
    collision += 1
    backup_path = BKP_ZSH_HISTORY_DIR / f"zsh_history-{stamp}-{collision:02d}"

  shutil.copy2(curr_history_path, backup_path)
  prune_backups()

  return backup_path


def prune_backups() -> None:
  backups = sorted(p for p in BKP_ZSH_HISTORY_DIR.glob("zsh_history-*") if p.is_file())

  for old_backup in backups[:-KEEP_BACKUPS]:
    old_backup.unlink()


def write_history(curr_history_path: Path, entries: Sequence[ZshHistoryEntry]) -> None:
  """Write every entry through a temporary file, then swap it in atomically."""
  mode = curr_history_path.stat().st_mode & 0o777
  fd, tmp_name = tempfile.mkstemp(
    dir=curr_history_path.parent,
    prefix=f".{curr_history_path.name}.",
    suffix=".tmp",
  )
  tmp_path = Path(tmp_name)

  try:
    with os.fdopen(fd, "wb") as tmp_file:
      for entry in entries:
        tmp_file.write(entry.raw)
      tmp_file.flush()
      os.fsync(tmp_file.fileno())

    tmp_path.chmod(mode)
    tmp_path.replace(curr_history_path)
  except BaseException:
    tmp_path.unlink(missing_ok=True)
    raise


def merge_and_overwrite_histories(
  curr_history_path: Path, *, hosts: Sequence[str], dry_run: bool = False
) -> int:
  if not curr_history_path.is_file():
    print(f"ABORT: {curr_history_path} does not exist")
    return 1

  patterns = load_forget_patterns()
  disk_entries = history_to_entries(curr_history_path.read_bytes())
  local_entries = drop_forgotten(disk_entries, patterns)
  forgotten = len(disk_entries) - len(local_entries)
  print(f"  local: {len(disk_entries)} entries, {forgotten} forgotten")

  # Remote entries are filtered too, so a forgotten one never comes back.
  all_entries = drop_forgotten(collect_entries(local_entries, hosts), patterns)

  if len(all_entries) < len(local_entries):
    # The merge is a superset of the local history by construction, so this
    # only trips when something went wrong. Never overwrite in that case.
    print("ABORT: merged history is smaller than the local one, nothing written")
    return 1

  if all_entries == disk_entries:
    print("Nothing new, local history left untouched")
    return 0

  if dry_run:
    print(f"[dry-run] would write {len(all_entries)} entries")
    return 0

  backup_path = backup_history(curr_history_path)
  write_history(curr_history_path, sort_entries(all_entries))
  print(f"Backup: {backup_path}")
  print(f"Merged: {len(all_entries)} entries (+{len(all_entries - disk_entries)})")

  return 0


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument(
    "--dry-run", action="store_true", help="read and merge without writing"
  )
  parser.add_argument("--additional-hosts", nargs="+", default=[], metavar="HOST")
  args = parser.parse_args()
  try:
    hosts = list_hosts(args.additional_hosts)
  except (subprocess.SubprocessError, OSError) as err:
    print(f"Cannot load host list: {err}", file=sys.stderr)
    if isinstance(err, subprocess.CalledProcessError) and err.stderr:
      print(err.stderr.strip(), file=sys.stderr)
    return 1

  print()
  print("ZSH History Sync starting...")
  exit_code = merge_and_overwrite_histories(
    CURR_ZSH_HISTORY, hosts=hosts, dry_run=args.dry_run
  )
  print("Sync done!" if exit_code == 0 else "Sync failed!")
  print()
  return exit_code


if __name__ == "__main__":
  sys.exit(main())
