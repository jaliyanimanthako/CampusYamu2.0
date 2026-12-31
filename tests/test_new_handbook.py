"""A new handbook put in place while the student API runs: loaded without a restart, never mixed with the old one,
and results from the old one are marked out of date."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from campusyamu.api import service as service_module
from campusyamu.api.limits import DailyLimits
from campusyamu.api.service import BOOK_CHANGING, AdvisorService
from campusyamu.core import edition
from campusyamu.memory.store import MemoryStore

from test_api_service import FORM


class NewHandbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.web = AdvisorService()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.web.finder.close()

    def replaced(self, stamp: object):
        return mock.patch.object(edition, "fingerprint", return_value=(stamp,))

    def test_a_replaced_book_is_loaded_at_the_next_search(self) -> None:
        self.assertEqual(self.web.run(FORM)[0], 200)
        finder, handbook = self.web.finder, self.web.chat.handbook
        self.assertEqual(self.web.run(FORM)[0], 200)
        self.assertIs(self.web.finder, finder)                          # same files: nothing is read again
        with self.replaced("new book"), mock.patch.object(edition, "academic_year", return_value="2030/2031"):
            status, data = self.web.run(FORM)
            loaded = self.web.finder
            self.web.run(FORM)
            self.assertIs(self.web.finder, loaded)                      # once per change
        self.assertEqual((status, data["report"]["handbook_year"]), (200, "2030/2031"))
        self.assertIsNot(loaded, finder)
        self.assertIsNot(self.web.chat.handbook, handbook)
        self.assertIn("UGC 2030/2031 handbook", self.web.chat.system_prompt)

    def test_half_replaced_files_are_never_searched(self) -> None:
        with self.replaced("half"):
            with mock.patch.object(service_module.CourseFinder, "mismatched", return_value=["082D"]), \
                    self.assertLogs(service_module.log, "WARNING"):
                self.assertEqual(self.web.run(FORM), (503, {"errors": [BOOK_CHANGING]}))
                self.assertEqual(self.web.run(FORM)[0], 503)
            with mock.patch.object(service_module, "HandbookCourseIndex", side_effect=ValueError("being written")), \
                    self.assertLogs(service_module.log, "WARNING"):
                self.assertEqual(self.web.run(FORM)[0], 503)
            self.assertEqual(self.web.run(FORM)[0], 200)                # the files match now: open again by itself

    def test_the_live_files_are_from_one_book(self) -> None:
        self.assertEqual(self.web.finder.mismatched(), [])
        rows = [r for band in self.web.run(FORM)[1]["report"]["bands"].values() for r in band]
        self.assertTrue(rows and all(r["university"] for r in rows))


class OldResultsTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = MemoryStore(Path(folder.name) / "m.db")
        self.svc = object.__new__(AdvisorService)
        self.svc.memory = SimpleNamespace(store=self.store)
        self.svc.limits = DailyLimits(lambda: self.store, {"chat": 5, "ai_recommendations": 1, "research": 1})
        self.svc.options = {"llm_available": True, "preference_ai_available": True}
        self.svc.book_year = edition.academic_year()
        self.svc._current_book = lambda: True
        self.svc.pipeline = lambda *a: None
        patch = mock.patch.object(service_module, "run_pipeline", return_value={"report": {"bands": {}}})
        patch.start()
        self.addCleanup(patch.stop)

    def used(self) -> int:
        return self.svc.limits.status("u")["ai_recommendations"]["used"]

    def test_results_say_which_book_they_are_from(self) -> None:
        self.store.save_results("u", FORM, {"bands": {}}, False)          # saved before the year was kept
        self.assertTrue(self.svc.results("u")[1]["out_of_date"])
        self.store.save_results("u", FORM, {"bands": {}, "handbook_year": "2020/2021"}, False)
        self.assertTrue(self.svc.results("u")[1]["out_of_date"])
        self.assertEqual(self.svc.run(FORM, "u")[0], 200)
        saved = self.svc.results("u")[1]
        self.assertEqual((saved["out_of_date"], saved["handbook_year"]), (False, edition.academic_year()))

    def test_updating_old_results_is_not_counted_and_only_once(self) -> None:
        ai = {**FORM, "use_llm": True}
        self.svc.limits.record("u", "ai_recommendations")                 # today's one AI search is already used
        self.assertEqual(self.svc.run(ai, "u")[0], 429)                   # nothing saved: the usual limit
        self.store.save_results("u", FORM, {"bands": {}, "handbook_year": "2020/2021"}, True)
        self.assertEqual(self.svc.run(ai, "u")[0], 200)
        self.assertEqual(self.used(), 1)
        self.assertEqual(self.svc.run(ai, "u")[0], 429)                   # the results are new now


if __name__ == "__main__":
    unittest.main()
