"""Admin Phase 2: plans (catalog, default, limits per day and month), manual subscriptions (grant, extend, cancel,
grace), the billing summary, and what the student API makes of them. Temporary SQLite only; no network."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import create_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.api import plans as catalog
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.limits import DailyLimits
from campusyamu.api.service import AdvisorService
from campusyamu.memory import ChatMemory, MemoryStore

from tests.test_admin_users import ANNA, BOSS, KAMAL, SECRET, TOKEN, URL, FakeSupabase, Store, admin_token

PLUS = {"chat": {"day": 150, "month": 2000}, "ai_recommendations": {"day": 30, "month": None},
        "research": {"day": 10, "month": 12}}


class PlanCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        self.addCleanup(audit.configure, None)
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        self.client = TestClient(create_app(auth=auth, store=self.store, user_admin=FakeSupabase(self.store)),
                                 client=("10.0.0.5", 1))
        self.h = admin_token(BOSS)
        self.limits = DailyLimits(lambda: self.store)

    def create_plus(self, **over):
        body = {"id": "plus", "name": "Plus", "price_lkr": 990, "billing_interval": "month", "limits": PLUS,
                "reason": "launch Plus", **over}
        return self.client.post("/admin/v1/plans", json=body, headers=self.h)

    def grant(self, user=ANNA, plan="plus", days=30, **over):
        return self.client.post(f"/admin/v1/users/{user}/subscriptions",
                                json={"plan_id": plan, "days": days, "reason": "scholarship", **over}, headers=self.h)

    # --- the catalog -------------------------------------------------------------------------------------------------
    def test_free_is_made_from_settings_the_first_time(self) -> None:
        plans = self.client.get("/admin/v1/plans", headers=self.h).json()
        self.assertEqual([(p["id"], p["is_default"], p["active"]) for p in plans], [("free", True, True)])
        self.assertEqual(plans[0]["limits"], {a: {"day": v["day"], "month": None}
                                              for a, v in catalog.settings_limits().items()})
        self.assertEqual(self.limits.summary(ANNA)["id"], "free")

    def test_create_and_validate(self) -> None:
        r = self.create_plus()
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual((r.json()["price_lkr"], r.json()["limits"]["chat"]), (990, {"day": 150, "month": 2000}))
        self.assertEqual(self.create_plus().status_code, 409)                               # the id exists
        self.assertEqual(self.create_plus(id="Bad Id").status_code, 422)
        bad = self.create_plus(id="pro", limits={**PLUS, "research": {"day": 10, "month": 5}})
        self.assertIn("month limit can't be below the day limit", bad.json()["errors"][0])
        missing = self.create_plus(id="pro", limits={"chat": {"day": 1}})
        self.assertIn("missing: ai_recommendations, research", missing.json()["errors"][0])
        self.assertEqual([e["action"] for e in audit.recent(action="plan.*")], ["plan.create"])

    def test_the_default_plan_is_protected_and_can_move(self) -> None:
        self.create_plus()
        r = self.client.post("/admin/v1/plans/free", json={"active": False, "reason": "x" * 3}, headers=self.h)
        self.assertEqual(r.status_code, 409)
        r = self.client.post("/admin/v1/plans/free", json={"is_default": False, "reason": "x" * 3}, headers=self.h)
        self.assertIn("make another plan the default", r.json()["errors"][0])
        r = self.client.post("/admin/v1/plans/plus", json={"is_default": True, "reason": "everyone gets Plus"},
                             headers=self.h)
        self.assertTrue(r.json()["is_default"])
        plans = {p["id"]: p for p in self.client.get("/admin/v1/plans", headers=self.h).json()}
        self.assertEqual((plans["free"]["is_default"], plans["plus"]["is_default"]), (False, True))
        self.assertEqual(self.limits.summary(KAMAL)["id"], "plus")
        change = audit.recent(action="plan.update")[0]["detail"]
        self.assertEqual((change["from"], change["to"]), ({"is_default": False}, {"is_default": True}))

    def test_limit_changes_count_at_once(self) -> None:
        free = self.client.get("/admin/v1/plans", headers=self.h).json()[0]["limits"]
        free["chat"] = {"day": 2, "month": None}
        self.client.post("/admin/v1/plans/free", json={"limits": free, "reason": "cost spike"}, headers=self.h)
        for _ in range(2):
            self.limits.record(ANNA, "chat")
        self.assertEqual(self.limits.check(ANNA, "chat"),
                         "Daily limit reached: 2 chat questions a day on the Free plan. Try again tomorrow.")

    # --- subscriptions -------------------------------------------------------------------------------------------------
    def test_grant_extend_cancel(self) -> None:
        self.create_plus()
        r = self.grant()
        self.assertEqual(r.status_code, 201, r.text)
        sub = r.json()["subscription"]
        self.assertEqual((sub["plan_id"], sub["status"], sub["gateway"]), ("plus", "active", "manual"))
        self.assertEqual(self.limits.summary(ANNA)["id"], "plus")
        self.assertEqual(self.limits.status(ANNA)["chat"]["limit"], 150)
        self.assertEqual(self.limits.status(ANNA)["chat"]["month_limit"], 2000)

        before = datetime.fromisoformat(sub["current_period_end"])
        r = self.client.post(f"/admin/v1/users/{ANNA}/subscriptions/{sub['id']}/extend",
                             json={"days": 10, "reason": "ticket 9"}, headers=self.h).json()
        self.assertEqual(datetime.fromisoformat(r["subscription"]["current_period_end"]) - before, timedelta(days=10))

        detail = self.client.get(f"/admin/v1/users/{ANNA}", headers=self.h).json()
        self.assertEqual((detail["plan"]["id"], detail["plan"]["source"], len(detail["subscriptions"])),
                         ("plus", "subscription", 1))
        directory = {u["id"]: u["plan"] for u in self.client.get("/admin/v1/users", headers=self.h).json()["users"]}
        self.assertEqual((directory[ANNA], directory[KAMAL]), ("plus", "free"))

        r = self.client.post(f"/admin/v1/users/{ANNA}/subscriptions/{sub['id']}/cancel",
                             json={"reason": "left"}, headers=self.h).json()
        self.assertEqual(r["subscription"]["status"], "canceled")
        self.assertEqual(self.limits.summary(ANNA)["id"], "free")                      # back on the default
        again = self.client.post(f"/admin/v1/users/{ANNA}/subscriptions/{sub['id']}/extend",
                                 json={"days": 1, "reason": "oops"}, headers=self.h)
        self.assertEqual(again.status_code, 409)
        actions = [e["action"] for e in audit.recent(action="user.subscription_*")]
        self.assertEqual(actions, ["user.subscription_cancel", "user.subscription_extend", "user.subscription_grant"])

    def test_a_new_grant_replaces_the_current_one(self) -> None:
        self.create_plus()
        self.create_plus(id="pro", name="Pro")
        first = self.grant().json()["subscription"]
        r = self.grant(plan="pro", trial=True).json()
        self.assertEqual(r["subscription"]["status"], "trialing")
        self.assertIn("previous subscription ended", r["notes"][1])
        self.assertEqual(self.store.subscription(first["id"])["status"], "canceled")
        self.assertEqual(self.limits.summary(ANNA)["id"], "pro")

    def test_grant_guards(self) -> None:
        self.create_plus()
        self.assertEqual(self.grant(plan="free").status_code, 400)                      # the default plan
        self.assertEqual(self.grant(plan="nope").status_code, 404)
        self.client.post("/admin/v1/plans/plus", json={"active": False, "reason": "retired"}, headers=self.h)
        self.assertIn("archived", self.grant().json()["errors"][0])
        self.assertEqual(self.grant(user="99999999-9999-4999-8999-999999999999", plan="free").status_code, 404)

    def test_past_due_counts_within_the_grace_days_only(self) -> None:
        self.create_plus()
        now = datetime.now(timezone.utc)
        sub = self.store.add_subscription({"user_id": ANNA, "plan_id": "plus", "status": "past_due",
                                           "current_period_end": (now - timedelta(days=1)).isoformat(),
                                           "created_by": "gateway"})
        self.assertEqual(self.limits.summary(ANNA)["id"], "plus")                       # 1 day late, grace is 3
        self.store.update_subscription(sub["id"], {"current_period_end": (now - timedelta(days=5)).isoformat()})
        self.assertEqual(self.limits.summary(ANNA)["id"], "free")
        r = self.client.post(f"/admin/v1/users/{ANNA}/subscriptions/{sub['id']}/extend",
                             json={"days": 30, "reason": "paid by bank transfer"}, headers=self.h).json()
        self.assertEqual(r["subscription"]["status"], "active")                         # an ended one restarts today
        self.assertGreater(datetime.fromisoformat(r["subscription"]["current_period_end"]),
                           now + timedelta(days=29))

    def test_monthly_limit(self) -> None:
        self.create_plus()
        self.grant()
        self.limits.today = lambda: self.limits.month_start()[:8] + "15"      # on the 1st, day 02 is not here yet
        for day in ("01", "02"):
            for _ in range(6):
                self.store.add_usage(ANNA, "research", self.limits.month_start()[:8] + day)
        message = self.limits.check(ANNA, "research")           # 12 this month, Plus allows 12 a month
        self.assertTrue(message.startswith("Monthly limit reached: 12 web research runs a month on the Plus plan."),
                        message)

    def test_billing_summary(self) -> None:
        self.create_plus()
        self.grant(days=3)
        self.grant(user=KAMAL, days=40)
        b = self.client.get("/admin/v1/billing/summary", headers=self.h).json()
        self.assertEqual((b["total_subscribers"], b["manual"], b["default_plan"]["id"]), (2, 2, "free"))
        self.assertEqual(b["subscribers"], [{"plan": "plus", "plan_name": "Plus", "by_status": {"active": 2},
                                             "total": 2}])
        self.assertEqual([(e["user_id"], e["email"]) for e in b["ending_in_7_days"]], [(ANNA, "anna@example.com")])
        self.assertIsNone(b["revenue"])


class StudentSideTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")

    def test_without_plan_tables_the_settings_limits_apply(self) -> None:
        class Old:                                    # a store from before the plans migration
            def plans(self):
                raise RuntimeError('relation "plans" does not exist')

            def usage(self, user, day):
                return {}

            def bonus(self, user, at):
                return {}

        limits = DailyLimits(lambda: Old())
        with self.assertLogs("campusyamu.api.limits", "WARNING"):
            self.assertEqual(limits.summary("u")["source"], "settings")
        with self.assertLogs("campusyamu.api.limits", "WARNING"):
            self.assertIsNone(limits.check("u", "chat"))

    def test_me_has_the_plan_and_plans_are_listed(self) -> None:
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.limits = DailyLimits(lambda: self.store)
        me = svc.me("user-1")
        self.assertEqual((me["plan"]["id"], me["plan"]["source"]), ("free", "default"))
        self.assertIn("month_limit", me["usage"]["chat"])
        self.assertEqual([p["id"] for p in svc.plans()], ["free"])

    def test_the_public_plans_endpoint(self) -> None:
        from campusyamu.api import create_app as student_app

        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.options = {"llm_available": False}
        svc.close = lambda: None
        with TestClient(student_app(lambda: svc, auth=SupabaseAuth(url=URL, jwt_secret=SECRET))) as client:
            r = client.get("/v1/plans")                                                  # no sign-in needed
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()[0]["id"], "free")


if __name__ == "__main__":
    unittest.main()
