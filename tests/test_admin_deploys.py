"""The admin API's Deploy endpoints: what they show, when they refuse, and the request they leave for the server.
Temporary folders only. The last test runs the server's own scripts (deploy/) on what the API wrote."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import create_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.admin_api.deploys import Deploys
from campusyamu.api.auth import SupabaseAuth
from campusyamu.memory import MemoryStore

from tests.test_admin_users import SECRET, URL, admin_token
from tests.test_deploy_script import DEPLOY, ServerRepos

OLD, NEW = "a" * 40, "b" * 40
API = "/admin/v1/deploy"


def ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def pending(**more) -> dict:
    side = {"author": "t", "date": ago(hours=1), "title": "x"}
    return {"checked_at": ago(minutes=1), "branch": "uat/all", "error": None, "nightly_on": True,
            "server": {"commit": OLD, **side}, "newest": {"commit": NEW, **side}, "up_to_date": False,
            "commits": [{"commit": NEW, **side}], "commit_count": 1, "files_changed": 2,
            "by_hand": {"migrations": [], "settings": [], "systemd": []}, "refills_neo4j": False,
            "longer_build": False, **more}


class Api:
    """An admin API whose deploy files are in a temporary folder."""

    def start(self, state: Path, request: Path) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(audit.configure, None)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        self.request_file, self.state_dir = request, state
        self.client = TestClient(create_app(
            auth=AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=""), store=self.store,
            deploys=Deploys(state, request)))
        self.boss = admin_token("boss")

    def get(self) -> dict:
        r = self.client.get(API, headers=self.boss)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def post(self, path: str = "", **body):
        return self.client.post(API + path, headers=self.boss, json=body)


class DeployApiTests(Api, unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = Path(tmp.name) / "state"
        state.mkdir()
        self.start(state, Path(tmp.name) / "outputs" / "deploy" / "request.json")

    def server_says(self, **files) -> None:
        for name, data in files.items():
            (self.state_dir / f"{name}.json").write_text(json.dumps(data))

    def refused(self, response, words: str) -> None:
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn(words, response.json()["errors"][0])
        self.assertFalse(self.request_file.exists())

    def test_only_admins(self) -> None:
        self.server_says(pending=pending())
        for headers, code in (({}, 401), (admin_token("anna", "student"), 403)):
            self.assertEqual(self.client.get(API, headers=headers).status_code, code)
            self.assertEqual(self.client.post(f"{API}/check", headers=headers).status_code, code)
            self.assertEqual(self.client.post(API, headers=headers, json={"commit": NEW}).status_code, code)
        self.assertFalse(self.request_file.exists())

    def test_not_set_up_on_this_machine(self) -> None:
        self.assertEqual(self.get()["state"], "unavailable")
        self.refused(self.post("/check"), "not set up")
        self.refused(self.post(commit=NEW), "not set up")

    def test_deploy_now_leaves_a_request_and_an_audit_entry(self) -> None:
        self.server_says(pending=pending())
        self.assertTrue(self.get()["can_deploy"])
        r = self.post(commit=NEW)
        self.assertEqual((r.status_code, r.json()["state"]), (202, "requested"), r.text)
        asked = json.loads(self.request_file.read_text())
        self.assertEqual((asked["action"], asked["commit"], asked["by"]), ("deploy", NEW, "x@example.com"))
        self.assertEqual(self.post(commit=NEW).status_code, 409)               # a second press does nothing
        self.assertEqual(self.post("/check").status_code, 202)                 # and a check doesn't replace it
        self.assertEqual(json.loads(self.request_file.read_text()), asked)
        entries = self.store.audit(action="deploy.*")
        self.assertEqual([e["action"] for e in entries], ["deploy.request"])
        self.assertEqual((entries[0]["detail"]["from"], entries[0]["detail"]["to"]), (OLD, NEW))

    def test_check_then_deploy_without_waiting(self) -> None:
        self.server_says(pending=pending())
        self.assertEqual(self.post("/check").json()["requested"]["action"], "check")
        self.assertEqual(self.post(commit=NEW).status_code, 202)
        self.assertEqual(json.loads(self.request_file.read_text())["action"], "deploy")

    def test_refusals(self) -> None:
        self.server_says(pending=pending())
        self.refused(self.post(commit="c" * 40), "newer changes")
        for bad in ("uat/all", NEW[:9], ""):
            self.assertEqual(self.post(commit=bad).status_code, 422)
        self.server_says(pending=pending(up_to_date=True))
        self.refused(self.post(commit=NEW), "Nothing new")
        self.server_says(pending={"checked_at": ago(), "branch": "uat/all", "nightly_on": None, "error": "no network"})
        self.refused(self.post(commit=NEW), "no network")
        self.server_says(pending=pending(), running={"step": "building", "started_at": ago(minutes=3)})
        self.refused(self.post(commit=NEW), "running")

    def test_new_migrations_must_be_confirmed(self) -> None:
        hand = {"migrations": ["supabase/migrations/2027_x.sql"], "settings": [], "systemd": []}
        self.server_says(pending=pending(by_hand=hand))
        self.refused(self.post(commit=NEW), "2027_x.sql")
        self.assertEqual(self.post(commit=NEW, migrations_run=True).status_code, 202)

    def test_a_running_deploy_and_one_that_was_cut_off(self) -> None:
        self.server_says(pending=pending(), running={"step": "building", "started_at": ago(minutes=3), "by": None})
        shown = self.get()
        self.assertEqual((shown["state"], shown["running"]["label"]), ("running", "Building and restarting"))
        self.server_says(running={"step": "building", "started_at": ago(hours=2), "by": None})
        shown = self.get()
        self.assertEqual((shown["state"], shown["can_deploy"]), ("idle", True))
        self.assertIn("cut off", shown["warnings"][0])

    def test_a_request_nobody_picks_up_is_reported_and_can_be_repeated(self) -> None:
        self.server_says(pending=pending())
        self.request_file.parent.mkdir(parents=True)
        self.request_file.write_text(json.dumps({"action": "deploy", "commit": NEW, "at": ago(minutes=5)}))
        shown = self.get()
        self.assertEqual(shown["state"], "idle")
        self.assertIn("campusyamu-deploy-request.path", shown["warnings"][0])
        self.assertEqual(self.post(commit=NEW).status_code, 202)

    def test_the_last_result_and_history(self) -> None:
        self.server_says(pending=pending(), status={"status": "rolled_back", "message": "m", "to": NEW, "at": ago()})
        (self.state_dir / "history.log").write_text("".join(
            f"t{i}\tdeployed\taaa\tbbb\tnow on bbb\t{'x@example.com' if i % 2 else ''}\n" for i in range(12))
            + "old\tdeployed\taaa\tbbb\twithout a name\n")
        shown = self.get()
        self.assertIn("already failed", shown["warnings"][0])
        self.assertEqual([len(shown["history"]), shown["history"][0]["at"], shown["history"][0]["by"]], [10, "old", None])
        self.assertEqual((shown["history"][1]["by"], shown["history"][2]["by"]), ("x@example.com", None))
        self.assertIn("T23:00:00+05:30", shown["nightly"]["next"])


class WithTheServersScriptsTests(Api, ServerRepos):
    """The API and deploy/request.py agree on the files: press the button, run what the watcher runs, look again."""

    def watcher(self) -> None:
        subprocess.run([sys.executable, str(DEPLOY / "request.py")], env=self.env, check=True, capture_output=True,
                       timeout=60)

    def test_check_deploy_and_result(self) -> None:
        self.start(self.server / "deploy/state", self.server / "outputs/deploy/request.json")
        subprocess.run([sys.executable, str(DEPLOY / "check.py")], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.get()["why_not"], "Nothing new: the server runs the newest version")
        new = self.commit({"app.py": "v2\n", "supabase/migrations/1.sql": "x\n"}, "second")
        self.assertEqual(self.post("/check").status_code, 202)
        self.watcher()
        shown = self.get()
        self.assertEqual((shown["state"], [c["title"] for c in shown["pending"]["commits"]]), ("idle", ["second"]))
        self.assertEqual(self.post(commit=new).status_code, 409)               # the migration
        self.assertEqual(self.post(commit=new, migrations_run=True).status_code, 202)
        self.watcher()
        shown = self.get()
        self.assertEqual((shown["last"]["status"], shown["last"]["by"], shown["pending"]["up_to_date"]),
                         ("deployed", "x@example.com", True))
        self.assertEqual(self.head(), new)


if __name__ == "__main__":
    unittest.main()
