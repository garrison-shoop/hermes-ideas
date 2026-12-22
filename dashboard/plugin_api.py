"""hermes-ideas backend API, mounted at /api/plugins/hermes-ideas/ behind Hermes's auth.

Serves the Ideas page in Hermes Desktop and the Webapp (desktop/plugin.js, via ctx.rest).
Hermes requires plugin backends to live in a folder called dashboard/."""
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
    except store.Conflict as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:  # the Hermes CLI failed (e.g. part-way through a promote)
        raise HTTPException(502, str(e))


def _decorate(i: dict, names: Optional[set]) -> dict:
    i["open_questions"] = sum(1 for n in i["notes"] if n["kind"] == "question" and not n["resolved"])
    i["problems"] = kanban.check(i, assignees=names) if i["stage"] in ("exploring", "shaped") else []
    i["attention"] = kanban.attention(i)
    return i


@router.get("/state")
def state() -> dict[str, Any]:
    kanban.sync()
    names = kanban.assignee_names()
    return {
        "ideas": [_decorate(store.get(i["id"]), names) for i in store.list_ideas()],
        "roster": kanban.roster(),
        "settings": rules.settings(),
        "set_up": rules.is_set_up(),
        "stages": list(store.STAGES),
        "sync_error": kanban.last_sync_error,
    }


class CaptureIn(BaseModel):
    text: str
    tags: list[str] = []


class UpdateIn(BaseModel):
    fields: dict[str, Any]
    expect: Optional[dict[str, Any]] = None  # the values the user was editing, to catch overlapping edits


class PromoteIn(BaseModel):
    plan_rev: Optional[int] = None  # the plan the user was looking at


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
    return {"id": _guard(kanban.update, idea_id, body.fields, author=_author(request), expect=body.expect)["id"]}


@router.post("/ideas/{idea_id}/note")
def note(idea_id: str, body: NoteIn, request: Request) -> dict:
    if body.resolve_question is not None:
        i = _guard(kanban.resolve_question, idea_id, body.resolve_question, body.text, author=_author(request))
    else:
        i = _guard(kanban.add_note, idea_id, body.text, author=_author(request), kind=body.kind)
    return {"id": i["id"], **(i.get("delivery") or {})}


@router.post("/ideas/{idea_id}/promote")
def promote(idea_id: str, body: PromoteIn, request: Request) -> dict:
    i = _guard(kanban.promote, idea_id, author=_author(request), plan_rev=body.plan_rev)
    return {"id": i["id"], "root_task": i["root_task"]}
