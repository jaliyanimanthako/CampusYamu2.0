"""Check a student's own order of Uni-Codes from the terminal.

    # a report from the student pipeline (python -m campusyamu.pipeline ... --save outputs/student_report.json)
    uv run python -m campusyamu.agents.my_order --report outputs/student_report.json --order 117G,005A,006B

    # a signed-in student's saved search (the chat-memory store: SQLite, or Supabase with SUPABASE_DB_URL)
    uv run python -m campusyamu.agents.my_order --user <user_id> --order 117G 005A 006B

    --list       print the courses in the report that can go in the order, then stop
    --llm        per-course advice from the model in models.<provider>.my_order (one paid call); default: the
                 rules' suggestions with fixed wording
    --model M    with --llm: use model M instead (to compare models)
    --json       print the whole result as JSON (--save FILE writes it to a file)
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path
from typing import Any, Sequence

from . import OrderError, check_order
from .analysis import REACH_TEXT, report_rows
from .feedback import SUGGESTION_TEXT, OrderFeedbackWriter, entry_numbers

SEVERITY = {"high": "!!", "medium": " !", "low": " ·"}


def _codes(values: Sequence[str]) -> list[str]:
    return [c for v in values for c in v.replace(",", " ").split() if c]


def _wrap(text: str, indent: str = "    ") -> str:
    return textwrap.fill(text, width=110, initial_indent=indent, subsequent_indent=indent)


def load_report(args: argparse.Namespace) -> dict[str, Any]:
    if args.report:
        return json.loads(Path(args.report).read_text(encoding="utf-8"))
    from campusyamu.memory.store import open_store

    saved = open_store().results(args.user)
    if saved is None:
        raise SystemExit(f"No saved search for user {args.user}")
    report = saved["report"]
    return json.loads(report) if isinstance(report, str) else report


def print_courses(report: dict[str, Any]) -> None:
    rows = sorted(report_rows(report).values(),
                  key=lambda r: (["strong", "competitive", "reach", "unlikely", "no_history"].index(
                      r.get("band") or "no_history"), -(r.get("predicted_cutoff") or 0)))
    for r in rows:
        cut = f"{r['predicted_cutoff']:.4f}" if r.get("predicted_cutoff") is not None else "   —  "
        print(f"  {r['uni_code']:<6} {r.get('band') or 'no_history':<11} cut-off {cut}  "
              f"{r.get('course_name')} — {r.get('university')}")


def print_result(result: dict[str, Any]) -> None:
    s, fb = result["student"], result["feedback"]
    print(f"Order check — Z-score {s['z_score']}, {s['admission_district']} district"
          + (f", interests: {s['interests']}" if s.get("interests") else ""))
    print(f"Wording: {fb['method']}" + (f" ({fb['model']})" if fb.get("model") else ""))
    print("\nSummary\n" + _wrap(fb["summary"]))
    print("\nYour order")
    for e in result["entries"]:
        print(f"  #{e['position']:<3} {e['uni_code']:<6} {e['course_name']} — {e['university']}"
              f"  [{e['band']}; {REACH_TEXT[e['reach']]}]")
        print(_wrap(entry_numbers(e), "         "))
    if fb["advice"]:
        print("\nSuggestions, course by course (the choice is yours)")
        for a in fb["advice"]:
            print(f"  #{a['position']:<3} {a['uni_code']:<6} {a['course_name']} — {a['university']}: "
                  f"{SUGGESTION_TEXT[a['suggestion']].upper()}")
            print(_wrap(a["text"], "         "))
    if result["issues"]:
        print("\nWhat we found")
        for i in result["issues"]:
            print(textwrap.fill(i["text"], width=110, initial_indent=f"  {SEVERITY[i['severity']]} ",
                                subsequent_indent="     "))
    if any(i.get("promotion_note") for i in result["issues"]) or \
            any(a["suggestion"] in ("move_up", "your_choice") for a in fb["advice"]):
        print("\n" + _wrap(result["promotion_note"], "  "))
    print("\n" + _wrap(result["deadline_note"], "  "))
    for n in fb.get("notes") or []:
        print(f"  note: {n}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m campusyamu.agents.my_order",
                                     description="Check a student's own order of Uni-Codes against how UGC selects.")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--report", type=Path, help="a pipeline report JSON (pipeline --save)")
    src.add_argument("--user", help="a signed-in student's id: use their saved search")
    parser.add_argument("--order", nargs="*", default=[], help="Uni-Codes, first = most preferred (spaces or commas)")
    parser.add_argument("--list", action="store_true", help="list the courses that can go in the order")
    parser.add_argument("--llm", action="store_true", help="per-course advice from the AI model (paid)")
    parser.add_argument("--model", help="with --llm: this model instead of models.<provider>.my_order")
    parser.add_argument("--json", action="store_true", help="print the whole result as JSON")
    parser.add_argument("--save", type=Path, help="write the whole result as JSON to this file")
    args = parser.parse_args(argv)

    from campusyamu.knowledge_graph.handbook_prose import _load_env
    try:
        _load_env(None)                            # the project .env: AI key, SUPABASE_DB_URL for --user
    except Exception as exc:                       # a bad .env should not stop an offline run
        print(f"warning: could not load .env: {exc}", file=sys.stderr)
    report = load_report(args)
    if args.list:
        print_courses(report)
        return 0
    try:
        writer = OrderFeedbackWriter(use_llm=args.llm, model=args.model)
        result = check_order(report, _codes(args.order), writer=writer)
    except OrderError as exc:
        for error in exc.errors:
            print(f"error: {error}", file=sys.stderr)
        print("Run with --list to see the courses you can choose from.", file=sys.stderr)
        return 2
    if args.save:
        args.save.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"saved {args.save}", file=sys.stderr)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    else:
        print_result(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
