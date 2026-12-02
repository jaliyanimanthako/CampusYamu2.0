"""The check of a student's own order (agents/my_order): the facts, the per-course suggestions, the checks on
the AI's suggestions, the CLI and the API service part.

No test calls a language model: the AI is tested through a fake call.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from campusyamu.agents.my_order import (DEADLINE_NOTE, PROMOTION_NOTE, OrderError, OrderFeedbackWriter,
                                        analyse_order, check_order)
from campusyamu.agents.my_order.__main__ import main as cli_main
from campusyamu.agents.my_order.feedback import LLMOrderFeedback, TemplateOrderFeedback, allowed_numbers, problem
from campusyamu.api.limits import DailyLimits
from campusyamu.api.service import AdvisorService
from campusyamu.memory import ChatMemory, MemoryStore


def row(code, name, uni, band, cut, unc=0.05, pref=None, car=60.0, marks=None, **extra):
    r = {"uni_code": code, "course_code": code[:3], "course_name": name, "university": uni, "site": uni,
         "band": band, "car_min": car, "status": "open", "aptitude_test": False, **extra}
    if cut is not None:
        r.update(predicted_cutoff=cut, uncertainty=unc, latest_cutoff=cut, latest_year="2024_2025",
                 forecast_year="2025_2026", evidence_confidence="high", years_met=0, years_compared=4,
                 cutoff_history=[{"academic_year": "2023_2024", "cutoff": round(cut - 0.01, 4), "status": "numeric"},
                                 {"academic_year": "2024_2025", "cutoff": cut, "status": "numeric"}])
    if pref is not None:
        r["preference_score"] = pref
        r["preference_marks"] = marks or [{"rank": 1, "phrase": "engineering", "mark": max(pref, 1), "net": pref}]
    return r


def other(net):
    return [{"rank": 1, "phrase": "engineering", "mark": 1, "net": net}]


ROWS = [
    row("008B", "Engineering", "Peradeniya", "unlikely", 1.92, pref=8),
    row("008C", "Engineering", "Sri Jayewardenepura", "unlikely", 1.81, pref=8),
    row("008G", "Engineering", "Moratuwa", "unlikely", 2.08, pref=8),
    row("008E", "Engineering", "Jaffna", "strong", 1.50, unc=0.1, pref=8, car=300),
    row("092K", "Tourism", "Rajarata", "strong", 1.40, pref=-5, marks=other(-5)),
    row("114U", "HR Development", "Uva Wellassa", "strong", 1.45, pref=-4, marks=other(-4)),
    row("012F", "Computer Science", "Ruhuna", "competitive", 1.55, pref=5),
    row("031D", "Peace Studies", "Kelaniya", "unlikely", 1.70, pref=-6, marks=other(-6)),
    row("024G", "Design", "Moratuwa", "strong", 0.70, unc=0.4, pref=8, car=56, aptitude_test=True,
        marks=[{"rank": 1, "phrase": "engineering", "mark": 1, "net": -1},
               {"rank": 2, "phrase": "design", "mark": 9, "net": 8}]),
    row("777X", "New Course", "Somewhere", "no_history", None, pref=0, zscore_note="no cut-off history"),
    row("010G", "Engineering (TM)", "Moratuwa", "strong", 1.49, unc=0.1, pref=8, car=56),
    row("025A", "Law", "Colombo", "unlikely", 1.96, pref=-9, marks=other(-9)),
]
REPORT = {
    "profile": {"stream": "Physical Science", "z_score": 1.56, "admission_district": "Gampaha"},
    "origin": {"town": "Minuwangoda", "district": "Gampaha"},
    "preferences": {"text": "engineering, design", "preferences": [{"rank": 1, "phrase": "engineering"},
                                                                  {"rank": 2, "phrase": "design"}]},
    "bands": {band: [r for r in ROWS if r["band"] == band]
              for band in ("strong", "competitive", "unlikely", "no_history")},
    "rankings": {"distance": {"suggestions": [{"uni_code": "008E", "position": 1}, {"uni_code": "092K", "position": 2}]}},
}


def kinds(result):
    return [i["kind"] for i in result["issues"]]


def advice_for(advice, code):
    return next(a for a in advice if a["uni_code"] == code)


class SelectionRuleTests(unittest.TestCase):
    def test_a_course_below_one_with_a_lower_cut_off_is_never_reached(self) -> None:
        a = analyse_order(REPORT, ["008B", "008C", "008G", "008E"])
        e = {x["uni_code"]: x for x in a["entries"]}
        self.assertEqual(e["008G"]["blocked_by"]["uni_code"], "008B")    # the earliest course with a lower cut-off
        self.assertEqual(e["008G"]["blocked_by"]["level"], "never")
        self.assertEqual(e["008G"]["reach"], "never_reached")
        never = next(i for i in a["issues"] if i["kind"] == "never_reached")
        self.assertEqual((never["severity"], never["uni_codes"], never["promotion_note"]), ("high", ["008G"], True))
        self.assertIn("costs you nothing", never["text"])
        self.assertNotIn("suggested", a)                                  # no suggested order any more

    def test_only_courses_that_match_the_interests_are_moved_up(self) -> None:
        a = analyse_order(REPORT, ["008E", "025A", "008G"])            # Law (-9) and Moratuwa (+8) both behind Jaffna
        harmless = next(i for i in a["issues"] if i["kind"] == "never_reached_no_interest")
        self.assertEqual((harmless["uni_codes"], harmless["severity"]), (["025A"], "low"))
        self.assertIn("does no harm", harmless["text"])
        self.assertEqual(advice_for(a["decisions"], "008G")["suggestion"], "move_up")
        self.assertEqual(advice_for(a["decisions"], "025A")["suggestion"], "keep")

    def test_the_two_trade_offs_in_words(self) -> None:
        a = analyse_order(REPORT, ["008E", "092K", "008G", "012F"])    # 012F blocked by #2, Jaffna is #1
        long_shot = advice_for(a["decisions"], "008G")["text"]
        self.assertIn("a long shot (forecast cut-off 2.0800, your Z-score 1.5600;", long_shot)
        self.assertIn("it costs nothing, because if you miss it UGC moves on", long_shot)
        self.assertIn("if seats open in a later round", long_shot)
        within = advice_for(a["decisions"], "012F")["text"]               # competitive, behind the likely placement
        self.assertIn("your Z-score is close to its expected cut-off", within)
        self.assertIn("you never get it: #1 Engineering at Jaffna comes first and your score reaches it", within)
        self.assertIn("Move it up, above #1", within)
        self.assertNotIn("lower cut-off", within)                         # Jaffna's is not lower than its own

    def test_interest_comes_first_a_placement_outside_the_interests_goes_down(self) -> None:
        a = analyse_order(REPORT, ["092K", "114U", "024G", "008E"])      # Tourism first: outside the interests
        issue = a["issues"][0]
        self.assertEqual((issue["kind"], issue["severity"], issue["placed"]), ("placement_not_your_interest",
                                                                              "high", "092K"))
        self.assertIn("doesn't match your interests (engineering, design)", issue["text"])
        self.assertEqual(issue["others"], ["114U"])                       # also reached, also outside the interests
        first = a["decisions"][0]
        self.assertEqual((first["uni_code"], first["suggestion"]), ("092K", "move_down"))
        self.assertEqual({d["uni_code"]: d["suggestion"] for d in a["decisions"][1:3]},
                         {"024G": "move_up", "008E": "move_up"})          # the interest courses, best match first
        self.assertNotIn("closer_option", kinds(a))                       # distance only between interest courses

    def test_a_strong_match_for_one_interest_counts(self) -> None:
        third = copy.deepcopy(REPORT)
        third["bands"]["strong"].append(row("034G", "Fashion Design", "Moratuwa", "strong", 0.80, pref=4.8,
                                            marks=[{"rank": 1, "phrase": "engineering", "mark": 2, "net": -3},
                                                   {"rank": 2, "phrase": "design", "mark": 8, "net": 6}]))
        a = analyse_order(third, ["034G"])
        self.assertEqual(a["entries"][0]["interest"]["tier"], "match")   # 4.8 overall, but 6 for "design"
        self.assertTrue(a["entries"][0]["interest"]["counts_as_match"])

    def test_without_interests_likeliness_then_distance_decide(self) -> None:
        bare = copy.deepcopy(REPORT)
        bare["preferences"] = {"text": "", "preferences": []}
        for band in bare["bands"].values():
            for r in band:
                r.pop("preference_score", None)
                r.pop("preference_marks", None)
        a = analyse_order(bare, ["008E", "008G", "010G"])
        self.assertEqual({d["uni_code"]: d["suggestion"] for d in a["decisions"]},
                         {"008G": "move_up", "010G": "your_choice", "008E": "keep"})
        self.assertNotIn("placement_not_your_interest", kinds(a))

    def test_never_reached_courses_are_grouped(self) -> None:
        a = analyse_order(REPORT, ["008E", "008C", "008B", "008G"])
        group = [i for i in a["issues"] if i["kind"] == "never_reached"]
        self.assertEqual(len(group), 1)
        self.assertEqual(group[0]["uni_codes"], ["008C", "008B", "008G"])
        self.assertIn("3 courses that match your interests", group[0]["text"])

    def test_an_interest_after_the_likely_placement_is_a_choice(self) -> None:
        a = analyse_order(REPORT, ["008E", "092K", "024G"])              # design only after Jaffna (engineering)
        issue = next(i for i in a["issues"] if i["kind"] == "interest_after_placement")
        self.assertEqual((issue["phrase"], issue["best"], issue["placed"]), ("design", "024G", "008E"))
        d = advice_for(a["decisions"], "024G")
        self.assertEqual(d["suggestion"], "your_choice")
        self.assertIn("If design is a real option for you, move Design above #1", d["text"])
        self.assertIn("keep your order", d["text"])
        self.assertIn("needs an aptitude test", d["text"])
        self.assertEqual(a["decisions"][0]["uni_code"], "024G")           # the biggest decision comes first
        first = analyse_order(REPORT, ["024G", "008E"])                  # design first: now engineering comes after
        self.assertEqual([i["phrase"] for i in first["issues"] if i["kind"] == "interest_after_placement"],
                         ["engineering"])

    def test_a_closer_option_about_as_good_is_a_choice(self) -> None:
        a = analyse_order(REPORT, ["008E", "010G"])                    # Jaffna 5h00, Moratuwa (TM) 56 min, both strong
        issue = next(i for i in a["issues"] if i["kind"] == "closer_option")
        self.assertEqual((issue["placed"], issue["closer"], issue["on_list"]), ("008E", "010G", True))
        self.assertIn("56 min from home", issue["text"])
        self.assertIn("if you'd rather study closer to home", issue["text"])
        self.assertEqual(advice_for(a["decisions"], "010G")["suggestion"], "your_choice")
        self.assertEqual(advice_for(a["decisions"], "008E")["suggestion"], "keep")
        off = analyse_order(REPORT, ["008E"])
        issue = next(i for i in off["issues"] if i["kind"] == "closer_option")
        self.assertEqual((issue["closer"], issue["on_list"]), ("010G", False))
        self.assertIn("not on your list", issue["text"])
        self.assertIn("about 5h00 from home", off["landing"]["text"])

    def test_overlapping_ranges_are_only_rarely_reached(self) -> None:
        a = analyse_order(REPORT, ["008E", "012F"])                     # 1.50 ± 0.10 then 1.55 ± 0.05
        self.assertEqual(a["entries"][1]["blocked_by"]["level"], "rarely")
        self.assertIn("rarely_reached", kinds(a))

    def test_landing_and_reach_words(self) -> None:
        a = analyse_order(REPORT, ["008B", "012F", "008E", "024G"])
        self.assertEqual([e["reach"] for e in a["entries"]],
                         ["long_shot", "real_chance", "likely_landing", "backup"])
        self.assertEqual(a["landing"]["position"], 3)

    def test_no_strong_choice_means_no_safety_net(self) -> None:
        a = analyse_order(REPORT, ["008G", "008B", "012F"])
        self.assertEqual(a["landing"]["position"], None)
        self.assertEqual(a["issues"][0]["kind"], "no_safety_net")

    def test_better_interest_match_after_the_likely_placement(self) -> None:
        a = analyse_order(REPORT, ["092K", "114U", "008E"])
        issue = next(i for i in a["issues"] if i["kind"] == "better_match_after_placement")
        self.assertEqual((issue["uni_codes"], issue["placed"]), (["008E"], "092K"))
        self.assertNotIn("008E", [c for i in a["issues"] if i["kind"] == "rarely_reached" for c in i["uni_codes"]])

    def test_a_buried_interest_match(self) -> None:
        a = analyse_order(REPORT, ["777X", "031D", "012F", "008E"])      # 012F (+5) behind two weaker matches
        buried = next(i for i in a["issues"] if i["kind"] == "buried_interest")
        self.assertIn("012F", buried["uni_codes"])
        self.assertEqual(advice_for(a["decisions"], "012F")["suggestion"], "move_up")

    def test_first_interest_missing_from_the_list(self) -> None:
        a = analyse_order(REPORT, ["092K", "114U"])
        issue = next(i for i in a["issues"] if i["kind"] == "top_interest_missing")
        self.assertIn("\"engineering\"", issue["text"])
        self.assertEqual(issue["suggestions"][0], "010G")              # strong options first, then nearest

    def test_per_course_checks_and_fixed_notes(self) -> None:
        a = analyse_order(REPORT, ["008E", "024G", "777X"])
        self.assertTrue({"aptitude_test", "no_history", "closer_option", "short_list"} <= set(kinds(a)))
        self.assertNotIn("far_from_home", kinds(a))                    # the closer option already says it
        self.assertEqual((a["promotion_note"], a["deadline_note"]), (PROMOTION_NOTE, DEADLINE_NOTE))
        self.assertIn("§4.2", PROMOTION_NOTE)
        self.assertIn("two weeks", DEADLINE_NOTE)
        self.assertIsNone(a["entries"][2]["numbers"])

    def test_numbers_are_the_real_facts(self) -> None:
        n = analyse_order(REPORT, ["008B"])["entries"][0]["numbers"]
        self.assertEqual(n["z_score"], 1.56)
        self.assertEqual(n["forecast"], {"year": "2025/2026", "cutoff": 1.92, "give_or_take": 0.05, "low": 1.87,
                                         "high": 1.97, "confidence": "high"})
        self.assertEqual(n["past_cutoffs"][-1], {"year": "2024/2025", "cutoff": 1.92, "status": "numeric"})

    def test_old_reports_get_the_past_cut_offs_from_the_lookup(self) -> None:
        old = copy.deepcopy(REPORT)
        for band in old["bands"].values():
            for r in band:
                r.pop("cutoff_history", None)
        asked = []

        def lookup(r, profile):
            asked.append((r["uni_code"], profile["admission_district"]))
            return [{"academic_year": "2022_2023", "cutoff": 1.9, "status": "numeric"}]

        a = analyse_order(old, ["008B", "777X"], history=lookup)
        self.assertEqual(asked, [("008B", "Gampaha")])
        self.assertEqual(a["entries"][0]["numbers"]["past_cutoffs"][0]["year"], "2022/2023")

    def test_the_list_itself_is_checked(self) -> None:
        for codes, expected in ((["008B", "008b"], "twice"), (["999Z"], "not one of the courses"),
                                ([], "at least one"), (["008B"] * 126, "at most 125")):
            with self.assertRaises(OrderError) as caught:
                analyse_order(REPORT, codes)
            self.assertTrue(any(expected in e for e in caught.exception.errors), caught.exception.errors)


class AdviceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.analysis = analyse_order(REPORT, ["008B", "008C", "008G", "008E", "092K", "024G"])

    def fake_llm(self, raw):
        llm = object.__new__(LLMOrderFeedback)
        llm.model, llm.template = "fake-model", TemplateOrderFeedback()
        llm._call = lambda payload: raw
        return llm

    def test_template_uses_the_rules_suggestions(self) -> None:
        fb = TemplateOrderFeedback().write(self.analysis)
        self.assertEqual([a["uni_code"] for a in fb["advice"]], [d["uni_code"] for d in self.analysis["decisions"]])
        self.assertTrue(all(a["source"] == "template" for a in fb["advice"]))
        self.assertIn("can't get your \"design\" courses", fb["summary"])
        self.assertNotIn("%", json.dumps(fb))
        allowed = allowed_numbers(self.analysis)
        for a in fb["advice"]:
            self.assertIsNone(problem(a["text"], allowed), a["text"])

    def test_the_checks_on_model_text(self) -> None:
        allowed = allowed_numbers(self.analysis)
        self.assertIsNone(problem("Your Z-score 1.56 is below the forecast of 1.92 (± 0.05).", allowed))
        self.assertIsNone(problem("At or above the cut-off in 0 of 4 past years.", allowed))
        self.assertIn("chance as a number", problem("About a 40% chance.", allowed))
        self.assertIn("chance as a number", problem("a 1 in 3 chance", allowed))
        self.assertIn("chance as a number", problem("the probability is low", allowed))
        self.assertIn("not in the facts", problem("The cut-off will be 1.7345.", allowed))

    def test_ai_suggestions_are_checked_one_by_one(self) -> None:
        fb = self.fake_llm({
            "summary": "You have a 30% chance at Moratuwa.",
            "advice": [
                {"uni_code": "024G", "suggestion": "your_choice", "text": "Design is strong for you; move it up if "
                                                                         "design is a real option."},
                {"uni_code": "092K", "suggestion": "move_up", "text": "Tourism is great."},    # no interest match
                {"uni_code": "008G", "suggestion": "move_up", "text": "Cut-off will be 2.3456."},  # invented number
                {"uni_code": "024G", "suggestion": "keep", "text": "Twice."},                    # repeated course
                {"uni_code": "008B", "suggestion": "maybe", "text": "Unknown suggestion."},
            ]}).write(self.analysis)
        self.assertEqual(fb["method"], "llm")
        self.assertNotIn("30%", fb["summary"])                                   # the template summary instead
        codes = [(a["uni_code"], a["suggestion"], a["source"]) for a in fb["advice"]]
        self.assertEqual(codes[0], ("024G", "your_choice", "llm"))
        self.assertNotIn("092K", [c for c, _, _ in codes])
        self.assertIn(("008G", "move_up", "template"), codes)                   # the rules' one replaces it
        self.assertEqual([c for c, _, _ in codes].count("024G"), 1)
        self.assertTrue(any("doesn't match your interests" in n for n in fb["notes"]))
        self.assertTrue(any("not in the facts" in n for n in fb["notes"]))

    def test_no_usable_ai_suggestion_falls_back_to_the_rules(self) -> None:
        fb = self.fake_llm({"summary": "s", "advice": []}).write(self.analysis)
        self.assertEqual([a["source"] for a in fb["advice"]], ["template"] * len(self.analysis["decisions"]))

    def test_the_request_holds_the_facts_and_a_strict_schema(self) -> None:
        llm = object.__new__(LLMOrderFeedback)
        llm.model = "fake-model"
        payload = llm.request_payload(self.analysis)
        self.assertTrue(payload["text"]["format"]["strict"])
        system = payload["input"][0]["content"]
        self.assertIn("NEVER give a probability", system)
        self.assertIn("you do NOT write a new order", system)
        facts = json.loads(payload["input"][1]["content"])
        self.assertEqual(facts["student"]["interests"], "engineering, design")
        self.assertTrue(facts["rules_suggestions"])
        item = payload["text"]["format"]["schema"]["properties"]["advice"]["items"]["properties"]
        self.assertEqual(item["suggestion"]["enum"], ["move_up", "keep", "move_down", "your_choice"])

    def test_a_long_list_sends_one_line_for_courses_that_dont_matter(self) -> None:
        many = copy.deepcopy(REPORT)
        extra = [row(f"9{i:02d}X", f"Filler {i}", "U", "strong", 1.0 - i / 100, pref=-3, marks=other(-3))
                 for i in range(30)]
        many["bands"]["strong"] += extra
        a = analyse_order(many, ["008E"] + [r["uni_code"] for r in extra] + ["024G"])
        facts = LLMOrderFeedback.facts(a)
        full = {c["uni_code"] for c in facts["courses"]}
        self.assertTrue({"008E", "024G"} <= full)                                  # placement, interest match
        self.assertIn("929X", {c["uni_code"] for c in facts["other_courses_brief"]})

    def test_a_failed_call_falls_back_to_the_rules(self) -> None:
        writer = OrderFeedbackWriter(use_llm=False)
        writer.llm = object.__new__(LLMOrderFeedback)

        def boom(analysis):
            raise RuntimeError("provider down")

        writer.llm.write = boom
        fb = writer.write(self.analysis)
        self.assertEqual(fb["method"], "template")
        self.assertIn("AI call failed (provider down)", fb["notes"][-1])

    def test_check_order_adds_the_advice(self) -> None:
        result = check_order(REPORT, ["008E"], writer=OrderFeedbackWriter(use_llm=False))
        self.assertEqual(result["feedback"]["method"], "template")
        self.assertNotIn("suggested", result)


class CliTests(unittest.TestCase):
    def test_cli_checks_a_report_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            path.write_text(json.dumps(REPORT), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli_main(["--report", str(path), "--order", "008E,092K", "008G", "024G"]), 0)
            text = out.getvalue()
            self.assertIn("Suggestions, course by course", text)
            self.assertIn("Design — Moratuwa: YOUR CHOICE", text)
            self.assertIn("Engineering — Moratuwa: MOVE UP", text)
            self.assertIn("Promotion Declaration", text)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli_main(["--report", str(path), "--order", "999Z"]), 2)
            self.assertIn("999Z is not one of the courses", err.getvalue())


class ServiceTests(unittest.TestCase):
    """AdvisorService.check_order / my_order, without the heavy course finder."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        svc = object.__new__(AdvisorService)
        svc.options = {"llm_available": False, "preference_ai_available": False}
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        svc.limits = DailyLimits(lambda: self.store, {"chat": 2, "ai_recommendations": 1, "research": 1,
                                                       "order_check": 1})
        svc._order_writers = {}
        svc.cutoff_history = lambda r, p: None
        self.svc = svc

    def test_sign_in_off_needs_the_report(self) -> None:
        status, data = self.svc.check_order({"uni_codes": ["008E"]})
        self.assertEqual(status, 400)
        self.assertIn("Send the report", data["errors"][0])
        status, data = self.svc.check_order({"uni_codes": ["008B", "008G"], "report": REPORT})
        self.assertEqual((status, data["used_llm"], data["entries"][1]["reach"]), (200, False, "never_reached"))
        self.assertNotIn("saved_at", data)

    def test_signed_in_uses_the_saved_search_and_saves_the_check(self) -> None:
        self.assertEqual(self.svc.check_order({"uni_codes": ["008E"]}, "u")[0], 400)   # no search yet
        self.assertEqual(self.svc.my_order("u")[0], 404)
        self.store.save_results("u", {"stream": "Physical Science"}, REPORT, False)
        status, data = self.svc.check_order({"uni_codes": ["008b", "008g"], "report": {"bands": {}}}, "u")
        self.assertEqual((status, data["uni_codes"]), (200, ["008B", "008G"]))       # the saved report, not the body
        status, saved = self.svc.my_order("u")
        self.assertEqual((status, saved["uni_codes"], saved["saved_at"]), (200, ["008B", "008G"], data["saved_at"]))
        status, data = self.svc.check_order({"uni_codes": ["008B", "999Z"]}, "u")
        self.assertEqual(status, 400)
        self.assertEqual(self.svc.my_order("u")[1]["uni_codes"], ["008B", "008G"])   # a failed check keeps the old
        self.store.delete_user("u")
        self.assertEqual(self.svc.my_order("u")[0], 404)

    def test_the_ai_advice_has_a_daily_limit(self) -> None:
        self.svc.options["llm_available"] = True
        fake = OrderFeedbackWriter(use_llm=False)
        fake.write = lambda analysis: {"method": "llm", "model": "m", "summary": "s", "advice": [], "notes": []}
        self.svc._order_writers[True] = fake
        body = {"uni_codes": ["008E"], "report": REPORT}
        self.store.save_results("u", {}, REPORT, False)
        self.assertEqual(self.svc.check_order(body, "u")[1]["used_llm"], True)
        status, data = self.svc.check_order(body, "u")
        self.assertEqual(status, 429)
        self.assertIn("Untick", data["errors"][0])
        status, data = self.svc.check_order({**body, "use_llm": False}, "u")        # still works without AI
        self.assertEqual((status, data["used_llm"]), (200, False))


if __name__ == "__main__":
    unittest.main()
