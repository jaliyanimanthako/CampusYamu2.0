"""Request and response models of the admin API (they make /admin/v1/openapi.json)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    errors: list[str] = Field(description="What went wrong, in words (show it as is)",
                              examples=[["Give a reason (it goes in the audit log)"]])


class Health(BaseModel):
    ok: bool
    version: str
    live_year: str | None = Field(description="The handbook edition the student app uses now", examples=["2025/2026"])
    sign_in: str = Field(description="How admins sign in: 'supabase', 'token', 'supabase+token', or 'local-only' "
                         "(nothing set up: this machine only, no sign-in)", examples=["supabase+token"])
    database: str | None = Field(None, description="The database shared with the student API: postgres | sqlite "
                                                   "(null: none given)")
    user_admin: bool = Field(False, description="SUPABASE_SECRET_KEY is set (roles, suspensions); see GET /setup")


class SetupDatabase(BaseModel):
    kind: str | None = Field(description="postgres | sqlite")
    reachable: bool
    missing_tables: list[str] = Field(description="Tables a Supabase migration should create but that aren't there")


class Setup(BaseModel):
    production: bool = Field(description="CAMPUSYAMU_ENV=production")
    sign_in: str
    database: SetupDatabase
    user_admin: str = Field(description="'ok' when SUPABASE_SECRET_KEY works, 'not set', or Supabase's error")
    ready: bool = Field(description="Nothing to fix")
    problems: list[str] = Field(description="What to fix, in words")
    tracing: dict[str, Any] | None = Field(None, description="Langfuse: host, keys_set, reachable, keys_ok, project, "
                                                            "problem (optional: not part of `ready`)")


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
    target_user: str | None = Field(None, description="The student the action was about")
    reason: str | None = Field(None, description="Why (required for actions on users)")
    detail: dict[str, Any]


# --- books (uploaded handbook PDFs) ---------------------------------------------------------------------------
class Book(BaseModel):
    name: str = Field(description="Use it as `book` in POST /runs {action: start}", examples=["student_handbook_2026.pdf"])
    size: int = Field(description="Bytes", examples=[35651584])
    uploaded: str = Field(examples=["2026-12-01 09:58:12"])
    year: str | None = Field(description="The handbook year printed in the PDF; null when it cannot be read "
                             "(then it is probably not a UGC handbook)", examples=["2026/2027"])


# --- users ------------------------------------------------------------------------------------------------------
class UserSummary(BaseModel):
    id: str
    email: str | None = None
    name: str | None = None
    avatar_url: str | None = Field(None, description="Profile picture from Google sign-in")
    avatar: str | None = Field(None, description="The animal avatar chosen in the app, if any")
    providers: list[str] = Field(description="How they sign in: email, google, ...")
    role: Literal["admin", "student"]
    status: Literal["active", "suspended"]
    suspended_until: str | None = Field(None, description="null while suspended = until reactivated")
    status_reason: str | None = None
    created_at: str | None = None
    last_sign_in_at: str | None = None
    last_active: str | None = Field(None, description="YYYY-MM-DD of their latest paid call, chat or saved search")
    plan: str | None = Field(None, description="Their plan now (the default plan without a subscription)")


class UserList(BaseModel):
    users: list[UserSummary]
    total: int = Field(description="How many match, in all pages")
    page: int
    per_page: int


class SharedAccount(BaseModel):
    user: dict[str, Any] = Field(description="The account (as in the directory; only `id` if it can't be read)")
    profiles: int = Field(description="Different results searched with (any change: grades, Z-score, ...)")
    cores: int = Field(description="Different students by stream, A/L subject names and district: above 1 is the "
                                   "strong sign of several students")
    searches: int
    first_seen: str | None = None
    last_seen: str | None = None


class SharedAccounts(BaseModel):
    accounts: list[SharedAccount]
    min_profiles: int
    days: int


class UserDetail(UserSummary):
    model_config = ConfigDict(extra="allow")
    supabase_banned_until: str | None = None
    usage: dict[str, Any] = Field(description="today {action: {used, limit, bonus}}, last_7_days and last_30_days "
                                              "{action: calls}, by_day [{day, action, used}]")
    quota_grants: list[dict[str, Any]] = Field(description="Every grant, newest first (revoked_at set when revoked)")
    saved_search: dict[str, Any] | None = Field(description="Their latest search: saved_at, stream, z_score, ...")
    chats: dict[str, Any] = Field(description="count, last_at")
    audit: list[dict[str, Any]] = Field(description="Admin actions on this user, newest first")
    plan: dict[str, Any] = Field(description="Their plan now: id, name, source (subscription | default), status, ends_at")
    subscriptions: list[dict[str, Any]] = Field(description="Every subscription, newest first")


class Reason(BaseModel):
    reason: str = Field(min_length=3, max_length=500, description="Why: kept in the audit log",
                        examples=["Support ticket #12: wrong limit"])


class RoleChange(Reason):
    role: Literal["admin", "student"]


class Suspension(Reason):
    days: int | None = Field(None, ge=1, le=3650, description="How long; none = until reactivated")


class UsageReset(Reason):
    action: str = Field(examples=["chat"], description="chat | ai_recommendations | research ...")


class QuotaGrantRequest(Reason):
    action: str = Field(examples=["chat"])
    extra: int = Field(ge=1, le=1000, description="Extra calls a day")
    days: int = Field(ge=1, le=90, description="For how many days")


class NotificationCreate(Reason):
    title_en: str = Field(min_length=3, max_length=120)
    body_en: str = Field(min_length=3, max_length=1000)
    title_si: str | None = Field(None, max_length=120, description="Sinhala: title and body together, or neither")
    body_si: str | None = Field(None, max_length=1000)
    title_ta: str | None = Field(None, max_length=120, description="Tamil: title and body together, or neither")
    body_ta: str | None = Field(None, max_length=1000)
    level: Literal["info", "warning"] = "info"


class UserActionResult(BaseModel):
    model_config = ConfigDict(extra="allow")
    done: bool = Field(description="false when nothing needed changing (see notes)")
    user: UserSummary
    notes: list[str] = Field(description="What happened and when it takes effect, in words")


# --- plans and subscriptions --------------------------------------------------------------------------------------
class PlanLimit(BaseModel):
    day: int | None = Field(None, description="Calls a day; null = no daily limit")
    month: int | None = Field(None, description="Calls a month; null = no monthly limit")


class PlanFields(BaseModel):
    name: str | None = Field(None, max_length=60, examples=["Plus"])
    description: str | None = Field(None, max_length=300)
    price_lkr: int | None = Field(None, ge=0, description="Per billing_interval; null = free")
    price_usd: float | None = Field(None, ge=0)
    billing_interval: Literal["month", "year"] | None = None
    limits: dict[str, PlanLimit] | None = Field(None, description="Every paid call: chat, ai_recommendations, research",
                                                 examples=[{"chat": {"day": 150, "month": 3000},
                                                            "ai_recommendations": {"day": 30, "month": None},
                                                            "research": {"day": 10, "month": 100}}])
    active: bool | None = Field(None, description="false = archived: no new subscriptions")
    is_default: bool | None = Field(None, description="true = what students without a subscription get")
    sort: int | None = Field(None, description="Order on a pricing page (low first)")


class PlanCreate(PlanFields):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,29}$", examples=["plus"])
    name: str = Field(max_length=60, examples=["Plus"])
    reason: str = Field(min_length=3, max_length=500)


class PlanUpdate(PlanFields):
    reason: str = Field(min_length=3, max_length=500)


class AdminPlan(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    description: str | None = None
    price_lkr: int | None = None
    price_usd: float | None = None
    billing_interval: str | None = None
    limits: dict[str, PlanLimit]
    active: bool
    is_default: bool
    sort: int
    subscribers: int | None = Field(None, description="Subscriptions that count now")
    created_at: str | None = None
    updated_at: str | None = None


class SubscriptionGrant(Reason):
    plan_id: str = Field(examples=["plus"])
    days: int = Field(ge=1, le=3650, description="How long, from now")
    trial: bool = Field(False, description="Mark it as a trial (status trialing)")


class SubscriptionExtend(Reason):
    days: int = Field(ge=1, le=3650, description="Added to the end (or to today, if it has ended)")


class BillingSummary(BaseModel):
    model_config = ConfigDict(extra="allow")
    default_plan: dict[str, Any]
    subscribers: list[dict[str, Any]] = Field(description="Per plan: by_status counts and total (default plan excluded)")
    total_subscribers: int
    manual: int = Field(description="Of them, granted by an admin")
    ending_in_7_days: list[dict[str, Any]]
    ended_last_30_days: int
    revenue: dict[str, Any] | None = Field(description="null until a payment gateway is connected")
    notes: list[str]


# --- site operations: switches, announcements, costs ---------------------------------------------------------------
class MaintenanceSwitch(Reason):
    on: bool
    message: str | None = Field(None, max_length=300, examples=["Updating the 2025/2026 cut-offs: back by 3 pm."])


class SignupsSwitch(Reason):
    paused: bool


class LanguagesSwitch(Reason):
    si: bool = Field(description="Offer the Sinhala interface")
    ta: bool = Field(description="Offer the Tamil interface")


class FeatureSwitch(Reason):
    paused: bool
    message: str | None = Field(None, max_length=300, description="What students see while it is paused")


class Budget(Reason):
    daily_usd: float | None = Field(None, gt=0, description="AI spend allowed a day (Sri Lanka time); null = none")
    monthly_usd: float | None = Field(None, gt=0, description="AI spend allowed a month; null = none")
    alert_at: list[int] | None = Field(None, description="Alert at these percentages (default 50, 80, 100)")
    auto_pause: list[str] = Field(default_factory=list, description="Features to pause at 100% until the day or "
                                                                    "month resets: chat, ai_recommendations, research")


class AnnouncementCreate(Reason):
    text_en: str = Field(min_length=3, max_length=500)
    text_si: str | None = Field(None, max_length=500)
    text_ta: str | None = Field(None, max_length=500)
    level: Literal["info", "warning"] = "info"
    starts_at: str | None = Field(None, description="ISO time; default now")
    ends_at: str | None = Field(None, description="ISO time; null = until ended")
    dismissible: bool = True


class AnnouncementUpdate(Reason):
    text_en: str | None = Field(None, min_length=3, max_length=500)
    text_si: str | None = Field(None, max_length=500)
    text_ta: str | None = Field(None, max_length=500)
    level: Literal["info", "warning"] | None = None
    starts_at: str | None = None
    ends_at: str | None = None
    dismissible: bool | None = None
    end_now: bool = Field(False, description="Stop showing it now")


class SiteOverview(BaseModel):
    model_config = ConfigDict(extra="allow")
    maintenance: dict[str, Any] = Field(description="value {on, message}, updated_by, updated_at")
    signups: dict[str, Any] = Field(description="value {paused, since}, updated_by, updated_at")
    languages: dict[str, Any] = Field(description="value {si, ta}, updated_by, updated_at")
    features: list[dict[str, Any]] = Field(description="Per paid feature: paused, by (admin | budget), message, until")
    announcements: list[dict[str, Any]] = Field(description="Every announcement, newest first")
    costs: dict[str, Any] = Field(description="today_usd, month_usd, budget, day_percent, month_percent, level "
                                              "(ok | warning | over): show a banner unless ok")
    notes: list[str]


class Costs(BaseModel):
    model_config = ConfigDict(extra="allow")
    days: int
    status: dict[str, Any]
    total_usd: float
    by_day: list[dict[str, Any]]
    by_feature: list[dict[str, Any]]
    by_model: list[dict[str, Any]]
    unpriced_models: list[dict[str, Any]] = Field(description="Models with no price in settings.yaml tracing.prices")
    alerts: list[dict[str, Any]] = Field(description="The budget's alerts and pauses, newest first")
    notes: list[str]


class DeployRequest(BaseModel):
    commit: str = Field(pattern=r"^[0-9a-f]{40}$", description="`pending.newest.commit`, as shown to the admin: "
                                                               "nothing newer is ever deployed unseen")
    migrations_run: bool = Field(False, description="The admin ran `pending.by_hand.migrations` in Supabase. Needed "
                                                    "when that list is not empty")


class Deploy(BaseModel):
    model_config = ConfigDict(extra="allow")
    state: Literal["idle", "requested", "running", "unavailable"] = Field(
        description="unavailable: deploying is not set up on this machine (e.g. a Mac)")
    can_deploy: bool
    why_not: str | None = Field(description="Why Deploy now is off, in words")
    pending: dict[str, Any] | None = Field(description="From the last check: checked_at, error, server and newest "
        "{commit, author, date, title}, up_to_date, commits (newest first, at most 50), commit_count, files_changed, "
        "by_hand {migrations, settings, systemd}, refills_neo4j, longer_build. After an error only checked_at, branch, "
        "nightly_on and error")
    running: dict[str, Any] | None = Field(description="step (fetching | building | refilling | checking | "
                                                       "rolling_back), label, to, started_at, by")
    requested: dict[str, Any] | None = Field(description="Asked for, not started yet: action (check | deploy), by, at")
    last: dict[str, Any] | None = Field(description="The last run: status (deployed | up_to_date | blocked | "
                                                    "rolled_back | failed), message, from, to, at, by (null: the "
                                                    "nightly run, or by hand on the server)")
    history: list[dict[str, Any]] = Field(description="The last 10 runs, newest first (short commit ids)")
    nightly: dict[str, Any] = Field(description="on (null: unknown), next (ISO time of the next 23:00)")
    warnings: list[str]
