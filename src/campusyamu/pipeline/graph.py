"""Student pipeline as a LangGraph graph.

    START -> validate_profile -> find_courses
          -> (fan-out, in parallel) analyze_course x N  +  score_preferences
          -> assemble -> course_details -> rank_suggestions -> explain_rankings -> END

* ``validate_profile`` builds the StudentProfile and resolves the admission
  district and home town; invalid input ends the run with errors.
* ``find_courses`` is step 1 (course_finder): A/L eligibility from the KG,
  O/L requirements, aptitude tests and travel to each teaching site.
* After step 1, one ``analyze_course`` branch is sent per course (LangGraph
  ``Send``), running in parallel: the Z-score agent compares the student's
  Z-score with that course's historical cut-offs for the *admission district*
  and the result is matched to each eligible offering (university).
* ``score_preferences`` runs alongside: it reads the student's free-text
  interests ("engineering, design, planning") and gives every eligible course
  a 1-10 mark per interest: one LLM call, or the reviewed category marks in
  data/reference/course_categories.json without an API key (agents.preference).
* ``assemble`` merges the branches into bands (strong / competitive / reach /
  unlikely / rarely selected / no history), nearest teaching site first within each band, and
  groups the same rows by the student's interests, highest mark first.

* ``course_details`` attaches each course's handbook facts for the course cards:
  degree programmes, duration, medium, notes (aptitude tests, selection by the
  faculty, ...) and the section text with its citation. Found by the course
  code in the handbook (course_details); no search or LLM.
* ``rank_suggestions`` (agents.ranking) builds the suggestion lists, 20 each:
  by Z-score analysis, by interests + last-year cut-off, and the same made
  distance-aware (far teaching sites pushed down). It also runs a what-if
  analysis on order 3 (re-ranking with interest / cut-off / distance x1.5).
* ``explain_rankings`` turns that analysis into feedback: a summary, a note per
  course and "if you care more about..." advice (one LLM call, or template
  sentences without an API key).

The LLM is used only to read the student's interests and to word the feedback;
every number and rank comes from
the KG, travel DB or Z-score DB.
Historical alignment is not an admission probability.
"""

from __future__ import annotations

import operator
import re
from typing import Annotated, Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from campusyamu.agents.course_details import HandbookCourseIndex
from campusyamu.agents.course_finder.finder import BLOCKED_OL, CourseFinder, ProfileError, StudentProfile
from campusyamu.agents.preference import Interpretation, Preference, PreferenceInterpreter, categorize, load_course_tags
from campusyamu.agents.preference.categorizer import DEFAULT_MIN_MARK
from campusyamu.agents.ranking import DEFAULT_LIMIT, build_rankings, own_stream_rows
from campusyamu.agents.ranking.feedback import FeedbackWriter, order_facts
from campusyamu.agents.ranking.sensitivity import analyse
from campusyamu.agents.zscore import ZScoreAgent
from campusyamu.agents.zscore.models import ZScoreRequest
from campusyamu.agents.zscore.text import canonical_institution, normalized_text

# historical_alignment -> band shown to the student (best first)
BANDS = {
    "high": "strong",
    "medium_high": "strong",
    "medium": "competitive",
    "medium_low": "reach",
    "low": "unlikely",
}
BAND_ORDER = ["strong", "competitive", "reach", "unlikely", "rarely_selected", "no_history"]
NEW_NOTE = "This is a new course with no past cut-offs yet, so we can't estimate your chance. You can still apply."
RARE_YEARS = 5      # NQC in this many latest published years = "rarely_selected", whatever the older cut-offs say
INSTITUTION_NOISE = {"university", "of", "the", "sri", "lanka", "and", "&"}
SPELLING = {"swamy": "swami", "wickramaarachchi": "wickramarachchi"}


class PipelineState(TypedDict, total=False):
    inputs: dict[str, Any]                                   # raw student input
    profile: dict[str, Any]                                  # validated StudentProfile
    preferences: dict[str, Any]                              # interpreted interests (Interpretation)
    finder: dict[str, Any]                                   # step 1 result (FinderResult.to_dict)
    candidates: list[dict[str, Any]]                         # eligible offerings to analyse
    zscore_results: Annotated[list[dict[str, Any]], operator.add]   # filled by parallel branches
    report: dict[str, Any]
    errors: Annotated[list[str], operator.add]


class PreferenceTask(TypedDict):
    """The payload Send() gives the score_preferences branch."""

    text: str
    courses: list[str]


class CourseTask(TypedDict):
    """The payload Send() gives one analyze_course branch."""

    zscore_course: str
    offerings: list[dict[str, Any]]
    admission_district: str
    z_score: float
    stream: str


def _tokens(name: str) -> set[str]:
    words = re.findall(r"[a-z]+", normalized_text(name or ""))
    return {SPELLING.get(w, w) for w in words} - INSTITUTION_NOISE


def match_reports(offering_institution: str, reports: list[dict[str, Any]]) -> tuple[dict | None, str]:
    """The Z-score report for one university: exact name first, then a name variant.

    The cut-off tables spell some campuses differently across years ("Trincomalee
    Campus", "Eastern University - Trincomalee Campus"); a variant matches when
    all distinctive words of the KG name appear in it. Among several, the series
    with the most recent year wins.
    """

    wanted = normalized_text(canonical_institution(offering_institution or ""))
    exact = [r for r in reports if normalized_text(r["institution"] or "") == wanted]
    if exact:
        return exact[0], "exact"
    words = _tokens(offering_institution)
    variants = [r for r in reports if words and words <= _tokens(r["institution"] or "")]
    if not variants:
        return None, "none"
    variants.sort(key=lambda r: (r["historical_summary"]["latest_academic_year"],
                                 r["comparison"]["years_compared"]), reverse=True)
    return variants[0], "name_variant"


def published_years(offering_institution: str, matches: list[dict[str, Any]]) -> dict[str, str]:
    """{academic year: cut-off or "NQC"} for one university, from the published ``matches`` (``fetch_history``)."""

    wanted = normalized_text(canonical_institution(offering_institution or ""))
    words = _tokens(offering_institution)
    exact, variant = {}, {}
    for m in matches:
        if normalized_text(m["institution"] or "") == wanted:
            found = exact
        elif words and words <= _tokens(m["institution"] or ""):
            found = variant
        else:
            continue
        if found.get(m["academic_year"], "nqc").casefold() == "nqc":      # two lists in one year: a number wins
            found[m["academic_year"]] = m["z_score"]
    return {**variant, **exact}                 # a year printed under the exact name wins over a name variant


def rarely_selected(offering_institution: str, matches: list[dict[str, Any]], latest_year: str) -> dict[str, Any] | None:
    """The NQC years when nobody from the district was selected in the latest ``RARE_YEARS`` published years.

    NQC (no qualified candidates) does not mean the course is closed to the district: about 1 in 12 such courses
    had a cut-off again the next year. But it says more than one old cut-off does, so it decides the band.
    """

    values = published_years(offering_institution, matches)
    years = sorted(values)
    recent = years[-RARE_YEARS:]
    if len(recent) < RARE_YEARS or recent[-1] != latest_year or any(values[y].casefold() != "nqc" for y in recent):
        return None
    older = [y for y in years if values[y].casefold() != "nqc"]
    return {"years": recent, "last_selected": (older[-1], values[older[-1]]) if older else None}


def build_pipeline(finder: CourseFinder | None = None, zscore: ZScoreAgent | None = None,
                   interpreter=None, use_llm: bool = True, min_mark: int = DEFAULT_MIN_MARK,
                   suggestions: int | None = DEFAULT_LIMIT, feedback_writer=None):
    finder = finder or CourseFinder()
    zscore = zscore or ZScoreAgent()
    tags = load_course_tags()
    interpreter = interpreter or PreferenceInterpreter(tags, use_llm=use_llm)
    feedback_writer = feedback_writer or FeedbackWriter(use_llm=use_llm)
    handbook = HandbookCourseIndex()
    lookups = {a["uni_code"]: a.get("zscore_lookup") or {}
               for _, a in finder.graph.nodes(data=True) if a["type"] == "Offering"}

    def published(offering: dict[str, Any], district: str, stream: str) -> list[dict[str, Any]]:
        """Every published cut-off and NQC for the offering's course in this district; the Z-score plays no part."""

        return zscore.store.fetch_history(ZScoreRequest(
            district=district, course=offering["zscore_course"], z_score=0.0, stream=stream)).get("matches", [])

    def new_course(offering: dict[str, Any], matches: list[dict[str, Any]]) -> dict[str, Any]:
        """Marks a course with nothing published, not even NQC: it is new, not hard to get into."""

        if published_years(offering["zscore_institution"], matches):
            return {}
        return {"new_course": True, "zscore_note": NEW_NOTE}

    def nqc_note(task: CourseTask, offering: dict[str, Any], matches: list[dict[str, Any]]) -> str | None:
        """'NQC in every published year' when the series exists but has no numeric cut-off."""

        wanted = normalized_text(canonical_institution(offering["zscore_institution"] or ""))
        years = sorted({m["academic_year"].replace("_", "/") for m in matches
                        if normalized_text(m["institution"]) == wanted})
        values = {m["z_score"].casefold() for m in matches
                  if normalized_text(m["institution"]) == wanted}
        if years and values == {"nqc"}:
            return (f"NQC (no qualified candidates selected) from {task['admission_district']} district "
                    f"in every published year ({years[0]}–{years[-1]}); no numeric cut-off to compare")
        return None

    # --- nodes ------------------------------------------------------------------------
    def validate_profile(state: PipelineState) -> dict[str, Any]:
        try:
            fields = {k: v for k, v in state["inputs"].items() if k != "preferences"}
            profile = StudentProfile.from_inputs(**fields)
            district = finder.resolve_admission_district(profile.admission_district)
            finder.resolve_origin(profile.home)
        except (ProfileError, TypeError, ValueError) as exc:
            hint = getattr(exc, "suggestions", None)
            return {"errors": [str(exc) + (f" (did you mean: {', '.join(hint[:6])}?)" if hint else "")]}
        profile.admission_district = district
        return {"profile": {**profile.__dict__, "student_stream": profile.stream}}

    def score_preferences(task: PreferenceTask) -> dict[str, Any]:
        return {"preferences": interpreter.interpret(task["text"], task["courses"]).to_dict()}

    def find_courses(state: PipelineState) -> dict[str, Any]:
        fields = {k: v for k, v in state["profile"].items() if k != "student_stream"}
        result = finder.find_courses(StudentProfile(**fields)).to_dict()
        stream = result["profile"].get("student_stream_resolved") or state["profile"]["stream"]
        candidates = []
        for group in ("can_apply", "with_conditions"):
            for course in result["groups"][group]:
                for offering in course["offerings"]:
                    if offering["status"] == BLOCKED_OL:
                        continue
                    lookup = lookups.get(offering["uni_code"], {})
                    candidates.append({**offering, "course_code": course["course_code"],
                                       "course_name": course["name"], "group": group,
                                       "zscore_course": lookup.get("course"),
                                       "zscore_institution": lookup.get("institution")})
        return {"finder": result, "candidates": candidates,
                "profile": {**state["profile"], "student_stream": stream}}

    def analyze_course(task: CourseTask) -> dict[str, Any]:
        analysis = zscore.analyze(district=task["admission_district"], course=task["zscore_course"],
                                  z_score=task["z_score"], limit=200, stream=task["stream"])
        reports = analysis.get("reports", [])
        matches = published(task["offerings"][0], task["admission_district"], task["stream"])
        latest_year = max(zscore.store.academic_years, default="")
        out = []
        for offering in task["offerings"]:
            rare = rarely_selected(offering["zscore_institution"], matches, latest_year)
            if rare:
                years = [y.replace("_", "/") for y in rare["years"]]
                note = (f"No one from {task['admission_district']} was selected in the last {len(years)} published "
                        f"years ({years[0]} to {years[-1]}).")
                if rare["last_selected"]:
                    year, cutoff = rare["last_selected"]
                    note += f" The last cut-off was {cutoff} in {year.replace('_', '/')}."
                # no cut-off numbers on the row: an old one must not look like a chance today
                out.append({**offering, "band": "rarely_selected", "matched_by": "none",
                            "zscore_status": analysis["status"], "nqc_years": years,
                            "zscore_note": note + " You can still apply, but don't rely on it."})
                continue
            report, matched_by = match_reports(offering["zscore_institution"], reports)
            if report is None:
                out.append({**offering, "band": "no_history", "matched_by": "none",
                            "zscore_status": analysis["status"],
                            "zscore_note": nqc_note(task, offering, matches) or analysis.get("message"),
                            **new_course(offering, matches)})
                continue
            summary, comparison = report["historical_summary"], report["comparison"]
            out.append({
                **offering,
                "band": BANDS[report["historical_alignment"]],
                "matched_by": matched_by,
                "zscore_series": f"{report['course']} — {report['institution']}",
                "historical_alignment": report["historical_alignment"],
                "evidence_confidence": report["evidence_confidence"],
                "predicted_cutoff": comparison["predicted_cutoff"],
                "uncertainty": comparison["uncertainty"],
                "expected_margin": comparison["expected_margin"],
                "years_met": comparison["years_met_or_exceeded"],
                "years_compared": comparison["years_compared"],
                "latest_cutoff": summary["latest_cutoff"],
                "latest_year": summary["latest_academic_year"],
                "forecast_year": comparison["forecast_academic_year"],
                "cutoff_history": report["history"],        # per year: the cut-off, or none for NQC (the chart)
                "reason": report["reason"],
            })
        return {"zscore_results": out}

    def assemble(state: PipelineState) -> dict[str, Any]:
        profile = state["profile"]
        results = state.get("zscore_results") or []
        analysed = {r["uni_code"] for r in results}
        skipped = [{**c, "band": "no_history", "matched_by": "none",
                    "zscore_note": "no Z-score given" if profile.get("z_score") is None
                    else "no cut-off table name for this offering",
                    **(new_course(c, published(c, profile["admission_district"], profile["student_stream"]))
                       if c.get("zscore_course") else {})}
                   for c in state.get("candidates", []) if c["uni_code"] not in analysed]
        rows = results + skipped

        def order(r):
            return (BAND_ORDER.index(r["band"]), r.get("car_min") or 1e9, r["uni_code"])

        raw = state.get("preferences") or {"text": "", "method": "none"}
        interpretation = Interpretation(**{**raw, "preferences": []})
        interpretation.preferences = [Preference(**p) for p in raw.get("preferences", [])]
        rows, preferences = categorize(rows, interpretation, tags, sort_key=order, min_mark=min_mark)
        rows.sort(key=order)
        bands = {band: [r for r in rows if r["band"] == band] for band in BAND_ORDER}
        return {"report": {
            "profile": profile,
            "origin": state["finder"]["origin"],
            "counts": {**state["finder"]["counts"], **{f"band_{b}": len(v) for b, v in bands.items()}},
            "preferences": preferences,
            "bands": bands,
            "notes": state["finder"]["notes"][1:] + [
                f"Z-score comparison uses the {profile['admission_district']} district cut-offs "
                "(admission district, handbook §1.5).",
                "Bands come from the Z-score agent's historical alignment: strong = high/medium-high, "
                "competitive = medium, reach = medium-low, unlikely = low. Rarely selected = no one from the "
                f"district was selected in the last {RARE_YEARS} published years. They are not admission "
                "probabilities or guarantees.",
            ],
        }}

    def course_details(state: PipelineState) -> dict[str, Any]:
        report = state["report"]
        details: dict[str, Any] = {}
        bands = {}
        for band, rows in report["bands"].items():
            out = []
            for row in rows:
                code = row.get("course_code") or ""
                if code not in details:
                    details[code] = {"course_name": row.get("course_name"),
                                     "blocks": [b.to_dict() for b in handbook.blocks_for(code)]}
                out.append({**row, "details_block": handbook.block_for_offering(
                    code, row.get("university"), row.get("site"))})
            bands[band] = out
        return {"report": {**report, "bands": bands, "course_details": details}}

    def rank_suggestions(state: PipelineState) -> dict[str, Any]:
        report = state["report"]
        rankings = build_rankings(report, suggestions)
        rows = [row for band in report["bands"].values() for row in band]
        rankings["distance"] = {**rankings["distance"], "analysis": analyse(rows, suggestions)}
        return {"report": {**report, "rankings": rankings}}

    def explain_rankings(state: PipelineState) -> dict[str, Any]:
        report = state["report"]
        profile, origin = report["profile"], report["origin"]
        context = {"stream": profile.get("stream"), "z_score": profile.get("z_score"),
                   "admission_district": profile.get("admission_district"),
                   "home": f"{origin['town']} ({origin['district']} district)",
                   "interests": (report.get("preferences") or {}).get("text")}
        distance = report["rankings"]["distance"]
        rows = [row for band in report["bands"].values() for row in band]
        shown = {name: [s["uni_code"] for s in report["rankings"][name]["suggestions"]]
                 for name in ("zscore", "preference")}
        shown["stream"] = [r["uni_code"] for r in own_stream_rows(rows, report.get("course_details") or {},
                                                                  profile.get("stream"), suggestions)]
        feedback = feedback_writer.write(distance["analysis"], context, order_facts(shown, rows))
        rankings = {**report["rankings"], "distance": {**distance, "feedback": feedback}}
        return {"report": {**report, "rankings": rankings}}

    # --- routing ------------------------------------------------------------------------
    def after_validation(state: PipelineState) -> str:
        return END if state.get("errors") else "find_courses"

    def fan_out(state: PipelineState):
        profile = state["profile"]
        sends = []
        text = state["inputs"].get("preferences") or ""
        if isinstance(text, (list, tuple)):
            text = ", ".join(t for t in text if t)
        if text.strip():
            courses = sorted({c["course_code"] for c in state["candidates"]})
            sends.append(Send("score_preferences", PreferenceTask(text=text, courses=courses)))
        tasks: dict[str, list[dict]] = {}
        if profile.get("z_score") is not None:
            for candidate in state["candidates"]:
                if candidate.get("zscore_course"):
                    tasks.setdefault(candidate["zscore_course"], []).append(candidate)
        sends += [Send("analyze_course", CourseTask(zscore_course=course, offerings=offerings,
                                                    admission_district=profile["admission_district"],
                                                    z_score=profile["z_score"],
                                                    stream=profile["student_stream"]))
                  for course, offerings in tasks.items()]
        return sends or "assemble"

    graph = StateGraph(PipelineState)
    graph.add_node("validate_profile", validate_profile)
    graph.add_node("find_courses", find_courses)
    graph.add_node("score_preferences", score_preferences)
    graph.add_node("analyze_course", analyze_course)
    graph.add_node("assemble", assemble)
    graph.add_node("course_details", course_details)
    graph.add_node("rank_suggestions", rank_suggestions)
    graph.add_node("explain_rankings", explain_rankings)
    graph.add_edge(START, "validate_profile")
    graph.add_conditional_edges("validate_profile", after_validation, ["find_courses", END])
    graph.add_conditional_edges("find_courses", fan_out, ["analyze_course", "score_preferences", "assemble"])
    graph.add_edge("analyze_course", "assemble")
    graph.add_edge("score_preferences", "assemble")
    graph.add_edge("assemble", "course_details")
    graph.add_edge("course_details", "rank_suggestions")
    graph.add_edge("rank_suggestions", "explain_rankings")
    graph.add_edge("explain_rankings", END)
    return graph.compile()


PROGRESS_STEPS = ("eligibility", "travel", "zscore", "interests", "ranking")


class PipelineProgress:
    """Turns LangGraph node updates into the five steps the analysing screen shows.

    Events are small dicts: {"step": one of PROGRESS_STEPS, "status": "running" | "done" | "skipped", ...}.

    * find_courses       -> eligibility done (courses_checked, eligible) and travel done (offerings, since travel
                            times are attached in the same node); starts zscore (total) and interests
    * analyze_course x N -> zscore running (done of total), one per course analysed
    * score_preferences  -> interests done
    * assemble           -> zscore done; ranking running
    * explain_rankings   -> ranking done
    """

    def __init__(self, emit: Callable[[dict[str, Any]], None], inputs: dict[str, Any]) -> None:
        self.emit_fn = emit
        text = inputs.get("preferences") or ""
        self.wants_interests = bool((", ".join(text) if isinstance(text, (list, tuple)) else str(text)).strip())
        self.zscore_total = 0
        self.zscore_done = 0

    def emit(self, event: dict[str, Any]) -> None:
        try:
            self.emit_fn(event)
        except Exception:                       # progress is a nicety; never break the run
            pass

    def update(self, node: str, update: dict[str, Any]) -> None:
        if node == "find_courses":
            counts = (update.get("finder") or {}).get("counts") or {}
            candidates = update.get("candidates") or []
            self.emit({"step": "eligibility", "status": "done", "courses_checked": sum(counts.values()),
                       "eligible": counts.get("can_apply", 0) + counts.get("with_conditions", 0)})
            self.emit({"step": "travel", "status": "done", "offerings": len(candidates)})
            has_z = (update.get("profile") or {}).get("z_score") is not None
            self.zscore_total = len({c["zscore_course"] for c in candidates if c.get("zscore_course")}) if has_z else 0
            self.emit({"step": "zscore", "status": "running" if self.zscore_total else "skipped",
                       "done": 0, "total": self.zscore_total})
            self.emit({"step": "interests", "status": "running" if self.wants_interests else "skipped"})
        elif node == "analyze_course":
            self.zscore_done += 1
            self.emit({"step": "zscore", "status": "running", "done": self.zscore_done, "total": self.zscore_total})
        elif node == "score_preferences":
            self.emit({"step": "interests", "status": "done"})
        elif node == "assemble":
            if self.zscore_total:
                self.emit({"step": "zscore", "status": "done", "done": self.zscore_total, "total": self.zscore_total})
            self.emit({"step": "ranking", "status": "running"})
        elif node == "explain_rankings":
            self.emit({"step": "ranking", "status": "done"})


def run_pipeline(inputs: dict[str, Any], app=None,
                 on_progress: Callable[[dict[str, Any]], None] | None = None) -> PipelineState:
    """Run once and return the final state (``report`` or ``errors``).

    With ``on_progress``, the graph is streamed and each finished step is reported as it happens
    (see PipelineProgress); the returned state is the same as without it.
    """

    app = app or build_pipeline()
    initial = {"inputs": inputs, "zscore_results": [], "errors": []}
    if on_progress is None:
        return app.invoke(initial)
    progress = PipelineProgress(on_progress, inputs)
    final: PipelineState = {}
    for mode, chunk in app.stream(initial, stream_mode=["updates", "values"]):
        if mode == "values":
            final = chunk
            continue
        for node, update in (chunk or {}).items():
            if isinstance(update, dict):
                progress.update(node, update)
    return final
