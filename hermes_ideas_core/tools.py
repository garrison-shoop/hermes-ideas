"""Agent tools (toolset ``ideas``)."""
from __future__ import annotations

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


def _capture(args: dict, **_: Any) -> dict:
    i = store.capture(args["text"], author=profile_name(), tags=args.get("tags") or [], source_profile=profile_name())
    return {"captured": i["id"], "title": i["title"]}


def _list(args: dict, **_: Any) -> dict:
    kanban.sync()
    return {"ideas": [_brief(i) for i in store.list_ideas(args.get("stage"))]}


def _get(args: dict, **_: Any) -> dict:
    i = store.get(args["id"])
    st = kanban.task_statuses([it["task_id"] for it in i["items"]] + [i["root_task"]])
    for it in i["items"]:
        t = st.get(it["task_id"])
        it["task_status"] = t["status"] if t else ""
    i["root_status"] = (st.get(i["root_task"]) or {}).get("status", "")
    return i


def _update(args: dict, **_: Any) -> dict:
    fields = {k: v for k, v in args.items() if k != "id"}
    return _brief(store.update(args["id"], fields, author=profile_name()))


def _note(args: dict, **_: Any) -> dict:
    if args.get("resolve_question"):
        i = store.resolve_question(args["id"], int(args["resolve_question"]), args.get("text", ""), author=profile_name())
    else:
        i = store.add_note(args["id"], args["text"], author=profile_name(), kind=args.get("kind", "note"))
    return {"ok": True, "id": i["id"], "notes": len(i["notes"])}


def _plan(args: dict, **_: Any) -> dict:
    i = store.set_plan(args["id"], args["size"], args["items"], lead=args.get("lead"), author=profile_name())
    return {"ok": True, "id": i["id"], "items": len(i["items"]), "problems": kanban.full_check(i)}


def _check(args: dict, **_: Any) -> dict:
    problems = kanban.full_check(store.get(args["id"]))
    return {"ready": not problems, "problems": problems}


def _roster(args: dict, **_: Any) -> dict:
    return {"assignees": kanban.roster(), "settings": rules.settings()}


def _rules(args: dict, **_: Any) -> Any:
    if args.get("action") == "save":
        p = rules.save(args.get("text", ""))
        return {"saved": str(p)}
    return {"set_up": rules.is_set_up(), "rules": rules.full_text()}


def _promote(args: dict, **_: Any) -> dict:
    if not rules.settings()["allow_chat_promote"]:
        return {"error": "Chat promotion is off. Ask the user to promote from the Ideas tab or with "
                         "`hermes ideas promote <id>`."}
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
        "Set an idea's title, summary, stage, size, lead or tags. Moving to 'shaped' only works when ideas_check passes.",
        {**ID, "title": {"type": "string"}, "summary": {"type": "string", "description": "<= 140 chars: what and why."},
         "stage": {"type": "string", "enum": ["spark", "exploring", "shaped", "parked"]},
         "size": {"type": "string", "enum": ["quick", "project"]},
         "lead": {"type": "string", "description": "Profile owning the overall outcome of a project idea."},
         "tags": {"type": "array", "items": {"type": "string"}}}, ["id"]),
    "ideas_note": (_note,
        "Add a note to an idea. kind=context: what you know that a worker needs (copied into kanban tasks). "
        "kind=question: something only the user can answer (blocks promotion until resolved). "
        "To record the user's answer, pass resolve_question=<question note id> with the answer as text.",
        {**ID, "text": {"type": "string"}, "kind": {"type": "string", "enum": ["note", "context", "question"]},
         "resolve_question": {"type": "integer"}}, ["id"]),
    "ideas_plan": (_plan,
        "Set the idea's plan, replacing any previous one. size=quick: exactly one item. size=project: 2-8 items, "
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


def register(ctx) -> None:
    global _ctx
    _ctx = ctx
    for name, (handler, description, props, required) in TOOLS.items():
        params: dict = {"type": "object", "properties": props}
        if required:
            params["required"] = required
        ctx.register_tool(name=name, toolset="ideas", handler=handler, description=description,
                          schema={"name": name, "description": description, "parameters": params}, emoji="💡")
