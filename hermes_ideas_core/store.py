"""SQLite store for ideas, notes and work items. Shared across every Hermes profile."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterable, Optional

PLUGIN_NAME = "hermes-ideas"
STAGES = ("spark", "exploring", "shaped", "promoted", "done", "parked")
SIZES = ("", "quick", "project")
NOTE_KINDS = ("note", "context", "question", "answer")
ITEM_FIELDS = ("title", "assignee", "spec", "done_when", "verify", "repo", "depends")
EDITABLE = ("title", "summary", "stage", "size", "lead", "tags")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ideas (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'spark', size TEXT NOT NULL DEFAULT '', lead TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '[]', source_profile TEXT NOT NULL DEFAULT '', raw TEXT NOT NULL,
  root_task TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, idea_id TEXT NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
  author TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'note', body TEXT NOT NULL,
  resolved INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, idea_id TEXT NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
  ord INTEGER NOT NULL, title TEXT NOT NULL, assignee TEXT NOT NULL DEFAULT '',
  spec TEXT NOT NULL DEFAULT '', done_when TEXT NOT NULL DEFAULT '', verify TEXT NOT NULL DEFAULT '',
  repo TEXT NOT NULL DEFAULT '', depends TEXT NOT NULL DEFAULT '[]', task_id TEXT NOT NULL DEFAULT '',
  UNIQUE (idea_id, ord)
);
CREATE INDEX IF NOT EXISTS idx_ideas_stage ON ideas(stage);
CREATE INDEX IF NOT EXISTS idx_notes_idea ON notes(idea_id);
CREATE INDEX IF NOT EXISTS idx_items_idea ON items(idea_id);
"""


# ---------- location ----------

_ROOT_MARKERS = ("config.yaml", ".env", "state.db")


def hermes_root() -> Path:
    """The Hermes root, worked out from ``HERMES_HOME`` without importing Hermes.

    A profile runs with ``HERMES_HOME=<root>/profiles/<name>``; the root is two levels up,
    when that directory really is a Hermes home (it holds config.yaml, .env or state.db)."""
    env = os.environ.get("HERMES_HOME", "").strip()
    home = Path(env).expanduser() if env else Path.home() / ".hermes"
    if home.parent.name == "profiles":
        root = home.parent.parent
        if root.name == ".hermes" or any((root / m).exists() for m in _ROOT_MARKERS):
            return root
    return home


def data_dir() -> Path:
    """``<hermes root>/plugin-data/hermes-ideas``: the root, not the active profile, so every
    profile reads and writes the same backlog (like the shared kanban.db)."""
    override = os.environ.get("HERMES_IDEAS_HOME")
    if override:
        p = Path(override)
    else:
        p = hermes_root() / "plugin-data" / PLUGIN_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


_local = threading.local()

# Columns added after 0.3: (table, column, definition). Applied to existing databases on open.
_ADDED = (
    ("ideas", "plan_rev", "INTEGER NOT NULL DEFAULT 0"),   # goes up whenever the plan stops matching its tasks
    ("ideas", "root_status", "TEXT NOT NULL DEFAULT ''"),  # last known kanban state, so reads need no CLI call
    ("ideas", "root_note", "TEXT NOT NULL DEFAULT ''"),
    ("ideas", "root_result", "TEXT NOT NULL DEFAULT ''"),
    ("items", "task_status", "TEXT NOT NULL DEFAULT ''"),
    ("items", "task_note", "TEXT NOT NULL DEFAULT ''"),
)


def _migrate(c: sqlite3.Connection) -> None:
    def missing() -> list:
        have = {t: {r["name"] for r in c.execute(f"PRAGMA table_info({t})")} for t in ("ideas", "items")}
        return [a for a in _ADDED if a[1] not in have[a[0]]]

    if not missing():
        return
    c.execute("BEGIN IMMEDIATE")  # another profile may be opening the same database right now
    try:
        for table, col, ddl in missing():
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


def _conn() -> sqlite3.Connection:
    path = data_dir() / "ideas.db"
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "path", None) != path:
        c = sqlite3.connect(path, timeout=10, check_same_thread=False, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.executescript(_SCHEMA)
        _migrate(c)
        _local.conn, _local.path = c, path
    return c


@contextmanager
def tx():
    c = _conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


# ---------- helpers ----------

def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return "-".join(s.split("-")[:6]) or "idea"


def _title_from(text: str) -> str:
    first = text.strip().splitlines()[0].strip()
    return first if len(first) <= 80 else first[:77].rsplit(" ", 1)[0] + "…"


def _row_to_idea(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["tags"] = json.loads(d.get("tags") or "[]")
    return d


def _item(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["depends"] = json.loads(d.get("depends") or "[]")
    return d


class NotFound(KeyError):
    def __str__(self) -> str:  # KeyError would show the message in quotes
        return str(self.args[0]) if self.args else ""


class Conflict(ValueError):
    """The idea changed since the caller last read it."""


def resolve_id(idea_id: str) -> str:
    c = _conn()
    idea_id = str(idea_id or "").strip()
    if not idea_id:
        raise NotFound("no idea id given")
    if c.execute("SELECT 1 FROM ideas WHERE id = ?", (idea_id,)).fetchone():
        return idea_id
    rows = c.execute("SELECT id FROM ideas WHERE instr(id, ?) > 0", (idea_id,)).fetchall()
    if len(rows) == 1:
        return rows[0]["id"]
    raise NotFound(f"no single idea matches {idea_id!r}" + (f" ({len(rows)} match)" if rows else ""))


# ---------- ideas ----------

def capture(text: str, *, author: str = "user", tags: Iterable[str] = (), source_profile: str = "") -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty idea")
    title = _title_from(text)
    base = f"{dt.date.today():%y%m%d}-{_slug(title)}"
    now = time.time()
    with tx() as c:
        idea_id, n = base, 2
        while c.execute("SELECT 1 FROM ideas WHERE id = ?", (idea_id,)).fetchone():
            idea_id, n = f"{base}-{n}", n + 1
        c.execute(
            "INSERT INTO ideas (id, title, raw, tags, source_profile, created, updated) VALUES (?,?,?,?,?,?,?)",
            (idea_id, title, text, json.dumps([t.strip() for t in tags if t.strip()]), source_profile, now, now),
        )
        c.execute("INSERT INTO notes (idea_id, author, kind, body, created) VALUES (?,?,?,?,?)",
                  (idea_id, author, "note", f"Captured by {author}" + (f" in {source_profile}" if source_profile else ""), now))
    return get(idea_id)


def list_ideas(stage: Optional[str] = None) -> list[dict]:
    c = _conn()
    q, args = "SELECT * FROM ideas", ()
    if stage:
        q, args = q + " WHERE stage = ?", (stage,)
    return [_row_to_idea(r) for r in c.execute(q + " ORDER BY updated DESC", args)]


def get(idea_id: str, *, full: bool = True) -> dict:
    idea_id = resolve_id(idea_id)
    c = _conn()
    idea = _row_to_idea(c.execute("SELECT * FROM ideas WHERE id = ?", (idea_id,)).fetchone())
    if full:
        idea["notes"] = [dict(r) for r in c.execute("SELECT * FROM notes WHERE idea_id = ? ORDER BY id", (idea_id,))]
        idea["items"] = [_item(r) for r in c.execute("SELECT * FROM items WHERE idea_id = ? ORDER BY ord", (idea_id,))]
    return idea


def _clean_tags(v) -> list[str]:
    return [t.strip() for t in (v if isinstance(v, list) else str(v or "").split(",")) if str(t).strip()]


def update(idea_id: str, fields: dict, *, author: str = "user", expect: Optional[dict] = None,
           checker: Optional[Callable[[dict], list]] = None) -> dict:
    """Set fields. ``expect`` holds the values the caller last saw: if one has changed since,
    nothing is written (Conflict). ``checker`` is the readiness check for moving to shaped."""
    idea_id = resolve_id(idea_id)
    new: dict = {}
    for k, v in fields.items():
        if k not in EDITABLE:
            raise ValueError(f"cannot set {k!r}; editable: {', '.join(EDITABLE)}")
        if k == "tags":
            v = _clean_tags(v)
        else:
            v = str(v if v is not None else "").strip()
        if k == "title" and not v:
            raise ValueError("title can't be empty")
        if k == "stage":
            if v not in STAGES:
                raise ValueError(f"stage must be one of {STAGES}")
            if v == "promoted":
                raise ValueError("use promote to move an idea to promoted")
        if k == "size" and v not in SIZES:
            raise ValueError(f"size must be one of {SIZES[1:]}")
        new[k] = v
    if not new:
        return get(idea_id)
    if new.get("stage") == "shaped":
        if checker is None:
            from .gate import check as checker
        problems = checker({**get(idea_id), **new})
        if problems:
            raise ValueError("not ready to be shaped: " + "; ".join(problems))
    with tx() as c:
        cur = _row_to_idea(c.execute("SELECT * FROM ideas WHERE id = ?", (idea_id,)).fetchone())
        for k, seen in (expect or {}).items():
            if k in EDITABLE and cur[k] != (_clean_tags(seen) if k == "tags" else seen):
                raise Conflict(f"{k} was changed by someone else while you were editing")
        if cur["stage"] in ("promoted", "done"):
            locked = [k for k in ("stage", "size", "lead") if k in new and new[k] != cur[k]]
            if locked:
                raise ValueError(f"idea is {cur['stage']}; its {' and '.join(locked)} can't be changed. Park it first.")
        vals = [json.dumps(v) if k == "tags" else v for k, v in new.items()]
        c.execute(f"UPDATE ideas SET {', '.join(k + ' = ?' for k in new)}, updated = ? WHERE id = ?",
                  (*vals, time.time(), idea_id))
    return get(idea_id)


def add_note(idea_id: str, body: str, *, author: str = "user", kind: str = "note") -> dict:
    idea_id = resolve_id(idea_id)
    if kind not in NOTE_KINDS:
        raise ValueError(f"kind must be one of {NOTE_KINDS}")
    if not (body or "").strip():
        raise ValueError("empty note")
    now = time.time()
    with tx() as c:
        c.execute("INSERT INTO notes (idea_id, author, kind, body, created) VALUES (?,?,?,?,?)",
                  (idea_id, author, kind, body.strip(), now))
        c.execute("UPDATE ideas SET updated = ? WHERE id = ?", (now, idea_id))
    return get(idea_id)


def resolve_question(idea_id: str, note_id: int, answer: str = "", *, author: str = "user") -> dict:
    idea_id = resolve_id(idea_id)
    with tx() as c:
        row = c.execute("SELECT kind FROM notes WHERE id = ? AND idea_id = ?", (note_id, idea_id)).fetchone()
        if not row or row["kind"] != "question":
            raise ValueError(f"note {note_id} is not a question on {idea_id}")
        c.execute("UPDATE notes SET resolved = 1 WHERE id = ?", (note_id,))
        if answer.strip():
            c.execute("INSERT INTO notes (idea_id, author, kind, body, created) VALUES (?,?,?,?,?)",
                      (idea_id, author, "answer", f"Re #{note_id}: {answer.strip()}", time.time()))
        c.execute("UPDATE ideas SET updated = ? WHERE id = ?", (time.time(), idea_id))
    return get(idea_id)


def set_plan(idea_id: str, size: str, items: list[dict], *, lead: Optional[str] = None, author: str = "user") -> dict:
    """Replace the idea's work items. ``depends`` holds 1-based item numbers."""
    idea_id = resolve_id(idea_id)
    if size not in ("quick", "project"):
        raise ValueError("size must be quick or project")
    clean = []
    for n, it in enumerate(items, 1):
        unknown = set(it) - set(ITEM_FIELDS)
        if unknown:
            raise ValueError(f"item {n}: unknown fields {sorted(unknown)}")
        if not str(it.get("title", "")).strip():
            raise ValueError(f"item {n}: title is required")
        deps = it.get("depends") or []
        if isinstance(deps, list):
            deps = [int(d) if isinstance(d, str) and d.strip().isdigit() else d for d in deps]
        if not isinstance(deps, list) or not all(isinstance(d, int) and not isinstance(d, bool) for d in deps):
            raise ValueError(f"item {n}: depends must be a list of item numbers")
        clean.append({k: (deps if k == "depends" else str(it.get(k, "") or "").strip()) for k in ITEM_FIELDS})
    now = time.time()
    with tx() as c:
        stage = c.execute("SELECT stage FROM ideas WHERE id = ?", (idea_id,)).fetchone()["stage"]
        if stage in ("promoted", "done"):
            raise ValueError(f"idea is {stage}; its plan is frozen. Park it first to re-plan.")
        c.execute("DELETE FROM items WHERE idea_id = ?", (idea_id,))
        for n, it in enumerate(clean, 1):
            c.execute(
                "INSERT INTO items (idea_id, ord, title, assignee, spec, done_when, verify, repo, depends) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (idea_id, n, it["title"], it["assignee"], it["spec"], it["done_when"], it["verify"], it["repo"],
                 json.dumps(it["depends"])),
            )
        c.execute("UPDATE ideas SET size = ?, lead = COALESCE(?, lead), plan_rev = plan_rev + 1, updated = ?, "
                  # a new plan needs a fresh look before it can be promoted
                  "stage = CASE stage WHEN 'shaped' THEN 'exploring' ELSE stage END WHERE id = ?",
                  (size, lead, now, idea_id))
        c.execute("INSERT INTO notes (idea_id, author, kind, body, created) VALUES (?,?,?,?,?)",
                  (idea_id, author, "note", f"Plan set: {size}, {len(clean)} item(s)", now))
    return get(idea_id)


# ---------- kanban links ----------

def _note(c: sqlite3.Connection, idea_id: str, author: str, body: str, *, kind: str = "note") -> None:
    c.execute("INSERT INTO notes (idea_id, author, kind, body, created) VALUES (?,?,?,?,?)",
              (idea_id, author, kind, body, time.time()))


def record_task(idea_id: str, plan_rev: int, ord_: int, task_id: str) -> None:
    """Remember a task as soon as it exists, so a half-finished promotion can be cleaned up."""
    with tx() as c:
        c.execute("UPDATE items SET task_id = ? WHERE idea_id = ? AND ord = ? "
                  "AND (SELECT plan_rev FROM ideas WHERE id = ?) = ?", (task_id, idea_id, ord_, idea_id, plan_rev))


def mark_promoted(idea_id: str, root_task: str, item_tasks: dict[int, str], *, author: str,
                  plan_rev: Optional[int] = None) -> bool:
    """False if the idea was re-planned or moved while its tasks were being created."""
    with tx() as c:
        cur = c.execute("SELECT stage, plan_rev FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        if plan_rev is not None and (cur["stage"] != "shaped" or cur["plan_rev"] != plan_rev):
            return False
        for ord_, task in item_tasks.items():
            c.execute("UPDATE items SET task_id = ? WHERE idea_id = ? AND ord = ?", (task, idea_id, ord_))
        c.execute("UPDATE ideas SET stage = 'promoted', root_task = ?, updated = ? WHERE id = ?",
                  (root_task, time.time(), idea_id))
        _note(c, idea_id, author, f"Promoted to the kanban (root task {root_task}).")
    return True


def save_status(idea: dict, root: tuple[str, str, str], items: dict[int, tuple[str, str]]) -> None:
    """Store the last known kanban state, unless the idea was re-planned meanwhile."""
    with tx() as c:
        n = c.execute("UPDATE ideas SET root_status = ?, root_note = ?, root_result = ? WHERE id = ? AND plan_rev = ?",
                      (*root, idea["id"], idea["plan_rev"])).rowcount
        if n:
            for ord_, (status, note) in items.items():
                c.execute("UPDATE items SET task_status = ?, task_note = ? WHERE idea_id = ? AND ord = ?",
                          (status, note, idea["id"], ord_))


def mark_done(idea_id: str, summary: str = "") -> bool:
    with tx() as c:
        n = c.execute("UPDATE ideas SET stage = 'done', updated = ? WHERE id = ? AND stage = 'promoted'",
                      (time.time(), idea_id)).rowcount
        if n:  # another profile's sync may have got here first
            _note(c, idea_id, PLUGIN_NAME, "All work done." + (f"\n\n{summary[:2000]}" if summary else ""))
    return bool(n)


def unlink_tasks(idea_id: str, *, note: str, context: str = "", stage: Optional[str] = None,
                 author: str = PLUGIN_NAME) -> dict:
    """Detach an idea from its kanban tasks, so promoting it again creates new ones."""
    with tx() as c:
        c.execute("UPDATE items SET task_id = '', task_status = '', task_note = '' WHERE idea_id = ?", (idea_id,))
        c.execute("UPDATE ideas SET root_task = '', root_status = '', root_note = '', root_result = '', "
                  "plan_rev = plan_rev + 1, stage = COALESCE(?, stage), updated = ? WHERE id = ?",
                  (stage, time.time(), idea_id))
        _note(c, idea_id, author, note)
        if context:
            _note(c, idea_id, author, context, kind="context")
    return get(idea_id)
