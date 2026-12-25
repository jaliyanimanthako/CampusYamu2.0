"""Database round trips per student page. Each one costs ~74 ms from the server to Supabase, so these tests pin how many
a page makes: /v1/me, the saved list (GET and PUT) and a chat's history. Also: a search is saved after the student
has the answer, and the pages that read the saved search wait for that save first."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from campusyamu.api.limits import DailyLimits
from campusyamu.api.service import AdvisorService, PendingSaves
from campusyamu.memory import ChatMemory, MemoryStore, PostgresMemoryStore

ROOT = Path(__file__).resolve().parents[1]

REPORT = {"bands": {"safe": [{"uni_code": "008G"}, {"uni_code": "023G"}], "reach": [{"uni_code": "001A"}]},
          "rankings": {"distance": {"suggestions": [{"uni_code": "008G"}, {"uni_code": "014B"}]}}}


class CountingStore(MemoryStore):
    """Counts the SQL statements sent (each one is a round trip on Postgres)."""

    trips = 0

    def _sql(self, sql: str) -> str:
        self.trips += 1
        return super()._sql(sql)


class Trips(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = CountingStore(Path(tmp.name) / "m.db")
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.limits = DailyLimits(lambda: self.store, plan_cache_seconds=30)
        self.svc = svc
        self.store.save_results("u", {"stream": "Physical Science"}, REPORT, False)
        self.svc.me("u")                                     # first visit: makes the free plan, keeps the plan

    def count(self, fn, *args):
        self.store.trips = 0
        out = fn(*args)
        return self.store.trips, out

    def test_me_is_one_trip_once_the_plan_is_kept(self) -> None:
        trips, me = self.count(self.svc.me, "u")
        self.assertEqual(trips, 1)                           # today + month + bonus in one query
        self.assertEqual(me["usage"]["chat"]["used"], 0)

    def test_me_counts_what_was_used(self) -> None:
        self.svc.limits.record("u", "chat")
        self.svc.limits.record("u", "chat")
        self.assertEqual(self.svc.me("u")["usage"]["chat"]["used"], 2)

    def test_the_list_reads(self) -> None:
        real_results, real_codes = self.store.results, self.store.result_codes

        def whole_report(*_):
            raise AssertionError("the list pages read only the codes, not the whole saved report (~250 KB)")

        def codes(user_id):                                  # SQLite works them out from the report; Postgres in SQL
            self.store.results = real_results
            try:
                return real_codes(user_id)
            finally:
                self.store.results = whole_report

        self.store.results, self.store.result_codes = whole_report, codes
        trips, (status, body) = self.count(self.svc.save_course_list, "u", {"uni_codes": ["008G"], "base_version": 0})
        self.assertEqual(status, 200, body)
        self.assertEqual(trips, 4)                           # the list, the codes once, the write and its row
        self.assertEqual(body["not_in_results"], [])
        trips, body = self.count(self.svc.course_list, "u")
        self.assertEqual(body["uni_codes"], ["008G"])
        self.assertEqual(trips, 2)                           # the list, the codes

    def test_chat_history_is_one_trip(self) -> None:
        conv = self.store.ensure_conversation("u", {"uni_code": "008G", "course_code": "008",
                                                     "course_name": "Eng", "university": "Moratuwa"})
        self.store.add_messages(conv["id"], [{"role": "user", "content": f"q{i}"} for i in range(5)])
        trips, (status, body) = self.count(self.svc.chat_history, "u", "008G", None, 3)
        self.assertEqual((status, trips), (200, 1))
        self.assertEqual(([m["content"] for m in body["messages"]], body["has_more"]), (["q2", "q3", "q4"], True))
        trips, (status, body) = self.count(self.svc.chat_history, "u", "008G", body["messages"][0]["seq"], 3)
        self.assertEqual((trips, [m["content"] for m in body["messages"]], body["has_more"]), (1, ["q0", "q1"], False))
        trips, (status, _) = self.count(self.svc.chat_history, "u", "999X", None, 3)
        self.assertEqual((status, trips), (404, 1))


class PendingSavesTests(unittest.TestCase):
    def test_one_students_saves_run_in_order_and_readers_wait(self) -> None:
        saves = PendingSaves()
        self.addCleanup(saves.close)
        done: list[str] = []
        gate = threading.Event()

        def save(name: str, hold: bool) -> None:
            if hold:
                gate.wait(5)
            done.append(name)

        saves.submit("u", save, "first", True)               # slow
        saves.submit("u", save, "second", False)             # must still come after the first
        saves.submit("other", save, "other", False)          # another student is not held up
        time.sleep(0.2)
        self.assertEqual(done, ["other"])
        threading.Timer(0.2, gate.set).start()
        saves.wait("u")                                      # a reader waits for both
        self.assertEqual(done, ["other", "first", "second"])

    def test_nothing_pending_is_no_wait(self) -> None:
        saves = PendingSaves()
        self.addCleanup(saves.close)
        started = time.monotonic()
        saves.wait("nobody")
        self.assertLess(time.monotonic() - started, 0.05)

    def test_a_failed_save_does_not_block_the_next(self) -> None:
        saves = PendingSaves()
        self.addCleanup(saves.close)
        done: list[str] = []

        def boom() -> None:
            raise RuntimeError("database down")

        saves.submit("u", boom)
        saves.submit("u", done.append, "next")
        saves.wait("u")
        self.assertEqual(done, ["next"])


class SaveAfterAnswerTests(unittest.TestCase):
    """The service: run() hands the save over; results() and the list wait for it."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        gate = self.gate = threading.Event()

        class SlowStore(MemoryStore):
            def save_results(self, *args, **kwargs):
                gate.wait(5)
                return super().save_results(*args, **kwargs)

        self.store = SlowStore(Path(tmp.name) / "m.db")
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        self.svc = svc
        self.addCleanup(svc.flush)

    def test_results_wait_for_the_save(self) -> None:
        self.svc._save_later("u", {"stream": "Arts"}, REPORT, False)
        self.assertIsNone(self.store.results("u"))           # not saved yet: the student already has it
        threading.Timer(0.2, self.gate.set).start()
        status, body = self.svc.results("u")                 # waits, then sees this search
        self.assertEqual(status, 200)
        self.assertEqual(body["form"], {"stream": "Arts"})

    def test_the_list_checks_against_the_new_search(self) -> None:
        self.svc._save_later("u", {"stream": "Arts"}, REPORT, False)
        threading.Timer(0.2, self.gate.set).start()
        status, body = self.svc.save_course_list("u", {"uni_codes": ["014B"], "base_version": 0})
        self.assertEqual(status, 200, body)


class StoreContract:
    """The one-query reads behave the same on SQLite and Postgres."""

    store: MemoryStore

    def user(self) -> str:
        import uuid

        return str(uuid.uuid4())

    def test_usage_overview(self) -> None:
        user, other = self.user(), self.user()
        for day, action in (("2026-12-01", "chat"), ("2026-12-24", "chat"), ("2026-12-25", "chat"),
                            ("2026-12-25", "chat"), ("2026-12-25", "research"), ("2026-11-30", "chat")):
            self.store.add_usage(user, action, day)
        self.store.add_usage(other, "chat", "2026-12-25")
        self.store.add_quota_grant(user, "chat", 5, "2027-01-01T00:00:00+00:00", "test", "admin")
        self.store.add_quota_grant(user, "chat", 3, "2027-01-01T00:00:00+00:00", "test", "admin")
        self.store.add_quota_grant(user, "research", 9, "2026-12-01T00:00:00+00:00", "ran out", "admin")
        over = self.store.usage_overview(user, "2026-12-25", "2026-12-01", "2026-12-25T10:00:00+00:00")
        self.assertEqual(over, {"today": {"chat": 2, "research": 1}, "month": {"chat": 4, "research": 1},
                                "bonus": {"chat": 8}})
        self.assertEqual(over["today"], self.store.usage(user, "2026-12-25"))
        self.assertEqual(over["month"], self.store.usage_between(user, "2026-12-01", "2026-12-25"))
        self.assertEqual(self.store.usage_overview(self.user(), "2026-12-25", "2026-12-01", "2026-12-25T10:00:00+00:00"),
                         {"today": {}, "month": {}, "bonus": {}})

    def test_result_codes(self) -> None:
        user = self.user()
        self.assertIsNone(self.store.result_codes(user))                          # no search yet
        self.store.save_results(user, {"stream": "Arts"}, REPORT, False)
        self.assertEqual(self.store.result_codes(user), {"008G", "023G", "001A", "014B"})
        self.store.save_results(user, {"stream": "Arts"}, {"bands": {}, "rankings": {"x": None}}, False)
        self.assertEqual(self.store.result_codes(user), set())                    # a search with nothing in it

    def test_chat_page(self) -> None:
        user = self.user()
        self.assertEqual(self.store.chat_page(user, "008G", 3), (None, []))
        conv = self.store.ensure_conversation(user, {"uni_code": "008G", "course_code": "008", "course_name": "Eng",
                                                     "university": "Moratuwa"})
        self.assertEqual(self.store.chat_page(user, "008G", 3)[1], [])            # a chat with no messages yet
        seqs = self.store.add_messages(conv["id"], [{"role": "user", "content": f"q{i}", "sources": [{"id": i}]}
                                                    for i in range(5)])
        found, messages = self.store.chat_page(user, "008G", 3)
        self.assertEqual({k: found[k] for k in ("uni_code", "course_code", "course_name", "university")},
                         {"uni_code": "008G", "course_code": "008", "course_name": "Eng", "university": "Moratuwa"})
        self.assertEqual([m["seq"] for m in messages], seqs[2:])                  # the newest, oldest first
        self.assertEqual(messages[0]["sources"], [{"id": 2}])
        self.assertEqual([m["content"] for m in self.store.chat_page(user, "008G", 3, before=seqs[2])[1]], ["q0", "q1"])
        self.assertEqual(self.store.chat_page(self.user(), "008G", 3), (None, []))  # another student's chat: none


class SqliteStoreTests(StoreContract, unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")


@unittest.skipUnless(os.getenv("CAMPUSYAMU_TEST_PG_URL"), "set CAMPUSYAMU_TEST_PG_URL to a throwaway Postgres")
class PostgresStoreTests(StoreContract, unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.url = os.environ["CAMPUSYAMU_TEST_PG_URL"]
        with psycopg.connect(cls.url, autocommit=True) as conn:
            conn.execute("create schema if not exists auth")
            conn.execute("create table if not exists auth.users (id uuid primary key)")
            for migration in sorted((ROOT / "supabase/migrations").glob("*.sql")):
                conn.execute(migration.read_text())
        cls.store = PostgresMemoryStore(cls.url)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.store.close()

    def user(self) -> str:
        import psycopg

        user = super().user()
        with psycopg.connect(self.url, autocommit=True) as conn:
            conn.execute("insert into auth.users (id) values (%s)", (user,))
        return user


if __name__ == "__main__":
    unittest.main()
