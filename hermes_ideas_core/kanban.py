"""Bridge to the Hermes kanban and profile roster. Imports Hermes lazily so the rest of the
package works (and tests run) outside a Hermes install."""
from __future__ import annotations

import os
from typing import Optional

from . import store
from .gate import check
from .rules import settings

AUTHOR = "hermes-ideas"


def roster() -> list[dict]:
    """Profiles with descriptions (what Hermes's own decomposer routes by), plus external lanes."""
    out: list[dict] = []
    try:
        from hermes_cli import profiles as profiles_mod
        for p in profiles_mod.list_profiles():
            out.append({"name": p.name, "kind": "profile", "description": (p.description or "").strip()})
    except Exception:
        pass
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


def promote(idea_id: str, *, author: str = "user") -> dict:
    """Create kanban tasks for a shaped idea. The human gate: only call on explicit user action."""
    from hermes_cli import kanban_db as kb
    from hermes_cli import kanban_db_connect as kbc

    idea = store.get(idea_id)
    problems = full_check(idea)
    if problems:
        raise ValueError("not ready: " + "; ".join(problems))
    items = _topo(idea["items"])
    item_tasks: dict[int, str] = {}
    with kbc.connect_closing() as conn:
        for it in items:
            kw = dict(
                title=it["title"], body=_item_body(idea, it), assignee=it["assignee"], created_by=AUTHOR,
                parents=[item_tasks[d] for d in it["depends"]],
                idempotency_key=f"idea:{idea['id']}:{it['ord']}", max_retries=2,
            )
            if it["repo"]:
                kw.update(workspace_kind="worktree", workspace_path=os.path.expanduser(it["repo"]),
                          branch_name=f"ideas/{idea['id'][:40]}-{it['ord']}")
            item_tasks[it["ord"]] = kb.create_task(conn, **kw)
        if idea["size"] == "quick":
            root = item_tasks[items[0]["ord"]]
        else:
            root = kb.create_task(
                conn, title=f"Outcome: {idea['title']}", body=_root_body(idea, item_tasks),
                assignee=idea["lead"], created_by=AUTHOR, parents=list(item_tasks.values()),
                idempotency_key=f"idea:{idea['id']}:root",
            )
    store.mark_promoted(idea["id"], root, item_tasks, author=author)
    return store.get(idea["id"])


def task_statuses(task_ids: list[str]) -> dict[str, dict]:
    ids = [t for t in task_ids if t]
    if not ids:
        return {}
    try:
        from hermes_cli import kanban_db_connect as kbc
        with kbc.connect_closing() as conn:
            q = ("SELECT id, status, assignee, result, branch_name, last_failure_error, started_at, completed_at "
                 f"FROM tasks WHERE id IN ({','.join('?' * len(ids))})")
            return {r["id"]: dict(r) for r in conn.execute(q, ids)}
    except Exception:
        return {}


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
