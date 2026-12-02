"""Check a student's own order of Uni-Codes against how UGC selects (deterministic, no LLM).

The rule everything rests on (handbook 2024/25, §3.1 point 14): UGC places a student in their most
preferred Uni-Code whose seats are not already filled by students with higher Z-scores; only then does
it look at the next one. So a course listed below one with a lower cut-off (same admission district)
is almost never reached: a score high enough for it is also high enough for the one above. Listing
the more competitive course first costs nothing: when it is missed, UGC moves on to the next.

``analyse_order(report, uni_codes)`` takes the pipeline report (the student's eligible courses with
their Z-score analysis) and the student's list, and returns facts only:

* every entry with its numbers: the student's Z-score, past cut-offs per year for their district, the
  forecast cut-off with its give-or-take range and confidence, the years at or above the cut-off,
  the band and a plain verdict, the interest match, travel time, flags;
* where the student most likely lands (words, never a percentage);
* issues: never reached, no safety net, a better interest match only reached after a likely
  placement, a buried interest, the top interest missing, a short list, aptitude tests, O/L checks,
  no cut-off history, far from home;
* ``decisions``: the courses that need a decision (at most MAX_ADVICE), each with a default suggestion
  (move_up, keep, your_choice) and its two-sided reason. There is no suggested order: the student keeps
  their own and decides course by course. The AI (``feedback``) may reword and reweigh these;
* the fixed promotion and deadline notes (handbook §4.2 and §5 C).

There are no probabilities anywhere: past cut-offs and forecasts are facts the student can check,
a chance of admission is not something past cut-offs can support.
"""

from __future__ import annotations

from typing import Any, Callable

from campusyamu.core import settings

MAX_CHOICES = 125                     # handbook §3.1 point 6: up to 125 Uni-Codes
FAR_MINUTES = settings.get("my_order.far_minutes", 240)          # "far from home" note from this car time
SHORT_LIST = settings.get("my_order.short_list", 10)            # fewer entries than this: suggest adding more
INTEREST_GAP = settings.get("my_order.interest_gap", 3)          # preference-score gap that counts as "better"
BURIED_AFTER = settings.get("my_order.buried_after", 2)          # weaker matches above it before it is "buried"
TOP_INTEREST_MARK = settings.get("my_order.top_interest_mark", 5)  # interest mark (1-10) that counts as a match
MAX_ADVICE = settings.get("my_order.max_advice", 15)            # courses that get a suggestion, most important first
STRONG_MATCH = settings.get("my_order.strong_match", 5)          # interest score (-9..+9), overall or for one interest,
                                                                 # from which a course matches
PARTIAL_MATCH = settings.get("my_order.partial_match", 1)        # ... a partial match: counts only when nothing matches
SUGGESTIONS = ("move_up", "keep", "move_down", "your_choice")
CLOSER_MINUTES = settings.get("my_order.closer_minutes", 60)     # "a closer option" saves at least this much car time
CLOSER_SHARE = settings.get("my_order.closer_share", 0.6)        # ... and takes at most this share of the time
SAME_DISTANCE = 15                                               # car minutes: "about the same distance"
BAND_ORDER = ["strong", "competitive", "reach", "unlikely", "no_history"]
CUTOFF_TEXT = {           # the course's cut-off against the student's Z-score, by band
    "strong": "within reach of your Z-score",
    "competitive": "close to your Z-score",
    "reach": "a little above your Z-score, so it is ambitious",
    "unlikely": "well above your Z-score, so it is a long shot",
}

VERDICTS = {
    "strong": "Strong: your Z-score is at or above the expected cut-off.",
    "competitive": "Competitive: your Z-score is close to the expected cut-off.",
    "reach": "A reach: your Z-score is a little below the expected cut-off.",
    "unlikely": "Unlikely: your Z-score is well below the expected cut-off.",
    "no_history": "No past cut-off for your district, so this one can't be judged.",
}
REACH_TEXT = {
    "likely_landing": "your most likely placement",
    "real_chance": "a real chance",
    "ambitious": "possible, but ambitious",
    "long_shot": "a long shot",
    "backup": "a backup: reached only if you miss the courses above it",
    "never_reached": "almost never reached in this order",
    "unknown": "can't be judged (no past cut-off)",
}
BEFORE_LANDING = {"strong": "likely_landing", "competitive": "real_chance", "reach": "ambitious",
                  "unlikely": "long_shot"}
CONFIDENCE_TEXT = {"high": "high", "medium_high": "medium-high", "medium": "medium",
                   "medium_low": "medium-low", "low": "low"}

PROMOTION_NOTE = (
    "Why the order matters later too: if seats open after the first selection, UGC can move you up to a "
    "course you listed higher than the one you were placed in. It never moves you to one you listed lower. "
    "This doesn't lock you in: when you register for the course you're placed in, the \"Promotion "
    "Declaration\" lets you tick the higher courses you no longer want (handbook §4.2).")
DEADLINE_NOTE = (
    "Get the order right before you submit. You can change it only within two weeks of the closing date "
    "(online, then the signed printout by registered post, handbook §5 C); after that the order is final.")
HANDBOOK_RULE = ("UGC places you in the highest course on your list that your Z-score reaches; it looks at the "
                 "next one only when the seats of that course are already filled by higher Z-scores "
                 "(handbook §3.1 point 14).")

HistoryLookup = Callable[[dict[str, Any], dict[str, Any]], list[dict[str, Any]] | None]


class OrderError(ValueError):
    """The list itself can't be checked (empty, too long, a course the student can't apply for, a repeat)."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def report_rows(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["uni_code"]: r for band in (report.get("bands") or {}).values() for r in band if r.get("uni_code")}


def validate(report: dict[str, Any], uni_codes: list[str]) -> list[str]:
    """The cleaned list (codes upper-cased); raises OrderError with every problem found."""

    rows = report_rows(report)
    codes = [str(c or "").strip().upper() for c in uni_codes]
    errors = []
    if not [c for c in codes if c]:
        errors.append("Add at least one course to your list")
    if len(codes) > MAX_CHOICES:
        errors.append(f"UGC accepts at most {MAX_CHOICES} Uni-Codes (handbook §3.1); your list has {len(codes)}")
    seen: set[str] = set()
    for code in codes:
        if not code:
            continue
        if code in seen:
            errors.append(f"{code} is in your list twice: each Uni-Code may appear only once (handbook §3.1)")
        seen.add(code)
        if code not in rows:
            errors.append(f"{code} is not one of the courses you can apply for (from your results)")
    if errors:
        raise OrderError(list(dict.fromkeys(errors)))
    return [c for c in codes if c]


def _year(value: str | None) -> str | None:
    return value.replace("_", "/") if value else None


def _name(e: dict[str, Any]) -> str:
    return f"{e['course_name']} at {e['university']}"


def _best_interest(row: dict[str, Any]) -> str | None:
    marks = [m for m in row.get("preference_marks") or [] if (m.get("net") or 0) > 0]
    return max(marks, key=lambda m: (m["net"], -m.get("rank", 99)))["phrase"] if marks else None


def _best_net(row: dict[str, Any]) -> float:
    return max((m.get("net") or 0 for m in row.get("preference_marks") or []), default=0)


def _entry(position: int, row: dict[str, Any], z: float | None, history: list[dict[str, Any]] | None) -> dict[str, Any]:
    band = row.get("band") or "no_history"
    has_forecast = row.get("predicted_cutoff") is not None
    flags = []
    if row.get("aptitude_test"):
        flags.append("aptitude_test")
    if row.get("status") == "check_ol":
        flags.append("ol_to_confirm")
    numbers = None
    if has_forecast:
        cut, unc = row["predicted_cutoff"], row.get("uncertainty") or 0.0
        numbers = {
            "z_score": z,
            "past_cutoffs": [{"year": _year(h.get("academic_year")), "cutoff": h.get("cutoff"),
                              "status": h.get("status", "numeric")} for h in history or []],
            "latest": {"year": _year(row.get("latest_year")), "cutoff": row.get("latest_cutoff")},
            "forecast": {"year": _year(row.get("forecast_year")), "cutoff": round(cut, 4),
                         "give_or_take": round(unc, 4), "low": round(cut - unc, 4), "high": round(cut + unc, 4),
                         "confidence": CONFIDENCE_TEXT.get(row.get("evidence_confidence"),
                                                           row.get("evidence_confidence"))},
            "years_at_or_above": {"met": row.get("years_met"), "compared": row.get("years_compared")},
        }
    return {
        "position": position,
        "uni_code": row["uni_code"],
        "course_code": row.get("course_code"),
        "course_name": row.get("course_name"),
        "university": row.get("university"),
        "site": (row.get("site") or "").split(" (incl.")[0] or None,
        "band": band,
        "verdict": VERDICTS.get(band, VERDICTS["no_history"]),
        "numbers": numbers,
        "no_history_note": None if has_forecast else (row.get("zscore_note") or "no past cut-off"),
        "interest": None if row.get("preference_score") is None else {
            "score": row["preference_score"], "best_match": _best_interest(row),
            # a match: overall (weighted by the interests' order) or strongly for any one interest, so a real
            # design course is a match even when design is the student's third interest
            "tier": ("match" if row["preference_score"] >= STRONG_MATCH or _best_net(row) >= STRONG_MATCH else
                     "partial" if row["preference_score"] >= PARTIAL_MATCH else "none"),
            "counts_as_match": False},          # set in mark_matches, once the whole list is known
        "car_min": row.get("car_min"),
        "flags": flags,
        "reach": None,              # filled in below
        "blocked_by": None,
        "issues": [],
    }


def _forecast(e: dict[str, Any]) -> tuple[float, float, float] | None:
    """(cut-off, low, high) of the forecast, or None without one."""

    f = (e.get("numbers") or {}).get("forecast")
    return (f["cutoff"], f["low"], f["high"]) if f else None


def blockers(entries: list[dict[str, Any]]) -> None:
    """Mark each entry listed below one with a lower expected cut-off.

    never  -- its whole give-or-take range is above the other's (a score that reaches it reaches the other)
    rarely -- its expected cut-off is higher but the ranges overlap (only in a year the two swap)
    The earliest blocking entry of the strongest level is kept.
    """

    for j, e in enumerate(entries):
        fj = _forecast(e)
        if fj is None:
            continue
        found = None
        for i in range(j):
            fi = _forecast(entries[i])
            if fi is None or fj[0] <= fi[0]:
                continue
            level = "never" if fj[1] > fi[2] else "rarely"
            if found is None or (level == "never" and found["level"] == "rarely"):
                found = {"position": entries[i]["position"], "uni_code": entries[i]["uni_code"], "level": level,
                         "its_cutoff": fi[0], "this_cutoff": fj[0]}
                if level == "never":
                    break
        e["blocked_by"] = found


def landing(entries: list[dict[str, Any]]) -> int | None:
    """Fill each entry's `reach`; return the index of the most likely placement (the first strong entry)."""

    land = next((i for i, e in enumerate(entries) if e["band"] == "strong"
                 and not ((e["blocked_by"] or {}).get("level") == "never")), None)
    for i, e in enumerate(entries):
        if (e["blocked_by"] or {}).get("level") == "never":
            e["reach"] = "never_reached"
        elif e["band"] not in BEFORE_LANDING:
            e["reach"] = "unknown"
        elif land is not None and i > land:
            e["reach"] = "backup"
        else:
            e["reach"] = BEFORE_LANDING[e["band"]]
    return land


def _car(minutes: float) -> str:
    h, m = divmod(round(minutes), 60)
    return f"{h}h{m:02d}" if h else f"{m} min"


def mark_matches(entries: list[dict[str, Any]]) -> None:
    """Which courses count as matching the interests: tier "match" (score >= STRONG_MATCH); when no course on
    the list reaches that, the partial matches count instead."""

    known = [e for e in entries if e["interest"] is not None]
    tier = "match" if any(e["interest"]["tier"] == "match" for e in known) else "partial"
    for e in known:
        e["interest"]["counts_as_match"] = e["interest"]["tier"] == "match" or (
            tier == "partial" and e["interest"]["tier"] == "partial")


def matches_interests(e: dict[str, Any]) -> bool:
    """True when the course counts as matching the student's interests, or when they gave none."""

    return e["interest"] is None or e["interest"]["counts_as_match"]


def has_interests(entries: list[dict[str, Any]]) -> bool:
    return any(e["interest"] is not None for e in entries)


def distance_text(e: dict[str, Any], other: dict[str, Any]) -> str:
    if e.get("car_min") is None or other.get("car_min") is None:
        return ""
    if abs(other["car_min"] - e["car_min"]) < SAME_DISTANCE:
        return f" Both are about {_car(e['car_min'])} from home."
    return (f" It is {_car(e['car_min'])} from home, against {_car(other['car_min'])} for {other['course_name']} "
            f"at {other['university']}.")


def never_text(e: dict[str, Any], above: dict[str, Any], placed: dict[str, Any] | None = None) -> str:
    """Why a course that matches the interests is never reached where it is, and what moving it up gives.

    When the likely placement is listed above the course that blocks it, the likely placement is the real
    comparison: moving the course just above the blocker would still leave it behind the placement.
    """

    b = e["blocked_by"]
    z = (e.get("numbers") or {}).get("z_score")
    numbers = f"forecast cut-off {b['this_cutoff']:.4f}" + (f", your Z-score {z:.4f}" if z is not None else "")
    ref, its = above, b["its_cutoff"]
    if placed is not None and placed["position"] < above["position"] and placed is not e:
        ref, its = placed, placed["numbers"]["forecast"]["cutoff"]
    # why the course above wins: the likely placement because the score reaches it; a blocker by its lower cut-off
    why = ("your likely placement, #{p} {n}, comes first and your score reaches it".format(p=ref["position"], n=_name(ref))
           if ref is placed else f"{_name(ref)} (#{ref['position']}) has a lower cut-off ({its:.4f})")
    if e["band"] in ("reach", "unlikely"):
        text = (f"{_name(e)} is {'a long shot' if e['band'] == 'unlikely' else 'ambitious'} ({numbers}). At "
                f"#{e['position']} it is never considered: {why}, so UGC places you there first. Listed above #{ref['position']} it costs you nothing: if the cut-off falls in "
                "your year, UGC considers it first, and if not, it moves on. If you'd go there if you got in, move "
                "it up.")
    else:
        text = (f"{_name(e)} matches your interests and its cut-off is {CUTOFF_TEXT[e['band']]} ({numbers}). At "
                f"#{e['position']} it is never given to you: {why}, so UGC places you there first. If you'd rather "
                "study it"
                + (f" than {ref['course_name']} at {ref['university']}" if ref is placed else "")
                + f", move it above #{ref['position']}.")
    return text + distance_text(e, ref)


def _issue(kind: str, severity: str, text: str, entries: list[dict[str, Any]] = (), **extra: Any) -> dict[str, Any]:
    issue = {"kind": kind, "severity": severity, "uni_codes": [e["uni_code"] for e in entries],
             "positions": [e["position"] for e in entries], "text": text, **extra}
    for e in entries:
        e["issues"].append(kind)
    return issue


def issues_for(entries: list[dict[str, Any]], land: int | None, report: dict[str, Any],
               listed: set[str]) -> list[dict[str, Any]]:
    by_code = {e["uni_code"]: e for e in entries}
    found = []

    # 0. the likely placement doesn't match the interests: courses below it that do are never given
    if land is not None and has_interests(entries) and not matches_interests(entries[land]):
        placed = entries[land]
        after = [e for e in entries[land + 1:] if matches_interests(e)]
        if after:
            best = sorted(after, key=lambda e: (-e["interest"]["score"], BAND_ORDER.index(e["band"])))[:3]
            first = min(e["position"] for e in after if e["band"] in ("strong", "competitive")) \
                if any(e["band"] in ("strong", "competitive") for e in after) else None
            others = [e for e in entries[land + 1:(first or 0) - 1] if not matches_interests(e)
                      and e["band"] in ("strong", "competitive")] if first else []
            f, z = placed["numbers"]["forecast"]["cutoff"], placed["numbers"]["z_score"]
            interests = (report.get("preferences") or {}).get("text") or "your interests"
            how = "is only a weak match for" if placed["interest"]["tier"] == "partial" else "doesn't match"
            text = (f"{_name(placed)} (#{placed['position']}) {how} your interests ({interests}). Your Z-score is "
                    f"above its expected cut-off (forecast cut-off {f:.4f}, your Z-score {z:.4f}), so UGC places you "
                    "here and stops: the courses below it that match your interests, such as "
                    + ", ".join(f"{e['course_name']} at {e['university']} (#{e['position']})" for e in best)
                    + ", are never given to you. Move it below your interest courses, or take it off your list if "
                    "you wouldn't study it.")
            if others:
                text += (f" The same goes for {len(others)} more course{'s' if len(others) != 1 else ''} between "
                         f"#{placed['position'] + 1} and #{first - 1} that your score reaches but that don't match your "
                         "interests: while they are above your interest courses, you'll be placed in one of them.")
            found.append(_issue("placement_not_your_interest", "high", text, [placed], placed=placed["uni_code"],
                                matches=[e["uni_code"] for e in after], others=[e["uni_code"] for e in others],
                                promotion_note=True))

    # 1. never / rarely reached: a move is suggested only for courses that match the student's interests
    never = [e for e in entries if (e["blocked_by"] or {}).get("level") == "never"]
    wanted = [e for e in never if matches_interests(e)]
    if wanted:
        items = [{"uni_code": e["uni_code"], "position": e["position"], "above": e["blocked_by"]["uni_code"],
                  "text": never_text(e, by_code[e["blocked_by"]["uni_code"]],
                                     entries[land] if land is not None else None)} for e in wanted]
        if len(wanted) == 1:
            text = items[0]["text"]
        else:
            text = (f"{len(wanted)} courses that match your interests are almost never reached where they are, "
                    "because a course with a lower cut-off is listed above each one: "
                    + "; ".join(f"{_name(e)} (#{e['position']}, behind #{by_code[e['blocked_by']['uni_code']]['position']})"
                                for e in wanted)
                    + ". If you'd rather have any of them, list it above the course that blocks it: if there is a "
                      "chance, UGC considers it first, and if you miss it UGC moves on, so it costs you nothing.")
        found.append(_issue("never_reached", "high", text, wanted, items=items, promotion_note=True))
    harmless = [e for e in never if not matches_interests(e)]
    if harmless:
        one = len(harmless) == 1
        text = (", ".join(f"{_name(e)} (#{e['position']})" for e in harmless)
                + (" doesn't" if one else " don't") + " match your interests and "
                + ("is" if one else "are") + " almost never reached where " + ("it is" if one else "they are")
                + ", because a course with a lower cut-off is listed above. That does no harm: leave "
                + ("it" if one else "them") + " there or take " + ("it" if one else "them") + " off your list.")
        found.append(_issue("never_reached_no_interest", "low", text, harmless))
    for e in entries:
        b = e["blocked_by"]
        if b and b["level"] == "rarely" and matches_interests(e):
            above = by_code[b["uni_code"]]
            text = (f"{_name(e)} (#{e['position']}) is rarely reached: its expected cut-off ({b['this_cutoff']:.4f}) "
                    f"is higher than that of {_name(above)} (#{above['position']}, {b['its_cutoff']:.4f}), so it is "
                    f"reached only in a year when the two swap. If you prefer it, list it higher.")
            found.append(_issue("rarely_reached", "low", text, [e], above=above["uni_code"], promotion_note=True))

    # 2. safety net
    strong = [e for e in entries if e["band"] == "strong"]
    if not strong:
        text = ("None of your choices is strong by past cut-offs, so you might not be placed at all. Add a few "
                "courses where your Z-score is at or above the expected cut-off, at the end of your list.")
        found.append(_issue("no_safety_net", "high", text))
    elif land is not None and land == len(entries) - 1 and len(strong) == 1:
        e = entries[land]
        text = (f"Your only strong choice is the last one, {_name(e)} (#{e['position']}). One more strong "
                "course at the end would give you a second fallback.")
        found.append(_issue("thin_safety_net", "medium", text, [e]))

    # 2b. the likely placement is far, and an option about as good is much closer to home. Distance comes last:
    # only between courses that match the interests (or when none were given)
    if land is not None and entries[land]["car_min"] is not None and matches_interests(entries[land]):
        placed = entries[land]
        cut = placed["numbers"]["forecast"]["cutoff"]
        z = placed["numbers"].get("z_score")
        mine = (placed["interest"] or {}).get("score")

        def as_good(band: str | None, score: float | None, car: float | None) -> bool:
            if band != "strong" or car is None:
                return False
            if mine is not None and (score is None or score < STRONG_MATCH and placed["interest"]["tier"] == "match"):
                return False
            if car > placed["car_min"] - CLOSER_MINUTES or car > CLOSER_SHARE * placed["car_min"]:
                return False
            return mine is None or (score is not None and score >= mine - 1)

        head = (f"By past cut-offs, your most likely placement is #{placed['position']}, {_name(placed)} (forecast "
                f"cut-off {cut:.4f}" + (f", your Z-score {z:.4f}" if z is not None else "")
                + f"), about {_car(placed['car_min'])} from home. ")
        same = ", matches your interests as well," if mine is not None else ""
        same_interest = (placed["interest"] or {}).get("best_match")   # prefer a course for the same interest
        near = sorted((e for e in entries if e is not placed and e["reach"] != "never_reached"
                       and as_good(e["band"], (e["interest"] or {}).get("score"), e["car_min"])),
                      key=lambda e: ((e["interest"] or {}).get("best_match") != same_interest, e["car_min"]))
        if near:
            c = near[0]
            text = (head + f"{_name(c)} (#{c['position']}) is also strong (forecast cut-off "
                    f"{c['numbers']['forecast']['cutoff']:.4f}){same} and is {_car(c['car_min'])} from home. UGC "
                    "places you at whichever of the two comes first on your list, so if you'd rather study closer to "
                    f"home, list it above #{placed['position']}; if you'd rather have {placed['university']}, keep "
                    "your order.")
            found.append(_issue("closer_option", "medium", text, [placed, c], placed=placed["uni_code"],
                                closer=c["uni_code"], on_list=True, promotion_note=True))
        else:
            rows = report_rows(report)
            outside = sorted((r for code, r in rows.items() if code not in listed
                              and as_good(r.get("band"), r.get("preference_score"), r.get("car_min"))),
                             key=lambda r: (_best_interest(r) != same_interest, r["car_min"]))
            if outside:
                r = outside[0]
                text = (head + f"{r['course_name']} at {r['university']} ({r['uni_code']}) is not on your list: it "
                        f"is also strong (forecast cut-off {r['predicted_cutoff']:.4f}){same} and is "
                        f"{_car(r['car_min'])} from home. If you'd rather study closer to home, add it above "
                        f"#{placed['position']}.")
                found.append(_issue("closer_option", "medium", text, [placed], placed=placed["uni_code"],
                                    closer=r["uni_code"], on_list=False, promotion_note=True))

    # 3. a better interest match only reached after the likely placement
    if land is not None and entries[land]["interest"] is not None:
        placed = entries[land]
        better = [e for e in entries[land + 1:] if e["interest"] is not None and e["reach"] != "never_reached"
                  and e["interest"]["score"] >= placed["interest"]["score"] + INTEREST_GAP]
        if better:
            names = ", ".join(f"{_name(e)} (#{e['position']})" for e in better[:3])
            text = (f"You'll most likely be placed at #{placed['position']}, {_name(placed)}. "
                    f"{names} match{'es' if len(better) == 1 else ''} your interests better but "
                    f"{'is' if len(better) == 1 else 'are'} reached only if you miss #{placed['position']}. "
                    "If you'd rather study those, list them above it.")
            found.append(_issue("better_match_after_placement", "medium", text, better[:3],
                                placed=placed["uni_code"], promotion_note=True))

    # 3b. every course of one interest comes after the likely placement: with this order it can't happen
    prefs = (report.get("preferences") or {}).get("preferences") or []
    rows = report_rows(report)
    if land is not None and prefs:
        placed = entries[land]

        def phrase_mark(code: str, phrase: str) -> int:
            return max((m.get("mark") or 0 for m in rows[code].get("preference_marks") or []
                        if m.get("phrase") == phrase), default=0)

        for pref in prefs:
            phrase = pref.get("phrase")
            if not phrase or phrase_mark(placed["uni_code"], phrase) >= TOP_INTEREST_MARK:
                continue
            mine = [e for e in entries if phrase_mark(e["uni_code"], phrase) >= TOP_INTEREST_MARK]
            if not mine or any(e["position"] < placed["position"] for e in mine):
                continue
            pool = [e for e in mine if e["band"] in ("strong", "competitive")] or mine
            best = sorted(pool, key=lambda e: (-phrase_mark(e["uni_code"], phrase), BAND_ORDER.index(e["band"]),
                                               e["car_min"] or 1e9))[0]
            others = [e for e in mine if e is not best]
            cut = (best.get("numbers") or {}).get("forecast", {}).get("cutoff")
            text = (f"{_name(best)} (#{best['position']}) is your best match for \"{phrase}\""
                    + (f" and its cut-off is {CUTOFF_TEXT[best['band']]} (forecast cut-off {cut:.4f})"
                       if cut is not None and best["band"] in CUTOFF_TEXT else "")
                    + f". With this order you'll most likely be placed at #{placed['position']}, {_name(placed)}, "
                    f"which comes first, so you never get it"
                    + (f", nor your other \"{phrase}\" courses ("
                       + ", ".join(f"{e['course_name']} #{e['position']}" for e in others[:4])
                       + (" and more" if len(others) > 4 else "") + ")" if others else "")
                    + f". If {phrase} is a real option for you, move {best['course_name']} above "
                    f"#{placed['position']}; if {placed['course_name']} is your first choice, keep your order."
                    + distance_text(best, placed))
            found.append(_issue("interest_after_placement", "medium", text, mine, phrase=phrase,
                                best=best["uni_code"], placed=placed["uni_code"],
                                items=[{"uni_code": best["uni_code"], "position": best["position"], "text": text}]))

    # 4. a strong interest match buried below weaker ones
    flagged = {c for i in found for c in i["uni_codes"] if i["kind"] in ("better_match_after_placement",
                                                                         "never_reached")}
    buried = []
    for j, e in enumerate(entries):
        if e["interest"] is None or e["uni_code"] in flagged or e["interest"]["score"] <= 0:
            continue
        weaker = [x for x in entries[:j] if x["interest"] is not None
                  and x["interest"]["score"] <= e["interest"]["score"] - INTEREST_GAP]
        if len(weaker) >= BURIED_AFTER:
            match = f" (your interest \"{e['interest']['best_match']}\")" if e["interest"]["best_match"] else ""
            text = (f"{_name(e)} is one of your best interest matches{match} but sits at #{e['position']}, "
                    f"behind {len(weaker)} course{'s' if len(weaker) != 1 else ''} that match your interests less.")
            buried.append((e, {"uni_code": e["uni_code"], "position": e["position"], "weaker_above": len(weaker),
                               "text": text}))
    if buried:
        text = buried[0][1]["text"] if len(buried) == 1 else (
            f"{len(buried)} courses that match your interests well sit behind courses that match them less: "
            + "; ".join(f"{_name(e)} (#{e['position']}, behind {i['weaker_above']} weaker matches)" for e, i in buried)
            + ". If you'd rather study those, list them higher.")
        found.append(_issue("buried_interest", "medium", text, [e for e, _ in buried],
                            items=[i for _, i in buried]))

    # 5. the first interest has nothing in the list
    if prefs:
        first = prefs[0].get("phrase")

        def mark(row: dict[str, Any]) -> int:
            return max((m.get("mark") or 0 for m in row.get("preference_marks") or [] if m.get("phrase") == first),
                       default=0)

        in_list = [c for c in listed if mark(rows[c]) >= TOP_INTEREST_MARK]
        if first and not in_list:
            options = sorted((r for c, r in rows.items() if c not in listed and mark(r) >= TOP_INTEREST_MARK),
                             key=lambda r: (["strong", "competitive", "reach", "unlikely", "no_history"].index(
                                 r.get("band") or "no_history"), -mark(r), r.get("car_min") or 1e9))[:3]
            if options:
                text = (f"Your first interest is \"{first}\", but none of your choices match it. Courses you can "
                        "apply for that do: " + ", ".join(f"{r['course_name']} at {r['university']} ({r['uni_code']}, "
                                                          f"{r.get('band') or 'no history'})" for r in options) + ".")
                found.append(_issue("top_interest_missing", "medium", text,
                                    suggestions=[r["uni_code"] for r in options]))

    # 6. a short list
    rows = report_rows(report)
    unlisted_strong = [c for c, r in rows.items() if c not in listed and r.get("band") == "strong"]
    if len(entries) < SHORT_LIST and unlisted_strong:
        text = (f"Your list has {len(entries)} course{'s' if len(entries) != 1 else ''}. The handbook advises "
                "listing every eligible course you would accept (§3.1): adding more at the end never lowers your "
                f"chances for the ones above. {len(unlisted_strong)} strong option(s) you can apply for are not on it.")
        found.append(_issue("short_list", "low", text))

    # 7. per-course checks
    tests = [e for e in entries if "aptitude_test" in e["flags"]]
    if tests:
        text = (f"{_name(tests[0])} (#{tests[0]['position']}) needs an aptitude test" if len(tests) == 1 else
                f"{len(tests)} courses need an aptitude test: "
                + ", ".join(f"{_name(e)} (#{e['position']})" for e in tests)) + \
            ". If you don't sit and pass the test, UGC skips that choice."
        found.append(_issue("aptitude_test", "medium", text, tests))
    for e in entries:
        if "ol_to_confirm" in e["flags"]:
            found.append(_issue("ol_to_confirm", "low",
                                f"{_name(e)} (#{e['position']}) has an O/L requirement still to confirm in the "
                                "handbook.", [e]))
        if e["band"] == "no_history":
            found.append(_issue("no_history", "low",
                                f"{_name(e)} (#{e['position']}) has no past cut-off for your district, so its place "
                                "in your list can't be checked.", [e]))
        if e["car_min"] is not None and e["car_min"] >= FAR_MINUTES and e["position"] <= 5 and \
                "closer_option" not in e["issues"]:
            found.append(_issue("far_from_home", "low",
                                f"{_name(e)} (#{e['position']}) is about {_car(e['car_min'])} from home by car.", [e]))
    # "rarely reached" says nothing new for a course already named as a better match after the placement
    covered = {c for i in found if i["kind"] == "better_match_after_placement" for c in i["uni_codes"]}
    for i in [i for i in found if i["kind"] == "rarely_reached" and i["uni_codes"][0] in covered]:
        found.remove(i)
        by_code[i["uni_codes"][0]]["issues"].remove("rarely_reached")
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(found, key=lambda i: (order[i["severity"]], min(i["positions"] or [999])))


def _years(e: dict[str, Any]) -> str:
    met = (e.get("numbers") or {}).get("years_at_or_above") or {}
    return (f"; at or above the cut-off in {met['met']} of {met['compared']} past years"
            if met.get("compared") else "")


def move_up_text(e: dict[str, Any], ref: dict[str, Any], is_placement: bool) -> str:
    """Why an interest course that is never given where it is should go up: what it gives, by how likely it is."""

    n = e["numbers"] or {}
    f, z = (n.get("forecast") or {}).get("cutoff"), n.get("z_score")
    numbers = (f"forecast cut-off {f:.4f}" + (f", your Z-score {z:.4f}" if z is not None else "") + _years(e)) \
        if f is not None else "no past cut-off"
    best = (e["interest"] or {}).get("best_match")
    match = f"matches your interest \"{best}\"" if best else "matches your interests"
    why = (f"#{ref['position']} {_name(ref)} comes first and your score reaches it" if is_placement else
           f"{_name(ref)} (#{ref['position']}) has a lower cut-off and comes first")
    outside = is_placement and ref["interest"] is not None and not matches_interests(ref)
    if e["band"] in ("strong", "competitive"):
        chance = ("your Z-score is above its expected cut-off" if e["band"] == "strong"
                  else "your Z-score is close to its expected cut-off")
        text = (f"{_name(e)} {match}, and {chance} ({numbers}). At #{e['position']} you never get it: {why}. "
                f"Move it up, above #{ref['position']}"
                + (", ahead of the courses that don't match your interests." if outside else "."))
    else:
        level = "ambitious" if e["band"] == "reach" else "a long shot"
        text = (f"{_name(e)} {match}, but it is {level} ({numbers}). At #{e['position']} it is never considered: "
                f"{why}. Put it near the top, above your safer choices: it costs nothing, because if you miss it UGC "
                "moves on. If the cut-off falls in your year you get it, and if seats open in a later round UGC can "
                "still move you up to it, but only if it is listed above the course you're placed in.")
    return text + distance_text(e, ref)


def decisions(entries: list[dict[str, Any]], issues: list[dict[str, Any]], land: int | None,
              limit: int = MAX_ADVICE) -> list[dict[str, Any]]:
    """The courses that need a decision, most important first, each with a default suggestion and reason.

    Interest first, then how likely, then distance:
    1. the likely placement, when it is outside the interests: move down;
    2. interest courses that are never given where they are (behind the likely placement, or behind a course
       with a lower cut-off): move up, best match first, then the ones within reach before the long shots;
       then an interest whose courses all come after a placement that matches another interest: your choice;
    3. courses outside the interests listed above the likely placement (they would catch the student first if
       reached): move down;
    4. interest matches buried behind weaker ones before the likely placement: move up;
    5. a much closer option about as good: your choice;
    6. the likely placement when it matches: keep;
    7. courses outside the interests that are never reached anyway: keep (harmless).
    Without interests, only the cut-offs and distance decide (2 uses the never-reached courses, 5, 6).
    """

    by_code = {e["uni_code"]: e for e in entries}
    out: dict[str, dict[str, Any]] = {}
    placed = entries[land] if land is not None else None
    interests = has_interests(entries)

    def add(code: str, suggestion: str, text: str, kind: str) -> None:
        if code in by_code and code not in out:
            e = by_code[code]
            if "aptitude_test" in e["flags"] and suggestion in ("move_up", "your_choice"):
                text += f" Note: {e['course_name']} needs an aptitude test; without passing it, UGC skips it."
            out[code] = {"uni_code": code, "position": e["position"], "course_name": e["course_name"],
                         "university": e["university"], "suggestion": suggestion, "kind": kind, "text": text}

    def of(kind: str) -> list[dict[str, Any]]:
        return [i for i in issues if i["kind"] == kind]

    for issue in of("placement_not_your_interest"):                                       # 1
        add(issue["placed"], "move_down", issue["text"], "placement_not_your_interest")

    wanted = []                                                                            # 2
    for e in entries:
        if e is placed or not matches_interests(e):
            continue
        blocked = (e["blocked_by"] or {}).get("level") == "never"
        after = placed is not None and e["position"] > placed["position"]
        if after and interests and matches_interests(placed) and not blocked and \
                e["interest"]["score"] < placed["interest"]["score"] + INTEREST_GAP:
            continue                       # a backup behind a placement that matches about as well: fine
        if not interests and not blocked:
            continue
        if after or blocked:
            ref = placed if after else by_code[e["blocked_by"]["uni_code"]]
            wanted.append((e, ref, after))
    wanted.sort(key=lambda w: (-((w[0]["interest"] or {}).get("score") or 0),
                               w[0]["band"] not in ("strong", "competitive"), BAND_ORDER.index(w[0]["band"]),
                               w[0]["car_min"] or 1e9))
    for e, ref, after in wanted:
        add(e["uni_code"], "move_up", move_up_text(e, ref, after), "interest_not_reached")

    for issue in of("interest_after_placement"):            # 2b: another interest entirely after the placement
        add(issue["best"], "your_choice", issue["text"], "interest_after_placement")

    if placed is not None and interests:                                                  # 3
        for e in entries[:land]:
            if not matches_interests(e) and e["band"] in ("competitive", "reach", "unlikely"):
                add(e["uni_code"], "move_down",
                    f"{_name(e)} doesn't match your interests. If your score reaches it, UGC places you here before "
                    "any course below it, including your interest courses. Move it below them, or take it off your "
                    "list if you wouldn't study it.", "outside_interests_above")

    for issue in of("buried_interest"):                                                   # 4
        for item in issue["items"]:
            if by_code[item["uni_code"]]["reach"] not in ("backup", "never_reached"):
                add(item["uni_code"], "move_up", item["text"] + " If you'd rather study it, move it up.",
                    "buried_interest")
    for issue in of("closer_option"):                                                     # 5
        if issue.get("on_list"):
            add(issue["closer"], "your_choice", issue["text"], "closer_option")
    if placed is not None and matches_interests(placed):                                  # 6
        f = placed["numbers"]["forecast"]
        add(placed["uni_code"], "keep",
            f"By past cut-offs this is your most likely placement (forecast cut-off {f['cutoff']:.4f}, your Z-score "
            f"{placed['numbers']['z_score']:.4f}): UGC places you here unless your score reaches a course above it. "
            "Everything below it is only a backup.", "likely_placement")
    for issue in of("never_reached_no_interest"):                                         # 7
        for code in issue["uni_codes"]:
            add(code, "keep", f"{_name(by_code[code])} doesn't match your interests and is never reached where it "
                              "is. That does no harm: keep it there or take it off your list.",
                "never_reached_no_interest")
    return list(out.values())[:limit]


def compare_orders(report: dict[str, Any], codes: list[str]) -> dict[str, Any]:
    """Where each of the student's courses sits in our three orders, and our top picks they left out."""

    rankings = report.get("rankings") or {}
    out: dict[str, Any] = {"positions": {}, "not_in_your_list": {}}
    for name in ("zscore", "preference", "distance"):
        suggestions = (rankings.get(name) or {}).get("suggestions") or []
        pos = {s["uni_code"]: s.get("position") for s in suggestions}
        out["positions"][name] = {c: pos.get(c) for c in codes}
        out["not_in_your_list"][name] = [s["uni_code"] for s in suggestions[:5] if s["uni_code"] not in codes]
    return out


def analyse_order(report: dict[str, Any], uni_codes: list[str],
                  history: HistoryLookup | None = None) -> dict[str, Any]:
    """Every fact about one student's own order; raises OrderError when the list can't be checked.

    ``history(row, profile)`` returns the past cut-offs of one course for the student's district
    (used when the report row has no ``cutoff_history``, e.g. a report saved before it was added).
    """

    codes = validate(report, uni_codes)
    rows = report_rows(report)
    profile = report.get("profile") or {}
    z = profile.get("z_score")
    entries = []
    for pos, code in enumerate(codes, 1):
        row = rows[code]
        past = row.get("cutoff_history")
        if past is None and history is not None and row.get("predicted_cutoff") is not None:
            past = history(row, profile)
        entries.append(_entry(pos, row, z, past))
    mark_matches(entries)
    blockers(entries)
    land = landing(entries)
    issues = issues_for(entries, land, report, set(codes))
    placed = entries[land] if land is not None else None
    origin = report.get("origin") or {}
    return {
        "student": {"z_score": z, "admission_district": profile.get("admission_district"),
                    "stream": profile.get("stream"),
                    "home": origin.get("town") or origin.get("ds_division"),
                    "interests": (report.get("preferences") or {}).get("text") or None},
        "uni_codes": codes,
        "entries": entries,
        "landing": {"position": placed["position"], "uni_code": placed["uni_code"],
                    "text": f"Most likely you'll be placed at #{placed['position']}, {_name(placed)}"
                            + (f" (about {_car(placed['car_min'])} from home)" if placed["car_min"] is not None else "")
                            + ", or higher."}
        if placed else {"position": None, "uni_code": None,
                        "text": "None of your choices is strong by past cut-offs, so there is no likely placement."},
        "issues": issues,
        "decisions": decisions(entries, issues, land),
        "compare": compare_orders(report, codes),
        "counts": {"entries": len(entries), **{b: sum(e["band"] == b for e in entries)
                                               for b in ("strong", "competitive", "reach", "unlikely", "no_history")},
                   "high": sum(i["severity"] == "high" for i in issues),
                   "medium": sum(i["severity"] == "medium" for i in issues),
                   "low": sum(i["severity"] == "low" for i in issues)},
        "rule": HANDBOOK_RULE,
        "promotion_note": PROMOTION_NOTE,
        "deadline_note": DEADLINE_NOTE,
        "notes": ["Chances are given in words only: past cut-offs and forecasts are facts, a percentage "
                  "chance of admission is not something they can support."],
    }
