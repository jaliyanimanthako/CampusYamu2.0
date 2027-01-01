"""Run the chat's answer-quality test set.

    make chat-eval                              all cases (paid: chat model + scope check, a few cents)
    make chat-eval ARGS="--group out-of-scope"  one group;  --ids a,b  chosen cases;  --list  show them, no calls
    uv run python -m campusyamu.chat_eval --no-search     without the Neo4j handbook search (the course's own section only)

The report lists every failed case with its reasons, then the score per group and in total. Each run is saved
to outputs/chat_eval/<time>.json (model, provider, answers) and compared with the run before it: "newly failing"
is what your change broke. Exit status 1 when any case fails. Langfuse is off for the run unless --trace.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from campusyamu.core import llm, paths, settings

from .runner import CASES_FILE, Outcome, load_cases, run, search_state

RESULTS_DIR = paths.OUTPUTS_DIR / "chat_eval"


def previous_run(directory: Path = RESULTS_DIR) -> dict | None:
    files = sorted(directory.glob("*.json")) if directory.is_dir() else []
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None


def save(outcomes: list[Outcome], meta: dict, directory: Path = RESULTS_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({**meta, "results": [
        {"id": o.case.id, "group": o.case.group, "passed": o.passed, "reasons": o.reasons, "status": o.status,
         "cited": o.cited, "seconds": o.seconds, "question": o.case.question,
         "search_question": o.search_question, "first_word": getattr(o, "first_word", None), "answer": o.answer}
        for o in outcomes]}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def timing(outcomes: list) -> dict | None:
    """Average and slow-end (90th percentile) seconds until the first word, and the average whole answer;
    None when no answer was streamed (--no-stream, or only refusals)."""

    firsts = sorted(o.first_word for o in outcomes if getattr(o, "first_word", None) is not None)
    if not firsts:
        return None
    totals = [o.seconds for o in outcomes if getattr(o, "first_word", None) is not None]
    return {"first_word_avg": round(sum(firsts) / len(firsts), 1),
            "first_word_p90": firsts[min(len(firsts) - 1, int(len(firsts) * 0.9))],
            "total_avg": round(sum(totals) / len(totals), 1), "answers": len(firsts)}


def report(outcomes: list[Outcome], before: dict | None, verbose: bool = False, search: str | None = None) -> str:
    lines, groups = [], defaultdict(lambda: [0, 0])
    for o in outcomes:
        groups[o.case.group][1] += 1
        groups[o.case.group][0] += o.passed
    for o in outcomes:
        if o.passed and not verbose:
            continue
        lines.append(f"{'PASS' if o.passed else 'FAIL'}  {o.case.id}  [{o.case.group}]  {o.seconds}s")
        for reason in o.reasons:
            lines.append(f"      - {reason}")
        if not o.passed or verbose:
            lines.append(f"      Q: {o.case.question}")
            if o.search_question and o.search_question != o.case.question:
                lines.append(f"      searched: {o.search_question}")
            lines.append(f"      A: {' '.join(o.answer.split())[:400] or '(no answer)'}")
    lines.append("")
    lines += [f"  {name:<18} {ok}/{total}" for name, (ok, total) in groups.items()]
    passed = sum(o.passed for o in outcomes)
    lines.append(f"  {'TOTAL':<18} {passed}/{len(outcomes)}")
    speed = timing(outcomes)
    if speed:
        lines.append(f"\n  Speed: first word {speed['first_word_avg']}s on average ({speed['first_word_p90']}s for "
                     f"the slowest 10%); whole answer {speed['total_avg']}s on average")
        if before and before.get("stream") is not True:
            lines.append("  Note: the earlier run used the one-shot JSON answer, not the streamed one: answers may "
                         "differ in wording and status for that reason alone.")
        if before and before.get("speed"):
            old = before["speed"]
            lines.append(f"  Before: first word {old.get('first_word_avg')}s, whole answer {old.get('total_avg')}s")
    if before:
        old = {r["id"]: r["passed"] for r in before.get("results", [])}
        worse = [o.case.id for o in outcomes if old.get(o.case.id) is True and not o.passed]
        better = [o.case.id for o in outcomes if old.get(o.case.id) is False and o.passed]
        was = sum(old.values())
        lines.append(f"\nBefore ({before.get('provider')}/{before.get('model')}): {was}/{len(old)}.  "
                     f"Newly failing: {', '.join(worse) or 'none'}.  Newly passing: {', '.join(better) or 'none'}.")
        was_search = before.get("search_state")
        if search and was_search and was_search != search:
            lines.append(f"WARNING: handbook search was {was_search} in the earlier run and is {search} now, "
                         "so this is not a like-for-like comparison.")
        elif search and not was_search:
            lines.append("Note: the earlier run did not record whether the handbook search was on.")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m campusyamu.chat_eval", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, default=CASES_FILE, help="the cases file (default config/chat_eval.yaml)")
    parser.add_argument("--group", help="only this group")
    parser.add_argument("--ids", help="only these case ids, comma separated")
    parser.add_argument("--list", action="store_true", help="show the cases and stop (no calls, no cost)")
    parser.add_argument("--no-search", action="store_true", help="skip the Neo4j handbook search (H sources)")
    parser.add_argument("--workers", type=int, default=4, help="questions asked at the same time (default 4; "
                        "use 1 for speed figures without the questions slowing each other)")
    parser.add_argument("--no-stream", action="store_true", help="ask for the one-shot JSON answer (POST /v1/chat) "
                        "instead of the streamed one the app shows (POST /v1/chat/stream)")
    parser.add_argument("--trace", action="store_true", help="send the calls to Langfuse (off by default)")
    parser.add_argument("--no-save", action="store_true", help="do not write outputs/chat_eval/<time>.json")
    parser.add_argument("--verbose", action="store_true", help="also print the answers that passed")
    args = parser.parse_args(argv)

    cases, student = load_cases(args.cases)
    if args.group:
        cases = [c for c in cases if c.group == args.group]
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",") if i.strip()}
        unknown = wanted - {c.id for c in cases}
        if unknown:
            parser.error(f"no such case(s): {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c.id in wanted]
    if not cases:
        parser.error("no cases selected")
    if args.list:
        for c in cases:
            print(f"{c.id:<30} {c.group:<16} {c.course['course_name']}: {c.question}")
        print(f"\n{len(cases)} case(s)")
        return 0

    from campusyamu.knowledge_graph.handbook_prose import _load_env

    _load_env(None)
    if not args.trace:                                # eval questions are not student traffic
        os.environ["LANGFUSE_PUBLIC_KEY"] = os.environ["LANGFUSE_SECRET_KEY"] = ""
    if not llm.available():
        print(f"No key for the {llm.label()} provider ({llm.key_name()} in .env): nothing to run.")
        return 2

    from campusyamu.agents.course_finder.finder import CourseFinder
    from campusyamu.web.career_outlook import CareerOutlookStore
    from campusyamu.web.compare import offerings_from_graph
    from campusyamu.web.course_chat import CourseChat
    from campusyamu.web.guardrail import ScopeGuard

    guard = ScopeGuard()
    with tempfile.TemporaryDirectory() as empty:      # no cached career research: the same inputs every run
        chat = CourseChat(use_search=not args.no_search, outlooks=CareerOutlookStore(Path(empty)), guard=guard)
        finder = CourseFinder()
        chat.offerings = offerings_from_graph(finder.graph)              # comparisons, as in the app
        finder.close()
        search_at_start, why = search_state(chat)
        with llm.thinking(settings.get("chat.thinking")):
            thinking = llm.gemini_thinking() if llm.provider() == "gemini" else None
        print(f"{len(cases)} questions | provider {llm.provider()} | chat model {chat.model}"
              + (f" (thinking {thinking})" if thinking not in (None, "") else "")
              + f" | {'one-shot JSON' if args.no_stream else 'streamed, as in the app'} | "
              f"scope check {guard.model if guard.active else 'OFF'}", flush=True)
        print(f"handbook search: {search_at_start.upper()} ({why})", flush=True)
        if search_at_start == "off":
            print("  !! answers come from the course's own section only: results will differ from production "
                  "(start Neo4j: make docker-up)", flush=True)
        print(flush=True)
        before = previous_run()
        done = []
        outcomes = run(chat, cases, student, args.workers,
                       progress=lambda o: print(f"  {'ok  ' if o.passed else 'FAIL'} {o.case.id}", flush=True) or done.append(o),
                       stream=not args.no_stream)
        search_at_end, _ = search_state(chat)
        search = search_at_start if search_at_end == search_at_start else "changed"
        chat.close()
    print("\n" + report(outcomes, before, args.verbose, search))
    if search == "changed":
        print(f"WARNING: the handbook search was {search_at_start} at the start and {search_at_end} at the end "
              "of the run: run it again.")
    if not args.no_save and not (args.group or args.ids):         # a partial run would break the comparison
        meta = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "provider": llm.provider(), "model": chat.model,
                "scope_model": guard.model, "search": not args.no_search,
                "search_state": search, "stream": not args.no_stream, "workers": args.workers,
                "thinking": None if thinking in (None, "") else str(thinking), "speed": timing(outcomes)}
        print(f"\nSaved {save(outcomes, meta)}")
    return 0 if all(o.passed for o in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
