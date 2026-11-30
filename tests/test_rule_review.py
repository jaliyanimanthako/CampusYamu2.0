"""The gate for A/L rules written by the AI: sanity checks, the extraction loop, carry-over, approvals."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path

from campusyamu.admin_panel import rules_review as rr
from campusyamu.core import edition
from campusyamu.knowledge_graph.rule_sanity import sanity_errors

FIXTURE = Path(__file__).parent / "fixtures" / "handbook_2024_2025"


def rule(target="course:117", **fields):
    base = {"target_type": "Course", "target_id": target, "requirement_type": "al_subject_combination",
            "subjects": [], "subject_groups": [], "subject_grade_requirements": [], "selection_constraints": [],
            "eligible_streams": [], "minimum_grades": {"required_a_grades": 0, "required_b_grades": 0,
                                                       "required_c_grades": 0, "required_s_grades": 3},
            "common_general_paper": {"required": False, "minimum_percentage": 0}, "alternative_group": "",
            "alternative_option": 0, "conditions": [], "evidence_text": "x"}
    base.update(fields)
    return base


AI_TEXT = ["At least a ‘C’ grade in Combined Mathematics or Physics or Higher Mathematics; and",
           "At least ‘S’ grades in two other subjects listed below at the G.C.E. (Advanced Level) Examination;",
           "- Combined Mathematics", "- Physics", "- Chemistry"]
C_ITEM = [{"subject": "Combined Mathematics", "alternatives": ["Physics", "Higher Mathematics"], "minimum_grade": "C"}]
GOOD = [rule(requirement_type="al_subject_choice", subject_grade_requirements=C_ITEM,
             minimum_grades={"required_c_grades": 1}),
        rule(minimum_grades={"required_s_grades": 2})]
# 2025/26's accepted mistake: "1 C, then 3 more passes" = 4 subjects
IMPOSSIBLE = [rule(subject_grade_requirements=C_ITEM, minimum_grades={"required_c_grades": 1, "required_s_grades": 3},
                   subject_groups=[{"name": "list", "subjects": ["Combined Mathematics", "Physics", "Chemistry"],
                                    "minimum_required": 3, "maximum_allowed": 3}])]


class SanityTests(unittest.TestCase):
    def test_grade_counts_must_fit_three_subjects(self) -> None:
        errors = sanity_errors(IMPOSSIBLE)
        self.assertTrue(any("add up to 4 subjects" in e for e in errors))
        self.assertTrue(any("cumulative" in e for e in errors))          # worded so the model can fix it

    def test_someone_must_qualify(self) -> None:
        nobody = [rule(subjects=["Physics"], subject_groups=[{"name": "g", "subjects": ["Chemistry", "Biology"],
                                                               "minimum_required": 3, "maximum_allowed": 3}])]
        self.assertTrue(any("No three-subject" in e for e in sanity_errors(nobody)))
        self.assertEqual(sanity_errors(GOOD), [])

    def test_rules_apply_per_course(self) -> None:
        """One unit can cover Music, Dance, ...: one rule each, not all required together."""
        arts = [rule(target=f"course:0{i}", subjects=[s], minimum_grades={"required_c_grades": 1, "required_s_grades": 2})
                for i, s in ((68, "Music"), (69, "Dance"), (85, "Art"))]
        self.assertEqual(sanity_errors(arts), [])

    def test_describe_says_how_many_subjects(self) -> None:
        text = " ".join(rr.describe(IMPOSSIBLE))
        self.assertIn("4 subjects in total", text)
        self.assertIn("MORE THAN THE THREE", text)


def _request(rid="al-extraction:2.2.4.11", lines=AI_TEXT):
    evidence = [{"markdown_line": 10, "pdf_page": 82, "text": "##### 2.2.4.11 Artificial Intelligence"},
                {"markdown_line": 11, "pdf_page": 82, "text": "**Minimum eligibility requirements for admission :**"}]
    evidence += [{"markdown_line": 12 + i, "pdf_page": 82, "text": t} for i, t in enumerate(lines)]
    evidence += [{"markdown_line": 30, "pdf_page": 82, "text": "- Degree Programme : BSc"}]
    return {"id": rid, "section_title": "2.2.4.11 Artificial Intelligence", "section_number": "2.2.4.11",
            "evidence_lines": evidence, "candidate_target_ids": ["course:117"],
            "candidate_target_names": ["Artificial Intelligence"], "stream_id": "subject-stream:physical-science"}


class CardTests(unittest.TestCase):
    def root(self, tmp: str, rules) -> Path:
        root = Path(tmp)
        (root / rr.KG_DIR).mkdir(parents=True)
        (root / rr.REQUESTS).write_text(json.dumps({"requests": [_request()]}))
        (root / rr.PROPOSALS).write_text(json.dumps({"results": [
            {"request_id": "al-extraction:2.2.4.11", "extraction_method": "llm_harness", "extraction_status": "rules_found",
             "review_status": "auto_accepted", "review_basis": "model_consensus", "rules": rules}]}))
        edition.write({**edition.DEFAULT}, root)
        return root

    def test_requirement_text_stops_at_the_degree_list(self) -> None:
        self.assertEqual(rr.requirement_text(_request()).splitlines(), AI_TEXT)

    def test_impossible_rule_cannot_be_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.root(tmp, IMPOSSIBLE)
            [card] = rr.cards(root)
            self.assertTrue(card.blocked)
            self.assertEqual(card.eligible, [])
            with self.assertRaises(ValueError):
                rr.decide(card.request_id, "approved", root=root)
            rr.decide(card.request_id, "rejected", "nobody qualifies", root=root)
            result = json.loads((root / rr.PROPOSALS).read_text())["results"][0]
            self.assertEqual(result["review_status"], "unresolved")      # picked up by the next --only-open run

    def test_approval_counts_only_for_the_rule_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self.root(tmp, GOOD)
            [card] = rr.cards(root)
            self.assertFalse(card.blocked)
            self.assertTrue(any("Combined Mathematics A" in s for s in card.eligible))
            rr.decide(card.request_id, "approved", root=root)
            self.assertEqual(rr.cards(root)[0].status, "approved")
            changed = json.loads((root / rr.PROPOSALS).read_text())
            changed["results"][0]["rules"][1]["minimum_grades"] = {"required_s_grades": 3}
            (root / rr.PROPOSALS).write_text(json.dumps(changed))
            self.assertEqual(rr.cards(root)[0].status, "stale")          # re-extracted: approve again

    def test_including_subject_must_be_required(self) -> None:
        lines = ["Should have passed the three subjects including Physics and the third subject from the list given below,",
                 "- Chemistry", "- Biology"]
        loose = [rule(subject_groups=[{"name": "g", "subjects": ["Physics", "Chemistry", "Biology"],
                                       "minimum_required": 1, "maximum_allowed": 0}])]
        issues, _, _ = rr.check(_request(lines=lines), {"rules": loose}, "Physical Science")
        self.assertTrue(any("must include Physics" in i.message for i in issues))


class HarnessAndCarryOverTests(unittest.TestCase):
    """On the frozen 2024/25 handbook (real requests, real code-parsed rules)."""

    @classmethod
    def setUpClass(cls) -> None:
        from campusyamu.knowledge_graph import handbook_prose as hp
        from campusyamu.knowledge_graph.name_normalization import load_name_mappings
        from campusyamu.knowledge_graph.normalize_names import normalize_graph_data
        from campusyamu.knowledge_graph.parse_tables import build_graph_data
        from campusyamu.knowledge_graph.source_registry import build_registry, file_sha256

        graph, _ = normalize_graph_data(build_graph_data(FIXTURE, build_registry(FIXTURE)),
                                        load_name_mappings(FIXTURE / "name_mappings.json"))
        md = FIXTURE / "data/raw/handbook/student_handbook_english_structured.md"
        _, requests = hp.parse_handbook_structure(md.read_text(encoding="utf-8"), graph,
                                                  source_path="x", source_checksum=file_sha256(md))
        cls.hp = hp
        cls.requests = {r["id"]: r for r in requests["requests"]}
        cls.ai = cls.requests["al-extraction:2.2.4.11"]                # code-parsed in 2024/25
        cls.raw = hp.deterministic_proposal(cls.ai)

    def test_extraction_loop_sends_an_impossible_rule_back(self) -> None:
        bad = copy.deepcopy(self.raw)
        bad["rules"][0]["minimum_grades"]["required_s_grades"] = 3     # "1 C, then 3 more passes": 4 subjects

        class Model:
            model = "fake"
            answers = [bad, self.raw]

            def extract(self, request, schema, correction_history):
                return self.answers[len(correction_history)]

        raw, rules, audit = self.hp._run_guarded_extraction(self.ai, Model(), max_attempts=2)
        self.assertEqual([a["status"] for a in audit], ["rejected", "accepted"])
        self.assertIn("Semantic check failed", audit[0]["validation_error"])

    def test_carry_over_replaces_a_different_ai_rule_for_unchanged_text(self) -> None:
        previous = {"results": [{**self.raw, "request_id": self.ai["id"], "extraction_method": "deterministic",
                                 "review_status": "auto_accepted",
                                 "rules": self.hp.validate_proposal(self.ai, self.raw)}]}
        wrong = copy.deepcopy(previous["results"][0])
        wrong.update(extraction_method="llm_harness", review_basis="model_consensus")
        wrong["rules"][0]["minimum_grades"]["required_s_grades"] = 3   # the 2025/26 mistake
        merged, carried = rr.carry_over([self.ai], {"results": [wrong]}, [self.ai], previous, "2023/2024")
        self.assertEqual(len(carried), 1)
        self.assertFalse(carried[0]["this_years_ai_agreed"])
        result = merged["results"][0]
        self.assertEqual((result["extraction_method"], result["review_status"]), ("carried_over", "auto_accepted"))
        self.assertEqual(sanity_errors(result["rules"]), [])

    def test_no_carry_over_when_the_text_changed(self) -> None:
        changed = copy.deepcopy(self.ai)
        changed["evidence_lines"] = [dict(line, text=line["text"].replace("two other", "three other"))
                                     for line in changed["evidence_lines"]]
        previous = {"results": [{**self.raw, "request_id": self.ai["id"], "review_status": "auto_accepted",
                                 "extraction_method": "deterministic", "rules": self.hp.validate_proposal(self.ai, self.raw)}]}
        _, carried = rr.carry_over([changed], {"results": []}, [self.ai], previous, "2023/2024")
        self.assertEqual(carried, [])


if __name__ == "__main__":
    unittest.main()
