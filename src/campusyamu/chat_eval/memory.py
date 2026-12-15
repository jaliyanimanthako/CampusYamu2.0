"""Test set for the chat's memory (config/memory_eval.yaml): rewrite, summary and student facts.

    make memory-eval                                        the memory model from settings.yaml
    make memory-eval ARGS="--model gemini-3.5-flash-lite"   another model for the same provider, settings unchanged
    make memory-eval ARGS="--kind facts"                    one kind;  --ids a,b  chosen cases;  --list  no calls

Each case runs one memory job of the real ChatMemory (its prompts, schema and clean-up rules) on a temporary SQLite
file: nothing reaches Supabase. Checks are fixed rules, no model judges another. Each full run is saved to
outputs/memory_eval/<time>.json and compared with the run before it, like make chat-eval. Exit status 1 when any
case fails. Langfuse is off for the run unless --trace.
"""

from __future__ import annotations

import argparse
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from campusyamu.core import llm, paths

from .runner import NON_LATIN, Outcome, _list

CASES_FILE = paths.PROJECT_ROOT / "config" / "memory_eval.yaml"
RESULTS_DIR = paths.OUTPUTS_DIR / "memory_eval"
KINDS = ("rewrite", "summary", "facts")
KNOWN_KEYS = {"id", "kind", "course", "question", "history", "summary_so_far", "messages", "existing_facts",
              "must_include", "must_not_include", "english", "max_words", "facts_include", "facts_exclude",
              "max_facts"}


@dataclass
class MemoryCase:
    id: str
    kind: str
    course: dict[str, Any]
    question: str = ""                        # rewrite: the latest message; others: a label for the report
    history: list[dict[str, str]] = field(default_factory=list)
    summary_so_far: str = ""
    messages: list[dict[str, str]] = field(default_factory=list)
    existing_facts: list[dict[str, str]] = field(default_factory=list)
    must_include: tuple[str, ...] = ()
    must_not_include: tuple[str, ...] = ()
    english: bool = False
    max_words: int | None = None
    facts_include: tuple[str, ...] = ()
    facts_exclude: tuple[str, ...] = ()
    max_facts: int | None = None

    @property
    def group(self) -> str:                   # the report groups by kind
        return self.kind


def load_cases(path: Path = CASES_FILE) -> list[MemoryCase]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    courses, cases, seen = data.get("courses") or {}, [], set()
    for raw in data.get("cases") or []:
        name = raw.get("id") or "(no id)"
        if name in seen:
            raise ValueError(f"memory_eval: id {name!r} is used twice")
        seen.add(name)
        unknown = set(raw) - KNOWN_KEYS
        if unknown:
            raise ValueError(f"memory_eval: {name}: unknown key(s) {sorted(unknown)}")
        if raw.get("kind") not in KINDS:
            raise ValueError(f"memory_eval: {name}: kind must be one of {KINDS}")
        if raw.get("course") not in courses:
            raise ValueError(f"memory_eval: {name}: course {raw.get('course')!r} is not under courses:")
        kind = raw["kind"]
        if kind == "rewrite" and not raw.get("question"):
            raise ValueError(f"memory_eval: {name}: a rewrite case needs a question")
        if kind in ("summary", "facts") and not raw.get("messages"):
            raise ValueError(f"memory_eval: {name}: a {kind} case needs messages")
        for message in list(raw.get("messages") or []) + list(raw.get("history") or []):
            if message.get("role") not in ("user", "assistant") or not message.get("content"):
                raise ValueError(f"memory_eval: {name}: each message needs role user|assistant and content")
        case = MemoryCase(
            id=name, kind=kind, course=dict(courses[raw["course"]]),
            question=str(raw.get("question") or (raw["messages"][0]["content"] if raw.get("messages") else "")),
            history=list(raw.get("history") or []), summary_so_far=str(raw.get("summary_so_far") or ""),
            messages=list(raw.get("messages") or []), existing_facts=list(raw.get("existing_facts") or []),
            must_include=_list(raw.get("must_include")), must_not_include=_list(raw.get("must_not_include")),
            english=bool(raw.get("english")), max_words=raw.get("max_words"),
            facts_include=_list(raw.get("facts_include")), facts_exclude=_list(raw.get("facts_exclude")),
            max_facts=raw.get("max_facts"))
        for pattern in case.must_include + case.must_not_include + case.facts_include + case.facts_exclude:
            re.compile(pattern)
        checks = (case.must_include, case.must_not_include, case.english, case.max_words, case.facts_include,
                  case.facts_exclude, case.max_facts is not None)
        if not any(checks):
            raise ValueError(f"memory_eval: {name}: nothing to check")
        cases.append(case)
    return cases


def check_text(case: MemoryCase, text: str) -> list[str]:
    """Rewrite and summary checks on the text the memory model wrote."""

    reasons = []
    for pattern in case.must_include:
        if not re.search(pattern, text, re.IGNORECASE):
            reasons.append(f"does not mention /{pattern}/")
    for pattern in case.must_not_include:
        found = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if found:
            reasons.append(f"contains /{pattern}/ ({found.group(0)[:40]!r})")
    if case.english and NON_LATIN.search(text):
        reasons.append("is not in English")
    if case.max_words is not None and len(text.split()) > case.max_words:
        reasons.append(f"has {len(text.split())} words, more than {case.max_words}")
    return reasons


def check_facts(case: MemoryCase, facts: list[str]) -> list[str]:
    reasons = []
    for pattern in case.facts_include:
        if not any(re.search(pattern, f, re.IGNORECASE) for f in facts):
            reasons.append(f"no fact matches /{pattern}/")
    for pattern in case.facts_exclude:
        bad = [f for f in facts if re.search(pattern, f, re.IGNORECASE)]
        if bad:
            reasons.append(f"a fact matches /{pattern}/ ({bad[0]!r})")
    if case.max_facts is not None and len(facts) > case.max_facts:
        reasons.append(f"{len(facts)} facts kept, at most {case.max_facts} expected")
    return reasons


def run_case(memory, case: MemoryCase) -> Outcome:
    """One memory job, as the chat runs it. `memory` is a ChatMemory on a throwaway store."""

    from campusyamu.memory.chat_memory import Recall

    start = time.perf_counter()
    try:
        if case.kind == "rewrite":
            text = memory.standalone_question(case.question, Recall(turns=list(case.history)), dict(case.course))
            reasons = check_text(case, text)
        elif case.kind == "summary":
            conversation = {**case.course, "summary": case.summary_so_far}
            text = memory._summarize(conversation, case.messages)
            reasons = check_text(case, text)
        else:
            user = f"eval-{case.id}"
            store = memory.store
            if case.existing_facts:
                store.change_facts(user, add=[{"fact": f["fact"], "category": f["category"]}
                                              for f in case.existing_facts])
            conversation = store.ensure_conversation(user, case.course)
            memory._refresh_facts(user, conversation, case.messages)
            facts = [f["fact"] for f in store.facts(user)]
            text = " | ".join(facts) or "(no facts)"
            reasons = check_facts(case, facts)
    except Exception as exc:
        text, reasons = "", [f"the call failed: {type(exc).__name__}: {str(exc)[:160]}"]
    outcome = Outcome(case, not reasons, reasons, answer=text, status=case.kind)  # type: ignore[arg-type]
    outcome.seconds = round(time.perf_counter() - start, 1)
    return outcome


def run(memory, cases: list[MemoryCase], workers: int = 4, progress=None) -> list[Outcome]:
    def one(case: MemoryCase) -> Outcome:
        outcome = run_case(memory, case)
        if progress:
            progress(outcome)
        return outcome

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(one, cases))


def main(argv: list[str] | None = None) -> int:
    from . import __main__ as chat_cli

    parser = argparse.ArgumentParser(prog="python -m campusyamu.chat_eval.memory", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", type=Path, default=CASES_FILE, help="the cases file (default config/memory_eval.yaml)")
    parser.add_argument("--model", help="memory model to test (default: models.<provider>.memory in settings.yaml)")
    parser.add_argument("--kind", choices=KINDS, help="only this kind")
    parser.add_argument("--ids", help="only these case ids, comma separated")
    parser.add_argument("--list", action="store_true", help="show the cases and stop (no calls, no cost)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--trace", action="store_true", help="send the calls to Langfuse (off by default)")
    parser.add_argument("--no-save", action="store_true", help="do not write outputs/memory_eval/<time>.json")
    parser.add_argument("--verbose", action="store_true", help="also print what passed")
    args = parser.parse_args(argv)

    cases = load_cases(args.cases)
    if args.kind:
        cases = [c for c in cases if c.kind == args.kind]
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
            print(f"{c.id:<40} {c.kind:<8} {c.course['course_name']}: {c.question[:70]}")
        print(f"\n{len(cases)} case(s)")
        return 0

    from campusyamu.knowledge_graph.handbook_prose import _load_env

    _load_env(None)
    if not args.trace:
        os.environ["LANGFUSE_PUBLIC_KEY"] = os.environ["LANGFUSE_SECRET_KEY"] = ""
    if not llm.available():
        print(f"No key for the {llm.label()} provider ({llm.key_name()} in .env): nothing to run.")
        return 2

    from campusyamu.memory import ChatMemory
    from campusyamu.memory.store import MemoryStore

    with tempfile.TemporaryDirectory() as tmp:            # a throwaway database: never Supabase
        memory = ChatMemory(store=MemoryStore(Path(tmp) / "memory_eval.db"), model=args.model, background=False)
        print(f"{len(cases)} cases | provider {llm.provider()} | memory model {memory.model}\n", flush=True)
        before = chat_cli.previous_run(RESULTS_DIR)
        outcomes = run(memory, cases, args.workers,
                       progress=lambda o: print(f"  {'ok  ' if o.passed else 'FAIL'} {o.case.id}", flush=True))
        memory.close()
    print("\n" + chat_cli.report(outcomes, before, args.verbose))
    if not args.no_save and not (args.kind or args.ids):
        meta = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "provider": llm.provider(), "model": memory.model}
        print(f"\nSaved {chat_cli.save(outcomes, meta, RESULTS_DIR)}")
    return 0 if all(o.passed for o in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
