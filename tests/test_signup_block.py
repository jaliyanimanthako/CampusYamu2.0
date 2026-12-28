"""Supabase refuses new accounts while sign-ups are paused (the "Before User Created" hook, a Postgres function).

Runs only when CAMPUSYAMU_TEST_PG_URL points at a throwaway database (see test_chat_memory.py)."""

from __future__ import annotations

import os
import unittest

from campusyamu.memory import PostgresMemoryStore
from tests.pg_database import migrate

EVENT = '{"user": {"email": "new@example.com", "app_metadata": {"provider": "google"}}}'


@unittest.skipUnless(os.getenv("CAMPUSYAMU_TEST_PG_URL"), "set CAMPUSYAMU_TEST_PG_URL to a throwaway Postgres")
class SignupBlockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.db = psycopg.connect(os.environ["CAMPUSYAMU_TEST_PG_URL"], autocommit=True)
        migrate(cls.db)
        migrate(cls.db)                                                 # running it twice is fine
        cls.store = PostgresMemoryStore(os.environ["CAMPUSYAMU_TEST_PG_URL"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls.store.close()
        cls.db.close()

    def setUp(self) -> None:
        self.db.execute("delete from app_flags")
        self.addCleanup(self.db.execute, "delete from app_flags")
        self.addCleanup(self.db.execute, "reset role")

    def ask(self, role: str = "supabase_auth_admin") -> dict:
        self.db.execute(f"set role {role}")
        try:
            return self.db.execute("select public.refuse_signups_while_paused(%s::jsonb)", (EVENT,)).fetchone()[0]
        finally:
            self.db.execute("reset role")

    def pause(self, value: object) -> None:
        self.store.set_flag("signups", value, "admin")                  # as the admin panel saves it

    def test_follows_the_switch(self) -> None:
        self.assertEqual(self.ask(), {})
        self.pause({"paused": True, "since": "2026-12-28T00:00:00+00:00"})
        error = self.ask()["error"]
        self.assertEqual(error["http_code"], 403)
        self.assertIn("sign-ups are paused", error["message"])          # frontend/src/auth/redirectError.ts looks for it
        self.pause({"paused": False, "since": None})
        self.assertEqual(self.ask(), {})

    def test_a_fault_lets_the_signup_through(self) -> None:
        for odd in (None, [], "paused", {"paused": "maybe"}):
            self.pause(odd)
            self.assertEqual(self.ask(), {}, odd)
        self.pause({"paused": True})
        self.db.execute("revoke select on app_flags from supabase_auth_admin")
        try:
            self.assertEqual(self.ask(), {})
        finally:
            self.db.execute("grant select on app_flags to supabase_auth_admin")
        self.assertIn("error", self.ask())

    def test_nobody_else_gets_in(self) -> None:
        for role in ("anon", "authenticated"):
            with self.assertRaisesRegex(Exception, "permission denied"):
                self.ask(role)
        self.pause({"paused": True})
        self.store.set_flag("maintenance", {"on": False}, "admin")
        self.db.execute("set role supabase_auth_admin")
        self.assertEqual(self.db.execute("select key from app_flags").fetchall(), [("signups",)])
        with self.assertRaisesRegex(Exception, "permission denied"):
            self.db.execute("update app_flags set value = '{}'")


if __name__ == "__main__":
    unittest.main()
