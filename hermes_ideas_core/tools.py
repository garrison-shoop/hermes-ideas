"""Agent tools (toolset ``ideas``)."""
from __future__ import annotations

import json
from typing import Any, Callable

from . import kanban, rules, store


_ctx = None


def profile_name() -> str:
    try:
        return (_ctx.profile_name if _ctx is not None else "") or "default"
    except Exception:
        return "default"


def _brief(i: dict) -> dict:
    return {k: i[k] for k in ("id", "title", "summary", "stage", "size", "lead", "tags")}


def _delivery(i: dict) -> dict:
    d = i.get("delivery") or {}
    out = {}
    if d.get("delivered"):
        out["sent_to_kanban_tasks"] = d["delivered"]
    if d.get("failed"):
        out["warning"] = f"saved, but {d['failed']} kanban task(s) could not be told"
    return out


def _capture(args: dict, **_: Any) -> dict:
    i = store.capture(args["text"], author=profile_name(), tags=args.get("tags") or [], source_profile=profile_name())
    return {"captured": i["id"], "title": i["title"]}


def _list(args: dict, **_: Any) -> dict:
    kanban.sync()
    out = []
    for i in store.list_ideas(args.get("stage")):
        b = _brief(i)
        if i["stage"] == "promoted":
            waiting = kanban.attention(store.get(i["id"]))
            if waiting:
                b["needs_attention"] = waiting
        out.append(b)
    res: dict = {"ideas": out}
    if kanban.last_sync_error:
        res["warning"] = f"kanban status may be out of date: {kanban.last_sync_error}"
    return res


def _get(args: dict, **_: Any) -> dict:
    kanban.sync()
    i = store.get(args["id"])
    i["needs_attention"] = kanban.attention(i)
    return i


def _update(args: dict, **_: Any) -> dict:
    fields = {k: args[k] for k in ("title", "summary", "stage", "size", "lead", "tags") if args.get(k) is not None}
    if not fields:
        raise ValueError("nothing to update: pass title, summary, stage, size, lead or tags")
    if fields.get("stage") == "shaped" and not args.get("user_asked"):
        cap = rules.settings()["max_review"]
        idea = store.get(args["id"])
        waiting = [i["id"] for i in store.list_ideas("shaped") if i["id"] != idea["id"]]
        if cap and len(waiting) >= cap:
            raise ValueError(f"{len(waiting)} shaped ideas already wait for the user's go (their limit is {cap}). Leave "
                             "this one in exploring, unless the user asked for it to be shaped: then pass user_asked=true")
    return _brief(kanban.update(args["id"], fields, author=profile_name()))


def _note(args: dict, **_: Any) -> dict:
    if args.get("resolve_question"):
        i = kanban.resolve_question(args["id"], int(args["resolve_question"]), args.get("text") or "", author=profile_name())
    else:
        kind = args.get("kind") or "note"
        # only context goes to running workers: an agent's own remarks would just be noise there
        i = kanban.add_note(args["id"], args.get("text") or "", author=profile_name(), kind=kind, deliver=kind == "context")
    return {"ok": True, "id": i["id"], "notes": len(i["notes"]), **_delivery(i)}


def _plan(args: dict, **_: Any) -> dict:
    items = args["items"]
    if isinstance(items, str):  # smaller models sometimes send the list as JSON text
        try:
            items = json.loads(items)
        except ValueError:
            raise ValueError("items must be a list of work items")
    if not isinstance(items, list) or not all(isinstance(it, dict) for it in items):
        raise ValueError("items must be a list of work items")
    was = store.get(args["id"])["stage"]
    i = kanban.set_plan(args["id"], args["size"], items, lead=args.get("lead"), author=profile_name())
    out = {"ok": True, "id": i["id"], "items": len(i["items"]), "stage": i["stage"], "problems": kanban.full_check(i)}
    if was != i["stage"]:
        out["note"] = f"The plan changed, so the idea moved back from {was} to {i['stage']}."
    return out


def _check(args: dict, **_: Any) -> dict:
    problems = kanban.full_check(store.get(args["id"]))
    return {"ready": not problems, "problems": problems}


def _roster(args: dict, **_: Any) -> dict:
    return {"assignees": kanban.roster(), "settings": rules.settings()}


def _rules(args: dict, **_: Any) -> Any:
    if args.get("action") == "save":
        p = rules.save(args.get("text") or "", by_agent=True)
        return {"saved": str(p)}
    return {"set_up": rules.is_set_up(), "rules": rules.full_text()}


def _promote(args: dict, **_: Any) -> dict:
    if not rules.settings()["allow_chat_promote"]:
        return {"error": "Only the user can promote ideas. Tell them it's ready and that they can promote it "
                         "on the Ideas page. Don't try to promote it another way."}
    i = kanban.promote(args["id"], author=f"{profile_name()} (user request)")
    return {"promoted": i["id"], "root_task": i["root_task"]}


ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Imperative, <= 80 chars."},
        "assignee": {"type": "string", "description": "Profile (or lane) from ideas_roster whose purview this is."},
        "spec": {"type": "string", "description": "What a fresh worker with no memory needs: goal, approach, scope."},
        "done_when": {"type": "string", "description": "Observable completion condition."},
        "verify": {"type": "string", "description": "Shell command that exits 0 when done. Required when repo is set."},
        "repo": {"type": "string", "description": "Absolute path to the git repo, if the item changes code."},
        "depends": {"type": "array", "items": {"type": "integer"}, "description": "1-based numbers of items that must finish first."},
    },
    "required": ["title", "assignee", "done_when"],
}

ID = {"id": {"type": "string", "description": "Idea id (or a unique fragment of it)."}}

TOOLS: dict[str, tuple[Callable, str, dict, list[str]]] = {
    "ideas_capture": (_capture,
        "Save a raw idea to the user's shared idea backlog, verbatim, instantly. Use whenever the user floats "
        "an idea, a 'someday', a 'we should', something they're thinking about doing or want to bounce off you, "
        "or asks you to jot something down. No keyword is needed. If unsure whether it's an idea worth keeping, "
        "ask 'Want me to add this to your ideas backlog?' Capture first, then discuss it as asked.",
        {"text": {"type": "string", "description": "The user's words, verbatim."},
         "tags": {"type": "array", "items": {"type": "string"}}}, ["text"]),
    "ideas_list": (_list, "List ideas in the backlog, optionally by stage.",
        {"stage": {"type": "string", "enum": list(store.STAGES)}}, []),
    "ideas_get": (_get, "Read one idea with its notes, plan items and live kanban status.", ID, ["id"]),
    "ideas_update": (_update,
        "Set an idea's title, summary, stage, size, lead or tags. Moving to 'shaped' only works when ideas_check passes. "
        "Parking a promoted idea stops its kanban tasks, so only do that when the user asks.",
        {**ID, "title": {"type": "string"}, "summary": {"type": "string", "description": "<= 140 chars: what and why."},
         "stage": {"type": "string", "enum": ["spark", "exploring", "shaped", "parked"]},
         "size": {"type": "string", "enum": ["quick", "project"]},
         "lead": {"type": "string", "description": "Profile owning the overall outcome of a project idea."},
         "user_asked": {"type": "boolean", "description": "True only if the user asked for this idea to be shaped now."},
         "tags": {"type": "array", "items": {"type": "string"}}}, ["id"]),
    "ideas_note": (_note,
        "Add a note to an idea. kind=context: what a worker needs to know (copied into kanban tasks; if the idea is already "
        "promoted, sent to its unfinished tasks as a comment, so use it for the user's late changes). "
        "kind=question: something only the user can answer (blocks promotion until resolved). "
        "To record the user's answer, pass resolve_question=<question note id> with the answer as text.",
        {**ID, "text": {"type": "string"}, "kind": {"type": "string", "enum": ["note", "context", "question"]},
         "resolve_question": {"type": "integer"}}, ["id"]),
    "ideas_plan": (_plan,
        "Set the idea's plan, replacing any previous one (a shaped idea goes back to exploring). size=quick: exactly one item. size=project: 2-8 items, "
        "each owned by the profile whose purview it is, with dependencies; give a lead profile for the whole outcome. "
        "Returns any readiness problems.",
        {**ID, "size": {"type": "string", "enum": ["quick", "project"]},
         "lead": {"type": "string"}, "items": {"type": "array", "items": ITEM_SCHEMA}}, ["id", "size", "items"]),
    "ideas_check": (_check, "Is this idea ready to promote? Returns the problems to fix.", ID, ["id"]),
    "ideas_roster": (_roster,
        "Profiles (with descriptions) and external lanes that can own work items, plus backlog settings. "
        "Route each item by matching it to a profile's description.", {}, []),
    "ideas_rules": (_rules,
        "Read the backlog workflow rules (defaults + the user's overrides). Read before grooming or planning. "
        "action=save writes the user's RULES.md (onboarding only, with the user's agreement).",
        {"action": {"type": "string", "enum": ["read", "save"]}, "text": {"type": "string"}}, []),
    "ideas_promote": (_promote,
        "Promote a shaped idea onto the kanban. Only when the user explicitly says to in this conversation, "
        "and only if their rules allow chat promotion.", ID, ["id"]),
}


def _as_tool(handler: Callable, required: list[str]) -> Callable:
    """Hermes accepts only text from a tool, and passes errors to the agent as ``{"error": ...}``."""
    def run(args: dict, **_: Any) -> str:
        args = args or {}
        try:
            missing = [k for k in required if args.get(k) in (None, "")]
            if missing:
                raise ValueError(f"missing: {', '.join(missing)}")
            out = handler(args)
        except (ValueError, TypeError, store.NotFound, RuntimeError) as e:
            out = {"error": str(e)}
        return json.dumps(out, ensure_ascii=False)
    run.__name__ = handler.__name__.lstrip("_")
    return run


def register(ctx) -> None:
    global _ctx
    _ctx = ctx
    for name, (handler, description, props, required) in TOOLS.items():
        params: dict = {"type": "object", "properties": props}
        if required:
            params["required"] = required
        ctx.register_tool(name=name, toolset="ideas", handler=_as_tool(handler, required), description=description,
                          schema={"name": name, "description": description, "parameters": params}, emoji="💡")
