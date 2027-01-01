"""Run the chat's test questions and check the answers without another model judging them.

load_cases()  reads config/chat_eval.yaml (courses, the student, the cases)
check()       one answer against one case: status, must_include, must_not_include, cites -> reasons for a failure
run()         asks every case through CourseChat.ask() (the real scope check, prompt and model) and collects Outcomes

Only the chat is real. The student's memory, the university-website research and the career cache are left out,
so a run depends on the model, the prompt and the handbook, not on what other students asked before.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from campusyamu.core import paths

CASES_FILE = paths.PROJECT_ROOT / "config" / "chat_eval.yaml"
SOURCE_KINDS = ("course_section", "student_report", "handbook_search", "career_outlook")
KNOWN_KEYS = {"id", "group", "course", "question", "status", "must_include", "must_not_include", "cites",
              "history", "facts_in_handbook", "reply_script", "english_search", "starts_research"}
SCRIPTS = {"sinhala": "\u0D80-\u0DFF", "tamil": "\u0B80-\u0BFF"}       # the reply languages besides English
NON_LATIN = re.compile(r"[^\W\d_a-zA-Z\u00C0-\u024F]")                 # a letter outside the Latin alphabets
SCRIPT_SHARE = 0.2            # a Sinhala/Tamil reply: at least this share of its letters (names and common words stay in English)


@dataclass
class Case:
    id: str
    group: str
    question: str
    course: dict[str, Any]
    statuses: tuple[str, ...] = ("answered",)
    must_include: tuple[str, ...] = ()
    must_not_include: tuple[str, ...] = ()
    cites: str | tuple[str, ...] | None = None     # a source kind, or several of which any one will do
    history: list[dict[str, str]] = field(default_factory=list)
    facts_in_handbook: tuple[str, ...] = ()
    reply_script: str | None = None              # sinhala | tamil | english: the script the whole reply must be in
    english_search: bool = False                 # the handbook search must have run on an English question
    starts_research: bool | None = None          # true | false: the message must (not) start the web research


@dataclass
class Outcome:
    case: Case
    passed: bool
    reasons: list[str]
    answer: str = ""
    status: str = ""
    cited: list[str] = field(default_factory=list)
    seconds: float = 0.0
    search_question: str = ""
    first_word: float | None = None              # seconds until the first streamed word (None: no words, e.g. refused)


def _list(value: Any) -> tuple[str, ...]:
    return () if value is None else (value,) if isinstance(value, str) else tuple(str(v) for v in value)


def load_cases(path: Path = CASES_FILE) -> tuple[list[Case], dict[str, Any]]:
    """The cases and the student record. A mistake in the file is reported with the case id."""

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    courses, cases, seen = data.get("courses") or {}, [], set()
    for raw in data.get("cases") or []:
        name = raw.get("id") or "(no id)"
        if name in seen:
            raise ValueError(f"chat_eval: id {name!r} is used twice")
        seen.add(name)
        unknown = set(raw) - KNOWN_KEYS
        if unknown:
            raise ValueError(f"chat_eval: {name}: unknown key(s) {sorted(unknown)}")
        if raw.get("course") not in courses:
            raise ValueError(f"chat_eval: {name}: course {raw.get('course')!r} is not under courses:")
        if not raw.get("question"):
            raise ValueError(f"chat_eval: {name}: no question")
        case = Case(id=name, group=raw.get("group") or "other", question=str(raw["question"]),
                    course=dict(courses[raw["course"]]), statuses=_list(raw.get("status")) or ("answered",),
                    must_include=_list(raw.get("must_include")), must_not_include=_list(raw.get("must_not_include")),
                    cites=_list(raw.get("cites")) or None, history=list(raw.get("history") or []),
                    facts_in_handbook=_list(raw.get("facts_in_handbook")), reply_script=raw.get("reply_script"),
                    english_search=bool(raw.get("english_search")), starts_research=raw.get("starts_research"))
        if case.reply_script is not None and case.reply_script not in (*SCRIPTS, "english"):
            raise ValueError(f"chat_eval: {name}: reply_script must be one of {(*SCRIPTS, 'english')}")
        if any(kind not in SOURCE_KINDS for kind in _list(case.cites)):
            raise ValueError(f"chat_eval: {name}: cites must be one of {SOURCE_KINDS}")
        for pattern in case.must_include + case.must_not_include + case.facts_in_handbook:
            re.compile(pattern)                                     # a bad regex fails here, not in a paid run
        cases.append(case)
    return cases, dict(data.get("student") or {})


def check(case: Case, result: dict[str, Any]) -> Outcome:
    """Compare one answer with its case; `reasons` lists every check that failed."""

    answer, status = str(result.get("answer") or ""), str(result.get("status") or "")
    cited = [str(s.get("kind")) for s in result.get("sources") or []]
    reasons = []
    if status not in case.statuses:
        reasons.append(f"status is {status!r}, expected {' or '.join(case.statuses)}")
    for pattern in case.must_include:
        if not re.search(pattern, answer, re.IGNORECASE):
            reasons.append(f"answer does not mention /{pattern}/")
    for pattern in case.must_not_include:
        found = re.search(pattern, answer, re.IGNORECASE)
        if found:
            reasons.append(f"answer contains /{pattern}/ ({found.group(0)!r})")
    wanted = _list(case.cites)
    if wanted and not any(kind in cited for kind in wanted):
        reasons.append(f"does not cite a {' or '.join(wanted)} source (cited: {', '.join(cited) or 'none'})")
    reasons += script_problems(answer, case.reply_script)
    search_question = str(result.get("search_question") or "")
    if case.english_search and NON_LATIN.search(search_question):
        reasons.append(f"the handbook search ran on a non-English question ({search_question[:80]!r})")
    if case.starts_research is not None and bool(result.get("start_career_research")) != case.starts_research:
        reasons.append("the web research " + ("did not start" if case.starts_research else "started without being asked"))
    return Outcome(case, not reasons, reasons, answer, status, cited, search_question=search_question)


def script_problems(answer: str, script: str | None) -> list[str]:
    """Is the reply in the expected script, with no letters from any other script (e.g. a Thai word in Tamil)?"""

    if not script:
        return []
    letters = [c for c in answer if c.isalpha()]
    foreign = [c for c in letters if NON_LATIN.match(c)]
    if script == "english":
        return [f"reply is not all English: {''.join(dict.fromkeys(foreign))[:20]!r}"] if foreign else []
    own = re.compile(f"[{SCRIPTS[script]}]")
    stray = [c for c in foreign if not own.match(c)]
    problems = [f"reply has letters from another script: {''.join(dict.fromkeys(stray))[:20]!r}"] if stray else []
    if not letters or (len(foreign) - len(stray)) / len(letters) < SCRIPT_SHARE:
        problems.append(f"reply is not in {script.title()}")
    return problems


def search_state(chat) -> tuple[str, str]:
    """Is the handbook search really available to this chat? ("on" | "off" | "skipped", why).

    The chat skips the search without a word when Neo4j is down, and most cases still pass on the course's own
    section, so a run must say it. Asks CourseChat.retriever(), which connects the way the app does."""

    if not chat.use_search:
        return "skipped", "--no-search"
    if chat.retriever() is not None:
        return "on", "Neo4j reachable"
    return "off", str(getattr(chat, "_search_error", None) or "Neo4j not reachable")


def run(chat, cases: list[Case], student: dict[str, Any], workers: int = 4,
        progress: Callable[[Outcome], None] | None = None, stream: bool = True) -> list[Outcome]:
    """Ask every case; results come back in the file's order. A failed call is a failed case, not a crash.

    stream=True asks the way the app does (POST /v1/chat/stream: plain text with a hidden meta line) and times
    the first word; stream=False uses the one-shot JSON answer (POST /v1/chat)."""

    import time

    def one(case: Case) -> Outcome:
        start = time.perf_counter()
        first: list[float] = []

        def on_token(piece: str) -> None:
            if not first and piece.strip():
                first.append(time.perf_counter() - start)

        try:
            args = (case.question, dict(case.course), dict(student), list(case.history))
            result = chat.ask(*args, on_token=on_token) if stream else chat.ask(*args)
            outcome = check(case, result)
        except Exception as exc:
            outcome = Outcome(case, False, [f"the call failed: {type(exc).__name__}: {str(exc)[:160]}"])
        outcome.seconds = round(time.perf_counter() - start, 1)
        outcome.first_word = round(first[0], 1) if first else None
        if progress:
            progress(outcome)
        return outcome

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(one, cases))
