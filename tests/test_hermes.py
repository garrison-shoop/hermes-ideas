"""End-to-end check inside a real Hermes: its plugin loader, tool dispatcher, kanban and web API.

Run it with Hermes's own Python, from the Hermes source folder; it uses a throwaway HERMES_HOME:
    cd <hermes-agent folder> && <its python> /path/to/hermes-ideas/tests/test_hermes.py
Skipped when Hermes isn't importable."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, os.getcwd())
try:
    import hermes_cli  # noqa: F401
    HAVE = True
except ImportError:
    HAVE = False


def hermes(*a):
    exe = os.environ.get("HERMES_IDEAS_HERMES_BIN") or shutil.which("hermes")
    cmd = [exe] if exe else [sys.executable, "-c", "import sys; from hermes_cli.main import main; sys.exit(main())"]
    return subprocess.run([*cmd, *a], capture_output=True, text=True)


@unittest.skipUnless(HAVE, "needs a Hermes install")
class RealHermesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["HERMES_HOME"] = cls.tmp.name
        shutil.copytree(REPO, Path(cls.tmp.name) / "plugins" / "hermes-ideas", ignore=shutil.ignore_patterns(".git", "__pycache__"))
        r = hermes("plugins", "enable", "hermes-ideas")
        assert r.returncode == 0, r.stdout + r.stderr
        r = hermes("profile", "create", "home")
        assert r.returncode == 0, r.stdout + r.stderr
        from hermes_cli.plugins import discover_plugins
        discover_plugins()
        from tools.registry import registry
        cls.registry = registry

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def call(self, name, **args):
        out = json.loads(self.registry.dispatch(name, args))
        self.assertNotIn("error", out, name)
        return out

    def web(self):
        import importlib.util
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        if "ideas_api" not in sys.modules:
            spec = importlib.util.spec_from_file_location("ideas_api", REPO / "dashboard" / "plugin_api.py")
            sys.modules["ideas_api"] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(sys.modules["ideas_api"])
        api = sys.modules["ideas_api"]
        app = FastAPI()
        app.include_router(api.router)
        return TestClient(app), api.kanban

    PLAN = {"title": "Add alert", "assignee": "home", "done_when": "it pages"}

    def shaped(self):
        i = self.call("ideas_capture", text="garage door alert")["captured"]
        self.call("ideas_update", id=i, summary="Know when it's left open")
        self.call("ideas_note", id=i, text="The sensor is in the hall", kind="context")
        self.assertEqual(self.call("ideas_plan", id=i, size="quick", items=[self.PLAN])["problems"], [])
        self.call("ideas_update", id=i, stage="shaped")
        return i

    def show(self, task):
        return json.loads(hermes("kanban", "show", task, "--json").stdout)["task"]

    def test_tools_then_late_note_then_blocked(self):
        for name in ("ideas_list", "ideas_rules", "ideas_roster"):
            self.call(name)
        i = self.shaped()
        self.call("ideas_get", id=i)
        self.call("ideas_check", id=i)
        self.assertIn("Only the user", json.loads(self.registry.dispatch("ideas_promote", {"id": i}))["error"])
        web, kanban = self.web()
        rev = web.get("/state").json()["ideas"][0]["plan_rev"]
        self.assertEqual(web.post(f"/ideas/{i}/promote", json={"plan_rev": rev - 1}).status_code, 409)
        task = web.post(f"/ideas/{i}/promote", json={"plan_rev": rev}).json()["root_task"]
        self.assertEqual(web.post(f"/ideas/{i}/note", json={"text": "-- use the loud tone"}).json()["delivered"], 1)
        stale = {"fields": {"title": "x"}, "expect": {"title": "stale"}}
        self.assertEqual(web.post(f"/ideas/{i}/update", json=stale).status_code, 409)
        self.assertEqual(hermes("kanban", "block", task, "need the pager number").returncode, 0)
        kanban._invalidate("status")
        got = web.get("/state").json()["ideas"][0]["attention"][0]
        self.assertEqual((got["status"], got["note"]), ("blocked", "need the pager number"))
        worker = hermes("kanban", "context", task).stdout
        self.assertIn("The sensor is in the hall", worker)
        self.assertIn("use the loud tone", worker)

    def test_park_replan_promote_finish(self):
        web, kanban = self.web()
        i = self.shaped()
        first = web.post(f"/ideas/{i}/promote", json={}).json()["root_task"]
        self.assertEqual(web.post(f"/ideas/{i}/update", json={"fields": {"stage": "parked"}}).status_code, 200)
        self.assertEqual(self.show(first)["status"], "archived")
        self.call("ideas_plan", id=i, size="quick", items=[{**self.PLAN, "title": "Something else"}])
        self.call("ideas_update", id=i, stage="shaped")
        second = web.post(f"/ideas/{i}/promote", json={}).json()["root_task"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.show(second)["title"], "Something else")
        self.assertEqual(hermes("kanban", "complete", second, "--result", "Alert works").returncode, 0)
        kanban._invalidate("status")
        idea = web.get("/state").json()["ideas"][0]
        self.assertEqual((idea["stage"], idea["root_result"]), ("done", "Alert works"))


if __name__ == "__main__":
    unittest.main()
