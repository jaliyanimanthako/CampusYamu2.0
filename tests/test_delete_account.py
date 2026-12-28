"""DELETE /v1/me: a student deletes their own account and everything kept about them. Also: no API docs in production.

The Postgres tests run only when CAMPUSYAMU_TEST_PG_URL points at a throwaway database (see test_chat_memory.py)."""

from __future__ import annotations

import os
import re
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from campusyamu.api.app import create_app
from campusyamu.api.auth import AuthError, LocalAuthStore
from campusyamu.api.service import AdvisorService
from campusyamu.memory import ChatMemory, MemoryStore, PostgresMemoryStore

ROOT = Path(__file__).resolve().parents[1]
COURSE = {"course_code": "023", "uni_code": "023G", "course_name": "Architecture", "university": "University of Moratuwa"}
YES = {"confirm": "DELETE"}


class SupabaseStandIn:
    """Sign-in with Supabase switched on; the token is the user id."""

    enabled = True

    def user_id(self, token: str) -> str:
        if token == "bad":
            raise AuthError("Invalid sign-in token")
        return token

    def profile(self, token: str) -> dict:
        return {"display_name": None, "first_name": None}


class PostgresStandIn(MemoryStore):
    """SQLite that answers like the Supabase store."""

    kind = "postgres"
    answer: object = "deleted"

    def auth_user(self, user_id: str) -> dict:
        return {}

    def delete_account(self, user_id: str) -> str:
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer == "deleted":
            self.delete_user(user_id)
        return self.answer


def service_on(store: MemoryStore) -> AdvisorService:
    svc = object.__new__(AdvisorService)                        # without the heavy course finder
    svc.memory = ChatMemory(store, model="m", caller=lambda p: {}, background=False)
    svc.options = {"llm_available": False}                      # warm-up calls no AI
    return svc


def fill(store: MemoryStore, user: str) -> None:
    chat = store.ensure_conversation(user, COURSE)
    store.add_messages(chat["id"], [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}])
    store.change_facts(user, add=[{"fact": "lives in Kandy", "category": "location"}])
    store.save_results(user, {"stream": "Arts"}, {"bands": {"strong": [{"uni_code": "023G"}]}}, False)
    store.save_course_list(user, ["023G"], 0)
    store.add_usage(user, "chat", "2026-12-28")
    store.note_search_print(user, "p", "c")
    store.add_notification({"user_id": user, "kind": "message", "title_en": "Hi", "body_en": "Hello", "created_by": "a"})


class DeleteMeTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.store = PostgresStandIn(self.dir / "m.db")
        self.svc = service_on(self.store)
        self.client = self.open(SupabaseStandIn())
        for user in ("ann", "ben"):
            fill(self.store, user)

    def open(self, auth) -> TestClient:
        client = TestClient(create_app(lambda: self.svc, auth=auth), raise_server_exceptions=False)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def call(self, method: str, path: str, user: str | None = "ann", **kwargs):
        headers = {"Authorization": f"Bearer {user}"} if user else {}
        return self.client.request(method, path, headers=headers, **kwargs)

    def test_deletes_only_the_signed_in_student_and_refuses_their_token(self) -> None:
        r = self.call("DELETE", "/v1/me", json=YES)
        self.assertEqual((r.status_code, r.json()), (200, {"deleted": "account"}))
        self.assertIsNone(self.store.results("ann"))
        self.assertEqual(self.store.conversations("ann"), [])
        r = self.call("GET", "/v1/me/results")
        self.assertEqual((r.status_code, r.json()), (401, {"errors": ["This account has been deleted"]}))
        self.assertEqual(self.call("GET", "/v1/me/results", "ben").status_code, 200)       # the other student's stay
        self.assertEqual(len(self.store.conversations("ben")), 1)
        self.assertEqual(len(self.store.facts("ben")), 1)
        self.assertEqual([self.store.notifications(u)[1] for u in ("ann", "ben")], [0, 1])

    def test_nothing_happens_without_the_confirmation_or_a_sign_in(self) -> None:
        for body in ({}, {"json": {}}, {"json": {"confirm": "delete"}}, {"json": {"confirm": True}}):
            self.assertEqual(self.call("DELETE", "/v1/me", **body).status_code, 422, body)
        self.assertEqual(self.call("DELETE", "/v1/me", None, json=YES).status_code, 401)
        self.assertEqual(self.call("DELETE", "/v1/me", "bad", json=YES).status_code, 401)
        self.assertEqual(self.call("GET", "/v1/me/results").status_code, 200)

    def test_refused_or_failed_leaves_the_account_usable(self) -> None:
        for answer, status, words in (("admin", 403, "admin"), ("suspended", 403, "suspended"),
                                      (RuntimeError("database down"), 500, "Internal")):
            with self.subTest(answer):
                self.store.answer = answer
                r = self.call("DELETE", "/v1/me", json=YES)
                self.assertEqual(r.status_code, status)
                self.assertIn(words, r.json()["errors"][0])
                self.assertEqual(self.call("GET", "/v1/me/results").status_code, 200)

    def test_a_suspended_student_is_stopped_before_it(self) -> None:
        self.store.set_account_status("ann", "suspended", "admin")
        self.assertEqual(self.call("DELETE", "/v1/me", json=YES).status_code, 403)
        self.assertIsNotNone(self.store.results("ann"))

    def test_an_account_already_gone_is_fine(self) -> None:
        self.store.answer = "missing"
        self.assertEqual(self.call("DELETE", "/v1/me", json=YES).status_code, 200)

    def test_a_search_still_being_saved_goes_in_first(self) -> None:
        go, order = threading.Event(), []
        save, delete = self.store.save_results, self.store.delete_account

        def slow_save(*args):
            go.wait(5)
            save(*args)
            order.append("saved")

        def tracked_delete(user):
            order.append("deleted")
            return delete(user)

        with mock.patch.object(self.store, "save_results", slow_save), \
                mock.patch.object(self.store, "delete_account", tracked_delete):
            self.svc._save_later("ann", {"stream": "Arts"}, {"bands": {}}, False)
            threading.Timer(0.3, go.set).start()
            self.assertEqual(self.call("DELETE", "/v1/me", json=YES).status_code, 200)
        self.assertEqual(order, ["saved", "deleted"])
        self.assertIsNone(self.store.results("ann"))

    def test_supabase_sign_in_without_its_database_deletes_nothing(self) -> None:
        self.svc.memory = ChatMemory(MemoryStore(self.dir / "m.db"), model="m", caller=lambda p: {}, background=False)
        self.assertEqual(self.call("DELETE", "/v1/me", json=YES).status_code, 503)
        self.assertEqual(self.call("GET", "/v1/me/results").status_code, 200)

    def test_local_accounts(self) -> None:
        self.svc.memory = ChatMemory(MemoryStore(self.dir / "m.db"), model="m", caller=lambda p: {}, background=False)
        local = LocalAuthStore(self.dir / "accounts.db", secret="s" * 40)
        self.client = self.open(SimpleNamespace(enabled=False))
        self.client.app.state.local_auth = local
        made = local.signup("a@b.lk", "password1", "Ann")
        fill(self.store, made["user"]["id"])
        self.assertEqual(self.call("DELETE", "/v1/me", made["access_token"], json=YES).status_code, 200)
        self.assertIsNone(self.store.results(made["user"]["id"]))
        self.assertEqual(self.call("GET", "/v1/me/results", made["access_token"]).status_code, 401)
        with self.assertRaises(AuthError):
            local.signin("a@b.lk", "password1")
        self.assertNotEqual(local.signup("a@b.lk", "password1")["user"]["id"], made["user"]["id"])   # may come back


class CascadeTests(unittest.TestCase):
    def test_every_table_with_a_student_goes_with_the_account(self) -> None:
        """A new table with user_id must say ON DELETE CASCADE, or deleting an account would fail or leave data."""

        found = 0
        for migration in sorted((ROOT / "supabase/migrations").glob("*.sql")):
            for line in re.findall(r"^\s*user_id\s+uuid\b.*$", migration.read_text(), re.M | re.I):
                found += 1
                self.assertRegex(line, r"(?i)references auth\.users \(id\) on delete cascade", migration.name)
        self.assertGreaterEqual(found, 10)


class DocsInProductionTests(unittest.TestCase):
    def test_docs_only_in_development(self) -> None:
        paths = ("/docs", "/redoc", "/openapi.json")
        off = {"SUPABASE_SECRET_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": ""}
        with mock.patch.dict(os.environ, {"CAMPUSYAMU_ENV": "production", **off}):
            live = TestClient(create_app(lambda: None, auth=SupabaseStandIn()))
        self.assertEqual([live.get(p).status_code for p in paths], [404] * 3)
        self.assertEqual(live.get("/", follow_redirects=False).json(), {"name": "PodiGuide API"})
        self.assertEqual(live.get("/v1/health").status_code, 200)
        with mock.patch.dict(os.environ, {"CAMPUSYAMU_ENV": "", **off}):
            dev = TestClient(create_app(lambda: None, auth=SupabaseStandIn()))
        self.assertEqual([dev.get(p).status_code for p in paths], [200] * 3)
        self.assertEqual(dev.get("/", follow_redirects=False).headers["location"], "/docs")


@unittest.skipUnless(os.getenv("CAMPUSYAMU_TEST_PG_URL"), "set CAMPUSYAMU_TEST_PG_URL to a throwaway Postgres")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.db = psycopg.connect(os.environ["CAMPUSYAMU_TEST_PG_URL"], autocommit=True)
        cls.db.execute("create schema if not exists auth")
        cls.db.execute("create table if not exists auth.users (id uuid primary key)")
        cls.db.execute("alter table auth.users add column if not exists raw_app_meta_data jsonb")
        for migration in sorted((ROOT / "supabase/migrations").glob("*.sql")):
            cls.db.execute(migration.read_text())
        cls.store = PostgresMemoryStore(os.environ["CAMPUSYAMU_TEST_PG_URL"])
        cls.tables = [r[0] for r in cls.db.execute(
            "select table_name from information_schema.columns where table_schema = 'public' and column_name = 'user_id'")]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.store.close()
        cls.db.close()

    def student(self, meta: str = "{}") -> str:
        user = str(uuid.uuid4())
        self.db.execute("insert into auth.users (id, raw_app_meta_data) values (%s, %s)", (user, meta))
        fill(self.store, user)
        self.store.set_account_status(user, "active", "admin")
        self.store.add_quota_grant(user, "chat", 5, "2099-01-01T00:00:00+00:00", "test", "admin")
        self.db.execute("insert into plans (id, name, limits) values ('p', 'P', '{}') on conflict do nothing")
        self.store.add_subscription({"user_id": user, "plan_id": "p", "status": "active", "created_by": "admin",
                                     "current_period_end": "2099-01-01T00:00:00+00:00"})
        return user

    def rows(self, user: str) -> dict[str, int]:
        return {t: self.db.execute(f"select count(*) from {t} where user_id = %s", (user,)).fetchone()[0]
                for t in self.tables}

    def test_everything_goes_and_nothing_comes_back(self) -> None:
        user, other = self.student(), self.student()
        self.assertEqual({t for t, n in self.rows(user).items() if not n}, set())           # every table had something
        before, chat = self.rows(other), self.store.conversation(user, "023G")["id"]
        self.assertEqual(self.store.delete_account(user), "deleted")
        self.assertEqual(sum(self.rows(user).values()), 0)
        self.assertEqual(self.store.messages(chat), [])
        self.assertEqual(self.rows(other), before)
        for late in (lambda: self.store.save_results(user, {}, {}, False),
                     lambda: self.store.ensure_conversation(user, COURSE),
                     lambda: self.store.add_usage(user, "chat", "2026-12-28")):
            with self.assertRaisesRegex(Exception, "foreign key"):
                late()
        self.assertEqual(sum(self.rows(user).values()), 0)
        self.assertEqual(self.store.delete_account(user), "missing")

    def test_admins_and_suspended_accounts_are_refused(self) -> None:
        admin, suspended = self.student('{"role": "admin"}'), self.student()
        self.store.set_account_status(suspended, "suspended", "admin")
        for user, answer in ((admin, "admin"), (suspended, "suspended")):
            before = self.rows(user)
            self.assertEqual(self.store.delete_account(user), answer)
            self.assertEqual(self.rows(user), before)


if __name__ == "__main__":
    unittest.main()
