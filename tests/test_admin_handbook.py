"""Admin panel, phase 0: the handbook converter.

Unit tests use small made-up inputs and always run. The answer-key test converts the real 2024/25 PDF and
checks the result against the live hand-made files; it takes about 20 s (a minute without the pymupdf4llm
cache), so it runs only with HANDBOOK_TESTS=1 (`make handbook-test`).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from types import SimpleNamespace

from campusyamu.admin_panel.handbook import compare, verify
from campusyamu.admin_panel.handbook.body import _page_lines, build_markdown, course_codes
from campusyamu.admin_panel.handbook.book import year_key
from campusyamu.admin_panel.handbook.cutoffs import DISTRICTS, CutoffTable
from campusyamu.admin_panel.handbook.tables import Vocabulary, title_case
from campusyamu.core import paths

LIVE_PDF = paths.PROJECT_ROOT / "data/raw/handbook/student_handbook_english.pdf"


class BodyCleanupTests(unittest.TestCase):
    def test_footers_dropped(self) -> None:
        text = "Real line\n- 110 - _UNIVERSITY GRANTS COMMISSION_\n_ACADEMIC YEAR 2025/2026_\n- 66 -\n"
        self.assertEqual(_page_lines(text, 3), ["Real line"])

    def test_tables_and_pictures_become_notes(self) -> None:
        text = ("Before\n|a|b|\n|---|---|\n|1|2|\nAfter\n"
                "<!-- Start of picture text -->logo words<!-- End of picture text -->\n")
        self.assertEqual(_page_lines(text, 7), [
            "Before", "<!-- Table intentionally left empty; see original PDF page 7 -->", "After",
            "<!-- Figure or screenshot in PDF page 7; original image not embedded -->"])

    def test_glyph_bullets_split(self) -> None:
        self.assertEqual(_page_lines("Subjects  Physics  Chemistry", 1),
                         ["Subjects", "- Physics", "- Chemistry"])

    def test_headings_follow_numbering_and_contents_pages_skipped(self) -> None:
        contents = "\n".join(f"**2.2.{i} Stream {i} 1{i}**" for i in range(1, 6))
        body = "**2.2.4.11 Artificial Intelligence**\n(Course Code - 114)\n#### Minimum eligibility requirements\n"
        book = SimpleNamespace(academic_year="2025/2026", page_count=2)
        md = build_markdown(book, [contents, body])
        self.assertIn("##### 2.2.4.11 Artificial Intelligence", md)
        self.assertIn("**Minimum eligibility requirements**", md)
        self.assertNotIn("### 2.2.1 Stream 1", md)                # contents page stays plain text
        self.assertIn("**Academic Year:** 2025/2026", md)
        self.assertEqual(course_codes(md), {"114"})


class TableNameTests(unittest.TestCase):
    def test_title_case(self) -> None:
        self.assertEqual(title_case("UNIVERSITY OF THE VISUAL & PERFORMING ARTS"),
                         "University of the Visual & Performing Arts")
        self.assertEqual(title_case("SOUTH EASTERN UNIVERSITY (SEUSL)"), "South Eastern University (SEUSL)")

    def test_vocabulary_uses_last_years_spelling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ugc_uni_codes_2024_2025.md"
            path.write_text("| Course | University |\n|---|---|\n"
                            "| Marine and Fresh Water Sciences | University of Sri Jayewardenepura |\n",
                            encoding="utf-8")
            vocab = Vocabulary.from_files(path)
        self.assertEqual(vocab.spell("MARINE AND FRESH WATER SCIENCES", "uni_codes"), "Marine and Fresh Water Sciences")
        self.assertEqual(vocab.spell("University of Sri Jayewardenapura"), "University of Sri Jayewardenepura")
        self.assertIn("University of Sri Jayewardenapura", vocab.corrected)
        self.assertEqual(vocab.spell("SPORTS SCIENCE"), "Sports Science")
        self.assertIn("SPORTS SCIENCE", vocab.new)


class CompareTests(unittest.TestCase):
    def test_word_diff_ignores_layout_and_section_number(self) -> None:
        old = "##### 2.2.3.5 Agriculture\n(Course Code - 004)\n(Proposed Intake – 845)\n- Physics\n- Chemistry"
        same = "##### 2.2.3.9 Agriculture (Course Code - 004)\n(Proposed Intake – 845)\nPhysics Chemistry"
        changed = same.replace("845", "820")
        self.assertEqual(compare._section_words(old), compare._section_words(same))
        diff = compare._word_diff(old, changed)
        self.assertEqual(len(diff), 1)
        self.assertIn("[was: 845)] [now: 820)]", diff[0])

    def test_body_changes(self) -> None:
        def book(*sections: str) -> str:
            return "\n\n".join(sections)

        agri = "##### 2.2.3.5 Agriculture\n(Course Code - 004)\n(Proposed Intake - 845)"
        law = "##### 2.2.8.10 Law\n(Course Code - 025)\nThree S grades"
        new = "##### 2.2.8.21 Sports Science\n(Course Code - 141)"
        result = compare.body_changes(book(agri, law.replace("Three S", "Two C and one S"), new), book(agri, law))
        self.assertEqual(result["unchanged"], 1)
        self.assertEqual([c["course_codes"] for c in result["changed"]], ["025"])
        self.assertEqual([a["course_codes"] for a in result["added"]], ["141"])
        self.assertEqual(result["removed"], [])

    def test_suspended_notice(self) -> None:
        md = ("The following courses are temporarily suspended for this academic year:\n\n"
              "<!-- PDF page 5 -->\n\n- Service Management\n\n- **Yoga and Parapsychology**\n\nOther text\n\n"
              "- Not part of the list\n")
        self.assertEqual(compare.suspended_courses(md), ["Service Management", "Yoga and Parapsychology"])

    def test_cutoffs_vs_db(self) -> None:
        values = ["1.2345"] * len(DISTRICTS)
        table = CutoffTable(year="2024/2025", rows=[
            {"Course of Study": "Medicine", **dict(zip(DISTRICTS, values))},
            {"Course of Study": "Health Information and Communication Technology",
             **dict(zip(DISTRICTS, ["0.5000"] * len(DISTRICTS)))}])
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "z.db"
            cols = ", ".join(f'"{d}" TEXT' for d in DISTRICTS)
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute(f'CREATE TABLE z_scores_all ("Course of Study" TEXT, academic_year TEXT, {cols})')
                insert = f"INSERT INTO z_scores_all VALUES ({', '.join('?' * (len(DISTRICTS) + 2))})"
                db.execute(insert, ["Medicine", "2024_2025", *values[:-1], "1.0000"])
                db.execute(insert, ["Health Information and", "2024_2025", *["0.5000"] * len(DISTRICTS)])
            result = compare.cutoffs_vs_db(table, db_path)
            self.assertEqual(result["cells_differing"], 1)
            self.assertEqual(result["differences"][0]["district"], DISTRICTS[-1])
            self.assertEqual(result["names_differ_same_values"],
                             [{"book": "Health Information and Communication Technology", "db": "Health Information and"}])
            self.assertFalse(result["identical"])
            new_year = compare.cutoffs_vs_db(CutoffTable(year="2025/2026"), db_path)
            self.assertEqual(new_year["status"], "new_year")


def _reply(obj: dict) -> dict:
    return {"status": "completed", "usage": {"input_tokens": 100, "output_tokens": 10},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(obj)}]}]}


class ImageRequestTests(unittest.TestCase):
    """Page images reach every provider, and traces get a note instead of the image."""

    payload = {"input": [{"role": "system", "content": "sys"}, {"role": "user", "content": [
        {"type": "input_text", "text": "look"},
        {"type": "input_image", "image_url": "data:image/png;base64,QUJD", "detail": "high"}]}]}

    def test_gemini_inline_data(self) -> None:
        from campusyamu.core import llm

        body = llm.gemini_request(self.payload)
        self.assertEqual(body["contents"][0]["parts"],
                         [{"text": "look"}, {"inlineData": {"mimeType": "image/png", "data": "QUJD"}}])

    def test_chat_image_url(self) -> None:
        from campusyamu.core import llm

        message = llm.chat_request({**self.payload, "model": "m"}, "openrouter")["messages"][1]
        self.assertEqual(message["content"][1],
                         {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD", "detail": "high"}})
        plain = llm.chat_request({"model": "m", "input": [{"role": "user", "content": "hi"}]}, "openrouter")
        self.assertEqual(plain["messages"][0]["content"], "hi")

    def test_trace_without_image(self) -> None:
        from campusyamu.core import tracing

        traced = tracing.responses_input(self.payload)
        self.assertNotIn("QUJD", json.dumps(traced))
        self.assertIn("[image", json.dumps(traced))


class VerifierTests(unittest.TestCase):
    def table_check(self) -> verify.Check:
        line = "037A: course=Medicine; university=University of Kelaniya; uni_code=037A"
        return verify.Check(id="table:uni_codes:p1", kind="table", title="Uni-codes", page=1, rows={"037A": line},
                            context=[line, "038A: course=Dental Surgery; university=University of Peradeniya; uni_code=038A"])

    def test_claims_must_quote_the_page(self) -> None:
        check, page = self.table_check(), "MEDICINE UNIVERSITY OF COLOMBO 037A DENTAL SURGERY UNIVERSITY OF PERADENIYA 038A"
        real = {"kind": "wrong_value", "item": "037A", "extracted": "university=University of Kelaniya",
                "pdf": "UNIVERSITY OF COLOMBO", "explanation": ""}
        self.assertEqual(verify.supported(check, real, page), (True, ""))
        self.assertEqual(verify.supported(check, {**real, "pdf": "University of Moratuwa"}, page)[1],
                         "the quote is not on the page")
        extra = {"kind": "extra", "item": "037A", "extracted": "University of Kelaniya", "pdf": "", "explanation": ""}
        self.assertTrue(verify.supported(check, extra, page)[0])

    def test_rows_already_in_the_data_are_not_missing(self) -> None:
        check, page = self.table_check(), "MEDICINE UNIVERSITY OF COLOMBO 037A DENTAL SURGERY UNIVERSITY OF PERADENIYA 038A"
        missing = {"kind": "missing", "item": "038A", "extracted": "", "explanation": "",
                   "pdf": "DENTAL SURGERY   UNIVERSITY OF PERADENIYA   038A"}            # on another staged row
        self.assertEqual(verify.supported(check, missing, page), (False, "the data already has this"))
        reformatted = {"kind": "wrong_value", "item": "037A", "explanation": "different format",
                       "extracted": "course=Medicine; university=University of Kelaniya", "pdf": "MEDICINE"}
        self.assertFalse(verify.supported(check, reformatted, page)[0])

    def test_totals_are_not_missing_rows(self) -> None:
        check, page = self.table_check(), "University of Moratuwa Total 2358"
        total = {"kind": "missing", "item": "University of Moratuwa / Total", "extracted": "", "pdf": "Total 2358",
                 "explanation": ""}
        self.assertFalse(verify.supported(check, total, page)[0])

    def test_planted_table_error_leaves_the_staged_data_list_consistent(self) -> None:
        import random

        check = self.table_check()
        other = check.context[1]
        planted = verify._plant_table(check, random.Random(0))
        self.assertIn(other, check.context)
        self.assertEqual(sorted(check.rows.values()), sorted(x for x in check.context if x.startswith("037A")))
        self.assertTrue(planted["what"])

    def test_text_from_a_neighbouring_section_is_not_a_difference(self) -> None:
        law = "Failure to submit it will result in rejection of the application for the course of study in Law."
        design = law.replace("Law", "Design")
        page = f"{design} 2.2.8.10 Law Three subjects. {law}"
        check = verify.Check(id="body:2.2.8.10:p98", kind="body", title="2.2.8.10 Law", page=98,
                             text=f"Three subjects.\n{law}", context=[verify._alnum(design)])
        claim = {"kind": "other", "item": "last paragraph", "extracted": law, "pdf": design, "explanation": ""}
        self.assertFalse(verify.supported(check, claim, page)[0])        # our sentence is printed on the page
        above = {"kind": "missing", "item": "end", "extracted": "", "pdf": design, "explanation": ""}
        self.assertEqual(verify.supported(check, above, page), (False, "the data already has this"))
        subject = {"kind": "missing", "item": "list", "extracted": "", "pdf": "Physics", "explanation": ""}
        self.assertTrue(verify.supported(check, subject, page + " Physics")[0])   # short quotes are not skipped

    def test_a_short_claim_is_dropped_when_our_line_is_printed(self) -> None:
        line = "This course is conducted only in English Medium."
        check = verify.Check(id="body:2.2.1.1:p45", kind="body", title="2.2.1.1 Arts", page=45, text=line)
        claim = {"kind": "wrong_value", "item": "medium", "extracted": "English", "pdf": "Sinhala", "explanation": ""}
        self.assertEqual(verify.supported(check, claim, f"{line} Sinhala Medium"),
                         (False, "the data's line is printed on the page"))
        planted = verify.Check(id="b", kind="body", title="2.2.1.1 Arts", page=48, text="(Proposed Intake - 60)")
        number = {"kind": "wrong_value", "item": "intake", "extracted": "60", "pdf": "50", "explanation": ""}
        self.assertTrue(verify.supported(planted, number, "Music (Proposed Intake - 50) 2350")[0])

    def test_cutoff_pieces_lined_up_with_staged_values(self) -> None:
        check = verify.Check(id="cutoffs:p1:1", kind="cutoffs", title="", page=1,
                             segments=[("COLOMBO", 0, 4)], columns=["Medicine", "Law", "Arts", "Dental"],
                             expected={"COLOMBO": ["2.1000", "NQC", "1.5000", "1.2000"]})
        page = "COLOMBO 2.1000 2.1001 NQC 1.5000 1.2000"
        findings, unsupported, stats = verify.score_cutoffs(
            check, {"rows": [{"image": 1, "district": "COLOMBO", "values": ["2.1001", "nqc", "1.5000", "1.2000"]}]}, page)
        self.assertEqual(stats, {"cells": 4, "agreed": 3, "unreadable": 0})
        self.assertEqual(findings[0]["item"], "Medicine / COLOMBO")
        skipped, _, stats = verify.score_cutoffs(            # one value skipped: not read, the rest still agree
            check, {"rows": [{"image": 1, "district": "COLOMBO", "values": ["2.1000", "1.5000", "1.2000"]}]}, page)
        self.assertEqual((skipped, stats), ([], {"cells": 4, "agreed": 3, "unreadable": 1}))
        misread, dropped, _ = verify.score_cutoffs(
            check, {"rows": [{"image": 1, "district": "COLOMBO", "values": ["7.7777", "NQC", "1.5000", "1.2000"]}]}, page)
        self.assertEqual((misread, len(dropped)), ([], 1))             # 7.7777 is not printed on the page
        _, _, none = verify.score_cutoffs(check, {"rows": []}, page)
        self.assertEqual(none, {"cells": 4, "agreed": 0, "unreadable": 4})

    def test_planted_errors_are_recognised(self) -> None:
        import random

        check = verify.Check(id="body:x:p1", kind="body", title="x", page=1,
                             text="(Proposed Intake - 120)\n- Physics\n- Chemistry or Biology")
        check.section_text = "Heading\n" + check.text
        planted = verify._plant_body(check, random.Random(1))
        self.assertEqual(check.section_text, "Heading\n" + check.text)        # whole-section copy kept in step
        self.assertNotEqual(check.text, "(Proposed Intake - 120)\n- Physics\n- Chemistry or Biology")
        if planted["match"] == "number":
            hit = {"item": "intake", "extracted": f"(Proposed Intake - {planted['needles'][0]})", "pdf": "", "explanation": ""}
            self.assertTrue(verify.detected(planted, [hit]))
        self.assertFalse(verify.detected(planted, [{"item": "Mathematics", "extracted": "", "pdf": "x", "explanation": ""}]))
        number = {"what": "", "needles": ["09"], "match": "number"}
        self.assertFalse(verify.detected(number, [{"item": "", "extracted": "duration 4 years, 1909", "pdf": "", "explanation": ""}]))

    def test_end_to_end_with_a_stand_in_model(self) -> None:
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "2025_2026"
            (stage / "tables").mkdir(parents=True)
            (stage / "handbook").mkdir()
            pdf = Path(tmp) / "book.pdf"
            doc = pymupdf.open()
            doc.new_page().insert_text((72, 72), "Medicine University of Colombo 037A")
            doc.save(pdf)
            (stage / "report.json").write_text(json.dumps({"academic_year": "2025/2026", "mode": "change_report",
                                                           "body": {"review": []}, "changes": {"body": {}}}))
            (stage / "sources.json").write_text(json.dumps({"book": str(pdf), "tables": {"uni_codes": {"037A": 1}},
                                                            "cutoffs": {"rows": {}}}))
            (stage / "tables/uni_codes.csv").write_text("course,university,uni_code\nMedicine,University of Kelaniya,037A\n")
            (stage / "handbook/student_handbook_english_structured.md").write_text("# Title\n")
            sent = []

            def model(payload: dict) -> dict:
                sent.append(payload)
                return _reply({"findings": [
                    {"kind": "wrong_value", "item": "037A", "extracted": "University of Kelaniya",
                     "pdf": "University of Colombo", "explanation": "different university"},
                    {"kind": "missing", "item": "038A", "extracted": "", "pdf": "038A Dentistry", "explanation": "x"}]})

            dry = verify.verify("2025/2026", out_root=Path(tmp), dry_run=True)
            self.assertEqual(dry["estimate"]["calls"], 1)
            result = verify.verify("2025/2026", out_root=Path(tmp), call=model, model="m", provider="test")
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0]["input"][1]["content"][1]["type"], "input_image")
            [check] = result["results"]
            self.assertEqual([f["pdf"] for f in check["findings"]], ["University of Colombo"])
            self.assertEqual(len(check["unsupported"]), 1)
            report = (stage / "verify.md").read_text()
            self.assertIn("**1 findings to review**", report)
            self.assertIn("University of Colombo", report)


@unittest.skipUnless(os.environ.get("HANDBOOK_TESTS") == "1" and LIVE_PDF.is_file(),
                     "set HANDBOOK_TESTS=1 (make handbook-test) to convert the real 2024/25 handbook")
class AnswerKeyTests(unittest.TestCase):
    """Converting last year's book must give back what was made by hand."""

    @classmethod
    def setUpClass(cls) -> None:
        from campusyamu.admin_panel.handbook.convert import convert, live_year

        cls.tmp = tempfile.TemporaryDirectory()
        out_root = Path(cls.tmp.name)
        cache = paths.STAGING_DIR / year_key(live_year()) / "pages.json"
        if cache.is_file():                                           # skip the one-minute pymupdf4llm step
            (out_root / year_key(live_year())).mkdir(parents=True)
            shutil.copy(cache, out_root / year_key(live_year()) / "pages.json")
        cls.report = convert(LIVE_PDF, out_root=out_root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_mode(self) -> None:
        self.assertEqual(self.report["mode"], "answer_key")

    def test_no_problems(self) -> None:
        self.assertEqual(self.report["tables"]["problems"], [])
        self.assertEqual(self.report["cutoffs"]["problems"], [])
        self.assertNotIn("problems", self.report["body"])

    def test_tables_parse_identically(self) -> None:
        self.assertTrue(self.report["answer_key"]["tables"]["identical"], self.report["answer_key"]["tables"])

    def test_body_rules_parse_identically(self) -> None:
        body = self.report["answer_key"]["body"]
        self.assertNotIn("error", body)
        self.assertTrue(body["identical"])
        self.assertEqual(body["target_differences"], [])
        self.assertEqual(body["clause_differences"], [])
        # known differences from the hand-made file: 2.2.8.8 (two-column layout, fixed by hand) and 2.2.8.5
        # (the converter restores an "or" between the two options that the hand-made file lacks)
        self.assertLessEqual({d["section"] for d in body["text_differences"]},
                             {"al-extraction:2.2.8.5", "al-extraction:2.2.8.8"})

    def test_cutoffs_match_database(self) -> None:
        db = self.report["cutoffs"]["database"]
        self.assertEqual(db["status"], "in_database")
        self.assertEqual(db["cells_differing"], 0)


if __name__ == "__main__":
    unittest.main()
