"""Comparing courses in the chat: which other course is meant, and both sides in the sources. No paid calls."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from campusyamu.agents.course_finder.finder import CourseFinder
from campusyamu.web.career_outlook import CareerOutlookStore
from campusyamu.web.compare import find_others, named_courses, offerings_from_graph
from campusyamu.web.course_chat import CourseChat


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        finder = CourseFinder()
        cls.offerings = offerings_from_graph(finder.graph)
        finder.close()
        cls.by = {o["uni_code"]: o for o in cls.offerings}


class FindTests(Base):
    def found(self, own: str, question: str, *earlier: str) -> list[str]:
        return [o["uni_code"] for o in find_others([question], list(earlier), self.by[own], self.offerings)]

    def test_every_course_name_is_recognised(self) -> None:
        for o in {o["course_code"]: o for o in self.offerings}.values():
            self.assertEqual(named_courses(f"compare with {o['course_name']}", self.offerings, True), [o["course_code"]])

    def test_the_other_course_at_the_right_university(self) -> None:
        self.assertEqual(self.found("057G", "How is TMLE different from general Engineering?"), ["008G"])
        self.assertEqual(self.found("057G", "How is TMLE different from Engineering at Peradeniya?"), ["008B"])
        self.assertEqual(self.found("025A", "Compare Law at Colombo and Jaffna"), ["025E"])
        self.assertEqual(self.found("023G", "What about Medicine?"), ["001G"])
        self.assertEqual(len(self.found("008G", "Compare Medicine, Law, Nursing and Commerce")), 2)

    def test_a_follow_up_looks_back(self) -> None:
        self.assertEqual(self.found("057G", "Are the modules different?", "TMLE and Engineering both take 4 years."), ["008G"])
        self.assertEqual(self.found("057G", "How long is it?", "TMLE and Engineering both take 4 years."), [])

    def test_everyday_words_and_home_towns_are_not_courses(self) -> None:
        for question in ("Does it have management modules?", "Can I get a job in design?", "I live in Jaffna, how far is it?",
                         "Can I apply from the commerce stream?", "Is there an aptitude test?", "I like music"):
            self.assertEqual(self.found("057G", question), [], question)


class ChatTests(Base):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tmp.name)))
        self.addCleanup(self.chat.close)
        self.chat.offerings = self.offerings
        self.reads, self.payloads = [], []
        self.rows = [{**self.by["008G"], "latest_cutoff": 1.8, "latest_year": "2024_2025", "band": "reach", "details_block": 0},
                     {**self.by["057G"], "latest_cutoff": 1.5}]
        self.chat.saved_rows = lambda user: self.reads.append(user) or self.rows
        self.chat._call = lambda p: self.payloads.append(p) or {
            "answer": "TMLE [S1]; Engineering [X1S, X1R].", "status": "answered", "sources_used": ["S1", "X1S", "X1R"],
            "start_career_research": False}

    def ask(self, question: str) -> tuple[dict, dict]:
        about, sources = self.chat.others(question, question, self.by["057G"], [], "u")
        result = self.chat.ask(question, self.by["057G"])
        context = json.loads(self.payloads[-1]["input"][1]["content"].split("\n", 1)[1])
        return {**result, "about": about, "sources": {s["id"]: s for s in sources}}, context

    def test_both_sides_are_in_the_sources(self) -> None:
        result, context = self.ask("How is this different from Engineering?")
        self.assertEqual([s["id"] for s in context["sources"]], ["S1", "R", "X1S", "X1R"])
        self.assertIn("2238", result["sources"]["X1S"]["text"])
        self.assertTrue(result["sources"]["X1S"]["citation"].startswith("Engineering: Handbook"))
        self.assertEqual(json.loads(result["sources"]["X1R"]["text"])["latest_cutoff"], 1.8)     # the student's own row
        self.assertEqual(context["compared_courses"][0]["web_research"], "none")
        self.assertIn("more than this chat's course", self.payloads[-1]["input"][2]["content"])
        self.assertFalse(result["career_research"] or result["website_research"])
        self.assertEqual(self.reads, ["u"])

    def test_a_course_outside_the_results_says_so(self) -> None:
        result, _ = self.ask("How is this different from Medicine?")
        self.assertIn("Not in the student's results", result["sources"]["X1R"]["text"])

    def test_other_questions_are_unchanged(self) -> None:
        _, context = self.ask("Is there an aptitude test?")
        self.assertEqual([s["id"] for s in context["sources"]], ["S1", "R"])
        self.assertNotIn("compared_courses", context)
        self.assertEqual([m["role"] for m in self.payloads[-1]["input"]], ["system", "system", "user"])
        self.assertEqual(self.reads, [])                                   # the saved results are not even read


if __name__ == "__main__":
    unittest.main()
