"""hermes-ideas backend API, mounted at /api/plugins/hermes-ideas/ behind Hermes's auth.

Serves both UIs: the desktop app / Webapp page (desktop/plugin.js, via ctx.rest) and the
legacy web dashboard tab (dashboard/dist/index.js)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from hermes_ideas_core import kanban, rules, store  # noqa: E402

router = APIRouter()


def _author(request: Request) -> str:
    session = getattr(request.state, "session", None)
    name = getattr(session, "username", None) or getattr(session, "user", None)
    return name if isinstance(name, str) and name else "you"


def _guard(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except store.NotFound as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:  # the Hermes CLI failed (e.g. part-way through a promote)
        raise HTTPException(502, str(e))


def _decorate(i: dict, statuses: dict, names: Optional[set]) -> dict:
    for it in i.get("items", []):
        t = statuses.get(it["task_id"])
        it["task_status"] = t["status"] if t else ""
        it["task_error"] = (t or {}).get("last_failure_error") or ""
    root = statuses.get(i["root_task"]) or {}
    i["root_status"] = root.get("status", "")
    i["root_result"] = root.get("result") or ""
    i["open_questions"] = sum(1 for n in i.get("notes", []) if n["kind"] == "question" and not n["resolved"])
    i["problems"] = kanban.check(i, assignees=names) if i["stage"] in ("exploring", "shaped") else []
    return i


@router.get("/state")
def state() -> dict[str, Any]:
    kanban.sync()
    ideas = [store.get(i["id"]) for i in store.list_ideas()]
    task_ids = [i["root_task"] for i in ideas] + [it["task_id"] for i in ideas for it in i["items"]]
    statuses = kanban.task_statuses(task_ids)
    roster = kanban.roster()
    names = {r["name"] for r in roster} or None
    return {
        "ideas": [_decorate(i, statuses, names) for i in ideas],
        "roster": roster,
        "settings": rules.settings(),
        "set_up": rules.is_set_up(),
        "stages": list(store.STAGES),
    }


class CaptureIn(BaseModel):
    text: str
    tags: list[str] = []


class UpdateIn(BaseModel):
    fields: dict[str, Any]


class NoteIn(BaseModel):
    text: str = ""
    kind: str = "note"
    resolve_question: Optional[int] = None


@router.post("/ideas")
def capture(body: CaptureIn, request: Request) -> dict:
    i = _guard(store.capture, body.text, author=_author(request), tags=body.tags, source_profile="you")
    return {"id": i["id"]}


@router.post("/ideas/{idea_id}/update")
def update(idea_id: str, body: UpdateIn, request: Request) -> dict:
    return {"id": _guard(store.update, idea_id, body.fields, author=_author(request))["id"]}


@router.post("/ideas/{idea_id}/note")
def note(idea_id: str, body: NoteIn, request: Request) -> dict:
    if body.resolve_question is not None:
        i = _guard(store.resolve_question, idea_id, body.resolve_question, body.text, author=_author(request))
    else:
        i = _guard(store.add_note, idea_id, body.text, author=_author(request), kind=body.kind)
    return {"id": i["id"]}


@router.post("/ideas/{idea_id}/promote")
def promote(idea_id: str, request: Request) -> dict:
    i = _guard(kanban.promote, idea_id, author=_author(request))
    return {"id": i["id"], "root_task": i["root_task"]}
