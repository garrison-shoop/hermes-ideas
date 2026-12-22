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
_STATUS_TTL = 30
_ERROR_TTL = 30
_NO_DESC = re.compile(r"^\(no description set for ")
_FINISHED = ("done", "archived")
_NEEDS_YOU = ("blocked", "review", "triage", "missing")
_cache: dict[str, tuple[float, Any, Optional[Exception]]] = {}  # key -> (read started, value, error)
_flight: dict[str, threading.Lock] = {}
_generation = 0
_lock = threading.Lock()
_promote_lock = threading.Lock()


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


def _cached(key: str, ttl: float, fn, *, stale_ok: bool = False) -> tuple[float, Any]:
    """(when the read started, value). One caller reads at a time and the rest wait for its
    answer. Failures are remembered briefly too, so a broken CLI isn't hammered by every
    poll. ``stale_ok``: return an expired value at once and refresh it in the background."""
    with _lock:
        flight = _flight.setdefault(key, threading.Lock())

    def fresh():
        with _lock:
            hit = _cache.get(key)
        return hit if hit and time.time() - hit[0] < (min(ttl, _ERROR_TTL) if hit[2] else ttl) else None

    def read():
        with _lock:
            gen = _generation
        started = time.time()
        try:
            entry = (started, fn(), None)
        except HermesCLIError as e:
            entry = (started, None, e)
        with _lock:
            old = _cache.get(key)
            if entry[2] and stale_ok and old and old[2] is None:
                entry = (started, old[1], None)  # keep the last good answer
            if gen == _generation:  # otherwise something changed mid-read
                _cache[key] = entry
        return entry

    def background():
        try:
            read()
        finally:
            flight.release()

    entry = fresh()
    if entry is None and stale_ok:
        with _lock:
            old = _cache.get(key)
        if old and old[2] is None:
            if flight.acquire(blocking=False):
                threading.Thread(target=background, daemon=True).start()
            entry = old
    if entry is None:
        with flight:
            entry = fresh() or read()
    if entry[2] is not None:
        raise entry[2]
    return entry[0], entry[1]


def _invalidate(prefix: str) -> None:
    global _generation
    with _lock:
        _generation += 1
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


def _read_roster() -> tuple[list[dict], bool]:
    """(profiles and lanes, whether the profiles could be read)."""
    ok = True
    try:
        out = list(_cached("roster", _ROSTER_TTL, _profiles, stale_ok=True)[1])
    except HermesCLIError:
        out, ok = [], False
    for lane in settings()["lanes"]:
        if not any(r["name"] == lane for r in out):
            out.append({"name": lane, "kind": "lane",
                        "description": "External agent lane: claims its own tasks; Hermes never runs it."})
    return out, ok


def roster() -> list[dict]:
    """Profiles with descriptions (what Hermes's own decomposer routes by), plus external lanes."""
    return _read_roster()[0]


def assignee_names() -> Optional[set[str]]:
    """Valid owners, or None when Hermes couldn't tell us (not the same as "nobody")."""
    out, ok = _read_roster()
    return {x["name"] for x in out} if ok and out else None


def full_check(idea: dict) -> list[str]:
    return check(idea, assignees=assignee_names())


# ---------- editing (anything that may touch tasks already on the kanban) ----------

def _live_tasks(idea: dict) -> list[str]:
    """The idea's unfinished tasks, last to run first. Archiving a task releases the ones that
    wait on it, so the outcome task and later items have to go before what they depend on."""
    if not idea["root_task"] and not any(it["task_id"] for it in idea["items"]):
        return []
    items = list(reversed(_topo(idea["items"])))
    ids = [idea["root_task"]] + [it["task_id"] for it in items]
    return list(dict.fromkeys(t for t in ids if t))


def _stop_tasks(idea: dict) -> tuple[list[str], list[dict], list[str]]:
    """Archive the idea's unfinished tasks (Hermes stops their workers). Returns the archived
    ids, the items that had already finished, and ids that aren't on the current board.
    Raises if anything is still live."""
    ids = _live_tasks(idea)
    if not ids:
        return [], [], []
    _invalidate("status")
    before = _tasks()[1]
    live = [t for t in ids if t in before and before[t]["status"] not in _FINISHED]
    if live:
        try:
            _run(["kanban", "archive", *live])
        except HermesCLIError:
            pass  # one may have finished in the meantime: judge by the result below
        _invalidate("status")
        after = _tasks()[1]
        left = [t for t in live if t in after and after[t]["status"] not in _FINISHED]
        if left:
            raise HermesCLIError(f"couldn't stop kanban task(s) {', '.join(left)}; nothing was changed in the idea")
    done = [it for it in idea["items"] if before.get(it["task_id"], {}).get("status") == "done"]
    return live, done, [t for t in ids if t not in before]


def park(idea_id: str, *, author: str = "user") -> dict:
    """Park an idea, stopping any work it has on the kanban."""
    idea = store.get(idea_id)
    if idea["stage"] == "parked":
        return idea
    if not _live_tasks(idea):
        return store.update(idea["id"], {"stage": "parked"}, author=author)
    stopped, done, missing = _stop_tasks(idea)
    note = "Parked."
    if stopped:
        note += f" Stopped {len(stopped)} kanban task(s): {', '.join(stopped)}."
    if missing:
        note += f" Not on the current kanban board, so not stopped: {', '.join(missing)}."
    context = ""
    if done:
        context = "Already finished before this idea was parked (don't redo it):\n" + "\n".join(
            f"- {it['title']} (@{it['assignee']}, kanban task {it['task_id']})" for it in done)
    return store.unlink_tasks(idea["id"], stage="parked", author=author, context=context, note=note)


def update(idea_id: str, fields: dict, *, author: str = "user", expect: Optional[dict] = None) -> dict:
    fields = dict(fields)
    parking = fields.get("stage") == "parked"
    if parking:
        del fields["stage"]
    idea = store.update(idea_id, fields, author=author, expect=expect, checker=full_check)
    return park(idea["id"], author=author) if parking else idea


def set_plan(idea_id: str, size: str, items: list[dict], *, lead: Optional[str] = None, author: str = "user") -> dict:
    idea = store.get(idea_id)
    if size == "project" and not lead and not idea["lead"]:
        lead = settings()["default_lead"] or None
    if idea["stage"] not in ("promoted", "done") and _live_tasks(idea):
        # a promotion failed part-way: its tasks belong to the plan being replaced
        stopped = _stop_tasks(idea)[0]
        store.unlink_tasks(idea["id"], note=f"Stopped {len(stopped)} task(s) left over from the previous plan.")
    return store.set_plan(idea["id"], size, items, lead=lead, author=author)


def _deliver(idea: dict, text: str) -> dict:
    """Pass a late note on to the idea's unfinished tasks as comments, which workers read."""
    if idea["stage"] == "done":
        return {"delivered": 0, "failed": 0}
    status = {it["task_id"]: it["task_status"] for it in idea["items"]}
    status[idea["root_task"]] = idea["root_status"]
    ids = [t for t in _live_tasks(idea) if status.get(t) not in _FINISHED]
    if not ids:
        return {"delivered": 0, "failed": 0}

    def send(task_id: str) -> bool:
        try:
            _run(["kanban", "comment", task_id, text, "--author", AUTHOR])
            return True
        except HermesCLIError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        sent = list(pool.map(send, ids))
    return {"delivered": sum(sent), "failed": len(sent) - sum(sent)}


def add_note(idea_id: str, body: str, *, author: str = "user", kind: str = "note", deliver: bool = True) -> dict:
    idea = store.add_note(idea_id, body, author=author, kind=kind)
    if deliver and kind != "question":
        idea["delivery"] = _deliver(idea, f"New note on the idea from {author}: {body.strip()}")
    return idea


def resolve_question(idea_id: str, note_id: int, answer: str = "", *, author: str = "user") -> dict:
    idea = store.resolve_question(idea_id, note_id, answer, author=author)
    if answer.strip():
        q = next((n["body"] for n in idea["notes"] if n["id"] == note_id), "")
        idea["delivery"] = _deliver(idea, f"Decision on the idea from {author}. Question: {q}\nAnswer: {answer.strip()}")
    return idea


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
    args = ["kanban", "create", title.lstrip("- ") or "Untitled", "--body-file", "-", "--assignee", assignee,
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


def _key(idea: dict, part: Any) -> str:
    """Idempotency key: the same plan reuses its tasks on a retry, a new plan never does."""
    rev = f"r{idea['plan_rev']}:" if idea["plan_rev"] else ""  # no revision: made by 0.3 or older
    return f"idea:{idea['id']}:{rev}{part}"


def promote(idea_id: str, *, author: str = "user", plan_rev: Optional[int] = None) -> dict:
    """Create kanban tasks for a shaped idea. The human gate: only call on explicit user action.
    ``plan_rev``: the plan the user was looking at; refused if it has been replaced since.

    If creation fails part-way, promoting again reuses the tasks that already exist."""
    with _promote_lock:
        return _promote(idea_id, author, plan_rev)


def _promote(idea_id: str, author: str, plan_rev: Optional[int]) -> dict:
    idea = store.get(idea_id)
    if plan_rev is not None and plan_rev != idea["plan_rev"]:
        raise store.Conflict("the plan changed since you looked at it; check it and promote again")
    names = assignee_names()
    problems = check(idea, assignees=names)
    if not problems and idea["stage"] != "shaped":
        problems = [f"it is still {idea['stage']}; move it to shaped first"]
    if problems:
        raise ValueError("not ready: " + "; ".join(problems))
    if names is None:
        raise HermesCLIError("couldn't read the profiles from Hermes, so the owners can't be checked; try again")
    items = _topo(idea["items"])
    rev = idea["plan_rev"]
    item_tasks: dict[int, str] = {}
    try:
        for it in items:
            task = _create(
                it["title"], _item_body(idea, it), assignee=it["assignee"],
                key=_key(idea, it["ord"]), parents=[item_tasks[d] for d in it["depends"]],
                repo=it["repo"], branch=f"ideas/{idea['id'][:40]}-{it['ord']}" + (f"-r{rev}" if rev else ""),
            )
            item_tasks[it["ord"]] = task
            store.record_task(idea["id"], rev, it["ord"], task)
        if idea["size"] == "quick":
            root = item_tasks[items[0]["ord"]]
        else:
            root = _create(f"Outcome: {idea['title']}", _root_body(idea, item_tasks), assignee=idea["lead"],
                           key=_key(idea, "root"), parents=list(item_tasks.values()), max_retries=None)
    except HermesCLIError as e:
        made = len(item_tasks)
        raise HermesCLIError(f"{e}. {made} task(s) were created" +
                             ("; promote again to finish (nothing is duplicated)." if made else "."))
    finally:
        _invalidate("status")
    if not store.mark_promoted(idea["id"], root, item_tasks, author=author, plan_rev=rev):
        for it in idea["items"]:
            it["task_id"] = item_tasks[it["ord"]]
        _stop_tasks({**idea, "root_task": root})
        raise store.Conflict("the idea changed while it was being promoted, so its new tasks were stopped; "
                             "check the plan and promote again")
    return store.get(idea["id"])


# ---------- status ----------

_STATUS_FIELDS = ("id", "status", "result", "last_failure_error")
last_sync_error = ""


def _all_tasks() -> dict[str, dict]:
    out = {}
    for r in _run(["kanban", "list", "--archived", "--json"], as_json=True):
        if isinstance(r, dict) and r.get("id"):
            out[r["id"]] = {k: r.get(k) or "" for k in _STATUS_FIELDS}
            if r.get("status") == "archived" and r.get("completed_at"):
                out[r["id"]]["status"] = "done"  # finished first, tidied away later
    return out


def _tasks() -> tuple[float, dict[str, dict]]:
    return _cached("status", _STATUS_TTL, _all_tasks)


def _why(task_id: str, task: dict) -> str:
    """Why a task is waiting, in the worker's words."""
    try:
        shown = _run(["kanban", "show", task_id, "--json"], as_json=True)
        reason = shown.get("latest_summary") if isinstance(shown, dict) else ""
    except HermesCLIError:
        reason = ""
    return str(reason or task["last_failure_error"] or "").strip()[:1000]


def sync() -> list[str]:
    """Copy kanban state into promoted ideas. Returns the ids of ideas that finished.
    With nothing in motion this makes no CLI call at all."""
    global last_sync_error
    ideas = [store.get(i["id"]) for i in store.list_ideas()
             if i["stage"] == "promoted" or (i["stage"] == "done" and i["root_task"] and not i["root_status"])]
    if not ideas:
        last_sync_error = ""
        return []
    try:
        read_at, tasks = _tasks()
        last_sync_error = ""
    except HermesCLIError as e:
        last_sync_error = str(e)
        return []

    finished = []
    for i in ideas:
        def look(task_id: str, was: str, note: str) -> tuple[str, str]:
            t = tasks.get(task_id)
            if not t:
                if i["stage"] == "done":
                    return "done", ""
                # a read that began before the promotion can't know the task yet
                return ("missing", "Not on the current kanban board.") if read_at > i["updated"] else (was, note)
            if t["status"] not in ("blocked", "triage", "review"):
                return t["status"], ""
            return t["status"], note if note and was == t["status"] else _why(task_id, t)

        items = {it["ord"]: look(it["task_id"], it["task_status"], it["task_note"]) for it in i["items"]}
        if i["size"] == "quick" and i["items"]:
            status, note = items[i["items"][0]["ord"]]
        else:
            status, note = look(i["root_task"], i["root_status"], i["root_note"])
        root = (status, note, str(tasks.get(i["root_task"], {}).get("result") or "").strip() or i["root_result"])
        if (root != (i["root_status"], i["root_note"], i["root_result"])
                or any(items[it["ord"]] != (it["task_status"], it["task_note"]) for it in i["items"])):
            store.save_status(i, root, items)
        if i["stage"] != "promoted":
            continue
        if status == "done":
            if store.mark_done(i["id"], root[2]):
                finished.append(i["id"])
        elif status == "archived" and all(s in _FINISHED for s, _ in items.values()):
            store.unlink_tasks(i["id"], stage="parked",
                               note="Parked: its work was archived on the kanban before it finished.")
    return finished


def attention(idea: dict) -> list[dict]:
    """What in this promoted idea is waiting on the user: ``{title, status, note}``."""
    if idea["stage"] != "promoted":
        return []
    lanes = settings()["lanes"]
    out = []
    for it in idea["items"]:
        if it["task_status"] in _NEEDS_YOU:
            out.append({"title": it["title"], "status": it["task_status"], "note": it["task_note"]})
        elif it["task_status"] == "ready" and it["assignee"] in lanes:
            out.append({"title": it["title"], "status": "unclaimed",
                        "note": f"Hermes doesn't run @{it['assignee']}; it has to claim this task itself."})
    if idea["size"] == "project" and idea["root_status"] in (*_NEEDS_YOU, "archived"):
        out.append({"title": "Outcome", "status": idea["root_status"], "note": idea["root_note"]})
    return out
