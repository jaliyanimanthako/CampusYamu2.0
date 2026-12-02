"""Admin Phase 3: AI spend recording, the budget guard, site switches (maintenance, sign-ups, languages, paused
features), announcements, and what the student API does with them. Temporary SQLite only; no network, no AI calls."""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import jwt
from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import create_app as admin_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.api import create_app as student_app
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.limits import DailyLimits
from campusyamu.api.service import AdvisorService
from campusyamu.api.site import SiteState
from campusyamu.core import spend, tracing
from campusyamu.memory import ChatMemory, MemoryStore

from tests.test_admin_users import ANNA, BOSS, SECRET, TOKEN, URL, FakeSupabase, Store, admin_token


def temp_store(case, cls=MemoryStore):
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return cls(Path(tmp.name) / "m.db")


class SpendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = temp_store(self)
        spend.configure(lambda: self.store)
        self.addCleanup(spend.configure, None)
        self.today = spend.periods(spend.ZoneInfo("Asia/Colombo"))["today"]

    def test_every_ai_call_is_recorded_under_its_feature(self) -> None:
        with tracing.observe("recommendations"):
            with tracing.generation("Preference", model="gpt-4o-mini", provider="openai") as g:
                g.done({"usage": {"input_tokens": 1000, "output_tokens": 500}})
        with tracing.observe("chat"):
            with tracing.observe("inner step"):              # the outermost step names the feature
                spend.record("mystery-model", {"input": 10, "output": 5}, None)
        spend.record("gpt-4o-mini", {"input": 1, "output": 1}, {"total": 0.000001})   # outside any trace
        rows = {(r["feature"], r["model"]): r for r in self.store.spend(self.today, self.today)}
        rec = rows[("ai_recommendations", "gpt-4o-mini")]
        self.assertEqual((rec["calls"], rec["input_tokens"], rec["output_tokens"]), (1, 1000, 500))
        self.assertAlmostEqual(rec["cost_usd"], (1000 * 0.15 + 500 * 0.60) / 1_000_000)     # settings tracing.prices
        self.assertEqual(rows[("chat", "mystery-model")]["unpriced_calls"], 1)
        self.assertIn(("other", "gpt-4o-mini"), rows)

    def test_a_missing_table_never_breaks_a_call(self) -> None:
        class Old:
            def add_spend(self, *a):
                raise RuntimeError('relation "llm_spend" does not exist')

        spend.configure(lambda: Old())
        with self.assertLogs("campusyamu.core.spend", "WARNING"):
            spend.record("gpt-4o-mini", {"input": 1}, {"total": 0.1})

    def test_the_budget_alerts_once_per_level_and_pauses_at_100(self) -> None:
        self.store.set_flag("budget", {"daily_usd": 1.0, "monthly_usd": None, "alert_at": [50, 100],
                                       "auto_pause": ["research", "chat"]}, "admin-1")
        self.store.set_flag("features", {"chat": {"paused": True, "by": "admin", "message": "Fixing the chat"}},
                            "admin-1")
        guard = spend.SpendSink(lambda: self.store)
        self.store.add_spend(self.today, "chat", "m", 0, 0, 0.6)
        self.assertEqual(guard.check_budget(self.store), ["day 50%"])
        self.assertEqual(guard.check_budget(self.store), [])                       # no second alert for 50%
        self.store.add_spend(self.today, "chat", "m", 0, 0, 0.5)
        self.assertEqual(guard.check_budget(self.store), ["day 100%", "paused research"])
        features = self.store.flags()["features"]
        self.assertEqual((features["research"]["by"], features["research"]["paused"]), ("budget", True))
        self.assertEqual(features["chat"]["message"], "Fixing the chat")           # the admin's pause stays
        actions = [r["action"] for r in self.store.audit(action="cost.*")]
        self.assertEqual(actions, ["cost.auto_pause", "cost.alert", "cost.alert"])
        self.assertEqual(spend.status(self.store)["level"], "over")

    def test_a_budget_pause_ends_when_the_day_does(self) -> None:
        past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        self.store.set_flag("features", {"research": {"paused": True, "by": "budget", "until": past}}, "budget")
        self.assertIsNone(SiteState(lambda: self.store).paused("research"))


class SiteStateTests(unittest.TestCase):
    def test_switches_and_announcements(self) -> None:
        store = temp_store(self)
        now = datetime.now(timezone.utc)
        store.set_flag("maintenance", {"on": True, "message": "Back at 3 pm"}, "a")
        store.set_flag("languages", {"si": True, "ta": False}, "a")
        store.set_flag("features", {"chat": {"paused": True, "by": "admin", "message": None}}, "a")
        store.save_announcement({"text_en": "New cut-offs", "level": "info", "created_by": "a",
                                 "starts_at": (now - timedelta(hours=1)).isoformat()})
        store.save_announcement({"text_en": "Down tonight", "level": "warning", "created_by": "a",
                                 "starts_at": (now - timedelta(hours=1)).isoformat()})
        store.save_announcement({"text_en": "Later", "level": "info", "created_by": "a",
                                 "starts_at": (now + timedelta(days=1)).isoformat()})
        site = SiteState(lambda: store).public()
        self.assertEqual(site["maintenance"], {"on": True, "message": "Back at 3 pm"})
        self.assertEqual(site["languages"], {"en": True, "si": True, "ta": False})
        self.assertEqual(site["paused"], {"chat": "The course chat is paused for a while. Please try again later."})
        self.assertEqual([a["text_en"] for a in site["announcements"]], ["Down tonight", "New cut-offs"])

    def test_an_unreadable_store_switches_nothing_off(self) -> None:
        class Down:
            def flags(self):
                raise RuntimeError("database down")

        site = SiteState(lambda: Down())
        with self.assertLogs("campusyamu.api.site", "WARNING"):
            self.assertIsNone(site.maintenance())
        self.assertEqual(site.public()["paused"], {})


def student_token(sub=ANNA):
    claims = {"sub": sub, "aud": "authenticated", "role": "authenticated", "iss": f"{URL}/auth/v1",
              "exp": int(time.time()) + 600}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


class StudentApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = temp_store(self, Store)
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.options = {"llm_available": True, "preference_ai_available": False}
        svc.limits = DailyLimits(lambda: self.store)
        svc.site = SiteState(lambda: self.store, ttl=0)
        svc.close = lambda: None
        self.svc = svc
        self.app = student_app(lambda: svc, auth=SupabaseAuth(url=URL, jwt_secret=SECRET))

    def test_maintenance_stops_the_app_but_not_health_site_or_plans(self) -> None:
        self.store.set_flag("maintenance", {"on": True, "message": "Back at 3 pm"}, "a")
        with TestClient(self.app) as client:
            r = client.get("/v1/me", headers=student_token())
            self.assertEqual((r.status_code, r.json()["errors"]), (503, ["Back at 3 pm"]))
            for path in ("/v1/health", "/v1/site", "/v1/plans"):
                self.assertEqual(client.get(path).status_code, 200, path)
            self.assertTrue(client.get("/v1/site").json()["maintenance"]["on"])
            self.store.set_flag("maintenance", {"on": False}, "a")
            self.assertEqual(client.get("/v1/me", headers=student_token()).status_code, 200)

    def test_paused_features(self) -> None:
        self.store.set_flag("features", {"chat": {"paused": True, "by": "admin", "message": "Chat is resting"},
                                         "research": {"paused": True, "by": "budget"}}, "a")
        status, data = self.svc._ask({"question": "q", "course": {"course_code": "023"}}, ANNA)
        self.assertEqual((status, data["errors"]), (503, ["Chat is resting"]))
        self.svc.course_names = {"Architecture"}
        status, data = self.svc.start_career({"course": "Architecture"}, ANNA)
        self.assertEqual(status, 503)
        self.assertIn("Career and university research is paused", data["errors"][0])

    def test_accounts_created_during_a_sign_up_pause_are_refused(self) -> None:
        since = datetime.now(timezone.utc) - timedelta(hours=1)
        self.store.set_flag("signups", {"paused": True, "since": since.isoformat()}, "a")
        self.store.users[ANNA]["created_at"] = since + timedelta(minutes=5)       # signed up after the pause
        with TestClient(self.app) as client:
            r = client.get("/v1/me", headers=student_token(ANNA))
            self.assertEqual((r.status_code, r.json()["errors"][0][:23]), (403, "New sign-ups are paused"))
            self.assertEqual(client.get("/v1/me", headers=student_token(BOSS)).status_code, 200)   # older account
            self.assertFalse(client.get("/v1/site").json()["signups_open"])


class AdminSiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = temp_store(self, Store)
        self.addCleanup(audit.configure, None)
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        self.client = TestClient(admin_app(auth=auth, store=self.store, user_admin=FakeSupabase(self.store)),
                                 client=("10.0.0.5", 1))
        self.h = admin_token(BOSS)
        self.site = SiteState(lambda: self.store, ttl=0)

    def post(self, path, body):
        return self.client.post(f"/admin/v1{path}", json=body, headers=self.h)

    def test_switches_reach_the_student_side(self) -> None:
        r = self.post("/site/maintenance", {"on": True, "message": "Updating cut-offs", "reason": "new handbook"})
        self.assertEqual(r.json()["maintenance"]["value"], {"on": True, "message": "Updating cut-offs"})
        self.assertEqual(self.site.maintenance(), "Updating cut-offs")
        self.post("/site/features/research", {"paused": True, "message": "Back tomorrow", "reason": "cost spike"})
        self.assertEqual(self.site.paused("research"), "Back tomorrow")
        feature = next(f for f in self.client.get("/admin/v1/site", headers=self.h).json()["features"]
                       if f["feature"] == "research")
        self.assertEqual((feature["paused"], feature["by"]), (True, "admin"))
        self.post("/site/features/research", {"paused": False, "reason": "spike over"})
        self.assertIsNone(self.site.paused("research"))
        self.assertEqual(self.post("/site/features/nope", {"paused": True, "reason": "x" * 3}).status_code, 404)
        r = self.post("/site/signups", {"paused": True, "reason": "spam wave"}).json()
        self.assertTrue(any("Supabase dashboard" in n for n in r["notes"]))
        self.post("/site/languages", {"si": True, "ta": False, "reason": "Tamil text not checked yet"})
        self.assertEqual(self.site.public()["languages"]["ta"], False)
        actions = [e["action"] for e in audit.recent(action="site.*")]
        self.assertEqual(actions[0], "site.languages")
        self.assertEqual(len(actions), 5)

    def test_announcements(self) -> None:
        r = self.post("/announcements", {"text_en": "2025/2026 cut-offs are in", "text_si": "අලුත් කඩඉම්",
                                         "level": "info", "reason": "handbook published"})
        self.assertEqual(r.status_code, 201, r.text)
        item = r.json()
        self.assertEqual([a["text_en"] for a in self.site.public()["announcements"]], ["2025/2026 cut-offs are in"])
        bad = self.post("/announcements", {"text_en": "x" * 5, "starts_at": "2026-12-10", "ends_at": "2026-12-01",
                                           "reason": "x" * 3})
        self.assertIn("ends_at must be after", bad.json()["errors"][0])
        self.post(f"/announcements/{item['id']}", {"end_now": True, "reason": "wrong text"})
        self.site.forget()
        self.assertEqual(self.site.public()["announcements"], [])

    def test_costs_and_budget(self) -> None:
        today = spend.periods(spend.ZoneInfo("Asia/Colombo"))["today"]
        self.store.add_spend(today, "chat", "gpt-4o-mini", 1000, 200, 0.25)
        self.store.add_spend(today, "research", "mystery", 10, 10, None)
        r = self.client.get("/admin/v1/costs", params={"days": 7}, headers=self.h).json()
        self.assertEqual(r["total_usd"], 0.25)
        self.assertEqual([f["name"] for f in r["by_feature"]], ["chat", "research"])
        self.assertEqual(r["unpriced_models"], [{"model": "mystery", "calls": 1}])
        self.assertEqual(r["status"]["level"], "ok")
        r = self.post("/costs/budget", {"daily_usd": 0.4, "auto_pause": ["research"], "reason": "keep it small"})
        self.assertEqual((r.json()["status"]["day_percent"], r.json()["status"]["level"]), (62.5, "warning"))
        bad = self.post("/costs/budget", {"daily_usd": 1, "auto_pause": ["nope"], "reason": "x" * 3})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.client.get("/admin/v1/site", headers=self.h).json()["costs"]["level"], "warning")


if __name__ == "__main__":
    unittest.main()
