#!/usr/bin/env python3
# Copyright (c) 2026 Otávio Miranda
"""A fake `omq` for tests: the commands of its spec that our scripts call.

FAKE_OMQ_STATE names a JSON file: {"jobs": [...], "schedules": [...],
"status": {...}}. Jobs hold what `omq show --json` prints, plus "out" and "err"
(latin-1, so any byte fits); schedules hold what `omq schedules --json` prints,
plus "stdin". Every call is appended to FAKE_OMQ_STATE.calls, one JSON argv per
line, and accepted documents to FAKE_OMQ_STATE.documents. Like the real one, it
refuses unknown document fields.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NoReturn, cast

Json = dict[str, Any]

STATE = Path(os.environ["FAKE_OMQ_STATE"])
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
JOB_FIELDS = {"label", "concurrencyKey", "command", "stdin", "timeoutMs"}
SCHEDULE_FIELDS = {*JOB_FIELDS, "at", "cron", "timeZone", "scheduleId", "frontier"}
SHOW_ONLY = {"out", "err", "stdin", "stdinBytes", "command", "output"}
NOW = "2027-01-01T12:00:00.123Z"
SINCE_UNITS = {"m": "minutes", "h": "hours", "d": "days"}


def stop(status: int, message: str) -> NoReturn:
  print(f"omq: {message}", file=sys.stderr)
  raise SystemExit(status)


def log(kind: str, value: object) -> None:
  with Path(f"{STATE}.{kind}").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(value) + "\n")


def new_id(state: Json) -> str:
  count = len(state["jobs"]) + len(state["schedules"]) + 1
  return f"019b0000-0000-7000-8000-{count:012x}"


def read_document(allowed: set[str]) -> Json:
  document = cast("Json", json.loads(sys.stdin.read()))
  log("documents", document)
  unknown = sorted(set(document) - allowed)
  if unknown:
    stop(2, f"unknown field {unknown[0]}")
  command = document["command"]
  if set(command) != {"executable", "arguments", "workingDirectory"}:
    stop(2, "invalid command")
  if not str(document.get("label", "x")).strip():
    stop(2, "a label must not be blank")
  return document


def submit(state: Json, _arguments: list[str]) -> None:
  document = read_document(JOB_FIELDS)
  job_id = new_id(state)
  state["jobs"].append(
    {
      "jobId": job_id,
      "state": "queued",
      "label": None,
      "concurrencyKey": None,
      "createdAt": NOW,
      "startedAt": None,
      "finishedAt": None,
      "origin": {"kind": "manual"},
      "timeoutMs": None,
      "outcome": None,
      **document,
    }
  )
  print(json.dumps({"jobId": job_id, "state": "queued"}))


def schedule_add(state: Json, _arguments: list[str]) -> None:
  document = read_document(SCHEDULE_FIELDS)
  if ("at" in document) == ("cron" in document):
    stop(2, "give either at or cron")
  if ("cron" in document) != ("timeZone" in document):
    stop(2, "timeZone goes with cron")
  schedule_id = new_id(state)
  row = {"scheduleId": schedule_id, "status": "enabled", "createdAt": NOW, **document}
  state["schedules"].append(row)
  print(json.dumps({"scheduleId": schedule_id}))


def option(arguments: list[str], name: str) -> str | None:
  return arguments[arguments.index(name) + 1] if name in arguments else None


def finished_since(job: Json, since: str | None) -> bool:
  if since is None or job["finishedAt"] is None:
    return True
  age = timedelta(**{SINCE_UNITS[since[-1]]: int(since[:-1])})
  finished = datetime.fromisoformat(job["finishedAt"].replace("Z", "+00:00"))
  return finished >= datetime.now(timezone.utc) - age


def list_jobs(state: Json, arguments: list[str]) -> None:
  label, key = option(arguments, "--label"), option(arguments, "--key")
  states, since = option(arguments, "--state"), option(arguments, "--since")
  jobs: list[Json] = [
    {name: value for name, value in job.items() if name not in SHOW_ONLY}
    for job in state["jobs"]
    if (label is None or job["label"] == label)
    and (key is None or job["concurrencyKey"] == key)
    and (states is None or job["state"] in states.split(","))
    and finished_since(job, since)
  ]
  jobs.sort(key=lambda job: job["createdAt"], reverse=True)
  print(json.dumps({"jobs": jobs[: int(option(arguments, "--limit") or 25)]}))


def find(rows: list[Json], key: str, identity: str) -> Json:
  for row in rows:
    if row[key] == identity:
      return row
  if key == "jobId" and not UUID.fullmatch(identity):
    stop(2, f"not a job id: {identity}")
  stop(3, f"no such id: {identity}")


def show(job: Json, _arguments: list[str]) -> None:
  shown = {name: value for name, value in job.items() if name not in ("out", "err")}
  shown.setdefault("stdin", None)
  shown["stdinBytes"] = len((shown["stdin"] or "").encode())
  shown["output"] = {
    "stdout": {"path": "/state/out", "bytes": len(job.get("out", ""))},
    "stderr": {"path": "/state/err", "bytes": len(job.get("err", ""))},
  }
  print(json.dumps(shown))


def logs(job: Json, arguments: list[str]) -> None:
  out, err = (job.get(name, "").encode("latin-1") for name in ("out", "err"))
  if "--err" in arguments:
    sys.stdout.buffer.write(err)
    return
  sys.stdout.buffer.write(out)
  sys.stderr.buffer.write(err)


def cancel(job: Json, _arguments: list[str]) -> None:
  if job["state"] not in ("queued", "running"):
    stop(1, f"already {job['state']}")


def list_schedules(state: Json, arguments: list[str]) -> None:
  label = option(arguments, "--label")
  rows: list[Json] = [
    {name: value for name, value in row.items() if name != "stdin"}
    for row in state["schedules"]
    if ("--all" in arguments or row["status"] == "enabled")
    and (label is None or row.get("label") == label)
  ]
  print(json.dumps({"schedules": rows}))


def export(schedule: Json) -> None:
  document = {
    name: value
    for name, value in schedule.items()
    if name in SCHEDULE_FIELDS and value is not None
  }
  print(json.dumps(document))


def unschedule(schedule: Json) -> None:
  if schedule["status"] == "enabled":
    schedule["status"] = "removed"


def status(state: Json, _arguments: list[str]) -> None:
  print(json.dumps(state["status"]))
  raise SystemExit(0 if state["status"].get("healthy") else 1)


WHOLE_QUEUE = {
  "submit": submit,
  "schedule-add": schedule_add,
  "ls": list_jobs,
  "schedules": list_schedules,
  "status": status,
}
ONE_JOB = {
  "show": show,
  "logs": logs,
  "cancel": cancel,
}
ONE_SCHEDULE = {"export": export, "unschedule": unschedule}


def main() -> None:
  arguments = sys.argv[1:]
  log("calls", arguments)
  state = cast("Json", json.loads(STATE.read_text(encoding="utf-8")))
  command = arguments[0]
  if command in WHOLE_QUEUE:
    WHOLE_QUEUE[command](state, arguments)
  elif command in ONE_JOB:
    ONE_JOB[command](find(state["jobs"], "jobId", arguments[1]), arguments)
  elif command in ONE_SCHEDULE:
    ONE_SCHEDULE[command](find(state["schedules"], "scheduleId", arguments[1]))
  else:
    stop(2, f"unknown command {command}")
  STATE.write_text(json.dumps(state), encoding="utf-8")


if __name__ == "__main__":
  main()
