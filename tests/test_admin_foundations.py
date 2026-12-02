"""Admin Phase 0: the shared database (audit table, account status), the audit log, the Supabase admin client,
the production guard and the suspended-account check. Temporary SQLite files only; no network."""

from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import jwt
from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api import supabase_admin as sa
from campusyamu.admin_api.app import create_app as create_admin_app
from campusyamu.admin_api.auth import Admin, AdminAuth
from campusyamu.api import create_app
from campusyamu.api.account_status import AccountStatusCheck
from campusyamu.api.auth import SupabaseAuth
from campusyamu.memory import MemoryStore

ADMIN = Admin(id="admin-1", via="supabase", email="boss@example.com")
TOKEN = "t" * 40
URL, SECRET = "https://proj.supabase.co", "test-secret-that-is-long-enough-for-hs256"


def temp_store(case: unittest.TestCase) -> MemoryStore:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return MemoryStore(Path(tmp.name) / "m.db")


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = temp_store(self)

    def test_audit_rows_and_filters(self) -> None:
        self.store.add_audit({"admin_id": "a1", "via": "supabase", "action": "user.role", "target_user": "u1",
                              "reason": "new staff", "detail": {"role": "admin"}, "at": "2026-12-01T10:00:00+00:00"})
        self.store.add_audit({"admin_id": "a2", "via": "token", "action": "rule.decide", "detail": {},
                              "at": "2026-12-02T10:00:00+00:00"})
        rows = self.store.audit()
        self.assertEqual([r["action"] for r in rows], ["rule.decide", "user.role"])      # newest first
        self.assertEqual(rows[1]["detail"], {"role": "admin"})
        self.assertEqual([r["action"] for r in self.store.audit(action="user.*")], ["user.role"])
        self.assertEqual(len(self.store.audit(target_user="u1")), 1)
        self.assertEqual(len(self.store.audit(admin_id="a2")), 1)
        self.assertEqual(len(self.store.audit(since="2026-12-02")), 1)

    def test_account_status(self) -> None:
        self.assertIsNone(self.store.account_status("u1"))
        self.store.set_account_status("u1", "suspended", "admin-1", reason="spam", until="2099-01-01T00:00:00+00:00")
        row = self.store.account_status("u1")
        self.assertEqual((row["status"], row["reason"], row["updated_by"]), ("suspended", "spam", "admin-1"))
        self.store.set_account_status("u1", "active", "admin-1")
        self.assertEqual(self.store.account_status("u1")["status"], "active")
        self.store.delete_user("u1")
        self.assertIsNone(self.store.account_status("u1"))

    def test_postgres_dates_come_back_as_text_like_sqlite(self) -> None:
        from datetime import date, datetime, timezone

        row = MemoryStore._row({"day": date(2026, 12, 2), "at": datetime(2026, 12, 2, 4, 5, tzinfo=timezone.utc)})
        self.assertEqual(row, {"day": "2026-12-02", "at": "2026-12-02T04:05:00+00:00"})

    def test_sqlite_has_every_table(self) -> None:
        self.assertEqual(self.store.missing_tables(["admin_audit", "account_status", "daily_usage"]), [])
        self.assertEqual(self.store.missing_tables(["nope"]), ["nope"])
        self.assertEqual(self.store.kind, "sqlite")


class AuditTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "admin_audit.log"
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        patch = mock.patch.object(audit, "LOG", self.file)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(audit.configure, None)

    def test_with_a_store_entries_go_to_the_table_and_old_file_entries_stay_readable(self) -> None:
        self.file.write_text(json.dumps({"at": "2026-11-30T09:00:00+05:30", "admin": "old", "via": "token",
                                         "email": None, "action": "rule.decide", "detail": {}}) + "\n")
        audit.configure(self.store)
        audit.record(ADMIN, "user.suspend", {"days": 7}, target_user="u1", reason="abuse")
        self.assertEqual(len(self.file.read_text().splitlines()), 1)               # nothing new in the file
        entries = audit.recent()
        self.assertEqual([e["action"] for e in entries], ["user.suspend", "rule.decide"])
        self.assertEqual((entries[0]["target_user"], entries[0]["reason"]), ("u1", "abuse"))
        self.assertEqual([e["action"] for e in audit.recent(action="user.*")], ["user.suspend"])

    def test_a_failed_database_write_falls_back_to_the_file(self) -> None:
        broken = mock.Mock()
        broken.add_audit.side_effect = RuntimeError("database down")
        broken.audit.side_effect = RuntimeError("database down")
        audit.configure(broken)
        with self.assertLogs("campusyamu.admin_api.audit", "WARNING"):
            audit.record(ADMIN, "user.role", {"role": "admin"}, target_user="u1", reason="r")
        self.assertEqual(json.loads(self.file.read_text())["action"], "user.role")
        with self.assertLogs("campusyamu.admin_api.audit", "WARNING"):
            self.assertEqual([e["action"] for e in audit.recent()], ["user.role"])

    def test_without_a_store_it_is_the_file_as_before(self) -> None:
        audit.record(ADMIN, "book.upload", {"name": "x.pdf"})
        self.assertEqual(audit.recent()[0]["action"], "book.upload")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class SupabaseAdminTests(unittest.TestCase):
    def test_off_without_the_secret_key(self) -> None:
        client = sa.SupabaseAdmin(url=URL, key="")
        self.assertFalse(client.enabled)
        with self.assertRaises(sa.SupabaseAdminError) as caught:
            client.get_user("u1")
        self.assertEqual(caught.exception.status, 503)
        self.assertIn("SUPABASE_SECRET_KEY", str(caught.exception))

    def test_requests_and_app_metadata_merge(self) -> None:
        sent = []

        def urlopen(req, timeout):
            sent.append((req.get_method(), req.full_url, req.get_header("Apikey"), req.data))
            if req.get_method() == "GET":
                return FakeResponse(json.dumps({"id": "u1", "app_metadata": {"provider": "google"}}).encode())
            return FakeResponse(b'{"id": "u1"}')

        client = sa.SupabaseAdmin(url=URL, key="sb_secret_x")
        with mock.patch.object(sa.urllib.request, "urlopen", urlopen):
            client.set_app_metadata("u1", {"role": "admin"})
            client.ban("u1")
            client.unban("u1")
            self.assertEqual(client.check(), "ok")
        self.assertEqual(sent[0][:3], ("GET", f"{URL}/auth/v1/admin/users/u1", "sb_secret_x"))
        self.assertEqual(json.loads(sent[1][3]), {"app_metadata": {"provider": "google", "role": "admin"}})
        self.assertEqual(json.loads(sent[2][3]), {"ban_duration": sa.FOREVER})
        self.assertEqual(json.loads(sent[3][3]), {"ban_duration": "none"})
        self.assertIn("/admin/users?page=1&per_page=1", sent[4][1])

    def test_errors_carry_supabase_s_message(self) -> None:
        def urlopen(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b'{"msg": "Invalid API key"}'))

        with mock.patch.object(sa.urllib.request, "urlopen", urlopen):
            self.assertEqual(sa.SupabaseAdmin(url=URL, key="bad").check(), "Supabase: Invalid API key")

    def test_the_legacy_service_role_name_works(self) -> None:
        with mock.patch.dict(os.environ, {"SUPABASE_SECRET_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": "legacy"}):
            self.assertEqual(sa.secret_key(), "legacy")


class FakeUserAdmin:
    def __init__(self, enabled=True, answer="ok"):
        self.enabled, self.answer = enabled, answer

    def check(self):
        return self.answer


class AdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = temp_store(self)
        self.addCleanup(audit.configure, None)

    def client(self, store, user_admin, auth=None):
        auth = auth or AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN)
        return TestClient(create_admin_app(auth=auth, store=store, user_admin=user_admin), client=("10.0.0.5", 1))

    def test_health_says_which_database_and_if_user_admin_is_set(self) -> None:
        h = self.client(self.store, FakeUserAdmin()).get("/admin/v1/health").json()
        self.assertEqual((h["database"], h["user_admin"]), ("sqlite", True))
        h = self.client(None, FakeUserAdmin(enabled=False)).get("/admin/v1/health").json()
        self.assertEqual((h["database"], h["user_admin"]), (None, False))

    def test_setup_lists_what_to_fix(self) -> None:
        headers = {"Authorization": f"Bearer {TOKEN}"}
        r = self.client(self.store, FakeUserAdmin(enabled=False)).get("/admin/v1/setup", headers=headers).json()
        self.assertFalse(r["ready"])
        self.assertEqual(r["database"], {"kind": "sqlite", "reachable": True, "missing_tables": []})
        self.assertEqual(r["user_admin"], "not set")
        self.assertTrue(any("SUPABASE_SECRET_KEY is not set" in p for p in r["problems"]))
        self.assertTrue(any("Supabase is off" in p for p in r["problems"]))         # token-only sign-in here
        bad = self.client(self.store, FakeUserAdmin(answer="Supabase: Invalid API key"))
        self.assertIn("doesn't work: Supabase: Invalid API key",
                      " ".join(bad.get("/admin/v1/setup", headers=headers).json()["problems"]))
        self.assertEqual(self.client(self.store, FakeUserAdmin()).get("/admin/v1/setup").status_code, 401)

    def test_setup_is_ready_when_everything_is_there(self) -> None:
        auth = AdminAuth(supabase=SupabaseAuth(url=URL), token=TOKEN)
        r = self.client(self.store, FakeUserAdmin(), auth).get(
            "/admin/v1/setup", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        self.assertEqual((r["ready"], r["problems"], r["user_admin"]), (True, [], "ok"))

    def test_audit_endpoint_reads_the_table_with_filters(self) -> None:
        self.client(self.store, FakeUserAdmin())                                  # configures the audit log
        audit.record(ADMIN, "user.role", {"role": "admin"}, target_user="u1", reason="staff")
        audit.record(ADMIN, "rule.decide", {"id": "r1"})
        with mock.patch.object(audit, "LOG", Path(tempfile.gettempdir()) / "no-such-audit.log"):
            c = self.client(self.store, FakeUserAdmin())
            rows = c.get("/admin/v1/audit", params={"action": "user.*"},
                         headers={"Authorization": f"Bearer {TOKEN}"}).json()
        self.assertEqual([(r["action"], r["target_user"], r["reason"]) for r in rows], [("user.role", "u1", "staff")])


class Web:
    """A stand-in for the student API's service with a real (temporary) store."""

    def __init__(self, store):
        self.memory = SimpleNamespace(store=store)
        self.options = {"llm_available": False}

    def me(self, user):
        return {"user_id": user, "usage": {}}

    def close(self):
        pass


def token(sub="user-1"):
    claims = {"sub": sub, "aud": "authenticated", "role": "authenticated", "iss": f"{URL}/auth/v1",
              "exp": int(time.time()) + 600}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


class SuspendedAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = temp_store(self)
        self.app = create_app(lambda: Web(self.store), auth=SupabaseAuth(url=URL, jwt_secret=SECRET))

    def test_a_suspended_account_is_refused(self) -> None:
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/v1/me", headers=token()).status_code, 200)
            self.store.set_account_status("user-1", "suspended", "admin-1", reason="abuse")
            self.app.state.account_status.forget("user-1")                     # the cache would hold it a minute
            r = client.get("/v1/me", headers=token())
            self.assertEqual(r.status_code, 403)
            self.assertIn("This account is suspended", r.json()["errors"][0])
            self.assertEqual(client.get("/v1/me", headers=token("user-2")).status_code, 200)

    def test_a_suspension_that_has_run_out_lets_them_in(self) -> None:
        self.store.set_account_status("user-1", "suspended", "admin-1", until="2020-01-01T00:00:00+00:00")
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/v1/me", headers=token()).status_code, 200)

    def test_the_check_caches_and_fails_open(self) -> None:
        calls = []

        class Store:
            def account_status(self, user):
                calls.append(user)
                return {"status": "suspended", "until": "2099-01-01T00:00:00+00:00"}

        check = AccountStatusCheck(lambda: Store())
        self.assertIn("until 2099-01-01", check.blocked("u"))
        check.blocked("u")
        self.assertEqual(calls, ["u"])                                          # cached

        class Down:
            def account_status(self, user):
                raise RuntimeError("database down")

        with self.assertLogs("campusyamu.api.account_status", "WARNING"):
            self.assertIsNone(AccountStatusCheck(lambda: Down()).blocked("u"))


class ProductionGuardTests(unittest.TestCase):
    def test_production_needs_supabase_and_no_secret_key(self) -> None:
        with mock.patch.dict(os.environ, {"CAMPUSYAMU_ENV": "production", "SUPABASE_SECRET_KEY": "",
                                          "SUPABASE_SERVICE_ROLE_KEY": ""}):
            with self.assertRaises(RuntimeError) as caught:
                create_app(lambda: None, auth=SupabaseAuth(url=""))
            self.assertIn("needs SUPABASE_URL", str(caught.exception))
            with mock.patch.dict(os.environ, {"SUPABASE_SECRET_KEY": "sb_secret_x"}):
                with self.assertRaises(RuntimeError) as caught:
                    create_app(lambda: None, auth=SupabaseAuth(url=URL, jwt_secret=SECRET))
                self.assertIn("must not have SUPABASE_SECRET_KEY", str(caught.exception))
            app = create_app(lambda: Web(temp_store(self)), auth=SupabaseAuth(url=URL, jwt_secret=SECRET))
            self.assertIsNone(app.state.local_auth)
            with TestClient(app) as client:
                r = client.post("/v1/auth/signup", json={"email": "a@b.co", "password": "longpassword1",
                                                         "name": "A", "avatar": "fox"})
            self.assertEqual(r.status_code, 404)
            self.assertIn("Local accounts are off", r.json()["errors"][0])

    def test_development_keeps_local_accounts(self) -> None:
        with mock.patch.dict(os.environ, {"CAMPUSYAMU_ENV": ""}):
            self.assertIsNotNone(create_app(lambda: None, auth=SupabaseAuth(url="")).state.local_auth)


if __name__ == "__main__":
    unittest.main()
