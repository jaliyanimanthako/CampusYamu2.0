"""Request and response models of the admin API (they make /admin/v1/openapi.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    errors: list[str] = Field(examples=[["Unknown saved edition."]])


class Health(BaseModel):
    ok: bool
    version: str
    live_year: str | None = Field(description="The handbook edition the student app uses now", examples=["2025/2026"])
    sign_in: str = Field(description="How admins sign in: 'supabase', 'token', 'supabase+token', or 'local-only' "
                         "(nothing set up: this machine only, no sign-in)", examples=["supabase+token"])


class AdminUser(BaseModel):
    id: str = Field(description="Supabase user id, 'admin-token' or 'local'", examples=["8d0f5c2e-0000-4000-8000-1234567890ab"])
    via: str = Field(description="'supabase', 'token' or 'local'", examples=["supabase"])
    email: str | None = Field(None, examples=["admin@example.com"])


class AuthConfig(BaseModel):
    """What an admin sign-in page needs. Public values only: the publishable key is made for browsers."""

    sign_in: str = Field(description="As in /health: 'supabase', 'token', 'supabase+token' or 'local-only'",
                         examples=["supabase+token"])
    methods: list[str] = Field(description="How a person signs in on a page: ['password'] (Supabase email and "
                               "password), or [] when there is no sign-in page (token or local-only)",
                               examples=[["password"]])
    supabase_url: str | None = Field(description="For supabase.createClient(url, key)",
                                     examples=["https://abcd1234.supabase.co"])
    supabase_key: str | None = Field(description="The Supabase publishable key (public)",
                                     examples=["sb_publishable_..."])


class UpdateYear(BaseModel):
    key: str = Field(examples=["2025_2026"])
    year: str = Field(examples=["2025/2026"])
    stage: str = Field(examples=["review"])
    waiting: bool


class LogEntry(BaseModel):
    model_config = ConfigDict(extra="allow")
    at: str = Field(examples=["2026-11-29 21:50:35"])
    stage: str = Field(examples=["rules"])
    message: str | None = Field(None, examples=["done"])


class Status(BaseModel):
    """Where a yearly update is. `year` is null when no update has been started."""

    model_config = ConfigDict(extra="allow")
    live_year: str | None = Field(examples=["2025/2026"])
    years: list[UpdateYear] = Field(description="Every update started, newest first")
    stages: list[str] = Field(description="The stages in order", examples=[["preflight", "convert", "verify", "rules",
                              "ai_rules", "review", "build", "tests", "go_live", "swap", "load", "done"]])
    limit_usd: float = Field(description="Spending limit per update (settings.yaml handbook_update.spend_limit_usd)")
    year: str | None = Field(None, examples=["2025/2026"])
    key: str | None = Field(None, examples=["2025_2026"])
    stage: str | None = Field(None, examples=["review"])
    waiting: str | None = Field(None, description="Why it stopped (for you, a price, a fix); null while it can go on",
                                examples=["your review: 3 rules written by the AI to approve"])
    spent_usd: float | None = Field(None, examples=[1.49])
    book: str | None = None
    log: list[LogEntry] = Field(default_factory=list, description="The last 20 steps")
    change_summary: list[str] | None = Field(None, description="What changes for students (after the build)")
    todo: list[str] | None = None
    backup: str | None = Field(None, description="The saved previous edition (data/archive/...)")
    tests: dict[str, Any] | None = None
    reference_results: dict[str, Any] | None = None
    carried_over: list[str | None] = Field(default_factory=list)
    review_open: bool | None = Field(None, description="True while the update waits for your review")


# --- the review ---------------------------------------------------------------------------------------------
class Ack(BaseModel):
    verdict: str = Field(examples=["ok"])
    note: str = ""


class Finding(BaseModel):
    """Something the AI second reader saw differently from our data, on one PDF page."""

    model_config = ConfigDict(extra="allow")
    id: str = Field(description="Use it URL-encoded in the path (it contains '#')", examples=["page-0042#1"])
    page: int | str | None = Field(None, examples=[42])
    title: str | None = Field(None, examples=["2.2.8.27 Communication Studies"])
    kind: str | None = Field(None, examples=["intake"])
    item: str | None = Field(None, examples=["Proposed intake"])
    explanation: str | None = None
    extracted: str | None = Field(None, description="What our data says")
    pdf: str | None = Field(None, description="What the AI read on the PDF page")
    ack: Ack | None = Field(None, description="Your answer; null while it is still to tick")


class Issue(BaseModel):
    level: str = Field(description="'blocking' (cannot be approved), 'warning' or 'note'", examples=["warning"])
    message: str


class RuleCard(BaseModel):
    """One rule written by the AI, as you approve it: the handbook text next to the rule in plain English."""

    id: str = Field(examples=["al-extraction:2.2.8.27"])
    title: str
    status: str = Field(description="'pending', 'approved', 'rejected' (goes back to the AI) or 'stale' "
                        "(approved, then the rule changed)", examples=["pending"])
    review_status: str = Field("", description="'accepted' (two models agree) or 'unverified' (one model only)")
    review_basis: str = ""
    blocked: bool = Field(description="Fails an automatic check: it cannot be approved, only rejected")
    text: str = Field(description="The handbook section (Markdown)")
    plain: list[str] = Field(description="The rule in plain English, one line each")
    eligible: list[str] = Field(description="Example students who qualify ('*' = a subject the section does not list)")
    not_eligible: list[str]
    issues: list[Issue]


class Category(BaseModel):
    """A new course's interest marks (0-10 per category), drafted from the most similar existing course."""

    code: str = Field(examples=["141"])
    name: str = Field(examples=["Sports Science"])
    marks: dict[str, float] = Field(examples=[{"sports_health": 10, "science_research": 6}])
    accepted: bool
    copied_from: str | None = Field(None, examples=["082 Sports Science and Management"])


class OpenCounts(BaseModel):
    findings: int
    cards: int
    categories: int


class Review(BaseModel):
    """Everything waiting for your decision. `available` is false until the update has a build to review."""

    available: bool
    findings: list[Finding] = Field(default_factory=list)
    cards: list[RuleCard] = Field(default_factory=list)
    categories: list[Category] = Field(default_factory=list)
    open: OpenCounts | None = Field(None, description="How many are still to decide (the review is done at 0, 0, 0)")


class FindingDecision(BaseModel):
    verdict: Literal["real", "ok"] = Field(description="'real': a real problem, and you fixed it; 'ok': not a problem")
    note: str = Field("", max_length=1000)


class RuleDecision(BaseModel):
    decision: Literal["approved", "rejected"] = Field(description="'rejected' sends it back to the AI when the update "
                                                      "continues")
    note: str = Field("", max_length=1000)


class Done(BaseModel):
    ok: bool = True
    status: str | None = Field(None, description="The rule's status after your decision", examples=["approved"])


# --- runs -----------------------------------------------------------------------------------------------------
class RunRequest(BaseModel):
    """Start, continue or put live a yearly update (the same as make handbook-update)."""

    action: Literal["start", "continue", "go_live"] = Field(
        description="'start': a new handbook (needs `book`); 'continue': go on from where it waits (needs `year`); "
                    "'go_live': put the reviewed and tested build live (needs `year`)")
    year: str | None = Field(None, pattern=r"^\d{4}_\d{4}$", examples=["2026_2027"])
    book: str | None = Field(None, description="For 'start': the `name` of an uploaded book (POST /books), or a full "
                             "path on the server", max_length=1000, examples=["student_handbook_2026.pdf"])
    yes: bool = Field(False, description="Approve the next question (a paid step over the spending limit)")
    no_neo4j: bool = Field(False, description="Skip the Neo4j load (load it later)")
    force: bool = Field(False, description="Go past converter problems or failing tests")
    reverify: bool = Field(False, description="Run the AI second reader again (paid)")


class Run(BaseModel):
    id: str = Field(examples=["20261130-101500-a1b2"])
    kind: str = Field(description="'update' or 'switch'", examples=["update"])
    args: list[str] = Field(examples=[["update", "--year", "2026_2027"]])
    started: str
    started_by: str = Field(description="The admin's id (see /me)")
    state: str = Field(description="'running', 'finished' (exit 0), 'failed' or 'interrupted' (the API restarted "
                       "while it ran)", examples=["running"])
    code: int | None = Field(None, description="Exit code: 0 done or waiting for you, 1 stopped, 2 failed, 3 busy")
    finished: str | None = None
    total_lines: int
    lines: list[str] | None = Field(None, description="Output lines from `since` (only with ?since=)")


# --- editions -------------------------------------------------------------------------------------------------
class Edition(BaseModel):
    name: str = Field(description="Its folder in data/archive (use it to switch)", examples=["2024_2025__20261129-232218"])
    academic_year: str | None = Field(examples=["2024/2025"])
    created: str = Field(examples=["2026-11-29 23:22:18"])
    reason: str = Field(examples=["before the 2025/2026 update"])
    files: int


class Editions(BaseModel):
    live_year: str | None = Field(examples=["2025/2026"])
    editions: list[Edition] = Field(description="Saved editions, newest first")


class SwitchRequest(BaseModel):
    reload_neo4j: bool = Field(True, description="Also reload Neo4j with the edition (Neo4j must be running)")


# --- usage & costs --------------------------------------------------------------------------------------------
class Usage(BaseModel):
    """Usage & costs from Langfuse for the last `days` days. When Langfuse is off or refuses the keys, only
    `unavailable` (the reason) and `langfuse` are set."""

    model_config = ConfigDict(extra="allow")
    langfuse: str | None = Field(None, description="The Langfuse address the numbers come from",
                                 examples=["http://localhost:3000"])
    days: int = Field(examples=[30])
    unavailable: str | None = Field(None, examples=["Langfuse is not reachable at http://localhost:3000"])
    totals: dict[str, float] | None = Field(None, description="cost_today, cost_7d, cost_period (USD); students_today, "
                                            "students_7d, students_period; chats_7d, recommendations_7d, career_7d")
    daily: list[dict[str, Any]] | None = Field(None, description="One entry per day: date, cost, runs, students, "
                                               "by_feature {feature: cost}")
    features: list[dict[str, Any]] | None = Field(None, description="feature, audience (students|admin), runs, cost, "
                                                  "avg_cost, p95_latency_s")
    models: list[dict[str, Any]] | None = Field(None, description="model, calls, input_tokens, output_tokens, cost")
    students: list[dict[str, Any]] | None = Field(None, description="Top 10: student (id), chat, recommendations, "
                                                  "career, cost, last_day")
    health: dict[str, Any] | None = Field(None, description="calls, errors, warnings, problems [{level, feature, count}]")
    handbook_update: dict[str, Any] | None = Field(None, description="With ?year=: the update's estimate_usd, its paid "
                                                   "steps, and actual (what Langfuse recorded)")


class AuditEntry(BaseModel):
    model_config = ConfigDict(extra="allow")
    at: str
    admin: str
    via: str
    email: str | None = None
    action: str = Field(examples=["rule.decide"])
    detail: dict[str, Any]


# --- books (uploaded handbook PDFs) ---------------------------------------------------------------------------
class Book(BaseModel):
    name: str = Field(description="Use it as `book` in POST /runs {action: start}", examples=["student_handbook_2026.pdf"])
    size: int = Field(description="Bytes", examples=[35651584])
    uploaded: str = Field(examples=["2026-12-01 09:58:12"])
    year: str | None = Field(description="The handbook year printed in the PDF; null when it cannot be read "
                             "(then it is probably not a UGC handbook)", examples=["2026/2027"])
