import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class CoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HERMES_IDEAS_HOME"] = self.tmp.name
        from hermes_ideas_core import store
        store._local.__dict__.clear()
        self.store = store

    def tearDown(self):
        self.store._local.__dict__.clear()
        self.tmp.cleanup()

    def _shapeable(self, size="quick"):
        s = self.store
        i = s.capture("presence lighting that pages me if the door is open at night", author="general")
        s.update(i["id"], {"summary": "Lights follow presence; alert on open door at night"})
        if size == "quick":
            s.set_plan(i["id"], "quick", [{"title": "Add automation", "assignee": "home", "done_when": "lights follow presence"}])
        else:
            s.set_plan(i["id"], "project", [
                {"title": "Presence automation", "assignee": "home", "done_when": "works"},
                {"title": "Night door alert", "assignee": "alerting", "done_when": "pages", "depends": [1]},
            ], lead="general")
        return s.get(i["id"])

    def test_capture_and_resolve(self):
        i = self.store.capture("first idea\nwith more detail", author="general", source_profile="general")
        self.assertEqual(i["stage"], "spark")
        self.assertEqual(i["title"], "first idea")
        self.assertEqual(self.store.resolve_id(i["id"][-10:]), i["id"])
        j = self.store.capture("first idea")
        self.assertNotEqual(i["id"], j["id"])

    def test_quick_ready(self):
        from hermes_ideas_core.gate import check
        i = self._shapeable("quick")
        self.assertEqual(check(i, assignees={"home", "alerting", "general"}), [])
        self.assertIn("item 1: assignee 'home' is not a known profile or lane", check(i, assignees={"general"}))

    def test_project_rules(self):
        from hermes_ideas_core.gate import check
        i = self._shapeable("project")
        self.assertEqual(check(i, assignees={"home", "alerting", "general"}), [])
        self.store.set_plan(i["id"], "project", [
            {"title": "a", "assignee": "home", "done_when": "x", "depends": [2]},
            {"title": "b", "assignee": "home", "done_when": "x", "depends": [1], "repo": "/r"},
        ], lead="general")
        probs = check(self.store.get(i["id"]))
        self.assertIn("item dependencies form a cycle", probs)
        self.assertIn("item 2: touches a repo, so it needs a verify command", probs)

    def test_open_question_blocks_and_resolves(self):
        from hermes_ideas_core.gate import check
        i = self._shapeable()
        i = self.store.add_note(i["id"], "Which rooms?", author="general", kind="question")
        q = [n for n in i["notes"] if n["kind"] == "question"][0]
        self.assertIn("1 open question(s) need answers", check(i))
        i = self.store.resolve_question(i["id"], q["id"], "living room and hall")
        self.assertEqual(check(i), [])
        self.assertTrue(any(n["kind"] == "answer" for n in i["notes"]))

    def test_shaped_requires_check(self):
        i = self.store.capture("vague")
        with self.assertRaises(ValueError):
            self.store.update(i["id"], {"stage": "shaped"})
        with self.assertRaises(ValueError):
            self.store.update(i["id"], {"stage": "promoted"})
        i = self._shapeable()
        self.assertEqual(self.store.update(i["id"], {"stage": "shaped"})["stage"], "shaped")

    def test_promoted_plan_frozen(self):
        i = self._shapeable()
        self.store.mark_promoted(i["id"], "t_root", {1: "t_1"}, author="user")
        with self.assertRaises(ValueError):
            self.store.set_plan(i["id"], "quick", [{"title": "x", "assignee": "home", "done_when": "y"}])
        self.assertEqual(self.store.get(i["id"])["items"][0]["task_id"], "t_1")

    def test_rules_settings(self):
        from hermes_ideas_core import rules
        self.assertFalse(rules.is_set_up())
        self.assertIn("NOT SET UP", rules.full_text())
        rules.save("```yaml\ngroomer: general\nlanes: [claude]\nallow_chat_promote: true\n```\nBe nice.")
        s = rules.settings()
        self.assertEqual(s["groomer"], "general")
        self.assertEqual(s["lanes"], ["claude"])
        self.assertTrue(s["allow_chat_promote"])


class HermesRootTest(unittest.TestCase):
    def test_root_from_profile_home(self):
        from hermes_ideas_core import store
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "hh"; prof = root / "profiles" / "home"
            prof.mkdir(parents=True); (root / "config.yaml").write_text("")
            old = os.environ.get("HERMES_HOME")
            try:
                os.environ["HERMES_HOME"] = str(prof)
                self.assertEqual(store.hermes_root(), root)
                os.environ["HERMES_HOME"] = str(root)
                self.assertEqual(store.hermes_root(), root)
                (root / "config.yaml").unlink()  # not a real Hermes home: don't climb out
                os.environ["HERMES_HOME"] = str(prof)
                self.assertEqual(store.hermes_root(), prof)
            finally:
                if old is None: os.environ.pop("HERMES_HOME", None)
                else: os.environ["HERMES_HOME"] = old


if __name__ == "__main__":
    unittest.main()
