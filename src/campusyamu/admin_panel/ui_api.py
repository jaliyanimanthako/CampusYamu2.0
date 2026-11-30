"""JSON for the admin page (ui-mockup/public/admin.html): the yearly update's state and review, and your
decisions. Called by the mockup server on this machine; prints one JSON object.

    python -m campusyamu.admin_panel.ui_api status [--year 2025_2026]
    python -m campusyamu.admin_panel.ui_api review --year 2025_2026
    python -m campusyamu.admin_panel.ui_api ack --year 2025_2026 --id "<finding id>" --verdict real|ok [--note ...]
    python -m campusyamu.admin_panel.ui_api decide --year 2025_2026 --id <rule id> --decision approved|rejected [--note ...]
    python -m campusyamu.admin_panel.ui_api category --year 2025_2026 --code 141
    python -m campusyamu.admin_panel.ui_api usage --days 30 [--year 2025_2026]     (from the local Langfuse)
    python -m campusyamu.admin_panel.ui_api editions                                (saved editions to switch to)

Running the workflow itself (Continue / Go live) is `python -m campusyamu.admin_panel update ...`, which the
server starts in the background and streams to the page.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from campusyamu.core import edition, paths, settings

from . import workflow as wf


class NotFound(ValueError):
    """The update, finding, rule or course is not there (the admin API answers 404)."""


def _state(key: str) -> dict[str, Any]:
    state = wf.load_state(key)
    if not state:
        raise NotFound(f"no handbook update for {key}")
    return state


def _years() -> list[dict[str, Any]]:
    out = []
    if paths.STAGING_DIR.is_dir():
        for folder in sorted(paths.STAGING_DIR.iterdir(), reverse=True):
            state = wf.load_state(folder.name)
            if state:
                out.append({"key": folder.name, "year": state["year"], "stage": state["stage"],
                            "waiting": bool(state.get("waiting"))})
    return out


def status(year: str | None) -> dict[str, Any]:
    years = _years()
    key = year or (years[0]["key"] if years else None)
    state = wf.load_state(key) if key else None
    out: dict[str, Any] = {"live_year": edition.academic_year(), "years": years, "stages": list(wf.STAGES),
                           "limit_usd": float(settings.get("handbook_update.spend_limit_usd", 5) or 0)}
    if not state:
        return {**out, "year": None}
    return {**out, "year": state["year"], "key": key, "stage": state["stage"], "waiting": state.get("waiting"),
            "spent_usd": state.get("spent_usd", 0), "book": state.get("book"),
            "log": state.get("log", [])[-20:], "change_summary": state.get("change_summary"),
            "todo": state.get("todo"), "backup": state.get("backup"), "tests": state.get("tests"),
            "reference_results": state.get("reference_results"),
            "carried_over": [c.get("title") for c in state.get("carried_over", [])],
            "review_open": state["stage"] == "review" and bool(state.get("waiting"))}


def review(key: str) -> dict[str, Any]:
    state = wf.load_state(key)
    if not state or not wf.build_root(state["year"]).is_dir():
        return {"available": False}
    acks = state.get("verify_acks", {})
    status_ = wf.review_status(state)
    all_findings = wf.findings(state["year"])
    known = json.loads(paths.COURSE_CATEGORIES.read_text(encoding="utf-8"))["courses"]
    drafts = wf.category_drafts(state)
    return {
        "available": True,
        "findings": [{**f, "ack": acks.get(f["id"])} for f in all_findings],
        "cards": [{"id": c.request_id, "title": c.title, "status": c.status, "review_status": c.review_status,
                   "review_basis": c.review_basis, "blocked": c.blocked, "text": c.text, "plain": c.plain,
                   "eligible": c.eligible, "not_eligible": c.not_eligible,
                   "issues": [{"level": i.level, "message": i.message} for i in c.issues]} for c in status_["cards"]],
        "categories": [{"code": code, **draft, "accepted": False} for code, draft in drafts.items()]
                      + [{"code": code, "name": known[code]["name"], "marks": known[code]["marks"], "accepted": True,
                          "copied_from": None} for code in edition.new_courses(wf.build_root(state["year"]))
                         if code in known and code not in drafts],
        "open": {"findings": len(status_["findings"]), "cards": len(status_["pending_cards"]),
                 "categories": len(status_["categories"])},
    }


def ack(key: str, finding_id: str, verdict: str, note: str) -> dict[str, Any]:
    state = _state(key)
    if verdict not in ("real", "ok"):
        raise ValueError("verdict must be real or ok")
    if finding_id not in {f["id"] for f in wf.findings(state["year"])}:
        raise NotFound(f"no AI-reader finding {finding_id}")
    state.setdefault("verify_acks", {})[finding_id] = {"verdict": verdict, "note": note}
    wf.save_state(state)
    return {"ok": True}


def decide(key: str, rule_id: str, decision: str, note: str) -> dict[str, Any]:
    from . import rules_review

    state = _state(key)
    try:
        card = rules_review.decide(rule_id, decision, note, wf.build_root(state["year"]))
    except rules_review.UnknownRule as exc:
        raise NotFound(str(exc)) from exc
    return {"ok": True, "status": card.status}


def category(key: str, code: str) -> dict[str, Any]:
    state = _state(key)
    drafts = wf.category_drafts(state)
    if code not in drafts:
        raise NotFound(f"no drafted categories for course {code} (already confirmed, or not a new course)")
    wf.accept_category(code, drafts[code])
    state.setdefault("accepted_categories", []).append(code)
    wf.save_state(state)
    return {"ok": True}


def editions() -> dict[str, Any]:
    from . import publish

    return {"live_year": edition.academic_year(), "editions": publish.editions()}


def usage_view(days: int, key: str | None) -> dict[str, Any]:
    """Usage & costs from Langfuse, plus the handbook update's estimate next to what Langfuse recorded."""

    from datetime import datetime, timezone

    from . import usage

    out: dict[str, Any] = {"langfuse": usage.host(), "days": days}
    try:
        out.update(usage.dashboard(days))
    except usage.Unavailable as exc:
        return {**out, "unavailable": str(exc)}
    state = wf.load_state(key) if key else None
    if state and state.get("log"):
        start = datetime.fromisoformat(state["log"][0]["at"]).astimezone(timezone.utc)
        end = datetime.fromisoformat(state["log"][-1]["at"]).astimezone(timezone.utc)
        try:
            actual = usage.handbook_update_cost(start, max(end, datetime.now(timezone.utc)))
        except usage.Unavailable:
            actual = None
        out["handbook_update"] = {"year": state["year"], "estimate_usd": state.get("spent_usd", 0),
                                  "steps": state.get("spending", []), "actual": actual}
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="campusyamu.admin_panel.ui_api")
    parser.add_argument("action", choices=["status", "review", "ack", "decide", "category", "usage", "editions"])
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--year")
    parser.add_argument("--id")
    parser.add_argument("--verdict")
    parser.add_argument("--decision", choices=["approved", "rejected"])
    parser.add_argument("--code")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    wf._env()                                             # .env: Langfuse keys (read here, never sent to the page)
    try:
        if args.action == "status":
            out = status(args.year)
        elif args.action == "editions":
            out = editions()
        elif args.action == "usage":
            out = usage_view(max(1, min(args.days, 365)), args.year)
        elif not args.year:
            raise ValueError("--year is needed")
        elif args.action == "review":
            out = review(args.year)
        elif args.action == "ack":
            out = ack(args.year, args.id, args.verdict, args.note)
        elif args.action == "decide":
            out = decide(args.year, args.id, args.decision, args.note)
        else:
            out = category(args.year, args.code)
    except (ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
