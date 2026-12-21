"""The student's saved list of courses (their final list): the store, the service rules and the endpoints.

The Postgres store tests run only when CAMPUSYAMU_TEST_PG_URL points at a throwaway Postgres (like test_chat_memory)."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from campusyamu.api import create_app
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.service import MAX_LIST, AdvisorService, report_uni_codes
from campusyamu.memory import ChatMemory, MemoryStore, PostgresMemoryStore

ROOT = Path(__file__).resolve().parents[1]
REPORT = {"bands": {"safe": [{"uni_code": "008G"}, {"uni_code": "023G"}], "reach": [{"uni_code": "001A"}]},
          "rankings": {"distance": {"suggestions": [{"uni_code": "008G"}, {"uni_code": "014B"}]}, "x": None}}


class StoreContract:
    store: MemoryStore

    def user(self) -> str:
        return str(uuid.uuid4())

    def test_nothing_saved_yet(self) -> None:
        self.assertIsNone(self.store.course_list(self.user()))

    def test_first_save_then_replace_counts_versions(self) -> None:
        user = self.user()
        first = self.store.save_course_list(user, ["008G", "023G"], 0)
        self.assertEqual((first["uni_codes"], first["version"]), (["008G", "023G"], 1))
        second = self.store.save_course_list(user, ["023G", "008G", "001A"], 1)
        self.assertEqual((second["uni_codes"], second["version"]), (["023G", "008G", "001A"], 2))
        self.assertEqual(self.store.course_list(user)["uni_codes"], ["023G", "008G", "001A"])   # the order is kept

    def test_a_stale_save_changes_nothing(self) -> None:
        user = self.user()
        self.store.save_course_list(user, ["008G"], 0)
        self.store.save_course_list(user, ["008G", "023G"], 1)                    # now version 2
        self.assertIsNone(self.store.save_course_list(user, ["001A"], 1))         # started from version 1
        self.assertIsNone(self.store.save_course_list(user, ["001A"], 0))         # thinks nothing is saved
        self.assertEqual(self.store.course_list(user)["uni_codes"], ["008G", "023G"])

    def test_two_saves_from_the_same_version_only_one_wins(self) -> None:
        user = self.user()
        results = []

        def save(codes):
            results.append(self.store.save_course_list(user, codes, 0))

        threads = [threading.Thread(target=save, args=(["008G"],)), threading.Thread(target=save, args=(["023G"],))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(r is None for r in results), [False, True])
        self.assertEqual(self.store.course_list(user)["version"], 1)

    def test_lists_are_per_student_and_deletable(self) -> None:
        a, b = self.user(), self.user()
        self.store.save_course_list(a, ["008G"], 0)
        self.store.save_course_list(b, ["023G"], 0)
        self.assertTrue(self.store.delete_course_list(a))
        self.assertFalse(self.store.delete_course_list(a))
        self.assertIsNone(self.store.course_list(a))
        self.assertEqual(self.store.course_list(b)["uni_codes"], ["023G"])
        self.assertEqual(self.store.save_course_list(a, ["001A"], 0)["version"], 1)   # starts over

    def test_deleting_the_student_deletes_the_list(self) -> None:
        user = self.user()
        self.store.save_course_list(user, ["008G"], 0)
        self.store.delete_user(user)
        self.assertIsNone(self.store.course_list(user))


class SQLiteStoreTests(StoreContract, unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "memory.db")


@unittest.skipUnless(os.getenv("CAMPUSYAMU_TEST_PG_URL"), "set CAMPUSYAMU_TEST_PG_URL to a throwaway Postgres")
class PostgresStoreTests(StoreContract, unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        url = os.environ["CAMPUSYAMU_TEST_PG_URL"]
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("create schema if not exists auth")
            conn.execute("create table if not exists auth.users (id uuid primary key)")
            for migration in sorted((ROOT / "supabase/migrations").glob("*.sql")):
                conn.execute(migration.read_text())
        cls.store = PostgresMemoryStore(url)
        cls.url = url

    @classmethod
    def tearDownClass(cls) -> None:
        cls.store.close()

    def user(self) -> str:
        import psycopg

        user = str(uuid.uuid4())
        with psycopg.connect(self.url, autocommit=True) as conn:
            conn.execute("insert into auth.users (id) values (%s)", (user,))
        return user


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        self.svc = svc
        self.store.save_results("u", {"stream": "Physical Science"}, REPORT, False)

    def save(self, codes, base=0, user="u"):
        return self.svc.save_course_list(user, {"uni_codes": codes, "base_version": base})

    def test_the_codes_of_a_report(self) -> None:
        self.assertEqual(report_uni_codes(REPORT), {"008G", "023G", "001A", "014B"})
        self.assertEqual(report_uni_codes({}), set())

    def test_empty_before_the_first_save_never_an_error(self) -> None:
        self.assertEqual(self.svc.course_list("u"), {"uni_codes": [], "version": 0, "updated_at": None,
                                                     "not_in_results": []})

    def test_save_and_read_back_in_order(self) -> None:
        status, data = self.save(["023G", "008G", "014B"])
        self.assertEqual((status, data["version"], data["uni_codes"]), (200, 1, ["023G", "008G", "014B"]))
        self.assertEqual(self.svc.course_list("u")["uni_codes"], ["023G", "008G", "014B"])
        status, data = self.save(["008G", "023G"], base=1)
        self.assertEqual((status, data["version"]), (200, 2))

    def test_codes_outside_the_students_results_are_refused(self) -> None:
        status, data = self.save(["008G", "999X"])
        self.assertEqual(status, 400)
        self.assertIn("999X", data["errors"][0])
        self.assertIsNone(self.store.course_list("u"))

    def test_no_search_yet_means_no_list(self) -> None:
        status, data = self.save(["008G"], user="nobody")
        self.assertEqual(status, 400)
        self.assertIn("run a search first", data["errors"][0])
        self.assertEqual(self.save([], user="nobody")[0], 200)                     # clearing needs no results

    def test_repeated_codes_and_the_size_cap(self) -> None:
        status, data = self.save(["008G", "023G", "008G"])
        self.assertEqual(status, 400)
        self.assertIn("008G", data["errors"][0])
        status, data = self.save([f"C{i:03d}" for i in range(MAX_LIST + 1)])
        self.assertEqual(status, 400)
        self.assertIn(str(MAX_LIST), data["errors"][0])
        self.assertEqual(self.save([" "])[0], 400)
        self.assertEqual(self.save(["x" * 21])[0], 400)

    def test_surrounding_spaces_are_ignored(self) -> None:
        self.assertEqual(self.save([" 008G ", "023G\n"])[1]["uni_codes"], ["008G", "023G"])

    def test_a_stale_screen_gets_409_with_the_current_list(self) -> None:
        self.save(["008G"])
        self.save(["008G", "023G"], base=1)                                        # another tab, now version 2
        status, data = self.save(["001A"], base=1)
        self.assertEqual(status, 409)
        self.assertEqual((data["current"]["version"], data["current"]["uni_codes"]), (2, ["008G", "023G"]))
        self.assertEqual(self.save(["001A"], base=0)[0], 409)                      # thinks nothing is saved
        self.assertEqual(self.store.course_list("u")["uni_codes"], ["008G", "023G"])

    def test_saving_the_same_list_again_is_not_a_change(self) -> None:
        self.save(["008G", "023G"])
        status, data = self.save(["008G", "023G"], base=1)
        self.assertEqual((status, data["version"]), (200, 1))
        status, data = self.save(["008G", "023G"], base=0)                         # a retry that lost the answer
        self.assertEqual((status, data["version"]), (200, 1))

    def test_reordering_is_a_change(self) -> None:
        self.save(["008G", "023G"])
        self.assertEqual(self.save(["023G", "008G"], base=1)[1]["version"], 2)

    def test_a_new_search_keeps_the_list_and_flags_what_it_lost(self) -> None:
        self.save(["008G", "023G", "001A"])
        newer = {"bands": {"safe": [{"uni_code": "008G"}]}}
        self.store.save_results("u", {"stream": "Arts"}, newer, False)
        data = self.svc.course_list("u")
        self.assertEqual((data["uni_codes"], data["not_in_results"]), (["008G", "023G", "001A"], ["023G", "001A"]))
        status, data = self.save(["001A", "008G", "023G"], base=1)                  # reordering what is flagged is fine
        self.assertEqual((status, data["version"]), (200, 2))
        status, data = self.save(["008G", "014B"], base=2)                          # a new code must be in the results
        self.assertEqual(status, 400)
        self.assertEqual(self.save(["008G"], base=2)[0], 200)                       # removing the flagged ones is fine

    def test_delete_clears_and_repeats_safely(self) -> None:
        self.save(["008G"])
        self.assertEqual(self.svc.delete_course_list("u"), (200, {"deleted": "list"}))
        self.assertEqual(self.svc.delete_course_list("u"), (200, {"deleted": "list"}))
        self.assertEqual(self.svc.course_list("u")["version"], 0)

    def test_students_do_not_see_each_others_lists(self) -> None:
        self.store.save_results("v", {}, REPORT, False)
        self.save(["008G"])
        self.assertEqual(self.svc.course_list("v")["uni_codes"], [])


class EndpointTests(unittest.TestCase):
    URL, SECRET = "https://proj.supabase.co", "test-secret-that-is-long-enough-for-hs256"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        svc = object.__new__(AdvisorService)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.options = {"llm_available": True}
        svc.warm = {}
        svc.warm_up = lambda: {}
        svc.close = lambda: None
        self.store.save_results("user-1", {}, REPORT, False)
        self.app = create_app(lambda: svc, auth=SupabaseAuth(url=self.URL, jwt_secret=self.SECRET))

    def token(self, user="user-1"):
        import jwt

        claims = {"sub": user, "aud": "authenticated", "role": "authenticated", "iss": f"{self.URL}/auth/v1",
                  "exp": int(time.time()) + 600}
        return {"Authorization": "Bearer " + jwt.encode(claims, self.SECRET, algorithm="HS256")}

    def test_get_put_delete(self) -> None:
        with TestClient(self.app) as client:
            h = self.token()
            self.assertEqual(client.get("/v1/me/list", headers=h).json()["version"], 0)
            r = client.put("/v1/me/list", json={"uni_codes": ["023G", "008G"], "base_version": 0}, headers=h)
            self.assertEqual((r.status_code, r.json()["version"], r.json()["uni_codes"]), (200, 1, ["023G", "008G"]))
            self.assertEqual(client.get("/v1/me/list", headers=h).json()["uni_codes"], ["023G", "008G"])
            self.assertEqual(client.delete("/v1/me/list", headers=h).json(), {"deleted": "list"})
            self.assertEqual(client.get("/v1/me/list", headers=h).json()["uni_codes"], [])

    def test_errors_keep_the_errors_shape(self) -> None:
        with TestClient(self.app) as client:
            h = self.token()
            bad = client.put("/v1/me/list", json={"uni_codes": ["999X"], "base_version": 0}, headers=h)
            self.assertEqual((bad.status_code, list(bad.json())), (400, ["errors"]))
            client.put("/v1/me/list", json={"uni_codes": ["008G"], "base_version": 0}, headers=h)
            stale = client.put("/v1/me/list", json={"uni_codes": ["023G"], "base_version": 0}, headers=h)
            self.assertEqual(stale.status_code, 409)
            self.assertEqual(stale.json()["current"]["uni_codes"], ["008G"])
            for body in ({"uni_codes": ["008G"]}, {"uni_codes": "008G", "base_version": 0},
                         {"uni_codes": ["008G"], "base_version": -1},
                         {"uni_codes": [f"C{i}" for i in range(126)], "base_version": 1}):
                r = client.put("/v1/me/list", json=body, headers=h)
                self.assertEqual((r.status_code, list(r.json())), (422, ["errors"]), body)

    def test_sign_in_is_required_and_the_student_comes_from_the_token(self) -> None:
        with TestClient(self.app) as client:
            for call in (lambda: client.get("/v1/me/list"), lambda: client.delete("/v1/me/list"),
                         lambda: client.put("/v1/me/list", json={"uni_codes": [], "base_version": 0})):
                self.assertEqual(call().status_code, 401)
            client.put("/v1/me/list", json={"uni_codes": ["008G"], "base_version": 0}, headers=self.token())
            other = client.get("/v1/me/list", headers=self.token("user-2"))
            self.assertEqual(other.json()["uni_codes"], [])
            sneaky = client.put("/v1/me/list", json={"uni_codes": ["008G"], "base_version": 0, "user_id": "user-1"},
                                headers=self.token("user-2"))
            self.assertEqual(sneaky.status_code, 400)                  # user-2 has no search, user_id is not read


if __name__ == "__main__":
    unittest.main()
