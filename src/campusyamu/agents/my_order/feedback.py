"""The judgement part of the order check: a summary and a suggestion per course (no suggested order).

The student keeps their own order and decides course by course. For each course that needs a decision
they get a suggestion (move_up, keep, move_down, your_choice) and the trade-off behind it, e.g.:

* an interest course listed low: "if a course above it that your score reaches comes first, you never get it";
* a long shot they'd still like: "listed low it is never considered; listed at the top it costs nothing".

* ``LLMOrderFeedback`` gives the model (models.<provider>.my_order) the student, the rule, full facts for the
  courses that matter (the default decisions, the likely placement, the first 15, interest matches, courses
  named in a finding) and one line for every other course. It weighs interests, past cut-offs and distance and
  returns a summary and up to MAX_ADVICE suggestions, most important first (one call, strict JSON schema).
* Every suggestion is checked before it is shown: a known course, once; "move_up" only for a course that
  matches the student's interests; no probability or percentage; every decimal one of the facts. One that
  fails is dropped, and the rules' suggestion for that course (if any) is used.
* ``TemplateOrderFeedback`` uses the rules' decisions (``analysis["decisions"]``) with their fixed wording
  (no key, a failed call, the daily limit, and the tests).
* ``OrderFeedbackWriter`` picks the LLM when a key is set, else the template.

The facts themselves (eligibility, cut-off comparisons, numbers) always come from ``analysis``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from campusyamu.core import llm, settings
from campusyamu.prompts.my_order import MY_ORDER_SYSTEM

from .analysis import MAX_ADVICE, REACH_TEXT, SUGGESTIONS, _car, matches_interests

MAX_TEXT_CHARS = 700
FULL_FACTS_TOP = 15            # the first courses of the list always get full facts
# a chance given as a number: 40%, 40 percent, 1 in 3 chance, odds, probability
ODDS = re.compile(r"%|\bper ?cent\b|\bprobabilit|\bodds\b|\b\d+\s*(?:in|out of)\s*\d+\s*chance", re.I)
DECIMAL = re.compile(r"(?<![\d.])\d+\.\d+(?!\.?\d)")         # 1.7345 (also before a full stop), not 1.2.3
SUGGESTION_TEXT = {"move_up": "move up", "keep": "keep", "move_down": "move down", "your_choice": "your choice"}


def _fmt(value: float) -> str:
    return f"{value:.4f}"


def entry_numbers(e: dict[str, Any]) -> str:
    """The entry's facts in one line, e.g. 'Your Z-score 1.5600; forecast cut-off for 2025/2026 1.4812 ± 0.0620
    (medium confidence); past cut-offs 2024/2025 1.4500, 2023/2024 1.4021; at or above in 3 of 4 past years;
    56 min from home by car.'"""

    n = e.get("numbers")
    if not n:
        return e.get("no_history_note") or "No past cut-off for your district."
    f = n["forecast"]
    bits = []
    if n.get("z_score") is not None:
        bits.append(f"your Z-score {_fmt(n['z_score'])}")
    bits.append(f"forecast cut-off{' for ' + f['year'] if f.get('year') else ''} {_fmt(f['cutoff'])} "
                f"± {_fmt(f['give_or_take'])}" + (f" ({f['confidence']} confidence)" if f.get("confidence") else ""))
    every = (n.get("past_cutoffs") or [])[::-1]                    # newest first
    past = every[:4]
    if past:
        bits.append("past cut-offs " + ", ".join(f"{p['year']} {_fmt(p['cutoff'])}" if p.get("cutoff") is not None
                                                  else f"{p['year']} NQC" for p in past)
                    + (f" and {len(every) - 4} earlier year{'s' if len(every) > 5 else ''}" if len(every) > 4 else ""))
    elif n["latest"].get("cutoff") is not None:
        bits.append(f"last cut-off {n['latest']['year']} {_fmt(n['latest']['cutoff'])}")
    met = n.get("years_at_or_above") or {}
    if met.get("compared"):
        bits.append(f"at or above the cut-off in {met['met']} of {met['compared']} past years")
    if e.get("car_min") is not None:
        bits.append(f"{_car(e['car_min'])} from home by car")
    text = "; ".join(bits)
    return text[0].upper() + text[1:] + "."


class TemplateOrderFeedback:
    method = "template"

    def write(self, analysis: dict[str, Any]) -> dict[str, Any]:
        c = analysis["counts"]
        summary = (f"Your list has {c['entries']} course{'s' if c['entries'] != 1 else ''}: {c['strong']} strong, "
                   f"{c['competitive']} competitive, {c['reach']} reach and {c['unlikely']} unlikely by past cut-offs"
                   + (f", {c['no_history']} without a past cut-off" if c["no_history"] else "") + ". "
                   + analysis["landing"]["text"])
        kinds = {i["kind"]: i for i in analysis["issues"]}
        if "placement_not_your_interest" in kinds:
            i = kinds["placement_not_your_interest"]
            summary += (f" That course doesn't match your interests, and while it and other courses outside your "
                        f"interests are above them, your {len(i['matches'])} interest course"
                        f"{'s' if len(i['matches']) != 1 else ''} can't be given to you: move your interest courses "
                        "to the top, the ambitious ones first and the ones you're sure to get after them.")
        wanted = len(kinds.get("never_reached", {}).get("uni_codes", []))
        harmless = len(kinds.get("never_reached_no_interest", {}).get("uni_codes", []))
        if "interest_after_placement" in kinds and "placement_not_your_interest" not in kinds:
            phrases = [i["phrase"] for i in analysis["issues"] if i["kind"] == "interest_after_placement"]
            summary += (" With this order you can't get your \"" + "\", \"".join(phrases) + "\" courses: all of them "
                        "come after your likely placement.")
        if wanted:
            summary += (f" {wanted} course{'s' if wanted != 1 else ''} that match{'' if wanted != 1 else 'es'} your "
                        "interests " + ("are" if wanted != 1 else "is") + " almost never reached where "
                        + ("they are" if wanted != 1 else "it is") + ".")
        if harmless:
            summary += (f" {harmless} that don't match your interests {'are' if harmless != 1 else 'is'} never "
                        "reached either, which does no harm.")
        if "closer_option" in kinds:
            summary += " There is a much closer option that is about as good as your likely placement."
        if analysis["decisions"]:
            summary += " The suggestions below go course by course; the choice is yours."
        return {"method": self.method, "summary": summary,
                "advice": [{**d, "source": "template"} for d in analysis["decisions"]], "notes": []}


def allowed_numbers(analysis: dict[str, Any]) -> set[str]:
    """Every decimal the facts contain, written with 1 to 4 decimals (what a text may quote)."""

    values: set[float] = set()

    def walk(node: Any) -> None:
        if isinstance(node, bool):
            return
        if isinstance(node, (int, float)):
            values.add(float(node))
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            values.update(float(x) for x in DECIMAL.findall(node))

    walk({k: analysis[k] for k in ("student", "entries", "issues", "decisions")})
    return {f"{v:.{d}f}" for v in values for d in range(1, 5)}


def problem(text: str, allowed: set[str]) -> str | None:
    """Why a text from the model can't be shown, or None."""

    if ODDS.search(text):
        return "gives a chance as a number"
    unknown = [n for n in DECIMAL.findall(text) if n not in allowed]
    if unknown:
        return f"has numbers that are not in the facts ({', '.join(unknown[:3])})"
    return None


class LLMOrderFeedback:
    method = "llm"

    def __init__(self, model: str | None = None, api_key: str | None = None, timeout: int = 180) -> None:
        self.model = model or settings.model("my_order", default=settings.model("feedback"))
        self.api_key = api_key or llm.require_key()
        self.timeout = timeout
        self.template = TemplateOrderFeedback()

    @staticmethod
    def facts(analysis: dict[str, Any]) -> dict[str, Any]:
        """Full facts for the courses that matter, one line for the rest (a long list stays readable)."""

        named = {c for i in analysis["issues"] for c in i["uni_codes"]}
        named |= {d["uni_code"] for d in analysis["decisions"]}
        named.add(analysis["landing"].get("uni_code"))
        full_keys = ("position", "uni_code", "course_name", "university", "band", "verdict", "no_history_note",
                     "interest", "car_min", "flags", "reach", "blocked_by", "issues")
        full, brief = [], []
        for e in analysis["entries"]:
            if e["uni_code"] in named or e["position"] <= FULL_FACTS_TOP or matches_interests(e) and e["interest"]:
                item = {**{k: e[k] for k in full_keys}, "reach_meaning": REACH_TEXT[e["reach"]]}
                if e["numbers"]:
                    n = e["numbers"]
                    item["numbers"] = {**n, "past_cutoffs": n["past_cutoffs"][-4:]}     # the latest four years
                full.append(item)
            else:
                f = (e.get("numbers") or {}).get("forecast") or {}
                brief.append({"position": e["position"], "uni_code": e["uni_code"],
                              "course": f"{e['course_name']} at {e['university']}", "band": e["band"],
                              "forecast_cutoff": f.get("cutoff"), "interest_score": (e["interest"] or {}).get("score"),
                              "counts_as_match": matches_interests(e),
                              "car_min": e["car_min"], "reach": e["reach"]})
        return {
            "student": analysis["student"],
            "rule": analysis["rule"],
            "likely_placement": analysis["landing"],
            "courses": full,
            "other_courses_brief": brief,
            "issues": [{k: i[k] for k in ("kind", "severity", "uni_codes", "text") if k in i}
                       for i in analysis["issues"]],
            "rules_suggestions": [{k: d[k] for k in ("uni_code", "position", "suggestion", "kind", "text")}
                                  for d in analysis["decisions"]],
        }

    def request_payload(self, analysis: dict[str, Any]) -> dict[str, Any]:
        code = {"type": "string", "enum": [e["uni_code"] for e in analysis["entries"]]}
        schema = {
            "type": "object", "additionalProperties": False,
            "required": ["summary", "advice"],
            "properties": {
                "summary": {"type": "string"},
                "advice": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["uni_code", "suggestion", "text"],
                    "properties": {"uni_code": code, "suggestion": {"type": "string", "enum": list(SUGGESTIONS)},
                                   "text": {"type": "string"}}}},
            },
        }
        return {"model": self.model, "store": False, "max_output_tokens": 16000,
                "input": [{"role": "system", "content": MY_ORDER_SYSTEM},
                          {"role": "user", "content": json.dumps(self.facts(analysis), ensure_ascii=False,
                                                                 default=str)}],
                "text": {"format": {"type": "json_schema", "name": "my_order_advice", "strict": True,
                                    "schema": schema}}}

    def _call(self, payload: dict[str, Any]) -> dict[str, Any]:
        return llm.call_structured(payload, self.api_key, self.timeout, "CampusYamu-MyOrder/0.3")

    def write(self, analysis: dict[str, Any]) -> dict[str, Any]:
        return self.parse(self._call(self.request_payload(analysis)), analysis)

    def parse(self, raw: dict[str, Any], analysis: dict[str, Any]) -> dict[str, Any]:
        """Keep each suggestion that passes the checks; the rules' suggestions fill in when none does."""

        fallback = self.template.write(analysis)
        allowed = allowed_numbers(analysis)
        by_code = {e["uni_code"]: e for e in analysis["entries"]}
        notes: list[str] = []

        def clean(value: Any, limit: int) -> str:
            return " ".join(str(value or "").split())[:limit]

        summary = clean(raw.get("summary"), 2 * MAX_TEXT_CHARS)
        if summary and (why := problem(summary, allowed)):
            notes.append(f"summary {why}; used the template summary")
            summary = ""
        advice, seen = [], set()
        for item in raw.get("advice") or []:
            code, kind, text = item.get("uni_code"), item.get("suggestion"), clean(item.get("text"), MAX_TEXT_CHARS)
            if code not in by_code or code in seen or kind not in SUGGESTIONS or not text:
                continue
            if kind == "move_up" and not matches_interests(by_code[code]):
                notes.append(f"suggestion for {code} dropped: move up for a course that doesn't match your interests")
                continue
            if why := problem(text, allowed):
                notes.append(f"suggestion for {code} {why}; dropped it")
                continue
            seen.add(code)
            e = by_code[code]
            advice.append({"uni_code": code, "position": e["position"], "course_name": e["course_name"],
                           "university": e["university"], "suggestion": kind, "text": text, "source": "llm"})
        # a course the rules flagged must not lose its suggestion because the model's was dropped or missing
        for d in fallback["advice"]:
            if d["uni_code"] not in seen and d["suggestion"] in ("move_up", "your_choice") and \
                    any(n.startswith(f"suggestion for {d['uni_code']}") for n in notes):
                advice.append(d)
                seen.add(d["uni_code"])
        if not advice:
            advice = fallback["advice"]
            if analysis["decisions"]:
                notes.append("no usable AI suggestion; used the rules' suggestions")
        return {"method": self.method, "model": self.model, "summary": summary or fallback["summary"],
                "advice": advice[:MAX_ADVICE], "notes": notes}


class OrderFeedbackWriter:
    """LLM when available and wanted, template otherwise (or when the call fails)."""

    def __init__(self, use_llm: bool = True, model: str | None = None) -> None:
        self.template = TemplateOrderFeedback()
        self.llm: LLMOrderFeedback | None = None
        self.reason = "AI off"
        if use_llm:
            try:
                self.llm = LLMOrderFeedback(model=model)
            except RuntimeError as exc:
                self.reason = f"AI not used: {exc}"

    def write(self, analysis: dict[str, Any]) -> dict[str, Any]:
        if self.llm is not None:
            try:
                return self.llm.write(analysis)
            except (RuntimeError, ValueError, KeyError) as exc:
                result = self.template.write(analysis)
                result["notes"].append(f"AI call failed ({exc}); used the rules' suggestions")
                return result
        result = self.template.write(analysis)
        result["notes"].append(self.reason + "; used the rules' suggestions")
        return result
