"""Bridge to the Hermes kanban and profile roster, through the ``hermes`` CLI only.

The CLI (``hermes kanban ... --json``, ``hermes profile describe``) is Hermes's supported
interface for scripts, so the plugin doesn't import Hermes internals and isn't tied to one
release. Set ``HERMES_IDEAS_HERMES_BIN`` to override which ``hermes`` is run.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from . import store
from .gate import check
from .rules import settings

AUTHOR = "hermes-ideas"
_TIMEOUT = 60
_ROSTER_TTL = 300
_STATUS_TTL = 5
_NO_DESC = re.compile(r"^\(no description set for ")
_cache: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()


class HermesCLIError(RuntimeError):
    pass


def hermes_cmd() -> list[str]:
    """How to run the Hermes CLI: an explicit override, ``hermes`` on PATH, or else the
    ``hermes`` console-script entry point run by this interpreter (the same thing, for
    installs like some Docker images where the script isn't on PATH)."""
    exe = os.environ.get("HERMES_IDEAS_HERMES_BIN") or shutil.which("hermes")
    if exe:
        return [exe]
    return [sys.executable, "-c", "import sys; from hermes_cli.main import main; sys.exit(main())"]


def _run(args: list[str], *, stdin: Optional[str] = None, as_json: bool = False) -> Any:
    try:
        res = subprocess.run([*hermes_cmd(), *args], input=stdin, capture_output=True, text=True, timeout=_TIMEOUT)
    except FileNotFoundError:
        raise HermesCLIError("couldn't run the Hermes CLI (set HERMES_IDEAS_HERMES_BIN to the `hermes` command)")
    except subprocess.TimeoutExpired:
        raise HermesCLIError(f"`hermes {' '.join(args[:2])}` timed out")
    if res.returncode != 0:
        msg = (res.stderr or res.stdout).strip().splitlines()
        raise HermesCLIError(f"`hermes {' '.join(args[:2])}` failed: {msg[-1] if msg else res.returncode}")
    if not as_json:
        return res.stdout
    out = res.stdout.strip()
    start = min([i for i in (out.find("{"), out.find("[")) if i >= 0], default=-1)
    try:
        return json.loads(out[start:] if start >= 0 else out)
    except json.JSONDecodeError:
        raise HermesCLIError(f"`hermes {' '.join(args[:2])}` returned unexpected output")


def _cached(key: str, ttl: float, fn):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (time.time(), val)
    return val


def _invalidate(prefix: str) -> None:
    with _lock:
        for k in [k for k in _cache if k.startswith(prefix)]:
            del _cache[k]


# ---------- roster ----------

def _profiles() -> list[dict]:
    rows = _run(["kanban", "assignees", "--json"], as_json=True)
    names = sorted({r["name"] for r in rows if isinstance(r, dict) and r.get("on_disk") and r.get("name")})

    def describe(name: str) -> dict:
        try:
            desc = _run(["profile", "describe", name]).strip()
        except HermesCLIError:
            desc = ""
        return {"name": name, "kind": "profile", "description": "" if _NO_DESC.match(desc) else desc}

    if not names:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(names))) as pool:
        return list(pool.map(describe, names))


def roster() -> list[dict]:
    """Profiles with descriptions (what Hermes's own decomposer routes by), plus external lanes."""
    try:
        out = list(_cached("roster", _ROSTER_TTL, _profiles))
    except HermesCLIError:
        out = []
    for lane in settings()["lanes"]:
        if not any(r["name"] == lane for r in out):
            out.append({"name": lane, "kind": "lane",
                        "description": "External agent lane: claims its own tasks; Hermes never runs it."})
    return out


def assignee_names() -> Optional[set[str]]:
    r = roster()
    return {x["name"] for x in r} if r else None


def full_check(idea: dict) -> list[str]:
    return check(idea, assignees=assignee_names())


# ---------- promotion ----------

def _topo(items: list[dict]) -> list[dict]:
    done, out, pending = set(), [], list(items)
    while pending:
        progressed = False
        for it in list(pending):
            if all(d in done for d in it["depends"]):
                out.append(it); done.add(it["ord"]); pending.remove(it); progressed = True
        if not progressed:
            raise ValueError("item dependencies form a cycle")
    return out


def _item_body(idea: dict, it: dict) -> str:
    ctx = "\n\n".join(n["body"] for n in idea["notes"] if n["kind"] == "context")
    answers = "\n".join(f"- {n['body']}" for n in idea["notes"] if n["kind"] == "answer")
    parts = [
        f"Part of idea **{idea['title']}** ({idea['id']}): {idea['summary']}",
        it["spec"] or "",
        f"**Done when:** {it['done_when']}",
    ]
    if it["verify"]:
        parts.append(f"**Verify:** run `{it['verify']}`; it must exit 0. Include the output tail in your summary.")
    if it["repo"]:
        parts.append(f"**Repo:** {it['repo']}. Work only on this task's branch; never commit to the default branch.")
    if ctx:
        parts.append("## Context\n" + ctx)
    if answers:
        parts.append("## Decisions from the user\n" + answers)
    parts.append("If the spec turns out to be wrong, block the task with the reason instead of improvising scope. "
                 "When code changed, finish with request-review rather than complete.")
    return "\n\n".join(p for p in parts if p.strip())


def _root_body(idea: dict, item_tasks: dict[int, str]) -> str:
    lines = [f"- {it['ord']}. {it['title']} (@{it['assignee']}, task {item_tasks[it['ord']]})" for it in idea["items"]]
    return (
        f"You own the overall outcome of the idea **{idea['title']}** ({idea['id']}).\n\n{idea['summary']}\n\n"
        "## Work items\n" + "\n".join(lines) + "\n\n"
        "This task wakes when every item is done. Read their results, check the outcome as a whole against "
        "the idea, and either complete this task with a short summary for the user, or create follow-up tasks "
        "for what is missing and block with a note explaining why."
    )


def _create(title: str, body: str, *, assignee: str, key: str, parents: list[str],
            repo: str = "", branch: str = "", max_retries: Optional[int] = 2) -> str:
    args = ["kanban", "create", title, "--body-file", "-", "--assignee", assignee,
            "--idempotency-key", key, "--created-by", AUTHOR, "--json"]
    for p in parents:
        args += ["--parent", p]
    if max_retries is not None:
        args += ["--max-retries", str(max_retries)]
    if repo:
        args += ["--workspace", f"worktree:{os.path.expanduser(repo)}", "--branch", branch]
    task = _run(args, stdin=body, as_json=True)
    task_id = task.get("id") if isinstance(task, dict) else None
    if not task_id:
        raise HermesCLIError("`hermes kanban create` returned no task id")
    return task_id


def promote(idea_id: str, *, author: str = "user") -> dict:
    """Create kanban tasks for a shaped idea. The human gate: only call on explicit user action.

    Every task carries an idempotency key, so if creation fails part-way, promoting again
    reuses the tasks that already exist instead of duplicating them."""
    idea = store.get(idea_id)
    problems = full_check(idea)
    if problems:
        raise ValueError("not ready: " + "; ".join(problems))
    items = _topo(idea["items"])
    item_tasks: dict[int, str] = {}
    try:
        for it in items:
            item_tasks[it["ord"]] = _create(
                it["title"], _item_body(idea, it), assignee=it["assignee"],
                key=f"idea:{idea['id']}:{it['ord']}", parents=[item_tasks[d] for d in it["depends"]],
                repo=it["repo"], branch=f"ideas/{idea['id'][:40]}-{it['ord']}",
            )
        if idea["size"] == "quick":
            root = item_tasks[items[0]["ord"]]
        else:
            root = _create(f"Outcome: {idea['title']}", _root_body(idea, item_tasks), assignee=idea["lead"],
                           key=f"idea:{idea['id']}:root", parents=list(item_tasks.values()), max_retries=None)
    except HermesCLIError as e:
        made = len(item_tasks)
        raise RuntimeError(f"{e}. {made} task(s) were created; promote again to finish (nothing is duplicated).")
    finally:
        _invalidate("status")
    store.mark_promoted(idea["id"], root, item_tasks, author=author)
    return store.get(idea["id"])


# ---------- status ----------

_STATUS_FIELDS = ("id", "status", "assignee", "result", "branch_name", "last_failure_error", "started_at", "completed_at")


def _all_tasks() -> dict[str, dict]:
    rows = _run(["kanban", "list", "--archived", "--json"], as_json=True)
    return {r["id"]: {k: r.get(k) for k in _STATUS_FIELDS} for r in rows if isinstance(r, dict) and r.get("id")}


def task_statuses(task_ids: list[str]) -> dict[str, dict]:
    ids = {t for t in task_ids if t}
    if not ids:
        return {}
    try:
        tasks = _cached("status", _STATUS_TTL, _all_tasks)
    except HermesCLIError:
        return {}
    return {t: tasks[t] for t in ids if t in tasks}


def sync() -> list[str]:
    """Mark promoted ideas done when their root task is done."""
    promoted = store.list_ideas("promoted")
    st = task_statuses([i["root_task"] for i in promoted])
    changed = []
    for i in promoted:
        t = st.get(i["root_task"])
        if t and t["status"] == "done":
            store.mark_done(i["id"], (t.get("result") or "").strip())
            changed.append(i["id"])
    return changed
