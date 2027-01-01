"""The CampusYamu backend logic behind the API (campusyamu.api.app).

Course finder + LangGraph pipeline, course chat and career-outlook jobs, wrapped in
one object. The course finder holds SQLite connections, so searches (run) and anything else that uses it must stay on
one thread (the API's search lane). The account pages, the chat and career research use only the shared database,
files and the AI, so the API runs them on their own threads side by side (api/app.py, the lanes).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable

from campusyamu.agents.course_finder.finder import AL_GRADES, OL_GRADES, CourseFinder
from campusyamu.agents.preference import engine_available, preference_engine
from campusyamu.agents.course_details import HandbookCourseIndex
from campusyamu.core import chat_stream, edition, llm, settings, tracing
from campusyamu.knowledge_graph.al_clause_parsers import canonical_subject
from campusyamu.knowledge_graph.handbook_prose import OWNER_INTERPRETATIONS
from campusyamu.memory import ChatMemory
from campusyamu.memory.store import report_codes
from campusyamu.agents.zscore import ZScoreAgent
from campusyamu.pipeline.cutoff_history import add_cutoff_history
from campusyamu.pipeline.graph import build_pipeline, run_pipeline

from campusyamu.web.career_outlook import CareerOutlookStore, CareerResearchJobs, missing_keys
from campusyamu.web.compare import offerings_from_graph
from campusyamu.web.course_chat import CourseChat
from campusyamu.web.guardrail import ScopeGuard
from campusyamu.web.university_pages import UniversityPages

from . import account_sharing
from .limits import DailyLimits
from .site import SiteState

log = logging.getLogger(__name__)

BOOK_CHANGING = "We're adding the new handbook right now. Please try again in a few minutes."

OL_FORM_SUBJECTS = ["Science", "English", "Mathematics"]
# Form help only (defaults when the stream changes, and a soft warning when the
# subjects don't fit the stream). Eligibility never uses these: it is decided by
# the subjects themselves. Biological / Physical Science use the owner's
# stream_subjects lists (owner_interpretations.json); the rest are common practice.
STREAM_FORM_HINTS = {
    "Commerce": {"defaults": ["Accounting", "Business Studies", "Economics"],
                 "required_any": ["Accounting", "Business Studies", "Economics"]},
    "Engineering Technology": {"defaults": ["Engineering Technology", "Science for Technology",
                                            "Information & Communication Technology"],
                               "required_all": ["Engineering Technology", "Science for Technology"]},
    "Biosystems Technology": {"defaults": ["Biosystems Technology", "Science for Technology", "Agricultural Science"],
                              "required_all": ["Biosystems Technology", "Science for Technology"]},
    "Arts": {"defaults": []},
    "Information Communication Technology": {"defaults": []},
}
OWNER_STREAM_DEFAULTS = {"Biological Science": ["Biology", "Chemistry", "Physics"],
                         "Physical Science": ["Combined Mathematics", "Physics", "Chemistry"]}


def course_from_report(report: dict[str, Any], uni_code: str) -> dict[str, Any] | None:
    """The chat's course row for one offering, from a saved report: its band row plus its place in the
    distance ranking (the same fields the web page adds)."""

    row = next((r for band in (report.get("bands") or {}).values() for r in band if r.get("uni_code") == uni_code), None)
    if row is None:
        return None
    order3 = (report.get("rankings") or {}).get("distance") or {}
    pick = next((x for x in order3.get("suggestions") or [] if x.get("uni_code") == uni_code), {})
    note = (((order3.get("feedback") or {}).get("course_notes") or {}).get(uni_code) or {}).get("note")
    return {**row, "order3_position": pick.get("position"), "parts": pick.get("parts"), "order3_note": note}


MAX_LIST = 125                       # handbook: a candidate can mark up to 125 Uni-Codes, none twice


report_uni_codes = report_codes      # every UNI code in a saved report (memory.store, shared with the database query)
SETTLE_SECONDS = 15                  # longest a page waits for the student's own search to finish saving


def student_from_report(report: dict[str, Any]) -> dict[str, Any]:
    """The chat's student facts from a saved report."""

    profile, origin = report.get("profile") or {}, report.get("origin") or {}
    return {"stream": profile.get("stream"), "al_results": profile.get("al_results"),
            "z_score": profile.get("z_score"), "admission_district": profile.get("admission_district"),
            "home": f"{origin.get('town') or origin.get('ds_division')} ({origin.get('district')})",
            "interests": (report.get("preferences") or {}).get("text", "")}


def home_from_form(form: dict[str, Any]) -> str:
    """The home town for the travel lookup, as 'Town (District)' when the district is known.

    Forms saved before towns replaced DS divisions only have ``ds_division``; the
    travel lookup maps a DS division name to its main town.
    """

    name = (form.get("home_town") or "").strip() or (form.get("ds_division") or "").strip()
    district = (form.get("home_district") or "").strip()
    return f"{name} ({district})" if name and district else name


_PENDING_LOCK = threading.Lock()


class PendingSaves:
    """Saves that run after the student already has the answer (a search save is a database round trip of ~250 KB).
    Readers of a student's saved search call wait() first, so they never see the search before. One student's saves
    run one after another, in order; no thread is held waiting for another, so one slow student never holds up
    the others' saves."""

    def __init__(self, threads: int = 2) -> None:
        self._pool = ThreadPoolExecutor(threads, thread_name_prefix="campusyamu-save")
        self._queues: dict[str, deque] = {}                     # student -> saves not started yet
        self._idle: dict[str, threading.Event] = {}             # student -> set when all their saves are done
        self._lock = threading.Lock()

    def submit(self, key: str, fn: Callable[..., Any], *args: Any) -> None:
        with self._lock:
            queue = self._queues.get(key)
            if queue is not None:                               # this student's saves are running: join the line
                queue.append((fn, args))
                return
            self._queues[key] = deque([(fn, args)])
            self._idle[key] = threading.Event()
        self._pool.submit(self._drain, key)

    def wait(self, key: str) -> None:
        with self._lock:
            idle = self._idle.get(key)
        if idle is not None:
            idle.wait(SETTLE_SECONDS)

    def close(self) -> None:
        self._pool.shutdown(wait=True)

    def _drain(self, key: str) -> None:
        while True:
            with self._lock:
                queue = self._queues[key]
                if not queue:                                   # all done: readers may go on
                    del self._queues[key]
                    self._idle.pop(key).set()
                    return
                fn, args = queue.popleft()
            try:
                fn(*args)
            except Exception as exc:                            # the next save still runs
                log.warning("a save after the answer failed: %s", exc)


class AdvisorService:
    """Everything the API serves; methods return (status, body) or plain dicts. The API calls it from three lanes
    (see app.Service): searches on one thread (the course finder's SQLite connections belong to it), chats and
    account pages on their own threads."""

    def __init__(self) -> None:
        self._book = edition.fingerprint()                    # before reading the files: a later change is noticed
        self.book_year = edition.academic_year()
        self.finder = CourseFinder()
        self._book_ok = self._book_matches()
        self.outlooks = CareerOutlookStore()
        self.websites = UniversityPages()                 # chat.website.enabled decides if the chat uses it
        self.career_jobs = CareerResearchJobs(self.outlooks, websites=self.websites)
        self.memory = ChatMemory()                         # opens its store on first use
        self.chat = CourseChat(outlooks=self.outlooks, websites=self.websites, memory=self.memory,
                               guard=ScopeGuard())        # scope check: Gemini Decision (GEMINI_API_KEY)
        self.chat.offerings = offerings_from_graph(self.finder.graph)      # to compare courses in the chat
        self.chat.saved_rows = self._saved_rows
        self.limits = DailyLimits(lambda: self.memory.store,   # each student's plan kept 30 s: fewer database trips
                                  plan_cache_seconds=float(settings.get("limits.plan_cache_seconds", 30)))
        self.site = SiteState(lambda: self.memory.store)      # admin panel switches: maintenance, paused features
        self._saves = PendingSaves()                          # searches are saved after the student has them
        self._pipelines: dict[tuple[bool, int], Any] = {}
        self._io = ThreadPoolExecutor(2, thread_name_prefix="campusyamu-io")   # reads that run side by side
        self.warm: dict[str, float | None] = {}               # what warm_up() opened (seconds), None = failed
        self.options = self._options()
        self.course_names = {a["name"] for _, a in self.finder.graph.nodes(data=True) if a["type"] == "Course"}

    # --- the handbook in use ------------------------------------------------------------------
    def _book_matches(self) -> bool:
        wrong = self.finder.mismatched()
        if wrong:
            log.warning("the course list and the travel data are from different handbooks (%d courses, e.g. %s): "
                        "searches wait until they match", len(wrong), ", ".join(wrong[:3]))
        return not wrong

    def _current_book(self) -> bool:
        """Use the handbook whose files are in place now, without a restart: when they were replaced (a new book, a
        switch in the admin panel), load them again. False while they are half replaced; the next search tries again.
        On the search lane only (the course finder belongs to that thread)."""

        now = edition.fingerprint()
        if now == self._book:
            return self._book_ok
        try:
            year, finder, handbook = edition.academic_year(), CourseFinder(), HandbookCourseIndex()
        except Exception as exc:                                # a file being written
            log.warning("the new handbook can't be read yet: %s", exc)
            return False
        old, self.finder = self.finder, finder
        self._pipelines = {}                                    # built again from the new files when needed
        old.close()
        self._book_ok = self._book_matches()
        if not self._book_ok or edition.fingerprint() != now:   # still changing: not kept as the book in use
            self._book = None
            return False
        self.options = self._options()
        self.course_names = {a["name"] for _, a in finder.graph.nodes(data=True) if a["type"] == "Course"}
        self.chat.use_handbook(handbook, year)
        self.chat.offerings = offerings_from_graph(finder.graph)
        self.book_year, self._book = year, now
        log.info("the %s handbook is in use now", year)
        return True

    @staticmethod
    def handbook_year() -> str:
        """The live handbook's academic year, e.g. "2025/2026". Saved results from another year are out of date."""

        return edition.academic_year()

    def _out_of_date(self, report: dict[str, Any]) -> bool:
        return report.get("handbook_year") != self.handbook_year()   # none: saved before the year was kept

    def _owed_a_search(self, user_id: str | None) -> bool:
        """True when the student's saved results are from an older handbook: the search that replaces them is not
        counted, as the book changed, not the student. It saves new results, so this holds once per book."""

        if not user_id:
            return False
        try:
            self._settled(user_id)
            saved = self.memory.store.results(user_id)
            return bool(saved) and self._out_of_date(saved["report"])
        except Exception as exc:                                # the usual limit applies
            log.warning("could not read the saved results: %s", exc)
            return False

    def pipeline(self, use_llm: bool, suggestions: int = 20):
        key = (use_llm, suggestions)
        if key not in self._pipelines:
            self._pipelines[key] = build_pipeline(self.finder, use_llm=use_llm, suggestions=suggestions)
        return self._pipelines[key]

    def _options(self) -> dict[str, Any]:
        graph = self.finder.graph
        streams = [a["name"] for _, a in graph.nodes(data=True) if a["type"] == "Stream"]
        subjects = sorted({s for _, a in graph.nodes(data=True) if a["type"] == "Subject"
                           and (s := canonical_subject(a["name"]))})
        towns_by_district: dict[str, list[str]] = {}
        for origin in self.finder.travel.towns():
            towns_by_district.setdefault(origin.district, []).append(origin.town)
        return {
            "streams": streams,
            "stream_hints": self._stream_hints(streams),
            "al_subjects": subjects,
            "al_grades": list(AL_GRADES),
            "ol_subjects": OL_FORM_SUBJECTS,
            "ol_grades": list(OL_GRADES),
            "districts": sorted(towns_by_district),
            "towns": {d: sorted(v) for d, v in sorted(towns_by_district.items())},
            "llm_available": llm.available(),                         # llm.provider key: chat, feedback
            "llm_provider": llm.provider(),                           # openai | gemini | openrouter | groq
            "preference_engine": preference_engine(),                # AI that reads the interests
            "preference_ai_available": engine_available(),
        }

    @staticmethod
    def _stream_hints(streams: list[str]) -> dict[str, Any]:
        try:
            owner = json.loads(Path(OWNER_INTERPRETATIONS).read_text(encoding="utf-8"))
            owner_lists = owner.get("stream_subjects", {}).get("streams", {})
        except (OSError, ValueError):
            owner_lists = {}
        hints = {}
        for stream in streams:
            if stream in owner_lists:
                hints[stream] = {"defaults": OWNER_STREAM_DEFAULTS.get(stream, owner_lists[stream][:3]),
                                 "allowed": owner_lists[stream], "source": "owner stream_subjects"}
            else:
                hints[stream] = {**STREAM_FORM_HINTS.get(stream, {"defaults": []}), "source": "form hint"}
        return hints

    def career(self, course: str) -> dict[str, Any]:
        outlook = self.outlooks.get(course) if course else None
        missing = missing_keys()
        return {
            "course": course,
            "available": not missing, "missing_keys": missing,
            "outlook": None if not outlook else {
                "generated_at": outlook.get("generated_at"), "status": outlook.get("status"),
                "sources": len(outlook.get("evidence_index", [])),
                "overall": (outlook.get("analysis") or {}).get("overall_outlook"),
            },
            "job": self.career_jobs.status(course) if course else None,
        }

    def start_career(self, body: dict[str, Any], user_id: str | None = None) -> tuple[int, dict[str, Any]]:
        course = str(body.get("course") or "").strip()
        if not course or course not in self.course_names:
            return 400, {"errors": ["Unknown course"]}
        if paused := self._paused("research"):
            return 503, {"errors": [paused]}
        if missing := missing_keys():
            return 400, {"errors": ["Career research needs " + ", ".join(missing) + " in .env"]}
        if over := self.limits.check(user_id, "research"):
            return 429, {"errors": [over]}
        started, message = self.career_jobs.start(course, user_id=user_id, on_done=self._count_research(user_id))
        return (202 if started else 409), {"message": message, **self.career(course)}

    def _count_research(self, user_id: str | None) -> Callable[[], Any]:
        """Counts one research run, called when it succeeds: a run that failed or was stopped is not counted."""

        return lambda: self.limits.record(user_id, "research")

    def _finish_research(self, user_id: str | None, course: dict[str, Any], student: dict[str, Any],
                         asked: list[str]) -> Callable[[], Any]:
        """Called when research started from the chat succeeds: counts it, then adds the answer to the student's chat
        (one model call of ours: not one of their daily questions). Without sign-in there is no chat to add it to."""

        def finish() -> None:
            try:
                self.limits.record(user_id, "research")
            except Exception as exc:
                log.warning("a finished research run was not counted: %s", exc)
            if user_id and getattr(self.chat, "memory", None) is not None and not self._paused("chat"):
                try:
                    self.chat.research_answer(course, student, asked, user_id)
                except Exception as exc:                # the results are saved: the next question uses them
                    log.warning("no answer written after the research: %s", str(exc)[:200])

        return finish

    def ask(self, body: dict[str, Any], user_id: str | None = None,
            on_token: Callable[[str], None] | None = None) -> tuple[int, dict[str, Any]]:
        """One chat question. With user_id (a signed-in student) the server's memory replaces `history`.
        Traced as one "chat" trace per question (Langfuse, when configured); session = student + course."""

        uni = str(body.get("uni_code") or (body.get("course") or {}).get("uni_code") or "")
        with tracing.observe("chat", user_id=user_id, session_id=f"{user_id}:{uni}" if user_id and uni else None,
                             input=body.get("question"), metadata={"uni_code": uni or None}) as trace:
            status, result = self._ask(body, user_id, on_token)
            trace.update(output=result.get("answer") if status == 200 else result,
                         metadata={"uni_code": uni or None, "http_status": status, "status": result.get("status")},
                         level="WARNING" if status >= 400 else None)
            return status, result

    def _ask(self, body: dict[str, Any], user_id: str | None,
             on_token: Callable[[str], None] | None = None) -> tuple[int, dict[str, Any]]:
        if not self.options["llm_available"]:
            return 400, {"errors": [f"The course chat needs {llm.key_name()} in .env"]}
        course = body.get("course") or {}
        student = body.get("student") or {}
        if not course.get("course_code") and body.get("uni_code") and user_id:
            self._settled(user_id)
            saved = self.memory.store.results(user_id)          # the course from the student's saved search
            course = course_from_report(saved["report"], str(body["uni_code"])) if saved else None
            if course is None:
                return 400, {"errors": [f"{body['uni_code']} is not in your saved results: search again first"]}
            student = student or student_from_report(saved["report"])
        if not course.get("course_code") or not str(body.get("question") or "").strip():
            return 400, {"errors": ["Give a course (or, signed in, its uni_code) and a question"]}
        recall = None
        uni_code = str(course.get("uni_code") or "")
        if user_id and uni_code and getattr(self.chat, "memory", None) is not None:   # the recall's queries run while the limits are checked
            recall = self._io.submit(tracing.bind(self.memory.recall), user_id, uni_code)
        if paused := self._paused("chat"):
            return 503, {"errors": [paused]}
        if over := self.limits.check(user_id, "chat"):
            return 429, {"errors": [over]}
        history = [t for t in body.get("history") or [] if isinstance(t, dict)]
        try:
            extra: dict[str, Any] = {"recall_future": recall} if recall is not None else {}
            research = self.career_jobs.for_chat(str(course.get("course_name") or ""), uni_code)
            if research["state"] != "not_started":
                extra["research"] = research
            result = self.chat.ask(body["question"], course, student, history, user_id=user_id, on_token=on_token,
                                   **extra)
        except (RuntimeError, ValueError) as exc:
            return 502, {"errors": [f"Could not answer: {exc}"]}
        name = str(course.get("course_name") or "")
        if result.pop("start_career_research", False) and name in self.course_names:
            # only when the student asked for it in the chat
            problem = None
            if missing := missing_keys():
                result["notes"].append("career research is not configured (" + ", ".join(missing) + ")")
                problem = "Web research is not available right now."
            elif paused := self._paused("research"):
                problem = paused
            elif over := self.limits.check(user_id, "research"):
                problem = over
            else:                                       # careers + the university website + specialisations
                turns = recall.result().turns if recall is not None and recall.exception() is None else []
                asked = [t["content"] for t in turns if t["role"] == "user"][-2:] + [str(body["question"]).strip()]
                offering = {k: course.get(k) for k in ("uni_code", "course_code", "course_name", "university")}
                started, message = self.career_jobs.start(name, offering, user_id=user_id,
                                                          on_done=self._finish_research(user_id, course, student, asked))
                problem = None if started else message
            if problem:                                 # the answer has just said that it started: put it right
                if not missing:
                    result["notes"].append(problem)
                result["answer"] += f"\n\nSorry, the research did not start: {problem}"
        result["career"] = self.career(name) if name else None
        result["usage"] = self.limits.record(user_id, "chat")
        return 200, result

    # --- the signed-in student's own data (GET/DELETE /v1/me...) ------------------------------
    def _paused(self, feature: str) -> str | None:
        site = getattr(self, "site", None)
        return site.paused(feature) if site is not None else None

    WARMUP_SECONDS = 15.0                         # the longest the app waits for the warm-up before it takes requests

    def warm_up(self) -> dict[str, Any]:
        """Open the connections the first question would otherwise open: the memory database, the handbook search
        (Neo4j, with each search query run once on stored data), the streaming model's library and client, the
        provider's HTTP connection (a free model-list request, which also checks the key) and Langfuse. No model
        or embedding call is made, so it costs nothing. Every part is best effort: one that fails (Neo4j down, no
        key) is logged and the app starts anyway, working as it did without a warm-up. Returns {part: seconds or
        None}, also kept in `warm` for /v1/health."""

        def timed(name: str, fn: Callable[[], Any]) -> tuple[str, float | None]:
            start = time.perf_counter()
            try:
                fn()
                return name, round(time.perf_counter() - start, 2)
            except Exception as exc:
                log.warning("warm-up: %s failed (%s)", name, str(exc)[:160])
                return name, None

        def search() -> None:
            retriever = self.chat.retriever()
            if retriever is None:
                raise RuntimeError(self.chat._search_error or "handbook search unavailable")
            warm = getattr(getattr(retriever, "store", None), "warm_up", None)
            if warm is not None:
                warm()

        def stream() -> None:
            if self.options["llm_available"]:
                with llm.thinking(settings.get("chat.thinking")):     # the same model the chat answer uses
                    chat_stream.shared_model("chat")

        def provider() -> None:
            if self.options["llm_available"]:
                names = [llm.provider()]
                try:
                    embedding = llm.embedding_provider()
                except ValueError:
                    embedding = None
                if embedding and embedding not in names and llm.available(embedding):
                    names.append(embedding)
                for name in names:
                    llm.warm_connection(name)

        def langfuse() -> None:
            tracing.client()

        parts = {"search": search, "stream_model": stream, "provider": provider, "tracing": langfuse}
        pool = ThreadPoolExecutor(len(parts), thread_name_prefix="campusyamu-warmup")
        futures = [pool.submit(timed, name, fn) for name, fn in parts.items()]
        results = dict([timed("database", lambda: self.memory.store.ping())])   # on this thread: SQLite is bound to it
        done, late = wait(futures, timeout=self.WARMUP_SECONDS)
        results.update(f.result() for f in done)
        results.update({name: None for name in parts if name not in results})
        pool.shutdown(wait=False)                  # a part still running carries on; the app does not wait for it
        self.warm = results
        log.info("warm-up: %s", ", ".join(f"{k} {'failed' if v is None else f'{v}s'}" for k, v in results.items()))
        return results

    def site_status(self) -> dict[str, Any]:
        site = getattr(self, "site", None)
        return site.public() if site is not None else {"maintenance": {"on": False, "message": None},
                                                       "signups_open": True, "languages": {"en": True, "si": True,
                                                                                           "ta": True},
                                                       "paused": {}, "announcements": []}

    def refresh_site(self) -> dict[str, Any] | None:
        site = getattr(self, "site", None)
        return site.refresh() if site is not None else None

    def announcements(self) -> list[dict[str, Any]]:
        site = getattr(self, "site", None)
        return site.recent() if site is not None else []

    def notifications(self, user_id: str, limit: int = 50) -> dict[str, Any]:
        try:
            items, unread = self.memory.store.notifications(user_id, limit)
        except Exception as exc:
            if getattr(exc, "sqlstate", None) != "42P01":          # Postgres: undefined table
                raise
            log.warning("notifications: run the 20261228000000_notifications.sql migration")
            items, unread = [], 0
        return {"notifications": [{k: v for k, v in n.items() if k not in ("user_id", "created_by")} for n in items],
                "unread_count": unread}

    def read_notifications(self, user_id: str, notification_id: str | None) -> tuple[int, dict[str, Any]]:
        """Mark one read, or all of them (no id)."""

        try:
            unread = self.memory.store.read_notifications(user_id, notification_id)
        except Exception as exc:
            if getattr(exc, "sqlstate", None) != "42P01":
                raise
            unread = None if notification_id else 0
        if unread is None:
            return 404, {"errors": ["No such notification"]}
        return 200, {"unread_count": unread}

    def me(self, user_id: str) -> dict[str, Any]:
        return {"user_id": user_id, "plan": self.limits.summary(user_id), "usage": self.limits.status(user_id)}

    def plans(self) -> list[dict[str, Any]]:
        """The plans on offer (active), cheapest first, for a pricing page: name, prices, limits."""

        from . import plans as catalog

        try:
            store = self.memory.store
            catalog.default_plan(store)                         # makes "free" the first time
            rows = [p for p in store.plans() if p["active"]]
        except Exception as exc:                                # e.g. the plans migration not run yet
            log.warning("plans not read: %s", exc)
            rows = [catalog.free_plan()]
        keep = ("id", "name", "description", "price_lkr", "price_usd", "billing_interval", "limits", "is_default")
        return [{k: p.get(k) for k in keep} for p in rows]

    def _saved_rows(self, user_id: str) -> list[dict[str, Any]]:
        """Every course in the student's saved results, for a comparison in the chat."""

        self._settled(user_id)
        saved = self.memory.store.results(user_id)
        return [row for band in (saved["report"].get("bands") or {}).values() for row in band] if saved else []

    def results(self, user_id: str) -> tuple[int, dict[str, Any]]:
        """The student's latest search: the form they sent and the report."""

        self._settled(user_id)
        saved = self.memory.store.results(user_id)
        if saved is None:
            return 404, {"errors": ["No saved results yet: run a search first"]}
        try:
            add_cutoff_history(saved["report"], ZScoreAgent())
        except Exception as exc:                                # the results still open, without the past years
            log.warning("past cut-offs not added to the saved results: %s", exc)
        return 200, {**saved, "handbook_year": self.handbook_year(), "out_of_date": self._out_of_date(saved["report"])}

    # --- the student's saved list of courses (GET/PUT/DELETE /v1/me/list) ---------------------
    def course_list(self, user_id: str) -> dict[str, Any]:
        """The saved list (empty, version 0, before the first save); `not_in_results`: codes the latest search no
        longer has, so the screen can say so."""

        self._settled(user_id)
        return self._list_body(self.memory.store.course_list(user_id), user_id)

    def _list_body(self, saved: dict[str, Any] | None, user_id: str,
                   known: set[str] | None | bool = False) -> dict[str, Any]:
        """`known`: the codes of the latest search when the caller already read them (None: no search yet);
        False: read them here (only if the list has codes)."""

        codes = list(saved["uni_codes"]) if saved else []
        missing: list[str] = []
        if codes:
            if known is False:
                known = self.memory.store.result_codes(user_id)
            if known is not None:
                missing = [c for c in codes if c not in known]
        return {"uni_codes": codes, "version": saved["version"] if saved else 0,
                "updated_at": saved["updated_at"] if saved else None, "not_in_results": missing}

    def save_course_list(self, user_id: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Replace the whole list. 400: a bad list; 409: saved elsewhere since `base_version` (the reply carries
        `current` to show). The same list again is not a change: it returns the saved one."""

        codes = [str(c).strip() for c in body.get("uni_codes") or []]
        base = int(body.get("base_version") or 0)
        problems = []
        if any(not c or len(c) > 20 for c in codes):
            problems.append("Each Uni-Code must be 1 to 20 characters")
        if len(codes) > MAX_LIST:
            problems.append(f"At most {MAX_LIST} Uni-Codes can be listed (the UGC application allows {MAX_LIST})")
        twice = sorted({c for c in codes if codes.count(c) > 1})
        if twice:
            problems.append("A Uni-Code can be in the list once only: " + ", ".join(twice))
        if problems:
            return 400, {"errors": problems}
        store = self.memory.store
        self._settled(user_id)
        saved = store.course_list(user_id)
        if saved is None and not codes:
            return 200, self._list_body(None, user_id)             # an empty list, nothing saved: stays version 0
        stale = base != (saved["version"] if saved else 0)
        if saved is not None and codes == list(saved["uni_codes"]):
            return 200, self._list_body(saved, user_id)            # nothing changed (e.g. an autosave sent twice)
        if stale:
            return 409, {"errors": ["Your list was saved from another tab or device: showing that one"],
                         "current": self._list_body(saved, user_id)}
        known = store.result_codes(user_id)                    # read once: checked here, reused in the reply
        if known is None and codes:
            return 400, {"errors": ["No saved results yet: run a search first"]}
        allowed = (known or set()) | set(saved["uni_codes"] if saved else [])
        unknown = [c for c in codes if c not in allowed]       # codes already in the list stay, even if a new search dropped them
        if unknown:
            return 400, {"errors": ["Not in your results: " + ", ".join(unknown[:10])
                                    + (f" and {len(unknown) - 10} more" if len(unknown) > 10 else "")]}
        new = store.save_course_list(user_id, codes, base)
        if new is None:                                          # someone saved between the check and the write
            return 409, {"errors": ["Your list was saved from another tab or device: showing that one"],
                         "current": self._list_body(store.course_list(user_id), user_id)}
        return 200, self._list_body(new, user_id, known)

    def delete_course_list(self, user_id: str) -> tuple[int, dict[str, Any]]:
        self.memory.store.delete_course_list(user_id)             # nothing saved is fine: the result is the same
        return 200, {"deleted": "list"}

    def chats(self, user_id: str) -> list[dict[str, Any]]:
        keep = ("uni_code", "course_code", "course_name", "university", "messages", "created_at", "updated_at")
        return [{k: c[k] for k in keep} for c in self.memory.store.conversations(user_id)]

    def chat_history(self, user_id: str, uni_code: str, before: int | None = None,
                     limit: int = 50) -> tuple[int, dict[str, Any]]:
        """One course chat's messages, oldest first: the newest `limit`, or those before seq `before`."""

        conversation, messages = self.memory.store.chat_page(user_id, uni_code, limit + 1, before)
        if conversation is None:
            return 404, {"errors": [f"No chat for {uni_code}"]}
        more = len(messages) > limit
        return 200, {**{k: conversation[k] for k in ("uni_code", "course_code", "course_name", "university")},
                     "messages": messages[1:] if more else messages, "has_more": more}

    def delete_chat(self, user_id: str, uni_code: str) -> tuple[int, dict[str, Any]]:
        if not self.memory.store.delete_conversation(user_id, uni_code):
            return 404, {"errors": [f"No chat for {uni_code}"]}
        return 200, {"deleted": uni_code}

    def delete_account(self, user_id: str, supabase: bool = True) -> tuple[int, dict[str, Any]]:
        """Delete the student's account and everything kept about them, for good. `supabase` False: a local account,
        whose sign-in row the caller deletes."""

        store = self.memory.store
        if supabase and store.kind != "postgres":               # sign-in with Supabase, data in a local file: a Mac
            return 503, {"errors": ["Accounts can't be deleted on this server (no SUPABASE_DB_URL)"]}
        self._settled(user_id)                                  # a search or chat turn still being saved goes in first
        self.memory.settle(user_id)
        if not supabase:
            store.delete_user(user_id)
            return 200, {"deleted": "account"}
        done = store.delete_account(user_id)
        if done == "admin":
            return 403, {"errors": ["This is an admin account. Remove its admin role first."]}
        if done == "suspended":
            return 403, {"errors": ["This account is suspended. Contact PodiGuide support to have it deleted."]}
        log.info("a student deleted their account (%s)", done)  # never who
        return 200, {"deleted": "account"}

    @property
    def _pending(self) -> "PendingSaves":
        found = self.__dict__.get("_saves")
        if found is None:                                       # services built without __init__ (tests)
            with _PENDING_LOCK:
                found = self.__dict__.setdefault("_saves", PendingSaves())
        return found

    def _save_later(self, user_id: str, form: dict[str, Any], report: dict[str, Any], used_llm: bool) -> None:
        """Save the search on the saver threads; the student gets the results without waiting for it."""

        self._pending.submit(user_id, self._save, user_id, form, report, used_llm)

    def _save(self, user_id: str, form: dict[str, Any], report: dict[str, Any], used_llm: bool) -> None:
        try:
            self.memory.store.save_results(user_id, form, report, used_llm)
        except Exception as exc:                                # the student already has their results
            log.warning("could not save the results: %s", exc)
        self._note_search_print(user_id, form)

    def _settled(self, user_id: str) -> None:
        """Wait (at most SETTLE_SECONDS) until this student's last search is saved; at once when nothing is pending."""

        self._pending.wait(user_id)

    def flush(self) -> None:
        """Finish the saves still running (the API calls it when it stops)."""

        self._pending.close()

    def _note_search_print(self, user_id: str, form: dict[str, Any]) -> None:
        """Account sharing, stage 1: keep the fingerprint of the results searched with (measure only). On its own,
        after the save: a missing search_prints table (migration not run yet) must not lose the saved search."""

        try:
            found = account_sharing.prints(form)
            if found:
                self.memory.store.note_search_print(user_id, *found)
        except Exception as exc:
            log.warning("could not note the search fingerprint: %s", exc)

    def run(self, form: dict[str, Any], user_id: str | None = None,
            on_progress: Callable[[dict[str, Any]], None] | None = None) -> tuple[int, dict[str, Any]]:
        try:
            al = [f"{r['subject']}:{r['grade']}" for r in form.get("al", []) if r.get("subject")]
            ol = [f"{r['subject']}:{r['grade']}" for r in form.get("ol", []) if r.get("grade")]
            z = form.get("z_score")
            inputs = {
                "stream": form.get("stream"),
                "al": al,
                "cgt": int(form.get("cgt") or 0),
                "admission_district": form.get("admission_district"),
                "home": home_from_form(form),
                "ol": ol,
                "z_score": float(z) if z not in (None, "") else None,
                "preferences": (form.get("preferences") or "").strip(),
            }
        except (TypeError, ValueError, KeyError) as exc:
            return 400, {"errors": [f"Invalid form value: {exc}"]}
        missing = [label for key, label in (("stream", "stream"), ("admission_district", "admission district"),
                                            ("home", "home town")) if not inputs[key]]
        if len(al) != 3:
            missing.append("three A/L subjects")
        if len({a.split(':')[0] for a in al}) != len(al):
            return 400, {"errors": ["Choose three different A/L subjects"]}
        if missing:
            return 400, {"errors": ["Please fill in: " + ", ".join(missing)]}
        if not self._current_book():
            return 503, {"errors": [BOOK_CHANGING]}
        use_llm = bool(form.get("use_llm")) and (self.options["llm_available"]
                                                 or self.options["preference_ai_available"])
        try:
            suggestions = max(5, min(50, int(form.get("suggestions") or 20)))
        except (TypeError, ValueError):
            suggestions = 20
        ai_paused = self._paused("ai_recommendations") if use_llm else None
        if ai_paused:                                       # still search, without the AI reading of interests
            use_llm = False
        free = use_llm and self._owed_a_search(user_id)
        if use_llm and not free and (over := self.limits.check(user_id, "ai_recommendations")):
            return 429, {"errors": [over + " Untick \"Use AI\" to search without it."]}
        with tracing.observe("recommendations", as_type="chain", user_id=user_id,
                             input={k: v for k, v in inputs.items() if k != "preferences"} | {
                                 "preferences": inputs["preferences"] or None, "use_llm": use_llm}) as trace:
            state = run_pipeline(inputs, self.pipeline(use_llm, suggestions), on_progress)
            trace.update(output={"errors": state.get("errors") or None,
                                 "counts": (state.get("report") or {}).get("counts")},
                         level="WARNING" if state.get("errors") else None)
        if state.get("errors"):
            return 400, {"errors": state["errors"]}
        if use_llm and not free:
            self.limits.record(user_id, "ai_recommendations")
        report = {**state["report"], "handbook_year": self.book_year}
        if user_id:                                             # shown again after a reload / on another device
            self._save_later(user_id, form, report, use_llm)
        if ai_paused:                                           # a new dict: the one being saved is never changed
            report = {**report, "notes": [*(report.get("notes") or []),
                                          ai_paused + " Your interests were matched by keywords."]}
        return 200, {"report": report, "used_llm": use_llm}
