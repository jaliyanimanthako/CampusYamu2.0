"""Account sharing, stage 1 (measure only): the results fingerprints, the search_prints table, the step after a saved
search, and the admin list of accounts that searched for several students. Temporary SQLite only; no network."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import create_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.api.account_sharing import prints
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.service import AdvisorService
from campusyamu.memory import MemoryStore

from tests.test_admin_users import ANNA, BOSS, KAMAL, SECRET, TOKEN, URL, FakeSupabase, Store, admin_token
from tests.test_api_service import FORM

AL = [{"subject": "Combined Mathematics", "grade": "A"}, {"subject": "Physics", "grade": "B"},
      {"subject": "Chemistry", "grade": "C"}]
STUDENT = {"stream": "Physical Science", "al": AL, "z_score": 1.5612, "admission_district": "Kandy", "cgt": 60}


def student(**changes):
    return {**STUDENT, **changes}


class PrintTests(unittest.TestCase):
    def test_same_results_typed_differently_give_the_same_prints(self) -> None:
        retyped = {"stream": " physical  science ", "z_score": "1.5612", "admission_district": "KANDY",
                   "al": [{"subject": "chemistry", "grade": "c"}, {"subject": "Physics", "grade": "B "},
                          {"subject": "combined mathematics", "grade": "A"}, {"subject": "", "grade": "A"}]}
        self.assertEqual(prints(STUDENT), prints(retyped))

    def test_what_is_left_out_does_not_change_them(self) -> None:
        same = student(cgt=9, home_town="Galle", ol=[{"subject": "English", "grade": "A"}], preferences="medicine")
        self.assertEqual(prints(same), prints(STUDENT))

    def test_grades_or_z_score_change_the_profile_only(self) -> None:
        profile, core = prints(STUDENT)
        for other in (student(z_score=1.9), student(al=[{**AL[0], "grade": "B"}, *AL[1:]]), student(z_score=None)):
            self.assertNotEqual(prints(other)[0], profile)
            self.assertEqual(prints(other)[1], core)

    def test_subjects_stream_or_district_change_both(self) -> None:
        profile, core = prints(STUDENT)
        for other in (student(admission_district="Galle"), student(stream="Arts"),
                      student(al=[{"subject": "ICT", "grade": "A"}, *AL[1:]])):
            self.assertNotEqual(prints(other)[0], profile)
            self.assertNotEqual(prints(other)[1], core)

    def test_nothing_to_go_by(self) -> None:
        self.assertIsNone(prints({"stream": "Arts"}))
        self.assertIsNone(prints({"al": "not a list of subjects"}))
        self.assertEqual(len(prints(student(z_score="abc"))[0]), 16)          # a bad Z-score is just left out

    def test_only_hashes_are_kept(self) -> None:
        profile, core = prints(STUDENT)
        for text in ("kandy", "physics", "1.5612"):
            self.assertNotIn(text, profile + core)


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        self.path = Path(tmp.name) / "m.db"

    def note(self, user, form):
        self.store.note_search_print(user, *prints(form))

    def test_counts_profiles_cores_and_searches(self) -> None:
        for _ in range(3):
            self.note("one-student", STUDENT)                                 # the same results again and again
        self.note("one-student", student(z_score=1.7))                       # trying "what if"
        self.note("many", STUDENT)
        self.note("many", student(admission_district="Galle"))
        self.note("many", student(stream="Arts", al=[{"subject": "History", "grade": "A"}, *AL[1:]]))
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        rows = {r["user_id"]: r for r in self.store.shared_accounts(since, min_profiles=2)}
        self.assertEqual((rows["many"]["profiles"], rows["many"]["cores"], rows["many"]["searches"]), (3, 3, 3))
        self.assertEqual((rows["one-student"]["profiles"], rows["one-student"]["cores"],
                          rows["one-student"]["searches"]), (2, 1, 4))
        self.assertEqual([r["user_id"] for r in self.store.shared_accounts(since, min_profiles=2)],
                         ["many", "one-student"])                             # most different students first
        self.assertEqual([r["user_id"] for r in self.store.shared_accounts(since, min_profiles=3)], ["many"])
        self.assertEqual(len(self.store.shared_accounts(since, min_profiles=2, limit=1)), 1)

    def test_only_profiles_seen_in_the_window_count(self) -> None:
        self.note("old", STUDENT)
        self.note("old", student(z_score=1.1))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE search_prints SET last_seen = '2025-01-01T00:00:00+00:00'")
        since = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
        self.assertEqual(self.store.shared_accounts(since, min_profiles=2), [])
        self.note("old", STUDENT)                                             # seen again now
        self.note("old", student(z_score=1.1))
        self.assertEqual(self.store.shared_accounts(since, min_profiles=2)[0]["searches"], 4)


class AfterSearchTests(unittest.TestCase):
    """A signed-in search saves the results and then notes the prints; a missing table must not lose the save."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.web = AdvisorService()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.web.finder.close()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.old_store = self.web.memory._store
        self.addCleanup(setattr, self.web.memory, "_store", self.old_store)

    def test_a_search_notes_its_prints(self) -> None:
        store = self.web.memory._store = MemoryStore(self.tmp / "m.db")
        status, _ = self.web.run(FORM, user_id="u1")
        self.assertEqual(status, 200)
        self.web._settled("u1")                                                # saved after the answer
        self.assertIsNotNone(store.results("u1"))
        rows = store.shared_accounts("2000-01-01", min_profiles=1)
        self.assertEqual([(r["user_id"], r["searches"]) for r in rows], [("u1", 1)])
        self.web.run(FORM)                                                    # signed out: nothing kept
        self.assertEqual(store.shared_accounts("2000-01-01", min_profiles=1)[0]["searches"], 1)

    def test_without_the_table_the_search_is_still_saved(self) -> None:
        class NoPrintsTable(MemoryStore):
            def note_search_print(self, *args):
                raise RuntimeError('relation "search_prints" does not exist')

        store = self.web.memory._store = NoPrintsTable(self.tmp / "m.db")
        with self.assertLogs("campusyamu.api.service", "WARNING") as logs:
            status, data = self.web.run(FORM, user_id="u1")
            self.web._settled("u1")
        self.assertEqual(status, 200)
        self.assertIn("report", data)
        self.assertIsNotNone(store.results("u1"))
        self.assertIn("search fingerprint", logs.output[0])


class AdminSharingTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        self.addCleanup(audit.configure, None)
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        self.client = TestClient(create_app(auth=auth, store=self.store, user_admin=FakeSupabase(self.store)),
                                 client=("10.0.0.5", 1))

    def get(self, headers=None, **params):
        return self.client.get("/admin/v1/users/sharing", params=params,
                               headers=admin_token(BOSS) if headers is None else headers)

    def test_lists_accounts_with_several_students(self) -> None:
        for district in ("Kandy", "Galle", "Matara"):
            self.store.note_search_print(ANNA, *prints(student(admission_district=district)))
        self.store.note_search_print(KAMAL, *prints(STUDENT))
        self.store.note_search_print(KAMAL, *prints(student(z_score=1.8)))
        gone = "44444444-4444-4444-8444-444444444444"                         # an account deleted since
        for z in (1.1, 1.2, 1.3):
            self.store.note_search_print(gone, *prints(student(z_score=z)))
        r = self.get()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["min_profiles"], body["days"]), (3, 90))
        self.assertEqual([(a["user"]["id"], a["profiles"], a["cores"]) for a in body["accounts"]],
                         [(ANNA, 3, 3), (gone, 3, 1)])
        self.assertEqual(body["accounts"][0]["user"]["email"], "anna@example.com")
        self.assertEqual(body["accounts"][1]["user"], {"id": gone})
        self.assertEqual([a["user"]["id"] for a in self.get(min_profiles=2).json()["accounts"]], [ANNA, gone, KAMAL])

    def test_needs_an_admin_and_checks_its_inputs(self) -> None:
        self.assertEqual(self.get(headers={}).status_code, 401)
        self.assertEqual(self.get(headers=admin_token(ANNA, role="student")).status_code, 403)
        self.assertEqual(self.get(min_profiles=1).status_code, 422)
        self.assertEqual(self.get(days=0).status_code, 422)
        self.assertEqual(self.client.get(f"/admin/v1/users/{ANNA}", headers=admin_token(BOSS)).status_code, 200)

    def test_without_the_table(self) -> None:
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("DROP TABLE search_prints")
        r = self.get()
        self.assertEqual(r.status_code, 503)
        self.assertIn("run the search_prints migration", r.json()["errors"][0])


if __name__ == "__main__":
    unittest.main()
