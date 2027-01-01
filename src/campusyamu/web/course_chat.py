"""'Ask about this course': answer a student's question about one course.

Context for each question (numbered sources the answer must cite):

* S1..   the course's own handbook section, found by course code
         (course_details; for Arts courses offered in several places, the
         block for this university);
* R      the student's own facts for this course from the pipeline report
         (band, cut-off, margin, travel, O/L status, ranking position, ...);
* H1..   wider handbook passages from the hybrid search (BM25 + vector +
         optional reranker in Neo4j) for general questions, e.g. how
         aptitude tests or applications work. Skipped with a note when Neo4j
         is not reachable.
* C      the course's career outlook from the web agent (agents.career_trends),
         when it has been researched: career paths, a cited 5-year SWOT,
         local vs overseas, further study, with its evidence list (E001 ...
         -> title and URL). Cached per course (career_outlook.py).
* W      what the university's official website says about this course
         (university_pages.py): the applicant profile the LLM wrote from the
         pages (overview, faculty, modules, specialisations, training, ...),
         each fact with its page link;
* D      a card per specialisation from its department's page, with links.
         W and D come from the course research (course_research.py), started
         in the chat when the student asks for research, cached per offering;
         the chat only reads the cache, it never fetches while answering.

One language-model call per question (llm.provider: OpenAI, Gemini, OpenRouter or Groq; strict JSON). The model may only cite
the sources given; unknown ids are dropped.

Streaming (ask(..., on_token=...), POST /v1/chat/stream): the same steps, but the answer call goes through
LangChain (core/chat_stream.py) and is written as plain text with inline citations, so each piece reaches the
student as it is generated. The status and start_career_research flags come on a hidden last line
(<<meta {...}>>, prompts/course_chat.py) that MetaSplitter keeps out of the stream; the sources used are the
ones the answer cites.

Memory: with a user_id (a signed-in student) the server keeps the chat
(campusyamu.memory): the student's facts, this chat's running summary and the
newest turns go into the prompt, a follow-up is rewritten to stand alone for the
handbook search, and the turn is saved. Without a user_id the caller sends the
earlier turns as `history` (the last chat.history_turns are used).

Scope (web/guardrail.py): a Gemini Decision check runs alongside the rewrite and
the search; a message outside the course / selection-process domain gets a fixed
refusal (status out_of_scope) with no answer call and nothing saved. The refusal
goes out as soon as the check decides, without waiting for the rewrite.
The chat prompt has its own scope rules as a second layer.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any, Callable

from campusyamu.core import tracing
from campusyamu.core import settings

from campusyamu.agents.course_details import HandbookCourseIndex
from campusyamu.core import chat_stream, language, llm

from campusyamu.memory import ChatMemory
from campusyamu.memory.chat_memory import Recall, not_english
from campusyamu.prompts import guardrail as guard_prompts

from . import compare
from .career_outlook import CareerOutlookStore
from .guardrail import ScopeGuard, Verdict
from .university_pages import UniversityPages
from campusyamu.prompts.course_chat import COURSE_CHAT_STREAM_FORMAT, STREAM_META_START
from campusyamu.prompts.course_chat import COURSE_CHAT_SYSTEM as SYSTEM_PROMPT
from campusyamu.prompts.course_chat import COMPARE_NOTE, HANDBOOK_YEAR, RESEARCH_DONE

log = logging.getLogger(__name__)

MAX_QUESTION = 1000
CHAT_THREADS = 16                                   # 2 per question: 8 questions at once, more wait
STATUSES = ("answered", "partly_answered", "not_in_sources", "out_of_scope")
MAX_HISTORY_TURNS = settings.get("chat.history_turns", 8)
MAX_HISTORY_CHARS = 1500
MAX_SECTION_CHARS = 7000
MAX_CAREER_CHARS = 9000
MAX_OTHER_CHARS = 5000                              # each source of a course it is compared with
CAREER_FIELDS = ("overall_outlook", "course_introduction", "future_swot", "local_vs_overseas", "further_study",
                 "niche_specialisations", "limitations")
SEARCH_HITS = settings.get("chat.search_hits", 4)
SEARCH_RETRY_SECONDS = 60
REPORT_FIELDS = (
    "uni_code", "course_name", "university", "site", "band", "predicted_cutoff", "uncertainty",
    "latest_cutoff", "latest_year", "expected_margin", "years_met", "years_compared",
    "historical_alignment", "evidence_confidence", "zscore_note", "nqc_years", "new_course", "car_min", "bus_min_est", "road_km",
    "status", "ol_met", "ol_failed", "ol_unknown", "aptitude_test", "preference_score",
    "preference_marks", "order3_position", "order3_note", "parts",
)


def _trim(value: Any, limit: int = 600) -> Any:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return value if len(text) <= limit else text[:limit] + "…"


def website_sources(record: dict[str, Any] | None, course: dict[str, Any]) -> list[dict[str, Any]]:
    """W (the website profile) and D (the specialisation cards) from the cached course research."""

    if not record:
        return []
    out = []
    domain = (record.get("domains") or ["university website"])[0]
    university = course.get("university") or record.get("university")
    profile = record.get("profile") or {}
    if profile.get("facts"):
        pages = profile.get("pages") or {}
        lines = [f"{f['field'].replace('_', ' ')}: {f['detail']} ({', '.join(f['sources'])})" for f in profile["facts"]]
        if profile.get("missing"):
            lines.append("not on the website: " + ", ".join(m.replace("_", " ") for m in profile["missing"]))
        if not profile.get("about_this_course"):
            lines.insert(0, "(none of the pages is clearly about this course; these may be faculty facts)")
        lines.append("pages: " + "; ".join(f"{pid} = {p['url']}" for pid, p in pages.items()))
        out.append({"id": "W", "kind": "university_website",
                    "title": f"{university} website: {course.get('course_name') or record.get('course_name')}",
                    "citation": f"{domain} (official website), read {str(profile.get('generated_at', ''))[:10]}",
                    "text": "\n".join(lines)[:MAX_SECTION_CHARS],
                    "links": [{"id": pid, "title": p["title"], "url": p["url"]} for pid, p in pages.items()]})
    section = record.get("specialisations") or {}
    results = section.get("results") or []
    if any(r.get("card") for r in results):
        lines, links = [], []
        for r in results:
            card = r.get("card")
            if card:
                parts = [card["overview"]] + [f"{k}: {card[k]}" for k in ("modules", "facilities", "careers")
                                              if card.get(k)]
                lines.append(f"{r['name']}: " + " | ".join(parts) + f" (page {card['url']})")
                links.append({"id": r["name"], "title": f"{r['name']}: {card['title']}", "url": card["url"]})
            else:
                lines.append(f"{r['name']}: no department page found on the official website")
        names_from = {"handbook": "the UGC handbook", "website": "the university website"}.get(
            section.get("source"), "the research")
        out.append({"id": "D", "kind": "specialisations",
                    "title": f"Specialisations at {university} (names from {names_from})",
                    "citation": f"{domain} department pages, read {str(section.get('generated_at', ''))[:10]}",
                    "text": "\n".join(lines)[:MAX_SECTION_CHARS], "links": links})
    return out


class MetaSplitter:
    """Separates a streamed answer from its hidden `<<meta {...}>>` last line.

    feed() returns the text that may be shown now; a tail that could be the start of the marker is held back
    until the next piece shows whether it is. finish() returns what is still held back, then .answer is the
    whole visible text and .meta the raw marker line ("" if the model did not write one).
    """

    def __init__(self, mark: str = STREAM_META_START) -> None:
        self.mark = mark
        self.held = ""
        self.meta: str | None = None
        self.shown: list[str] = []

    def feed(self, piece: str) -> str:
        if self.meta is not None:
            self.meta += piece
            return ""
        self.held += piece
        at = self.held.find(self.mark)
        if at >= 0:
            out, self.meta, self.held = self.held[:at], self.held[at:], ""
        else:
            keep = next((k for k in range(min(len(self.mark) - 1, len(self.held)), 0, -1)
                         if self.mark.startswith(self.held[-k:])), 0)
            out, self.held = self.held[:len(self.held) - keep], self.held[len(self.held) - keep:]
        self.shown.append(out)
        return out

    def finish(self) -> str:
        out, self.held = self.held, ""
        self.shown.append(out)
        return out

    @property
    def answer(self) -> str:
        return "".join(self.shown).strip()


def parse_meta(raw: str | None) -> dict[str, Any]:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


STARTED = re.compile(r"\bresearch(?:ing)?\b(?:(?!\bnot\b|n['\u2019]t\b|\bnever\b)[^.!?\n]){0,40}\b(?:started|begun|under\s?way)\b"
                     r"|\b(?:started|starting|begun)\s+(?:(?:the|that|this|your|web|online)\s+)*research\b", re.I)
STARTED_LOCAL = re.compile(r"\bresearch\b[^.!?\n]{0,40}(?:පටන් ගත්ත|පටන්ගත්ත|start කළ|start වුණ|start උන|ஆரம்பிச்ச|ஆரம்பித்த"
                           r"|தொடங்கிய|தொடங்கிட்ட|start பண்ணி|start ஆகி)", re.I)       # the same, in Sinhala and Tamil
NOT_STARTED = re.compile(r"(?:\bnot|n['\u2019]t|\bnever|\bbefore|\bonce|\bif|\bwhen)\b[^.!?\n]{0,40}$", re.I)


def says_research_started(answer: str) -> bool:
    """True when the answer tells the student that the web research has started. The model sometimes says so
    without setting start_career_research; the research is then started, so what the student was told is true."""

    return (any(not NOT_STARTED.search(answer[:m.start()]) for m in STARTED.finditer(answer or ""))
            or STARTED_LOCAL.search(answer or "") is not None)


# A student asking for the web research itself. The patterns are English: a Sinhala or Tamil message is checked
# through its English rewrite (the one made for the handbook search).
_RESEARCH = r"research(?!\s+(?:projects?|papers?|thesis|work|degrees?|methods?|components?|opportunit\w+|areas?|topics?|centres?|facilities))"
ASKS = re.compile(
    r"\b(?:research|search|google|browse|look(?:\s+\w+){0,4}\s+up|look|find|check)\b[^.?!\n]{0,70}\b(?:web|internet|online)\b"
    r"|\b(?:do|start|run|begin|redo|restart)\s+(?:(?:the|that|this|a|some|more|your|web|online|internet|new)\s+)*(?:web\s+)?" + _RESEARCH + r"\b"
    r"|^(?:(?:please|pls|yes|yeah|ok|okay|can you|could you|will you|then)[\s,]+)*" + _RESEARCH + r"\s+(?:this|it|that|the|about|on|more|for|again)\b",
    re.I)
NOT_ASKING = re.compile(r"\b(?:do\s?n[o']t|don\u2019t|do not|not|never|stop|(?:can|could|do|did|should|will|may|must) (?:i|we|they|students)"
                        r"|where|how|did you|have you|was|were|is it|is there|are there)\b", re.I)
AGAIN = re.compile(r"^(?:(?:please|pls|yes|yeah|ok|okay|can you|could you|then)[\s,]+)*"
                   r"(?:(?:start|try|do|run|search|look)(?:\s+(?:it|that|this))?(?:\s+over)?\s+again|retry|restart(?:\s+it)?|redo(?:\s+it)?)\b", re.I)
YES = re.compile(r"^(?:yes|yeah|yep|yea|ya|sure|ok|okay|okey|please|pls|go ahead|do it|do that|start it|start)\b[\w\s,'!.]{0,30}$", re.I)
OFFER = re.compile(r"(?:would you like|do you want|shall i|should i|want me to|just ask me to|just say)\b", re.I)

# the chat's offer in Sinhala or Tamil ("... research කරන්නද?", "... research பண்ணட்டுமா?")
OFFER_LOCAL = re.compile(r"\bresearch\b[^.!?\n]{0,80}(?:න්නද|ඕනද|කියන්න|ட்டுமா|வேணுமா|வேண்டுமா|சொல்லுங்க)", re.I)


def asks_for_research(question: str, last_answer: str = "", state: str = "", english: str = "") -> bool:
    """True when the message itself asks for the web research ("search the web for this", "start again" after a run
    that stopped) or says yes to the chat's offer of it: it starts at once, without asking the student again.
    `english`: the English rewrite of a message in Sinhala or Tamil."""

    text = " ".join(str(question or "").split())
    about = re.search(r"\bresearch", last_answer or "", re.I) is not None
    if (YES.match(text) or language.says_yes(text)) and about and (
            OFFER.search(last_answer) or OFFER_LOCAL.search(last_answer)):
        return True
    if english and english != question and asks_for_research(english, last_answer, state):
        return True
    if AGAIN.match(text) and (about or state in ("stopped", "failed")):
        return True
    return ASKS.search(text) is not None and not NOT_ASKING.search(text)


def cited_ids(text: str, known: set[str]) -> list[str]:
    """Source ids cited inline ([S1], [R], [S1, H2] ...), in order of first use, limited to `known`."""

    found: list[str] = []
    for group in re.findall(r"\[([^\[\]]{1,40})\]", text or ""):
        for token in re.split(r"[,;\s]+", group):
            if token in known and token not in found:
                found.append(token)
    return found


class CourseChat:
    def __init__(self, handbook: HandbookCourseIndex | None = None, model: str | None = None,
                 use_search: bool = True, outlooks: CareerOutlookStore | None = None,
                 websites: UniversityPages | None = None, memory: ChatMemory | None = None,
                 guard: ScopeGuard | None = None) -> None:
        self.handbook = handbook or HandbookCourseIndex()
        self.system_prompt = SYSTEM_PROMPT
        self.memory = memory
        self.guard = guard                              # None: no scope check (the prompt's rules only)
        self._pool: ThreadPoolExecutor | None = None
        self._pool_lock = threading.Lock()
        self._search_lock = threading.Lock()            # several chats may open the handbook search at once
        self.outlooks = outlooks or CareerOutlookStore()
        self.websites = websites
        self.model = model or settings.model("chat")
        self.use_search = use_search
        self._retriever = None
        self._rewriter: ChatMemory | None = None
        self._driver = None
        self._search_error: str | None = None
        self._search_failed_at = 0.0
        self.offerings: list[dict[str, Any]] = []       # every course at every university (compare.offerings_from_graph)
        self.saved_rows: Callable[[str], list[dict[str, Any]]] | None = None   # the student's own results, by user id
        self.stream_model: Any = None                   # tests: a fake LangChain chat model for streaming

    def use_handbook(self, handbook: HandbookCourseIndex, year: str) -> None:
        """Answer from this handbook from now on (a new book went live while the server runs)."""

        self.handbook = handbook
        self.system_prompt = SYSTEM_PROMPT.replace(f"UGC {HANDBOOK_YEAR} handbook", f"UGC {year} handbook")

    def rewriter(self) -> ChatMemory:
        """Rewrites a Sinhala or Tamil question into English for the search. The chat's memory when there is one,
        else a memory object that never opens a database (only its rewrite call is used)."""

        if self.memory is not None:
            return self.memory
        if self._rewriter is None:
            self._rewriter = ChatMemory(background=False)
        return self._rewriter

    # --- handbook search (optional) ------------------------------------------------
    def retriever(self):
        """The hybrid retriever, or None (with a reason) when Neo4j isn't available.

        Without the llm.embedding_provider key the retriever still runs on BM25 alone."""

        if not self.use_search:
            self._search_error = "handbook search disabled"
            return None
        if self._retriever is not None:
            return self._retriever
        with self._search_lock:                         # one opens it; the others then use the same one
            return self._open_retriever()

    def _open_retriever(self):
        if self._retriever is not None:
            return self._retriever
        if time.time() - self._search_failed_at < SEARCH_RETRY_SECONDS:
            return None
        try:
            from campusyamu.handbook_search.embeddings import make_embedder
            from campusyamu.handbook_search.retriever import CrossEncoderReranker, HybridRetriever
            from campusyamu.handbook_search.store import HandbookStore, connect

            driver = connect()
            driver.verify_connectivity()
            try:
                reranker = CrossEncoderReranker()
            except Exception:                                   # optional extra not installed
                reranker = None
            try:
                embedder = make_embedder(query=True)
            except (RuntimeError, ValueError) as exc:           # no key / no embedding provider: keywords only
                log.warning("handbook search without vectors: %s", exc)
                embedder = None
            self._driver = driver
            store = HandbookStore(driver, os.getenv("NEO4J_DATABASE"),
                                  provider=getattr(embedder, "provider", None) or "openai", read_only=True)
            self._retriever = HybridRetriever(store, embedder, reranker)
            self._search_error = None
            return self._retriever
        except BaseException as exc:                            # connect() raises SystemExit on missing config
            if isinstance(exc, KeyboardInterrupt):
                raise
            self._search_failed_at = time.time()
            self._search_error = f"handbook search unavailable ({str(exc)[:120] or type(exc).__name__})"
            return None

    def _threads(self) -> ThreadPoolExecutor:
        """Threads for the scope check and the rewrite + search (two per question being answered)."""

        with self._pool_lock:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(CHAT_THREADS, thread_name_prefix="campusyamu-chat")
            return self._pool

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
        if self.memory is not None:
            self.memory.close()
        if self._pool is not None:
            self._pool.shutdown(wait=False)

    def _career_source(self, course: dict[str, Any], limit: int) -> list[dict[str, Any]]:
        """C: the saved career research of a course, [] when there is none."""

        outlook = self.outlooks.get(str(course.get("course_name") or ""))
        if not outlook:
            return []
        analysis = {k: outlook["analysis"].get(k) for k in CAREER_FIELDS if outlook["analysis"].get(k)}
        text = json.dumps(analysis, ensure_ascii=False, default=str)
        if len(text) > limit:
            text = text[:limit] + "…"
        evidence = "\n".join(f"{e.get('evidence_id')}: {e.get('title')} — {e.get('url')}"
                             + (" (trusted)" if e.get("trusted") else "")
                             for e in outlook.get("evidence_index", []))
        return [{"id": "C", "kind": "career_outlook",
                 "title": f"Career research: {outlook['course']} ({outlook.get('region', 'Sri Lanka')})",
                 "citation": f"web research, {str(outlook.get('generated_at', ''))[:10]}",
                 "text": f"{text}\n\nEvidence:\n{evidence}",
                 "links": [{"id": e.get("evidence_id"), "title": e.get("title"), "url": e.get("url")}
                           for e in outlook.get("evidence_index", []) if e.get("url")]}]

    def others(self, question: str, asked: str, course: dict[str, Any], history: list[dict[str, str]],
               user_id: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The other courses this question is about and their sources (X1S, X1R, X1W, X1D, X1C; X2...): their handbook
        section, the student's own numbers and the web research already saved. Nothing is researched here.
        `asked`: the English rewrite. ([], []) for a question about the chat's own course."""

        earlier = [str(t.get("content") or "") for t in reversed(history[-4:])]
        picked = compare.find_others([question, asked], earlier, course, self.offerings)
        if not picked:
            return [], []
        rows: list[dict[str, Any]] = []
        if user_id and self.saved_rows is not None:         # read only for a comparison
            try:
                rows = self.saved_rows(user_id)
            except Exception as exc:
                log.warning("the student's results were not read for a comparison: %s", exc)
        if rows:                                            # their own results decide which university is meant
            picked = compare.find_others([question, asked], earlier, course, [*rows, *self.offerings])
        mine = {str(r.get("uni_code")) for r in rows}
        about, sources = [], []
        for n, other in enumerate(picked, 1):
            name, university = str(other.get("course_name") or ""), str(other.get("university") or "")
            code, same = str(other.get("course_code") or ""), other.get("course_code") == course.get("course_code")
            blocks, index = self.handbook.blocks_for(code), other.get("details_block")
            if index is None:
                index = self.handbook.block_for_offering(code, university)
            chosen = [blocks[index]] if isinstance(index, int) and 0 <= index < len(blocks) else blocks[:2]
            own: list[dict[str, Any]] = []
            if chosen:
                own.append({"id": "S", "kind": "course_section", "title": chosen[0].title, "citation": chosen[0].citation,
                            "text": "\n\n".join(b.text for b in chosen)[:MAX_OTHER_CHARS]})
            facts = {k: other[k] for k in REPORT_FIELDS if other.get(k) not in (None, "", [])}
            if rows and str(other.get("uni_code")) not in mine:
                facts["note"] = ("Not in the student's results, which list only the courses their subjects and grades allow. "
                                 "No cut-off comparison is available; compare the handbook's requirements with their subjects.")
            own.append({"id": "R", "kind": "student_report", "title": f"Your results for {name}",
                        "citation": "Your PodiGuide report", "text": json.dumps(facts, ensure_ascii=False, default=str)})
            web: list[dict[str, Any]] = []
            if self.websites is not None and self.websites.enabled:
                web += website_sources(self.websites.store.get(str(other.get("uni_code") or "")), other)
            if not same:                                    # career research is per course: this chat already has it
                web += self._career_source(other, MAX_OTHER_CHARS)
            label = f"{name}, {university}" if same else name
            sources += [{**s, "id": f"X{n}{s['id']}", "citation": f"{label}: {s['citation']}",
                         "text": s["text"][:MAX_OTHER_CHARS]} for s in own + web]
            about.append({"prefix": f"X{n}", "course": f"{name} ({other.get('uni_code')}) — {university}",
                          "web_research": [f"X{n}{s['id']}" for s in web] or "none"})
        return about, sources

    # --- one question ------------------------------------------------------------------
    def sources(self, course: dict[str, Any], question: str) -> tuple[list[dict[str, Any]], list[str]]:
        """The numbered sources; `question` is only used for the handbook search (H)."""

        notes: list[str] = []
        code = str(course.get("course_code") or "")
        blocks = self.handbook.blocks_for(code)
        index = course.get("details_block")
        chosen = [blocks[index]] if isinstance(index, int) and 0 <= index < len(blocks) else blocks
        sources: list[dict[str, Any]] = []
        own_passages: set[str] = set()
        for i, block in enumerate(chosen, 1):
            own_passages |= set(block.passage_ids)
            text = block.text if len(block.text) <= MAX_SECTION_CHARS else block.text[:MAX_SECTION_CHARS] + "…"
            sources.append({"id": f"S{i}", "kind": "course_section", "title": block.title,
                            "citation": block.citation, "text": text})
        if not chosen:
            notes.append("no handbook section found for this course")
        facts = {k: course[k] for k in REPORT_FIELDS if course.get(k) not in (None, "", [])}
        sources.append({"id": "R", "kind": "student_report", "title": "Your results for this course",
                        "citation": "Your PodiGuide report", "text": json.dumps(facts, ensure_ascii=False, default=str)})
        sources += self._career_source(course, MAX_CAREER_CHARS)
        if self.websites is not None and self.websites.enabled:      # chat.website.enabled in settings.yaml
            sources += website_sources(self.websites.store.get(str(course.get("uni_code") or "")), course)
        retriever = self.retriever()
        if retriever is None:
            notes.append(self._search_error or "handbook search unavailable")
        else:
            try:
                hits = retriever.search(f"{course.get('course_name', '')}: {question}", k=SEARCH_HITS + len(own_passages))
            except Exception as exc:
                hits = []
                notes.append(f"handbook search failed ({str(exc)[:120]})")
            if getattr(retriever, "vector_error", None):
                notes.append(f"handbook search by keywords only: {retriever.vector_error}")
            extra =[h for h in hits if h.passage_id not in own_passages][:SEARCH_HITS]
            for i, hit in enumerate(extra, 1):
                sources.append({"id": f"H{i}", "kind": "handbook_search", "title": hit.title,
                                "citation": hit.citation, "text": hit.text[:3000]})
        return sources, notes

    def request_payload(self, question: str, course: dict[str, Any], student: dict[str, Any],
                        history: list[dict[str, str]], sources: list[dict[str, Any]],
                        memory: dict[str, Any] | None = None, trim_history: bool = True,
                        research: dict[str, Any] | None = None, lang: str = "en",
                        compared: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """trim_history=False: the turns come from memory, already cut to its token budget.
        `lang` si | ta adds how to talk in Sinhala / Tamil (config/chat_language.yaml); English adds nothing.
        `compared`: the other courses the question is about (others())."""

        turns = []
        for turn in history[-MAX_HISTORY_TURNS:] if trim_history else history:
            if turn.get("role") in ("user", "assistant") and str(turn.get("content", "")).strip():
                content = str(turn["content"])
                turns.append({"role": turn["role"], "content": content[:MAX_HISTORY_CHARS] if trim_history else content})
        context = {
            "course": f"{course.get('course_name')} ({course.get('uni_code')}) — {course.get('university')}",
            "student": {k: _trim(v) for k, v in student.items()},
            "sources": [{k: s[k] for k in ("id", "title", "citation", "text")} for s in sources],
        }
        have = [s["id"] for s in sources if s["id"] in ("W", "D", "C")]
        context["web_research"] = {**(research or {"state": "not_started"}), "results_in_sources": have or "none"}
        if compared:
            context["compared_courses"] = compared
        if memory:
            context["memory"] = memory
        schema = {
            "type": "object", "additionalProperties": False,
            "required": ["answer", "sources_used", "status", "start_career_research"],
            "properties": {
                "start_career_research": {"type": "boolean"},
                "answer": {"type": "string"},
                "sources_used": {"type": "array", "items": {"type": "string", "enum": [s["id"] for s in sources]}},
                "status": {"type": "string", "enum": list(STATUSES)},
            },
        }
        style = [{"role": "system", "content": language.style(lang)}] if lang in language.NAMES else []
        if compared:
            style.insert(0, {"role": "system", "content": COMPARE_NOTE})
        return {
            "model": self.model, "store": False, "max_output_tokens": 2500 if style else 1500,   # Sinhala and Tamil letters cost more
            "input": [{"role": "system", "content": self.system_prompt},
                      {"role": "system", "content": "Context:\n" + json.dumps(context, ensure_ascii=False, default=str)},
                      *style, *turns, {"role": "user", "content": question}],
            "text": {"format": {"type": "json_schema", "name": "course_answer", "strict": True, "schema": schema}},
        }

    def _refusal(self, question: str, course: dict[str, Any], verdict: Verdict, notes: list[str],
                 search_question: str, lang: str = "en") -> dict[str, Any]:
        """The fixed reply for a message outside the chat's domain: no answer call, nothing saved."""

        log.info("chat refused: %s by %s (p_in_scope=%s) %s: %.120s", verdict.verdict, verdict.method,
                 verdict.p_in_scope, course.get("uni_code"), question)
        return {"answer": guard_prompts.refusal(course, lang), "status": "out_of_scope", "sources": [],
                "career_research": False, "website_research": False, "start_career_research": False,
                "notes": notes, "model": self.model, "search_question": search_question}

    def _call(self, payload: dict[str, Any]) -> dict[str, Any]:
        with llm.thinking(settings.get("chat.thinking")):          # the answer's own thinking level (Gemini)
            return llm.call_structured(payload, llm.require_key(), 90, "CampusYamu-CourseChat/0.1")

    def _stream(self, payload: dict[str, Any], sources: list[dict[str, Any]],
                on_token: Callable[[str], None]) -> dict[str, Any]:
        """The answer call, streamed: same messages, plain-text format; returns the same fields as _call."""

        messages = [*payload["input"], {"role": "system", "content": COURSE_CHAT_STREAM_FORMAT}]
        splitter = MetaSplitter()

        def emit(piece: str) -> None:
            visible = splitter.feed(piece)
            if visible:
                on_token(visible)

        with llm.thinking(settings.get("chat.thinking")):          # the answer's own thinking level (Gemini)
            chat_stream.stream_text(messages, emit, max_tokens=int(payload.get("max_output_tokens") or 1500),
                                    model=self.stream_model)
        if tail := splitter.finish():
            on_token(tail)
        meta = parse_meta(splitter.meta)
        return {"answer": splitter.answer,
                "sources_used": cited_ids(splitter.answer, {s["id"] for s in sources}),
                "status": meta.get("status") if meta.get("status") in STATUSES else "answered",
                "start_career_research": meta.get("start_career_research") is True}

    def ask(self, question: str, course: dict[str, Any], student: dict[str, Any] | None = None,
            history: list[dict[str, str]] | None = None, user_id: str | None = None,
            on_token: Callable[[str], None] | None = None, recall_future: Future | None = None,
            research: dict[str, Any] | None = None) -> dict[str, Any]:
        """Answer one question. With a user_id (and memory configured) the earlier turns come from memory
        and `history` is ignored; the turn is saved afterwards (in the background). With `on_token`, the answer is
        streamed: on_token(piece) as it is written (a refusal arrives whole, in the result, with no pieces).
        `research`: where the web research for this course stands (CareerResearchJobs.for_chat).
        `recall_future`: the memory.recall() the caller already started (so it ran while the limits were checked)."""

        question = " ".join(str(question or "").split())[:MAX_QUESTION]
        if not question:
            raise ValueError("empty question")
        if self.guard is not None and self.guard.pattern(question):         # obvious manipulation: no calls
            return self._refusal(question, course, Verdict("manipulation", "pattern", 0.0), [], question,
                                 language.language(question))
        recall, search_question, notes = None, question, []
        uni_code = str(course.get("uni_code") or "")
        if user_id and self.memory is not None and uni_code:
            try:
                recall = recall_future.result() if recall_future is not None else self.memory.recall(user_id, uni_code)
                history = recall.turns
            except Exception as exc:                    # answer without memory rather than fail
                recall = None
                notes.append(f"chat memory unavailable ({str(exc)[:120]})")

        lang = language.reply_language(question, [str(t.get("content") or "") for t in history or []
                                                  if t.get("role") == "user"])

        def find() -> tuple[str, list[dict[str, Any]], list[str]]:
            """The rewrite (when needed) and the sources it searches with."""
            asked = question
            if recall is not None:
                asked = self.memory.standalone_question(question, recall, course)
            elif not_english(question):                   # the handbook search is English: search in English
                asked = self.rewriter().standalone_question(question, Recall(), course)
            return (asked, *self.sources(course, asked))

        verdict = None
        if self.guard is not None and self.guard.active:
            # the scope check and the rewrite + search run side by side; a refusal goes out as soon as the check
            # has decided, without waiting for the rewrite (which finishes unused)
            pool = self._threads()
            scope = pool.submit(tracing.bind(self.guard.check), question, course, list(history or []))
            found = pool.submit(tracing.bind(find))
            done, _ = wait([scope, found], return_when=FIRST_COMPLETED)
            if found not in done and (verdict := scope.result()).blocked:
                return self._refusal(question, course, verdict, [], question, lang)
            search_question, sources, source_notes = found.result()
            verdict = scope.result()
            if verdict.blocked:
                return self._refusal(question, course, verdict, [], search_question, lang)
        else:
            search_question, sources, source_notes = find()
        notes += source_notes
        about, other_sources = [], []
        if self.offerings:
            about, other_sources = self.others(question, search_question, course, list(history or []), user_id)
        # research runs only when the student asks, and only while something is still missing
        kinds = {s["kind"] for s in sources}
        possible = (research or {}).get("state") not in ("running", "busy") and not (
            "career_outlook" in kinds
            and ("university_website" in kinds or not (self.websites is not None and self.websites.enabled)))
        last = next((str(t.get("content") or "") for t in reversed(history or []) if t.get("role") == "assistant"), "")
        asked_for_it = possible and asks_for_research(question, last, str((research or {}).get("state") or ""),
                                                      search_question if lang != "en" else "")
        if asked_for_it:
            research = {**(research or {"state": "not_started"}), "requested_now": True}
        own_sources, sources = sources, sources + other_sources
        payload = self.request_payload(question, course, student or {}, history or [], sources,
                                       memory=recall.context() if recall else None, trim_history=recall is None,
                                       research=research, lang=lang, compared=about)
        raw = self._stream(payload, sources, on_token) if on_token else self._call(payload)
        known = {s["id"] for s in sources}
        used = [s for s in raw.get("sources_used", []) if s in known]
        start = bool(raw.get("start_career_research")) or asked_for_it
        if not start and says_research_started(str(raw.get("answer", ""))):
            log.warning("the chat said the research started without the flag (%s): starting it", course.get("uni_code"))
            start = True
        result = {
            "answer": str(raw.get("answer", "")).strip() or "Sorry, I could not answer that.",
            "status": raw.get("status") if raw.get("status") in STATUSES else "answered",
            "sources": [{k: s[k] for k in ("id", "kind", "title", "citation", "links") if k in s}
                        for s in sources if s["id"] in used],
            "career_research": any(s["kind"] == "career_outlook" for s in own_sources),
            "website_research": any(s["kind"] == "university_website" for s in own_sources),
            "start_career_research": start and possible and raw.get("status") != "out_of_scope",
            "notes": notes, "model": self.model,
            "search_question": search_question,
        }
        if result["status"] == "out_of_scope":            # the prompt's own scope rule refused it
            log.info("chat refused by the model (%s): %.120s", course.get("uni_code"), question)
        elif recall is not None:
            try:
                save = getattr(self.memory, "save_turn_soon", self.memory.save_turn)     # off the student's clock
                save(user_id, course, question, result["answer"], result["sources"])
            except Exception as exc:
                notes.append(f"this turn was not saved to memory ({str(exc)[:120]})")
        return result

    def research_answer(self, course: dict[str, Any], student: dict[str, Any] | None, asked: list[str],
                        user_id: str) -> dict[str, Any] | None:
        """The answer the chat adds by itself when the web research the student asked for has finished: to what they
        asked (`asked`: their last messages, oldest first, the last one started the research), from the new sources.
        Saved in their chat; None when there is no chat any more (deleted meanwhile) or nothing to say."""

        uni_code = str(course.get("uni_code") or "")
        if self.memory is None or self.memory.recall(user_id, uni_code).conversation is None:
            return None
        recall = self.memory.recall(user_id, uni_code)
        lang = language.reply_language(asked[-1], asked[:-1]) if asked else "en"
        search = " ".join(asked)[-MAX_QUESTION:]
        if lang != "en":                                # the handbook search is English
            search = self.memory.standalone_question(search, recall, course)
        sources, _ = self.sources(course, search)
        about, other_sources = [], []
        if self.offerings and asked:                    # "compare the modules" that led to the research
            about, other_sources = self.others(" ".join(asked), search, course, recall.turns, user_id)
        sources += other_sources
        lines = "\n".join(f"- {a[:MAX_QUESTION]}" for a in asked)
        payload = self.request_payload(RESEARCH_DONE + lines, course, student or {}, [], sources,
                                       memory=recall.context(), research={"state": "finished"}, lang=lang,
                                       compared=about)
        raw = self._call(payload)
        answer = str(raw.get("answer") or "").strip()
        if not answer or raw.get("status") == "out_of_scope":
            return None
        used = set(raw.get("sources_used") or [])
        cited = [{k: s[k] for k in ("id", "kind", "title", "citation", "links") if k in s}
                 for s in sources if s["id"] in used]
        return {"answer": answer, "sources": cited} if self.memory.save_answer(user_id, uni_code, answer, cited) else None
