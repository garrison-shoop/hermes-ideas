"""Deterministic readiness check: decides whether an idea's plan may be promoted."""
from __future__ import annotations

from typing import Iterable, Optional

MAX_PROJECT_ITEMS = 8


def _cycle(items: list[dict]) -> bool:
    graph = {it["ord"]: set(it["depends"]) for it in items}
    seen, stack = set(), set()

    def visit(n: int) -> bool:
        if n in stack:
            return True
        if n in seen:
            return False
        seen.add(n); stack.add(n)
        hit = any(visit(d) for d in graph.get(n, ()) if d in graph)
        stack.discard(n)
        return hit

    return any(visit(n) for n in graph)


def check(idea: dict, *, assignees: Optional[Iterable[str]] = None) -> list[str]:
    """Problems preventing promotion; empty means promotable. ``assignees``: valid names
    (profiles + external lanes); None skips that check (e.g. outside Hermes)."""
    p: list[str] = []
    if idea["stage"] in ("promoted", "done"):
        p.append(f"already {idea['stage']}")
        return p
    if not idea["summary"].strip():
        p.append("needs a one-line summary")
    open_q = [n for n in idea.get("notes", []) if n["kind"] == "question" and not n["resolved"]]
    if open_q:
        p.append(f"{len(open_q)} open question(s) need answers")
    items = idea.get("items", [])
    size = idea["size"]
    if size not in ("quick", "project"):
        p.append("needs a size (quick or project) and a plan")
        return p
    if size == "quick" and len(items) != 1:
        p.append("a quick idea has exactly one work item")
    if size == "project" and not (2 <= len(items) <= MAX_PROJECT_ITEMS):
        p.append(f"a project has 2-{MAX_PROJECT_ITEMS} work items (has {len(items)})")
    if size == "project" and not idea["lead"]:
        p.append("a project needs a lead profile to own the overall outcome")
    names = set(assignees) if assignees is not None else None
    if names is not None and idea["lead"] and idea["lead"] not in names:
        p.append(f"lead {idea['lead']!r} is not a known profile or lane")
    ords = {it["ord"] for it in items}
    for it in items:
        tag = f"item {it['ord']}"
        if not it["assignee"]:
            p.append(f"{tag}: needs an assignee")
        elif names is not None and it["assignee"] not in names:
            p.append(f"{tag}: assignee {it['assignee']!r} is not a known profile or lane")
        if not it["done_when"]:
            p.append(f"{tag}: needs 'done when'")
        if it["repo"] and not it["verify"]:
            p.append(f"{tag}: touches a repo, so it needs a verify command")
        bad = [d for d in it["depends"] if d not in ords or d == it["ord"]]
        if bad:
            p.append(f"{tag}: depends on missing item(s) {bad}")
    if items and _cycle(items):
        p.append("item dependencies form a cycle")
    return p
