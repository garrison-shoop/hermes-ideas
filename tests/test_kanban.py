"""Promotion, parking, status, tools, CLI and settings, against a stand-in `hermes` command."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from hermes_ideas_core import cli, kanban, rules, store, tools  # noqa: E402

QUICK = [{"title": "Add automation", "assignee": "home", "done_when": "works"}]
PROJECT = [
    {"title": "Presence", "assignee": "home", "done_when": "works"},
    {"title": "Alert", "assignee": "alerting", "done_when": "pages", "depends": [1]},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.state = Path(d) / "hermes.json"
        os.environ.update(HERMES_IDEAS_HOME=d, FAKE_HERMES_STATE=str(self.state),
                          HERMES_IDEAS_HERMES_BIN=str(HERE / "fake_hermes.py"))
        os.environ.pop("FAKE_HERMES_FAIL", None)
        store._local.__dict__.clear()
        kanban._cache.clear()
        self.tools = {}
        tools.register(type("Ctx", (), {"profile_name": "general",
                                        "register_tool": lambda _, **kw: self.tools.__setitem__(kw["name"], kw["handler"])})())

    def tearDown(self):
        store._local.__dict__.clear()
        self.tmp.cleanup()

    def db(self):
        return json.loads(self.state.read_text()) if self.state.exists() else {"tasks": {}, "calls": []}

    def task(self, tid, **changes):
        db = self.db()
        db["tasks"][tid].update(changes)
        self.state.write_text(json.dumps(db))
        kanban._invalidate("status")
        return db["tasks"][tid]

    def idea(self, items=QUICK, stage="shaped", text="an idea"):
        i = store.capture(text)
        kanban.update(i["id"], {"summary": "why"})
        kanban.set_plan(i["id"], "quick" if len(items) == 1 else "project", items, lead="general" if len(items) > 1 else None)
        return kanban.update(i["id"], {"stage": stage}) if stage else store.get(i["id"])

    def call(self, name, **args):
        out = self.tools[name](args)
        self.assertIsInstance(out, str)
        return json.loads(out)


class PromoteTest(Base):
    def test_project_graph(self):
        i = kanban.promote(self.idea(PROJECT)["id"])
        t = self.db()["tasks"]
        a, b = (x["task_id"] for x in i["items"])
        self.assertEqual(t[b]["parents"], [a])
        self.assertEqual(t[i["root_task"]]["parents"], [a, b])
        self.assertEqual(t[i["root_task"]]["assignee"], "general")

    def test_only_shaped_ideas(self):
        i = self.idea(stage=None)
        with self.assertRaisesRegex(ValueError, "shaped first"):
            kanban.promote(i["id"])
        self.assertEqual(self.db()["tasks"], {})

    def test_park_replan_promote_makes_new_work(self):
        i = kanban.promote(self.idea()["id"])
        old = i["root_task"]
        i = kanban.park(i["id"])
        self.assertEqual((i["stage"], i["root_task"], i["items"][0]["task_id"]), ("parked", "", ""))
        self.assertEqual(self.db()["tasks"][old]["status"], "archived")
        kanban.set_plan(i["id"], "quick", [{"title": "New work", "assignee": "alerting", "done_when": "x"}])
        kanban.update(i["id"], {"stage": "shaped"})
        i = kanban.promote(i["id"])
        new = self.db()["tasks"][i["root_task"]]
        self.assertNotEqual(i["root_task"], old)
        self.assertEqual((new["title"], new["assignee"]), ("New work", "alerting"))

    def test_park_stops_last_tasks_first(self):
        i = kanban.promote(self.idea(PROJECT)["id"])
        a, b = (x["task_id"] for x in i["items"])
        kanban.park(i["id"])
        self.assertEqual(self.db()["archive_order"], [i["root_task"], b, a])

    def test_park_keeps_finished_items(self):
        i = kanban.promote(self.idea(PROJECT)["id"])
        a = i["items"][0]["task_id"]
        self.task(a, status="done", completed_at=1)
        i = kanban.park(i["id"])
        self.assertEqual(self.db()["tasks"][a]["status"], "done")
        self.assertTrue(any(n["kind"] == "context" and "Presence" in n["body"] for n in i["notes"]))

    def test_park_fails_loudly_if_work_cannot_be_stopped(self):
        i = kanban.promote(self.idea()["id"])
        os.environ["FAKE_HERMES_FAIL"] = "archive"
        with self.assertRaises(RuntimeError):
            kanban.park(i["id"])
        self.assertEqual(store.get(i["id"])["stage"], "promoted")

    def test_partial_failure_retry_and_replan(self):
        i = self.idea(PROJECT)
        os.environ["FAKE_HERMES_FAIL"] = "create:2"
        with self.assertRaisesRegex(RuntimeError, "1 task"):
            kanban.promote(i["id"])
        os.environ.pop("FAKE_HERMES_FAIL")
        first = store.get(i["id"])["items"][0]["task_id"]
        self.assertTrue(first)
        done = kanban.promote(i["id"])  # same plan: carries on
        self.assertEqual(done["items"][0]["task_id"], first)
        self.assertEqual(len(self.db()["tasks"]), 3)

    def test_partial_failure_then_new_plan_stops_leftovers(self):
        i = self.idea(PROJECT)
        os.environ["FAKE_HERMES_FAIL"] = "create:2"
        with self.assertRaises(RuntimeError):
            kanban.promote(i["id"])
        os.environ.pop("FAKE_HERMES_FAIL")
        kanban.set_plan(i["id"], "quick", QUICK)
        self.assertEqual([t["status"] for t in self.db()["tasks"].values()], ["archived"])

    def test_stale_view_of_plan_refused(self):
        i = self.idea()
        kanban.set_plan(i["id"], "quick", QUICK)
        self.assertEqual(store.get(i["id"])["stage"], "exploring")  # a new plan needs a fresh look
        kanban.update(i["id"], {"stage": "shaped"})
        with self.assertRaises(store.Conflict):
            kanban.promote(i["id"], plan_rev=i["plan_rev"])

    def test_replanned_while_promoting(self):
        i = self.idea()
        real = kanban._create

        def create(*a, **kw):
            task = real(*a, **kw)
            store.set_plan(i["id"], "quick", QUICK)  # another profile, mid-promotion
            return task
        kanban._create = create
        try:
            with self.assertRaises(store.Conflict):
                kanban.promote(i["id"])
        finally:
            kanban._create = real
        self.assertEqual([t["status"] for t in self.db()["tasks"].values()], ["archived"])

    def test_unknown_owner_and_unreadable_profiles(self):
        i = self.idea()
        kanban._invalidate("roster")
        os.environ["FAKE_HERMES_FAIL"] = "assignees"
        rules.save("```yaml\nlanes: [claude]\n```")
        self.assertEqual(kanban.full_check(i), [])  # can't tell, so don't call "home" unknown...
        with self.assertRaisesRegex(RuntimeError, "profiles"):
            kanban.promote(i["id"])  # ...but don't create work on a guess either
        with self.assertRaisesRegex(ValueError, "not a known profile"):
            os.environ.pop("FAKE_HERMES_FAIL")
            kanban._invalidate("roster")
            self.idea([{**QUICK[0], "assignee": "nobody"}])


class StatusTest(Base):
    def test_done_once_with_result(self):
        i = kanban.promote(self.idea()["id"])
        self.task(i["root_task"], status="done", completed_at=1, result="All good")
        threads = [threading.Thread(target=kanban.sync) for _ in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        i = store.get(i["id"])
        self.assertEqual((i["stage"], i["root_result"]), ("done", "All good"))
        self.assertEqual(sum(n["body"].startswith("All work done") for n in i["notes"]), 1)
        self.assertFalse(store.mark_done(i["id"]))

    def test_archived_after_finishing_counts_as_done(self):
        i = kanban.promote(self.idea()["id"])
        self.task(i["root_task"], status="archived", completed_at=1)
        self.assertEqual(kanban.sync(), [i["id"]])

    def test_archived_unfinished_is_parked(self):
        i = kanban.promote(self.idea()["id"])
        self.task(i["root_task"], status="archived")
        kanban.sync()
        self.assertEqual(store.get(i["id"])["stage"], "parked")

    def test_blocked_and_review_need_attention(self):
        i = kanban.promote(self.idea(PROJECT)["id"])
        self.task(i["items"][0]["task_id"], status="blocked", why="need the sensor id")
        self.task(i["items"][1]["task_id"], status="review")
        kanban.sync()
        a = kanban.attention(store.get(i["id"]))
        self.assertEqual([(x["status"], x["note"]) for x in a], [("blocked", "need the sensor id"), ("review", "")])
        self.assertEqual(self.call("ideas_list")["ideas"][0]["needs_attention"], a)
        self.task(i["items"][0]["task_id"], status="running")
        self.task(i["items"][1]["task_id"], status="todo")
        kanban.sync()
        self.assertEqual(kanban.attention(store.get(i["id"])), [])

    def test_vanished_and_unclaimed(self):
        rules.save("```yaml\nlanes: claude\n```")
        i = kanban.promote(self.idea([{**QUICK[0], "assignee": "claude"}])["id"])
        kanban.sync()
        self.assertEqual(kanban.attention(store.get(i["id"]))[0]["status"], "unclaimed")
        self.state.write_text(json.dumps({"tasks": {}, "calls": []}))
        kanban._invalidate("status")
        kanban.sync()
        i = store.get(i["id"])
        self.assertEqual((i["stage"], kanban.attention(i)[0]["status"]), ("promoted", "missing"))

    def test_polling_is_cheap(self):
        i = self.idea()
        n = len(self.db()["calls"])
        for _ in range(5):
            kanban.sync()
        self.assertEqual(len(self.db()["calls"]), n)  # nothing in motion: no processes at all
        kanban.promote(i["id"])
        n = len(self.db()["calls"])
        threads = [threading.Thread(target=kanban.sync) for _ in range(6)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(len(self.db()["calls"]), n + 1)

    def test_cli_failure_is_reported_and_not_hammered(self):
        kanban.promote(self.idea()["id"])
        os.environ["FAKE_HERMES_FAIL"] = "list"
        n = len(self.db()["calls"])
        kanban.sync(); kanban.sync()
        self.assertIn("boom", kanban.last_sync_error)
        self.assertEqual(len(self.db()["calls"]), n + 1)
        self.assertIn("warning", self.call("ideas_list"))

    def test_late_notes_reach_unfinished_tasks(self):
        i = kanban.promote(self.idea(PROJECT)["id"])
        a, b = (x["task_id"] for x in i["items"])
        self.task(a, status="done", completed_at=1)
        kanban.sync()
        r = kanban.add_note(i["id"], "use the hall sensor", author="you")
        self.assertEqual(r["delivery"], {"delivered": 2, "failed": 0})
        t = self.db()["tasks"]
        self.assertEqual(t[a]["comments"], [])
        self.assertIn("use the hall sensor", t[b]["comments"][0])
        self.assertNotIn("sent_to_kanban_tasks", self.call("ideas_note", id=i["id"], text="fyi"))
        self.assertEqual(self.call("ideas_note", id=i["id"], text="x", kind="context")["sent_to_kanban_tasks"], 2)
        os.environ["FAKE_HERMES_FAIL"] = "comment"
        self.assertIn("warning", self.call("ideas_note", id=i["id"], text="y", kind="context"))


class ToolsTest(Base):
    def test_full_conversation(self):
        i = self.call("ideas_capture", text="garage alert")["captured"]
        self.call("ideas_update", id=i, summary="know when it's open", tags=["home"])
        r = self.call("ideas_plan", id=i, size="quick", items=json.dumps(QUICK))
        self.assertEqual(r["problems"], [])
        self.assertTrue(self.call("ideas_check", id=i)["ready"])
        self.assertEqual(self.call("ideas_update", id=i, stage="shaped")["stage"], "shaped")
        self.assertEqual(self.call("ideas_get", id=i)["stage"], "shaped")
        self.assertIn("rules", self.call("ideas_rules"))
        self.assertEqual(len(self.call("ideas_roster")["assignees"]), 3)

    def test_errors_are_readable(self):
        self.assertEqual(self.call("ideas_get"), {"error": "missing: id"})
        self.assertEqual(self.call("ideas_get", id="nope")["error"], "no single idea matches 'nope'")
        self.assertIn("empty note", self.call("ideas_note", id=self.idea()["id"])["error"])
        self.assertIn("error", self.call("ideas_get", id="%"))

    def test_agent_cannot_open_its_own_gate(self):
        i = self.idea()["id"]
        self.assertIn("Only the user", self.call("ideas_promote", id=i)["error"])
        for v in ("true", '"true"', "yes"):
            self.assertIn("can't turn on", self.call("ideas_rules", action="save", text=f"```yaml\nallow_chat_promote: {v}\n```")["error"])
        self.assertIn("Only the user", self.call("ideas_promote", id=i)["error"])
        rules.save("```yaml\nallow_chat_promote: true\n```")  # the user edits the file
        self.assertIn("saved", self.call("ideas_rules", action="save", text="```yaml\nallow_chat_promote: true\n```\nMore."))
        self.assertIn("promoted", self.call("ideas_promote", id=i))

    def test_max_review(self):
        rules.save("```yaml\nmax_review: 1\n```")
        self.idea()
        i = self.idea(stage=None)["id"]
        self.assertIn("limit is 1", self.call("ideas_update", id=i, stage="shaped")["error"])
        self.assertEqual(self.call("ideas_update", id=i, stage="shaped", user_asked=True)["stage"], "shaped")

    def test_default_lead(self):
        rules.save("```yaml\ndefault_lead: general\n```")
        i = store.capture("x")
        self.assertEqual(kanban.set_plan(i["id"], "project", PROJECT)["lead"], "general")


class SettingsTest(Base):
    def test_forgiving_values(self):
        for text, lanes in (("claude", ["claude"]), ("claude, codex", ["claude", "codex"]), ("[claude]", ["claude"]), ("", [])):
            self.assertEqual(rules.settings_from(f"```yaml\nlanes: {text}\n```")["lanes"], lanes)
        for text, want in (("false", False), ('"false"', False), ("no", False), ("true", True), ('"true"', True)):
            self.assertIs(rules.settings_from(f"```yaml\nallow_chat_promote: {text}\n```")["allow_chat_promote"], want)
        self.assertEqual(rules.settings_from("```yaml\nmax_review: lots\n```")["max_review"], 3)


class EditTest(Base):
    def test_overlapping_edits(self):
        i = self.idea()
        kanban.update(i["id"], {"summary": "agent's newer text", "tags": ["a"]})
        with self.assertRaises(store.Conflict):
            kanban.update(i["id"], {"summary": "mine"}, expect={"summary": "why"})
        self.assertEqual(store.get(i["id"])["summary"], "agent's newer text")
        self.assertEqual(kanban.update(i["id"], {"tags": "a, b"}, expect={"tags": "a"})["tags"], ["a", "b"])

    def test_summary_and_shaped_together(self):
        i = store.capture("x")
        kanban.set_plan(i["id"], "quick", QUICK)
        self.assertEqual(kanban.update(i["id"], {"summary": "s", "stage": "shaped"})["stage"], "shaped")

    def test_draft_plan_with_cycle_can_be_replaced_and_parked(self):
        i = store.capture("x")
        kanban.set_plan(i["id"], "project", [{**PROJECT[0], "depends": [2]}, PROJECT[1]], lead="general")
        kanban.set_plan(i["id"], "quick", QUICK)
        self.assertEqual(kanban.park(i["id"])["stage"], "parked")

    def test_database_from_0_3(self):
        c = sqlite3.connect(Path(self.tmp.name) / "ideas.db")
        c.executescript(store._SCHEMA)
        c.execute("INSERT INTO ideas (id,title,raw,stage,root_task,size,created,updated) VALUES ('old','t','t','done','t_9','quick',1,1)")
        c.execute("INSERT INTO items (idea_id,ord,title,task_id) VALUES ('old',1,'t','t_9')")
        c.commit(); c.close()
        kanban.sync()
        i = store.get("old")
        self.assertEqual((i["plan_rev"], i["root_status"], i["items"][0]["task_status"]), (0, "done", "done"))
        self.assertEqual(kanban._key(i, 1), "idea:old:1")


class CliTest(Base):
    def run_cli(self, *argv, tty=False, answer=""):
        out, err, stdin = io.StringIO(), io.StringIO(), sys.stdin
        fake = io.StringIO(answer + "\n"); fake.isatty = lambda: tty
        sys.stdin = fake
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(list(argv))
        finally:
            sys.stdin = stdin
        return code, out.getvalue() + err.getvalue()

    def test_promote_needs_a_person(self):
        i = self.idea()["id"]
        code, out = self.run_cli("promote", i)
        self.assertEqual(code, 1); self.assertIn("-it", out)
        self.assertEqual(self.run_cli("promote", i, tty=True, answer="n")[0], 1)
        self.assertEqual(store.get(i)["stage"], "shaped")
        self.assertEqual(self.run_cli("promote", i, tty=True, answer="y")[0], 0)

    def test_hermes_failure_is_one_line(self):
        i = self.idea()["id"]
        os.environ["FAKE_HERMES_FAIL"] = "create"
        code, out = self.run_cli("promote", i, tty=True, answer="y")
        self.assertEqual(code, 1); self.assertIn("boom", out); self.assertNotIn("Traceback", out)

    def test_other_commands(self):
        self.assertEqual(self.run_cli("add", "hello", "there")[0], 0)
        i = kanban.promote(self.idea()["id"])
        self.assertIn("sent to 1", self.run_cli("note", i["id"], "psst")[1])
        self.task(i["root_task"], status="blocked", why="stuck on x")
        self.assertIn("! blocked: Add automation (stuck on x)", self.run_cli("ls")[1])
        self.assertIn("Stopped 1", self.run_cli("park", i["id"])[1])
        for cmd in ("sync", "roster", "rules", "export"):
            self.assertEqual(self.run_cli(cmd)[0], 0, cmd)


if __name__ == "__main__":
    unittest.main()
