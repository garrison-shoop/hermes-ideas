#!/usr/bin/env python3
"""Stand-in for the `hermes` CLI: just the kanban behaviour the plugin relies on, kept in a
JSON file. FAKE_HERMES_FAIL="create:2" makes the 2nd create fail; "list" makes every list fail."""
import fcntl
import json
import os
import sys
import time
from pathlib import Path

F = Path(os.environ["FAKE_HERMES_STATE"])
lock = open(str(F) + ".lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)  # the plugin runs some commands in parallel
db = json.loads(F.read_text()) if F.exists() else {"tasks": {}, "calls": []}
args = sys.argv[1:]


def finish(out="", code=0):
    F.write_text(json.dumps(db))
    if out:
        print(out)
    sys.exit(code)


def opts(name):
    return [args[i + 1] for i, a in enumerate(args) if a == name]


verb = args[1] if args[0] == "kanban" else args[0]
db["calls"].append(args)
what, _, nth = os.environ.get("FAKE_HERMES_FAIL", "").partition(":")
if what == verb and (not nth or sum(1 for c in db["calls"] if verb in c[:2]) == int(nth)):
    finish("boom", 1)
if verb == "assignees":
    finish(json.dumps([{"name": n, "on_disk": True} for n in ("general", "home", "alerting")]))
if verb == "profile":
    finish(f"{args[2]} things")
if verb == "create":
    key = opts("--idempotency-key")[0]
    for t in db["tasks"].values():
        if t["key"] == key and t["status"] != "archived":
            finish(json.dumps(t))
    tid = f"t_{len(db['tasks']) + 1}"
    db["tasks"][tid] = {"id": tid, "title": args[2], "key": key, "assignee": opts("--assignee")[0], "parents": opts("--parent"),
                        "body": sys.stdin.read(), "branch": (opts("--branch") or [""])[0], "comments": [],
                        "status": "todo" if opts("--parent") else "ready", "completed_at": None, "result": None}
    finish(json.dumps(db["tasks"][tid]))
if verb == "list":
    finish(json.dumps(list(db["tasks"].values())))
if verb == "archive":
    bad = False
    for tid in args[2:]:
        t = db["tasks"].get(tid)
        if not t or t["status"] == "archived":
            bad = True
            continue
        t["status"] = "archived"
        t["archived_at"] = time.time()
        db.setdefault("archive_order", []).append(tid)
    finish("", 1 if bad else 0)
if verb == "comment":
    db["tasks"][args[2]]["comments"].append(args[3])
    finish()
if verb == "show":
    finish(json.dumps({"task": db["tasks"][args[2]], "latest_summary": db["tasks"][args[2]].get("why")}))
finish(f"unknown command {args}", 2)
