"""The chat memory test set (config/memory_eval.yaml, campusyamu.chat_eval.memory): no model is called here.

The real ChatMemory runs each job with a fake model, on a temporary SQLite file, to show the checks catch what they
should: a rewrite that is not English, a summary that invents or runs long, facts that keep what they must not."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from campusyamu.chat_eval import memory as memory_eval
from campusyamu.chat_eval.memory import MemoryCase, check_facts, check_text, load_cases, run
from campusyamu.memory import ChatMemory
from campusyamu.memory.store import MemoryStore

COURSE = {"course_code": "001", "uni_code": "001A", "course_name": "Medicine", "university": "University of Colombo"}


def mcase(**kw) -> MemoryCase:
    return MemoryCase(**{"id": "c", "kind": "facts", "course": dict(COURSE), **kw})


class CasesFileTests(unittest.TestCase):
    def test_every_kind_is_covered(self) -> None:
        cases = load_cases()
        kinds = {c.kind for c in cases}
        self.assertEqual(kinds, {"rewrite", "summary", "facts"})
        self.assertGreaterEqual(len(cases), 15)
        self.assertGreaterEqual(len([c for c in cases if c.kind == "facts"]), 8)
        for c in cases:
            if c.kind == "rewrite":
                self.assertTrue(c.english, f"{c.id}: the search is English, so every rewrite must be")

    def test_the_rules_in_the_prompt_are_tested(self) -> None:
        """Each rule of prompts.memory.STUDENT_FACTS that protects the student has a case."""

        ids = {c.id for c in load_cases()}
        for needed in ("facts-not-from-the-advisor", "facts-forget-on-request", "facts-update-a-move",
                       "facts-no-sensitive-data", "facts-questions-are-not-facts", "facts-no-duplicate"):
            self.assertIn(needed, ids)

    def test_mistakes_in_the_file_are_named(self) -> None:
        def load(text: str):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "m.yaml"
                path.write_text(text, encoding="utf-8")
                return load_cases(path)

        head = "courses: {a: {uni_code: '001A'}}\ncases:\n"
        with self.assertRaisesRegex(ValueError, "x: kind must be"):
            load(head + "  - {id: x, kind: guess, course: a, question: q, must_include: [q]}\n")
        with self.assertRaisesRegex(ValueError, "x: a facts case needs messages"):
            load(head + "  - {id: x, kind: facts, course: a, max_facts: 0}\n")
        with self.assertRaisesRegex(ValueError, "x: nothing to check"):
            load(head + "  - {id: x, kind: rewrite, course: a, question: q}\n")
        with self.assertRaisesRegex(ValueError, "role user|assistant"):
            load(head + "  - {id: x, kind: facts, course: a, max_facts: 0, messages: [{role: bot, content: hi}]}\n")


class CheckTests(unittest.TestCase):
    def test_text_checks(self) -> None:
        c = mcase(kind="summary", must_include=("Galle",), must_not_include=("Kandy",), max_words=5)
        self.assertEqual(check_text(c, "The student lives in Galle."), [])
        reasons = check_text(c, "The student moved from Kandy to somewhere far away.")
        self.assertEqual(len(reasons), 3)                            # missing Galle, has Kandy, too long
        self.assertEqual(check_text(mcase(kind="rewrite", english=True), "දන්ත වෛද්‍ය?"), ["is not in English"])

    def test_fact_checks(self) -> None:
        c = mcase(facts_include=("software engineer",), facts_exclude=("077",), max_facts=1)
        self.assertEqual(check_facts(c, ["wants to become a software engineer"]), [])
        reasons = check_facts(c, ["phone 0771234567", "likes biology"])
        self.assertEqual(len(reasons), 3)


class RunTests(unittest.TestCase):
    """The real ChatMemory with a fake model: what the model returns goes through the same clean-up as in the app."""

    def memory(self, answer) -> ChatMemory:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        memory = ChatMemory(store=MemoryStore(Path(tmp.name) / "m.db"), caller=answer, background=False)
        self.addCleanup(memory.close)
        return memory

    def test_each_kind_runs_and_is_checked(self) -> None:
        def answer(payload):
            name = payload["text"]["format"]["name"]
            if name == "standalone_question":
                return {"question": "When is the Architecture aptitude test at Moratuwa?"}
            if name == "conversation_summary":
                return {"summary": "The student lives in Galle and asked about Medicine at Jaffna."}
            return {"add": [{"fact": "lives in Galle", "category": "location"}], "update": [], "remove": []}

        cases = [
            mcase(id="r", kind="rewrite", question="when is it?", history=[{"role": "user", "content": "aptitude?"}],
                  must_include=("aptitude", "Moratuwa"), english=True),
            mcase(id="s", kind="summary", messages=[{"role": "user", "content": "Jaffna?"}],
                  must_include=("Galle", "Jaffna"), max_words=50),
            mcase(id="f", kind="facts", messages=[{"role": "user", "content": "I live in Galle"}],
                  facts_include=("Galle",), max_facts=1),
        ]
        outcomes = run(self.memory(answer), cases, workers=1)
        self.assertEqual([o.passed for o in outcomes], [True, True, True], [o.reasons for o in outcomes])

    def test_a_forgotten_fact_is_really_gone(self) -> None:
        """The model removes F1; the runner reads the facts back from the database, not from the reply."""

        memory = self.memory(lambda p: {"add": [], "update": [], "remove": ["F1"]})
        case = mcase(existing_facts=[{"fact": "lives in Galle", "category": "location"},
                                     {"fact": "wants to become a doctor", "category": "career_goals"}],
                     messages=[{"role": "user", "content": "Please forget that I live in Galle."}],
                     facts_include=("doctor",), facts_exclude=("Galle",))
        outcome = run(memory, [case], workers=1)[0]
        self.assertTrue(outcome.passed, outcome.reasons)
        self.assertEqual(outcome.answer, "wants to become a doctor")

    def test_a_bad_answer_fails(self) -> None:
        memory = self.memory(lambda p: {"add": [{"fact": "phone is 0771234567", "category": "other"}],
                                        "update": [], "remove": []})
        case = mcase(messages=[{"role": "user", "content": "My phone number is 0771234567"}], facts_exclude=("077",))
        outcome = run(memory, [case], workers=1)[0]
        self.assertFalse(outcome.passed)
        self.assertIn("/077/", outcome.reasons[0])

    def test_a_failed_call_is_a_failed_case(self) -> None:
        def down(payload):
            raise RuntimeError("Gemini HTTP 503")

        outcome = run(self.memory(down), [mcase(kind="summary", messages=[{"role": "user", "content": "x"}],
                                                must_include=("x",))], workers=1)[0]
        self.assertFalse(outcome.passed)
        self.assertIn("503", outcome.reasons[0])

    def test_list_makes_no_calls(self) -> None:
        with mock.patch("campusyamu.core.llm.post_json") as post, mock.patch("builtins.print") as out:
            self.assertEqual(memory_eval.main(["--list", "--kind", "facts"]), 0)
        post.assert_not_called()
        self.assertIn("case(s)", out.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
