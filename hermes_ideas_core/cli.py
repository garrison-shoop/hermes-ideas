"""``hermes ideas ...`` CLI."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys

from . import kanban, rules, store


def setup(p: argparse.ArgumentParser) -> None:
    sub = p.add_subparsers(dest="ideas_cmd")
    a = sub.add_parser("add", help="Capture an idea"); a.add_argument("text", nargs="+"); a.add_argument("--tag", action="append", default=[])
    l = sub.add_parser("ls", help="List ideas"); l.add_argument("--stage", choices=store.STAGES); l.add_argument("--json", action="store_true")
    s = sub.add_parser("show", help="Show an idea"); s.add_argument("id"); s.add_argument("--json", action="store_true")
    n = sub.add_parser("note", help="Add a note"); n.add_argument("id"); n.add_argument("text", nargs="+")
    c = sub.add_parser("check", help="Readiness check"); c.add_argument("id")
    pr = sub.add_parser("promote", help="Create kanban tasks for a shaped idea"); pr.add_argument("id")
    pk = sub.add_parser("park", help="Park an idea"); pk.add_argument("id")
    sub.add_parser("sync", help="Pull kanban status back into ideas")
    sub.add_parser("roster", help="Profiles and lanes that can own work")
    r = sub.add_parser("rules", help="Print the effective rules"); r.add_argument("--path", action="store_true")
    e = sub.add_parser("export", help="Write a markdown snapshot of every idea"); e.add_argument("--dir")


def _fmt(i: dict) -> str:
    size = f" [{i['size']}]" if i["size"] else ""
    lead = f" @{i['lead']}" if i["lead"] else ""
    return f"{i['stage']:<9} {i['id']:<44} {i['title'][:60]}{size}{lead}"


def to_markdown(i: dict) -> str:
    ts = lambda t: dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
    out = [f"# {i['title']}", "", f"- **id:** {i['id']}", f"- **stage:** {i['stage']}", f"- **size:** {i['size'] or '-'}",
           f"- **lead:** {i['lead'] or '-'}", f"- **tags:** {', '.join(i['tags']) or '-'}", "", i["summary"] or "", "",
           "## Raw", "", i["raw"], ""]
    if i["items"]:
        out += ["## Plan", ""]
        for it in i["items"]:
            dep = f" (after {', '.join(map(str, it['depends']))})" if it["depends"] else ""
            out += [f"### {it['ord']}. {it['title']} @{it['assignee']}{dep}", "", it["spec"], "",
                    f"- Done when: {it['done_when']}"] + ([f"- Verify: `{it['verify']}`"] if it["verify"] else []) + \
                   ([f"- Repo: {it['repo']}"] if it["repo"] else []) + ([f"- Task: {it['task_id']}"] if it["task_id"] else []) + [""]
    out += ["## Notes", ""]
    for nt in i["notes"]:
        flag = " (open)" if nt["kind"] == "question" and not nt["resolved"] else ""
        out += [f"**{nt['author']} · {nt['kind']}{flag} · {ts(nt['created'])}**", "", nt["body"], ""]
    return "\n".join(out)


def handle(args: argparse.Namespace) -> int:
    cmd = getattr(args, "ideas_cmd", None)
    try:
        if cmd == "add":
            i = store.capture(" ".join(args.text), author="user", tags=args.tag, source_profile="cli")
            print(f"captured {i['id']}")
        elif cmd in (None, "ls"):
            kanban.sync()
            ideas = store.list_ideas(getattr(args, "stage", None))
            if getattr(args, "json", False):
                print(json.dumps(ideas, indent=2))
            else:
                for i in ideas:
                    print(_fmt(i))
                if not ideas:
                    print("No ideas yet. Capture one: hermes ideas add \"...\"")
        elif cmd == "show":
            i = store.get(args.id)
            print(json.dumps(i, indent=2) if args.json else to_markdown(i))
        elif cmd == "note":
            store.add_note(args.id, " ".join(args.text), author="user"); print("noted")
        elif cmd == "check":
            problems = kanban.full_check(store.get(args.id))
            if problems:
                print("NOT READY"); [print(f"  - {p}") for p in problems]; return 1
            print("READY")
        elif cmd == "promote":
            i = kanban.promote(args.id, author="user (cli)")
            print(f"promoted {i['id']}: root task {i['root_task']}")
            for it in i["items"]:
                print(f"  {it['ord']}. {it['title']} @{it['assignee']} -> {it['task_id']}")
        elif cmd == "park":
            store.update(args.id, {"stage": "parked"}); print("parked")
        elif cmd == "sync":
            ch = kanban.sync(); print(f"{len(ch)} idea(s) marked done")
        elif cmd == "roster":
            for r in kanban.roster():
                print(f"{r['name']:<16} {r['kind']:<8} {r['description'] or '(no description: routing will be poor)'}")
        elif cmd == "rules":
            print(rules.user_rules_path() if args.path else rules.full_text())
        elif cmd == "export":
            from pathlib import Path
            d = Path(args.dir) if args.dir else store.data_dir() / "export"
            d.mkdir(parents=True, exist_ok=True)
            ideas = store.list_ideas()
            for i in ideas:
                (d / f"{i['id']}.md").write_text(to_markdown(store.get(i["id"])))
            print(f"exported {len(ideas)} idea(s) to {d}")
        return 0
    except (ValueError, store.NotFound) as e:
        print(f"hermes ideas: {e}", file=sys.stderr)
        return 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="hermes ideas")
    setup(p)
    return handle(p.parse_args(argv))
