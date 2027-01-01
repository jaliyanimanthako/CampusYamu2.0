"""Sinhala and Tamil in the course chat and the interests: detection, tone, fixed replies, web research. No paid calls."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from campusyamu.agents.preference.interpreter import PreferenceInterpreter
from campusyamu.agents.preference.categories import load_course_tags
from campusyamu.core import language
from campusyamu.core.paths import PROJECT_ROOT
from campusyamu.prompts import guardrail as guard_prompts
from campusyamu.web.career_outlook import CareerOutlookStore
from campusyamu.web.course_chat import CourseChat, asks_for_research, says_research_started
from campusyamu.web.guardrail import ScopeGuard

COURSE = {"course_name": "Architecture", "uni_code": "023G", "course_code": "023", "university": "University of Moratuwa"}
SINHALA = ("මේ course එකට Combined Maths ඕනද?", "mata me course eka karanna puluwanda", "dental eka kiyada?",
           "web eken hoyala denna", "cut off eka kiyada 2024", "kohomada apply karanne", "mage Z-score eka madida kiyala balanna")
TAMIL = ("இந்த course-க்கு என்ன வேணும்?", "enakku intha course padikka mudiyuma", "epdi apply pannanum",
         "intha course ku aptitude test irukka?", "web la thedi sollunga")
ENGLISH = ("How long is the course?", "Can I apply with one C?", "yes", "ok", "1.73", "", "A/L",
           "Is there an aptitude test for Architecture?", "My mama wants me to do Law, da best one?", "What is the API?",
           "Can I do Bio and Maths in Kandy, Galle or Jaffna?", "hari told me the cut off is 1.2", "Is Ow Lee at UoM?")


class DetectionTests(unittest.TestCase):
    def test_the_three_languages(self) -> None:
        for lang, texts in (("si", SINHALA), ("ta", TAMIL), ("en", ENGLISH)):
            for text in texts:
                self.assertEqual(language.language(text), lang, text)

    def test_no_english_question_is_taken_for_another_language(self) -> None:
        import yaml

        cases = yaml.safe_load((PROJECT_ROOT / "config" / "chat_eval.yaml").read_text())["cases"]
        english = [c["question"] for c in cases if c.get("reply_script") in (None, "english") and c["group"] != "multilingual"]
        handbook = (PROJECT_ROOT / "data/raw/handbook/student_handbook_english_structured.md").read_text()
        english += [line for line in handbook.splitlines() if line.strip()]
        self.assertGreater(len(english), 1000)
        self.assertEqual([t for t in english if language.typed_in(t)], [])

    def test_a_bare_yes_follows_the_earlier_messages(self) -> None:
        self.assertEqual(language.reply_language("yes", ["mata web eken hoyala denna", "ok"]), "si")
        self.assertEqual([language.reply_language(t) for t in ("ow", "hari", "aama", "ok")], ["si", "si", "ta", "en"])
        self.assertEqual(language.reply_language("yes", ["What are the modules?"]), "en")
        self.assertEqual(language.reply_language("What are the fees?", ["mata web eken hoyala denna"]), "en")

    def test_the_words_file(self) -> None:
        words = language.texts()
        for lang, letters in language.LETTERS.items():
            self.assertTrue(letters.search(words["style"][lang]) and letters.search(words["refusal"][lang]))
            self.assertTrue(all(isinstance(w, str) for w in words["typed_words"][lang]["clear"] + words["yes_words"][lang]))
        both = set(words["typed_words"]["si"]["clear"]) & set(words["typed_words"]["ta"]["clear"])
        self.assertEqual(both, set())


class ChatTests(unittest.TestCase):
    def chat(self, rewrite: str = "", guard: ScopeGuard | None = None, answer: str = "An answer.") -> CourseChat:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tmp.name)), guard=guard)
        self.addCleanup(chat.close)
        self.payloads: list[dict] = []
        chat.rewriter()._call = lambda *a, **k: {"question": rewrite}
        chat._call = lambda p: self.payloads.append(p) or {"answer": answer, "status": "answered", "sources_used": [],
                                                           "start_career_research": False}
        return chat

    def system(self) -> str:
        return "\n".join(m["content"] for m in self.payloads[-1]["input"] if m["role"] == "system")

    def test_the_tone_goes_only_with_sinhala_and_tamil(self) -> None:
        chat = self.chat("Is there an aptitude test?")
        chat.ask("me course ekata aptitude test ekak thiyenawada?", COURSE)
        self.assertIn("Answer in Sinhala, in Sinhala letters", self.system())
        chat.ask("இந்த course-க்கு test இருக்கா?", COURSE)
        self.assertIn("Answer in Tamil, in Tamil letters", self.system())
        chat.ask("Is there an aptitude test?", COURSE)
        self.assertEqual([m["role"] for m in self.payloads[-1]["input"]], ["system", "system", "user"])
        self.assertNotRegex(self.system(), "[\u0D80-\u0DFF\u0B80-\u0BFF]")
        self.assertEqual(self.payloads[-1]["max_output_tokens"], 1500)

    def test_a_cutoff_is_named_by_its_year(self) -> None:      # Law at Jaffna for Matara: the last one is 2022/2023
        for lang, last_year in (("si", "ගිය අවුරුද්දේ"), ("ta", "போன வருஷம்")):
            self.assertNotIn(last_year, language.style(lang))
            self.assertIn("[year]", language.style(lang))

    def test_refusals_in_the_students_language(self) -> None:
        guard = ScopeGuard(enabled=True, caller=lambda p: {"answers": {"scope": {"probabilities": {
            "in_scope": 0.05, "out_of_scope": 0.95, "manipulation": 0.0}}}})
        chat = self.chat("Who won the match?", guard)
        for question, lang in (("iye cricket match eka dinuwe kawda kiyanna", "si"), ("நேற்று match யார் ஜெயிச்சது?", "ta"),
                               ("Who won the match?", "en")):
            result = chat.ask(question, COURSE)
            self.assertEqual((result["status"], result["answer"]), ("out_of_scope", guard_prompts.refusal(COURSE, lang)))
            self.assertIn("Architecture", result["answer"])
            self.assertNotIn("{", result["answer"])
        self.assertEqual(self.payloads, [])

    def test_the_scope_check_is_told_the_language(self) -> None:
        guard = ScopeGuard(api_key="k", enabled=True)
        self.assertIn("The latest message is in Tamil", guard.payload("enakku intha course venum", COURSE, [])["input"])
        self.assertNotIn("The latest message is in", guard.payload("I want this course", COURSE, [])["input"])

    def test_web_research_starts_when_asked_in_any_language(self) -> None:
        ask = self.chat("Search the web for the modules of this course.").ask
        self.assertTrue(ask("me course eke modules web eken hoyala denna", COURSE)["start_career_research"])
        self.assertIn('"requested_now": true', self.system())
        ask = self.chat("Do not search the web, only use the handbook.").ask
        self.assertFalse(ask("web eken hoyanna epa, handbook eka witharak balanna", COURSE)["start_career_research"])

    def test_yes_to_the_offer(self) -> None:
        offer = "ඒක ගැන තාම research කරලා නෑ. මම web එකෙන් research කරන්නද?"
        for yes in ("ඔව්", "ow karanna", "hari", "yes"):
            self.assertTrue(asks_for_research(yes, offer), yes)
        self.assertTrue(asks_for_research("ஆமா", "இன்னும் research பண்ணல. research பண்ணட்டுமா?"))
        self.assertFalse(asks_for_research("ඔව්", "Web research එකේ විදිහට jobs තියෙනවා."))
        self.assertFalse(asks_for_research("නෑ", offer))

    def test_said_it_started(self) -> None:
        self.assertTrue(says_research_started("හරි, research එක පටන් ගත්තා. විනාඩි 2-3ක් යයි."))
        self.assertTrue(says_research_started("சரி, research தொடங்கியாச்சு."))
        self.assertFalse(says_research_started("තාම research කරලා නෑ."))


class InterestTests(unittest.TestCase):
    def interpreter(self, translate=None) -> PreferenceInterpreter:
        out = PreferenceInterpreter(load_course_tags(), use_llm=False, translate=translate or (lambda t: self.fail("call")))
        return out

    def test_known_words_work_without_ai(self) -> None:
        for text in ("ඉංජිනේරු, සංගීතය", "injineru saha sangeethaya", "பொறியியல், இசை"):
            result = self.interpreter().interpret(text)
            found = [c for p in result.preferences for c in p.categories]
            self.assertIn("engineering", found, text)
            self.assertGreaterEqual(len(found), 2, text)
            self.assertEqual(result.text, text)

    def test_translated_once_by_the_ai_and_only_when_needed(self) -> None:
        calls, read = [], []

        class Engine:
            def interpret(self, text, courses=None):
                from campusyamu.agents.preference.interpreter import Interpretation

                read.append(text)
                return Interpretation(text=text, method="llm")

        it = self.interpreter(lambda t: calls.append(t) or "software engineering, music")
        it.llm = Engine()
        mine = "mama kemathi software hadanna, music walata asai"
        self.assertEqual(it.interpret(mine).text, mine)
        it.interpret("software engineering and music")
        self.assertEqual((calls, read), ([mine], ["software engineering, music", "software engineering and music"]))

        def broken(_text):
            raise RuntimeError("down")

        it.translate = broken
        with self.assertLogs("campusyamu.agents.preference.interpreter", "WARNING"):
            it.interpret("ඉංජිනේරු")
        self.assertEqual(read[-1], "engineering")


if __name__ == "__main__":
    unittest.main()
