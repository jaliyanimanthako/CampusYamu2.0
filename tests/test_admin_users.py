"""Admin Phase 1: user management (directory, detail, role, suspend, sign-out, usage reset, quota grants) and the
live admin re-check. A temporary SQLite store with a stand-in for Supabase's auth.users; no network."""

from __future__ import annotations

import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import create_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.admin_api.supabase_admin import FOREVER, SupabaseAdminError
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.limits import DailyLimits
from campusyamu.memory import MemoryStore

TOKEN = "t" * 40
URL, SECRET = "https://proj.supabase.co", "test-secret-that-is-long-enough-for-hs256"
BOSS = "11111111-1111-4111-8111-111111111111"
ANNA = "22222222-2222-4222-8222-222222222222"
KAMAL = "33333333-3333-4333-8333-333333333333"
GHOST = "99999999-9999-4999-8999-999999999999"


class Store(MemoryStore):
    """SQLite for our tables, plus a pretend auth.users / auth.sessions."""

    def __init__(self, path):
        super().__init__(path)
        now = datetime.now(timezone.utc)
        self.users = {
            BOSS: {"id": BOSS, "email": "boss@example.com", "user_meta": {"full_name": "Boss Admin"},
                   "app_meta": {"provider": "email", "role": "admin"}, "created_at": now - timedelta(days=30),
                   "last_sign_in_at": now, "banned_until": None},
            ANNA: {"id": ANNA, "email": "anna@example.com", "user_meta": {"full_name": "Anna Perera",
                                                                         "avatar_url": "https://x/a.png"},
                   "app_meta": {"provider": "google", "providers": ["google"]}, "created_at": now - timedelta(days=2),
                   "last_sign_in_at": now, "banned_until": None},
            KAMAL: {"id": KAMAL, "email": "kamal@example.com", "user_meta": {"name": "Kamal"},
                    "app_meta": {"provider": "email"}, "created_at": now - timedelta(days=1),
                    "last_sign_in_at": None, "banned_until": None},
        }
        self.sessions = {ANNA: 2, KAMAL: 1}

    def _with_status(self, u):
        st = self.account_status(u["id"]) or {}
        return {**u, "status": st.get("status"), "suspended_until": st.get("until"), "status_reason": st.get("reason")}

    def auth_users(self, q=None, role=None, status=None, limit=50, offset=0, **plan_filter):
        from campusyamu.admin_api.users import summary

        rows = [self._with_status(u) for u in sorted(self.users.values(), key=lambda u: u["created_at"], reverse=True)]
        if q:
            rows = [r for r in rows if q.lower() in (r["email"] + str(r["user_meta"])).lower()]
        if role:
            rows = [r for r in rows if summary(r)["role"] == role]
        if status:
            rows = [r for r in rows if summary(r)["status"] == status]
        return rows[offset:offset + limit], len(rows)

    def auth_user(self, user_id):
        u = self.users.get(user_id)
        return self._with_status(u) if u else None

    def count_admins(self):
        return sum(1 for u in self.users.values() if u["app_meta"].get("role") == "admin")

    def delete_sessions(self, user_id):
        return self.sessions.pop(user_id, 0)


class FakeSupabase:
    enabled = True

    def __init__(self, store, fail_ban=False):
        self.store, self.fail_ban, self.calls = store, fail_ban, []

    def check(self):
        return "ok"

    def set_app_metadata(self, user_id, changes):
        self.calls.append(("app_metadata", user_id, changes))
        meta = self.store.users[user_id]["app_meta"]
        for k, v in changes.items():
            if v is None:
                meta.pop(k, None)
            else:
                meta[k] = v

    def ban(self, user_id, duration=FOREVER):
        self.calls.append(("ban", user_id, duration))
        if self.fail_ban:
            raise SupabaseAdminError(502, "Supabase could not be reached")

    def unban(self, user_id):
        self.calls.append(("unban", user_id))


def admin_token(sub, role="admin"):
    claims = {"sub": sub, "aud": "authenticated", "role": "authenticated", "iss": f"{URL}/auth/v1",
              "exp": int(time.time()) + 600, "email": "x@example.com", "app_metadata": {"role": role}}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


class UserAdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        self.supabase = FakeSupabase(self.store)
        self.addCleanup(audit.configure, None)
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        self.app = create_app(auth=auth, store=self.store, user_admin=self.supabase)
        self.client = TestClient(self.app, client=("10.0.0.5", 1))
        self.boss = admin_token(BOSS)

    def post(self, path, body, headers=None):
        return self.client.post(f"/admin/v1/users{path}", json=body, headers=headers or self.boss)

    # --- reads ---------------------------------------------------------------------------------------------
    def test_directory_with_search_filters_and_last_active(self) -> None:
        self.store.add_usage(ANNA, "chat", "2026-12-01")
        r = self.client.get("/admin/v1/users", headers=self.boss).json()
        self.assertEqual(r["total"], 3)
        self.assertEqual([u["email"] for u in r["users"]], ["kamal@example.com", "anna@example.com",
                                                             "boss@example.com"])                  # newest first
        anna = r["users"][1]
        self.assertEqual((anna["name"], anna["providers"], anna["role"], anna["status"], anna["avatar_url"],
                          anna["last_active"]), ("Anna Perera", ["google"], "student", "active", "https://x/a.png",
                                                 "2026-12-01"))
        self.assertEqual(self.client.get("/admin/v1/users", params={"role": "admin"}, headers=self.boss)
                         .json()["total"], 1)
        self.assertEqual([u["id"] for u in self.client.get("/admin/v1/users", params={"q": "kam"},
                                                           headers=self.boss).json()["users"]], [KAMAL])
        page = self.client.get("/admin/v1/users", params={"per_page": 1, "page": 2}, headers=self.boss).json()
        self.assertEqual(([u["id"] for u in page["users"]], page["total"]), ([ANNA], 3))
        self.assertEqual(self.client.get("/admin/v1/users", params={"role": "boss"}, headers=self.boss).status_code,
                         422)

    def test_detail_shows_usage_grants_and_audit(self) -> None:
        limits = DailyLimits(lambda: self.store)
        self.store.add_usage(ANNA, "chat", limits.today())
        self.store.save_results(ANNA, {"stream": "Arts", "z_score": 1.2, "admission_district": "Kandy"}, {}, False)
        self.post(f"/{ANNA}/quota-grants", {"action": "chat", "extra": 5, "days": 3, "reason": "testing the app"})
        d = self.client.get(f"/admin/v1/users/{ANNA}", headers=self.boss).json()
        self.assertEqual(d["usage"]["today"]["chat"]["used"], 1)
        self.assertEqual(d["usage"]["today"]["chat"]["bonus"], 5)
        self.assertEqual(d["usage"]["today"]["chat"]["limit"], limits.limits["chat"] + 5)
        self.assertEqual(d["usage"]["last_7_days"], {"chat": 1})
        self.assertEqual(d["saved_search"]["stream"], "Arts")
        self.assertEqual(d["chats"], {"count": 0, "last_at": None})
        self.assertEqual(d["quota_grants"][0]["extra"], 5)
        self.assertEqual([(a["action"], a["reason"]) for a in d["audit"]], [("user.quota_grant", "testing the app")])
        self.assertEqual(self.client.get(f"/admin/v1/users/{GHOST}", headers=self.boss).status_code, 404)
        self.assertEqual(self.client.get("/admin/v1/users/not-a-uuid", headers=self.boss).status_code, 404)

    def test_without_postgres_the_directory_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(auth=AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN),
                             store=MemoryStore(Path(tmp) / "m.db"), user_admin=self.supabase)
            r = TestClient(app, client=("10.0.0.5", 1)).get("/admin/v1/users",
                                                             headers={"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(r.status_code, 503)
        self.assertIn("SUPABASE_DB_URL", r.json()["errors"][0])

    # --- role --------------------------------------------------------------------------------------------------
    def test_promote_and_demote_with_guards(self) -> None:
        r = self.post(f"/{ANNA}/role", {"role": "admin", "reason": "new team member"}).json()
        self.assertEqual((r["done"], r["user"]["role"]), (True, "admin"))
        self.assertIn("next sign-in", r["notes"][0])
        self.assertEqual(self.store.users[ANNA]["app_meta"], {"provider": "google", "providers": ["google"],
                                                              "role": "admin"})            # the rest is kept
        self.assertFalse(self.post(f"/{ANNA}/role", {"role": "admin", "reason": "again"}).json()["done"])
        mine = self.post(f"/{BOSS}/role", {"role": "student", "reason": "stepping down"})
        self.assertEqual(mine.status_code, 409)
        self.assertIn("your own admin role", mine.json()["errors"][0])
        r = self.post(f"/{ANNA}/role", {"role": "student", "reason": "left the team"}).json()
        self.assertEqual(r["user"]["role"], "student")
        self.assertNotIn("role", self.store.users[ANNA]["app_meta"])
        actions = [(e["action"], e["target_user"], e["detail"]["to"]) for e in audit.recent(action="user.role")]
        self.assertEqual(actions, [("user.role", ANNA, "student"), ("user.role", ANNA, "admin")])

    def test_the_last_admin_cannot_be_removed(self) -> None:
        token = {"Authorization": f"Bearer {TOKEN}"}                      # the machine token, not an account
        r = self.post(f"/{BOSS}/role", {"role": "student", "reason": "oops"}, headers=token)
        self.assertEqual(r.status_code, 409)
        self.assertIn("last admin", r.json()["errors"][0])

    def test_a_reason_is_required(self) -> None:
        self.assertEqual(self.post(f"/{ANNA}/role", {"role": "admin"}).status_code, 422)
        self.assertEqual(self.post(f"/{ANNA}/role", {"role": "admin", "reason": "  "}).status_code, 422)

    # --- suspend / reactivate / sign out --------------------------------------------------------------------------
    def test_suspend_and_reactivate(self) -> None:
        r = self.post(f"/{ANNA}/suspend", {"reason": "abusive chat messages", "days": 7}).json()
        self.assertEqual(r["user"]["status"], "suspended")
        self.assertIsNotNone(r["user"]["suspended_until"])
        self.assertIn(("ban", ANNA, "168h"), self.supabase.calls)
        self.assertIn("Signed out of 2 sessions.", r["notes"])
        self.assertEqual(self.store.account_status(ANNA)["status"], "suspended")    # what the student API reads
        self.assertEqual(self.client.get("/admin/v1/users", params={"status": "suspended"},
                                         headers=self.boss).json()["total"], 1)
        promote = self.post(f"/{ANNA}/role", {"role": "admin", "reason": "x" * 5})
        self.assertEqual(promote.status_code, 409)
        r = self.post(f"/{ANNA}/reactivate", {"reason": "appeal accepted"}).json()
        self.assertEqual(r["user"]["status"], "active")
        self.assertIn(("unban", ANNA), self.supabase.calls)
        self.assertFalse(self.post(f"/{ANNA}/reactivate", {"reason": "again"}).json()["done"])

    def test_suspend_guards_and_a_failed_ban(self) -> None:
        self.assertEqual(self.post(f"/{BOSS}/suspend", {"reason": "test"}).status_code, 409)   # yourself
        self.post(f"/{ANNA}/role", {"role": "admin", "reason": "temp"})
        r = self.post(f"/{ANNA}/suspend", {"reason": "test"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("remove the admin role first", r.json()["errors"][0])
        self.supabase.fail_ban = True
        r = self.post(f"/{KAMAL}/suspend", {"reason": "spam"}).json()                         # until reactivated
        self.assertIn(("ban", KAMAL, FOREVER), self.supabase.calls)
        self.assertEqual(r["user"]["status"], "suspended")                 # our block holds even if Supabase failed
        self.assertTrue(any("Supabase ban not set" in n for n in r["notes"]))

    def test_sign_out(self) -> None:
        r = self.post(f"/{ANNA}/sign-out", {"reason": "lost phone"}).json()
        self.assertEqual((r["done"], r["notes"][0][:24]), (True, "Signed out of 2 sessions"))
        self.assertFalse(self.post(f"/{ANNA}/sign-out", {"reason": "again"}).json()["done"])

    # --- usage and quota -------------------------------------------------------------------------------------------
    def test_usage_reset_and_quota_grants(self) -> None:
        limits = DailyLimits(lambda: self.store)
        for _ in range(3):
            self.store.add_usage(ANNA, "research", limits.today())
        r = self.post(f"/{ANNA}/usage/reset", {"action": "research", "reason": "failed runs, ticket 7"}).json()
        self.assertIn("3 -> 0", r["notes"][0])
        self.assertEqual(self.store.usage(ANNA, limits.today()), {})
        self.assertEqual(self.post(f"/{ANNA}/usage/reset", {"action": "nope", "reason": "x" * 3}).status_code, 400)

        base = limits.limits["research"]
        for _ in range(base):
            limits.record(ANNA, "research")
        self.assertIsNotNone(limits.check(ANNA, "research"))                     # at the limit
        g = self.post(f"/{ANNA}/quota-grants", {"action": "research", "extra": 2, "days": 1, "reason": "tester"})
        self.assertEqual(g.status_code, 201)
        self.assertIsNone(limits.check(ANNA, "research"))                         # the grant counts
        grant_id = g.json()["grant"]["id"]
        self.post(f"/{ANNA}/quota-grants/{grant_id}/revoke", {"reason": "done testing"})
        self.assertIsNotNone(limits.check(ANNA, "research"))
        self.assertEqual(self.post(f"/{ANNA}/quota-grants/{grant_id}/revoke", {"reason": "again"}).status_code, 404)
        too_long = self.post(f"/{ANNA}/quota-grants", {"action": "chat", "extra": 1, "days": 91, "reason": "x" * 3})
        self.assertEqual(too_long.status_code, 422)

    # --- the live admin re-check ----------------------------------------------------------------------------------
    def test_a_removed_admin_is_refused_although_their_token_still_says_admin(self) -> None:
        self.post(f"/{ANNA}/role", {"role": "admin", "reason": "temp"})
        anna = admin_token(ANNA)
        self.assertEqual(self.client.get("/admin/v1/me", headers=anna).status_code, 200)
        self.post(f"/{ANNA}/role", {"role": "student", "reason": "done"})
        r = self.client.get("/admin/v1/me", headers=anna)                        # same token, role gone
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["errors"], ["Your admin role was removed"])
        ghost = self.client.get("/admin/v1/me", headers=admin_token(GHOST))
        self.assertEqual(ghost.json()["errors"], ["This account no longer exists"])
        self.assertEqual(self.client.get("/admin/v1/me", headers={"Authorization": f"Bearer {TOKEN}"}).status_code,
                         200)                                                     # the machine token isn't re-checked


if __name__ == "__main__":
    unittest.main()
