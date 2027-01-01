from __future__ import annotations

import unittest

from campusyamu.core import edition
from campusyamu.agents.course_finder.finder import CourseFinder
from campusyamu.pipeline.graph import BAND_ORDER, build_pipeline, match_reports, rarely_selected, run_pipeline

STUDENT = dict(stream="Physical Science", al=["Combined Mathematics:A", "Physics:B", "Chemistry:C"],
               cgt=40, admission_district="Gampaha", home="Minuwangoda",
               ol=["Science:B", "English:B", "Maths:A"], z_score=1.56)


def _report(institution: str, year: str = "2024_2025", years: int = 5) -> dict:
    return {"institution": institution, "historical_summary": {"latest_academic_year": year},
            "comparison": {"years_compared": years}}


def _published(*values: str, institution: str = "University of Jaffna") -> list[dict]:
    """Cut-offs for the years up to 2024/2025, oldest first."""

    first = 2025 - len(values)
    return [{"institution": institution, "academic_year": f"{y}_{y + 1}", "z_score": v}
            for y, v in enumerate(values, first)]


class RarelySelectedTests(unittest.TestCase):
    def rare(self, matches: list[dict], latest: str = "2024_2025"):
        return rarely_selected("University of Jaffna", matches, latest)

    def test_five_latest_years_decide(self) -> None:
        found = self.rare(_published("1.2110", *["NQC"] * 5))
        self.assertEqual(found["years"][0], "2020_2021")
        self.assertEqual(found["last_selected"], ("2019_2020", "1.2110"))
        self.assertIsNone(self.rare(_published(*["NQC"] * 6))["last_selected"])

    def test_anything_less_is_not_rare(self) -> None:
        self.assertIsNone(self.rare(_published(*["NQC"] * 4)))                      # too few years published
        self.assertIsNone(self.rare(_published(*["NQC"] * 5, "0.9")))              # selected again last year
        self.assertIsNone(self.rare(_published("NQC", "0.9", *["NQC"] * 4)))
        self.assertIsNone(self.rare(_published(*["NQC"] * 5), latest="2025_2026"))  # not in the newest list
        self.assertIsNone(self.rare(_published(*["NQC"] * 5, institution="University of Ruhuna")))


class StudentPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.finder = CourseFinder()
        cls.app = build_pipeline(cls.finder)
        cls.state = run_pipeline(STUDENT, cls.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.finder.close()

    def rows(self, state=None):
        report = (state or self.state)["report"]
        return [row for band in BAND_ORDER for row in report["bands"][band]]

    def test_graph_shape(self) -> None:
        nodes = set(self.app.get_graph().nodes)
        self.assertTrue({"validate_profile", "find_courses", "analyze_course", "assemble"} <= nodes)

    def test_every_eligible_offering_gets_a_band(self) -> None:
        rows = self.rows()
        self.assertEqual(len(rows), len(self.state["candidates"]))
        self.assertEqual(len({r["uni_code"] for r in rows}), len(rows))          # no duplicates from branches
        no_history = {r["uni_code"][:3] for r in rows if r["band"] == "no_history"}
        self.assertLessEqual(no_history, set(edition.new_courses()))       # only courses new this year lack cut-offs

    def test_an_old_cutoff_does_not_make_a_rarely_selected_course_strong(self) -> None:
        report = run_pipeline({**STUDENT, "z_score": 2.4, "admission_district": "Mannar"}, self.app)["report"]
        rare = {r["uni_code"]: r for r in report["bands"]["rarely_selected"]}
        self.assertEqual(report["counts"]["band_rarely_selected"], len(rare))
        computer_science = rare["012E"]                   # Jaffna: one cut-off in 2018/2019, NQC ever since
        self.assertIsNone(computer_science.get("latest_cutoff"))
        self.assertEqual(len(computer_science["nqc_years"]), 5)
        self.assertIn("No one from Mannar was selected in the last 5 published years", computer_science["zscore_note"])
        self.assertIn("1.2110 in 2018/2019", computer_science["zscore_note"])
        self.assertEqual(self.state["report"]["bands"]["rarely_selected"], [])         # Gampaha has none

    def test_only_courses_never_published_are_new(self) -> None:
        for z_score in (1.56, None):                      # without a Z-score every course is in "no history"
            rows = self.rows(run_pipeline({**STUDENT, "z_score": z_score}, self.app))
            new = {r["uni_code"][:3] for r in rows if r.get("new_course")}
            offered = {r["uni_code"][:3] for r in rows}
            self.assertEqual(new, set(edition.new_courses()) & offered)
        mannar = run_pipeline({**STUDENT, "admission_district": "Mannar"}, self.app)
        few_nqc = [r for r in self.rows(mannar) if r["band"] == "no_history" and "NQC" in r["zscore_note"]]
        self.assertTrue(few_nqc)                                      # NQC in fewer than 5 years is not new
        self.assertFalse(any(r.get("new_course") for r in few_nqc))

    def test_uses_admission_district_cutoffs(self) -> None:
        engineering = next(r for r in self.rows() if r["uni_code"] == "008C")
        self.assertIn(engineering["band"], {"unlikely", "reach"})
        self.assertLess(engineering["expected_margin"], 0)
        colombo = run_pipeline({**STUDENT, "admission_district": "Colombo"}, self.app)
        other = next(r for r in self.rows(colombo) if r["uni_code"] == "008C")
        self.assertNotEqual(other["predicted_cutoff"], engineering["predicted_cutoff"])
        self.assertIn("Colombo district cut-offs", " ".join(colombo["report"]["notes"]))

    def test_rows_carry_the_past_cutoffs_for_the_chart(self) -> None:
        import copy

        from campusyamu.agents.zscore import ZScoreAgent
        from campusyamu.pipeline.cutoff_history import add_cutoff_history

        rows = [r for band in self.state["report"]["bands"].values() for r in band if r.get("predicted_cutoff") is not None]
        self.assertTrue(rows)
        for r in rows:
            years = [h["academic_year"] for h in r["cutoff_history"]]
            self.assertEqual(years, sorted(years))
            self.assertEqual([h["cutoff"] for h in r["cutoff_history"] if h["cutoff"] is not None][-1], r["latest_cutoff"])
        old = copy.deepcopy(self.state["report"])                        # saved before the rows carried them
        for band in old["bands"].values():
            for r in band:
                r.pop("cutoff_history", None)
        add_cutoff_history(old, ZScoreAgent())
        for band, want in self.state["report"]["bands"].items():
            self.assertEqual([r.get("cutoff_history") for r in old["bands"][band]],
                             [[h for h in r["cutoff_history"] if h["academic_year"] <= r["latest_year"]]
                              if r.get("cutoff_history") else None for r in want], band)

    def test_without_z_score_no_analysis_runs(self) -> None:
        state = run_pipeline({**STUDENT, "z_score": None}, self.app)
        self.assertEqual(state["zscore_results"], [])
        self.assertTrue(all(r["band"] == "no_history" for r in self.rows(state)))

    def test_invalid_input_stops_early(self) -> None:
        state = run_pipeline({**STUDENT, "home": "Atlantis"}, self.app)
        self.assertIn("Atlantis", state["errors"][0])
        self.assertNotIn("report", state)

    def test_institution_name_variants(self) -> None:
        reports = [_report("Eastern University - Trincomalee Campus", "2022_2023"),
                   _report("Trincomalee Campus, Eastern University, Sri Lanka", "2024_2025"),
                   _report("University of Ruhuna")]
        match, how = match_reports("Trincomalee Campus", reports)
        # the KG's 'Trincomalee Campus' is canonicalised to the name the agent reports
        self.assertEqual((match["institution"], how), ("Trincomalee Campus, Eastern University, Sri Lanka",
                                                       "exact"))
        match, how = match_reports("Swamy Vipulananda Institute of Aesthetic Studies",
                                   [_report("Swami Vipulananda Institute of Aesthetic Studies")])
        self.assertEqual(how, "name_variant")
        self.assertEqual(match_reports("University of Colombo", reports), (None, "none"))


if __name__ == "__main__":
    unittest.main()
