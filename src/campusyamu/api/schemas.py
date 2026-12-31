"""Request and response models for the public API (they become the OpenAPI spec at /docs)."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SubjectGrade(BaseModel):
    subject: str = Field(examples=["Combined Mathematics"])
    grade: str = Field("", description="A, B, C, S or F; an empty grade is ignored", examples=["A"])


class RecommendationRequest(BaseModel):
    stream: str = Field(min_length=1, description="One of GET /v1/options `streams`", examples=["Physical Science"])
    al: list[SubjectGrade] = Field(description="Exactly three different A/L subjects (from `al_subjects`)")
    ol: list[SubjectGrade] = Field(default_factory=list, description="O/L Science, English, Mathematics")
    cgt: int = Field(ge=0, le=100, description="Common General Test mark (below the pass mark, no course is "
                                               "eligible)", examples=[40])
    z_score: float | None = Field(None, examples=[1.56])
    admission_district: str = Field(min_length=1, description="One of `districts`", examples=["Kandy"])
    home_district: str | None = Field(None, description="District of the home town (one of `districts`); "
                                                         "needed when a town name is in two districts",
                                      examples=["Gampaha"])
    home_town: str | None = Field(None, description="Home town, from `towns[home_district]`; travel times are "
                                                    "measured from it", examples=["Kotugoda"])
    ds_division: str | None = Field(None, deprecated=True,
                                    description="Old forms only: a home DS division, mapped to its main town")
    preferences: str = Field("", max_length=2000, description="Free-text interests",
                             examples=["engineering, design"])
    use_llm: bool = Field(False, description="Use AI to read the preferences (engine: `preference_engine`; "
                                             "needs `llm_available` or `preference_ai_available`)")
    suggestions: int = Field(20, ge=5, le=50, description="Entries per suggestion list")


    @model_validator(mode="after")
    def _needs_home(self) -> "RecommendationRequest":
        legacy = self.__dict__.get("ds_division")            # plain read: no deprecation warning
        if not (self.home_town or "").strip() and not (legacy or "").strip():
            raise ValueError("home_town is required")
        return self


class RecommendationResponse(BaseModel):
    report: dict[str, Any] = Field(description="Full report: profile, origin, bands, rankings, preferences, ...")
    used_llm: bool


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatCourse(BaseModel):
    """One course row from the recommendations report (send the whole row; extra fields help the answer)."""

    model_config = ConfigDict(extra="allow")
    course_code: str = Field(min_length=1)
    course_name: str = ""


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000, examples=["What are the career prospects?"])
    course: ChatCourse | None = Field(None, description="The course row from the report. Signed in, `uni_code` "
                                                        "is enough: the server takes the row from the saved results")
    uni_code: str | None = Field(None, description="Signed in: the course's UNI code from the saved results",
                                 examples=["008G"])
    student: dict[str, Any] = Field(default_factory=dict,
                                    description="stream, al_results, z_score, admission_district, home, interests")
    history: list[ChatTurn] = Field(default_factory=list, max_length=40,
                                    description="Earlier turns of this course's chat (at most 40)")


class CareerOutlookSummary(BaseModel):
    generated_at: str | None = None
    status: str | None = None
    sources: int = 0
    overall: Any = None


class CareerJob(BaseModel):
    model_config = ConfigDict(extra="allow")
    course: str
    state: Literal["running", "done", "failed"]
    message: str = ""
    started: float | None = None
    finished: float | None = None
    progress: int | None = Field(None, description="0-100, an estimate for the progress circle; 100 = done")


class CareerStatus(BaseModel):
    course: str
    available: bool = Field(description="False when the research keys are missing on the server")
    missing_keys: list[str]
    outlook: CareerOutlookSummary | None = Field(None, description="Cached outlook, if research has run")
    job: CareerJob | None = Field(None, description="Background research job; poll until state != running")


class CareerResearchRequest(BaseModel):
    course: str = Field(min_length=1, description="Exact course name", examples=["Quantity Surveying"])


class CareerResearchResponse(CareerStatus):
    message: str


class ChatSource(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    kind: str
    title: str | None = None
    citation: str | None = None
    links: list[Any] | None = None


class Usage(BaseModel):
    used: int = Field(description="Calls today (Sri Lanka time)")
    limit: int = Field(description="Daily limit; 0 = no limit. Includes `bonus`")
    bonus: int = Field(0, description="Extra calls today from an admin's grant (already in `limit`)")
    month_used: int = Field(0, description="Calls this month (Sri Lanka time)")
    month_limit: int = Field(0, description="Monthly limit of the student's plan; 0 = no monthly limit")


class PlanInfo(BaseModel):
    id: str | None = Field(None, description="free, plus, ... (null: plans not set up; settings.yaml limits apply)")
    name: str | None = None
    source: str = Field(description="subscription | default | settings")
    status: str | None = Field(None, description="The subscription's status: active, trialing, past_due")
    ends_at: str | None = Field(None, description="When the subscription's period ends (no automatic renewal yet)")


class SiteMaintenance(BaseModel):
    on: bool
    message: str | None = Field(None, description="Show it instead of the app while on")


class Announcement(BaseModel):
    id: str
    text_en: str
    text_si: str | None = Field(None, description="Sinhala; fall back to text_en when null")
    text_ta: str | None = Field(None, description="Tamil; fall back to text_en when null")
    level: str = Field(description="info | warning")
    dismissible: bool = Field(description="May the student close it (remember that on the device)")
    starts_at: str
    ends_at: str | None = None


class RecentAnnouncement(Announcement):
    active: bool = Field(description="Showing now; false: ended in the last 30 days")


class Notification(BaseModel):
    id: str
    kind: str = Field(description="message (from an admin) | quota_grant (extra daily calls) | plan (plan changed)")
    level: str = Field(description="info | warning")
    title_en: str
    title_si: str | None = Field(None, description="Sinhala; fall back to title_en when null")
    title_ta: str | None = Field(None, description="Tamil; fall back to title_en when null")
    body_en: str
    body_si: str | None = None
    body_ta: str | None = None
    detail: dict[str, Any] | None = Field(None, description="The facts of an automatic one, to word it in the "
                                          "student's language. quota_grant: action, extra, until. plan: change (given | "
                                          "extended | ended), plan, plan_name, trial, until")
    created_at: str
    read_at: str | None = Field(None, description="null = unread")


class Notifications(BaseModel):
    notifications: list[Notification] = Field(description="Newest first")
    unread_count: int = Field(description="All unread ones, also those past `limit`: the number on the bell")


class NotificationsRead(BaseModel):
    """Exactly one of the two."""

    id: UUID | None = Field(None, description="Mark this one read")
    all: Literal[True] | None = Field(None, description="Mark every one read")

    @model_validator(mode="after")
    def _one_of(self) -> "NotificationsRead":
        if (self.id is None) == (self.all is None):
            raise ValueError('send {"id": "..."} or {"all": true}')
        return self


class UnreadCount(BaseModel):
    unread_count: int


class SiteStatus(BaseModel):
    maintenance: SiteMaintenance
    signups_open: bool = Field(description="false: tell new visitors sign-ups are paused")
    languages: dict[str, bool] = Field(description="en, si, ta: which interface languages to offer")
    paused: dict[str, str] = Field(description="Paused paid features and their message: chat, ai_recommendations, "
                                               "research (disable their buttons and show the message)")
    announcements: list[Announcement] = Field(description="Showing now, warnings first")


class PlanLimit(BaseModel):
    day: int | None = Field(None, description="Calls a day; null = no daily limit")
    month: int | None = Field(None, description="Calls a month; null = no monthly limit")


class Plan(BaseModel):
    id: str
    name: str
    description: str | None = None
    price_lkr: int | None = Field(None, description="Per billing_interval; null = free")
    price_usd: float | None = None
    billing_interval: str | None = Field(None, description="month | year")
    limits: dict[str, PlanLimit] = Field(description="Per paid call: chat, ai_recommendations, research")
    is_default: bool = Field(description="What every student without a subscription gets")


class ChatResponse(BaseModel):
    answer: str
    status: Literal["answered", "partly_answered", "not_in_sources", "out_of_scope"] = Field(
        description="out_of_scope: the question was outside the course / selection-process domain and was refused")
    sources: list[ChatSource]
    career_research: bool = Field(description="True when a cached career outlook was used")
    notes: list[str]
    model: str
    career: CareerStatus | None = Field(None, description="Career research status for this course")
    usage: Usage | None = Field(None, description="Chat questions used today (signed in only)")


class Me(BaseModel):
    user_id: str
    display_name: str | None = Field(None, description="Name from the sign-in (Google profile or sign-up form)")
    first_name: str | None = Field(None, description="First word of display_name, for greetings")
    plan: PlanInfo | None = Field(None, description="The student's plan")
    usage: dict[str, Usage] = Field(description="Use of the paid calls today and this month: chat, ai_recommendations, "
                                                "research")


class ChatSummary(BaseModel):
    uni_code: str
    course_code: str
    course_name: str
    university: str
    messages: int
    created_at: str
    updated_at: str = Field(description="Last message")


class StoredMessage(BaseModel):
    seq: int = Field(description="1, 2, 3 ... within the chat; pass the smallest as `before` to page back")
    role: Literal["user", "assistant"]
    content: str
    sources: list[Any] = Field(description="For answers: the sources shown with it")
    created_at: str


class ChatHistory(BaseModel):
    uni_code: str
    course_code: str
    course_name: str
    university: str
    messages: list[StoredMessage] = Field(description="Oldest first")
    has_more: bool = Field(description="Older messages exist: ask again with before=<first seq>")


class SavedResults(BaseModel):
    form: dict[str, Any] = Field(description="The body sent to POST /v1/recommendations (to fill the form again)")
    report: dict[str, Any] = Field(description="The report it returned (show it again)")
    used_llm: bool
    saved_at: str
    handbook_year: str | None = Field(None, description="The handbook in use now, e.g. 2025/2026")
    out_of_date: bool = Field(False, description="The report is from an older handbook: don't show it, offer to search "
                                                 "again with `form` (that search isn't counted in the AI limit)")


class CourseList(BaseModel):
    uni_codes: list[str] = Field(description="The saved list, in the student's order (most preferred first). "
                                             "Empty before the first save.")
    version: int = Field(description="0 = nothing saved yet, then 1, 2, 3 ... on every change. Send it back as "
                                     "`base_version` with the next save.")
    updated_at: str | None = Field(None, description="When it was last saved; null before the first save")
    not_in_results: list[str] = Field(default_factory=list, description="Codes in the list that the student's latest "
                                      "search no longer contains: show a notice, they stay until removed")


class CourseListSave(BaseModel):
    uni_codes: list[str] = Field(max_length=125, examples=[["008G", "023G"]],
                                 description="The whole list, in order (replaces the saved one). At most 125 "
                                             "Uni-Codes, none twice (handbook), each from the student's results")
    base_version: int = Field(ge=0, description="The `version` the screen last received (0 = nothing saved yet). "
                                                "Another tab or device saving first gives 409.")


class Deleted(BaseModel):
    deleted: str


class DeleteAccount(BaseModel):
    confirm: Literal["DELETE"] = Field(description='Exactly "DELETE": what the student typed to confirm')


class StreamHint(BaseModel):
    model_config = ConfigDict(extra="allow")
    defaults: list[str]
    source: str


class Options(BaseModel):
    streams: list[str]
    stream_hints: dict[str, StreamHint]
    al_subjects: list[str]
    al_grades: list[str]
    ol_subjects: list[str]
    ol_grades: list[str]
    districts: list[str]
    towns: dict[str, list[str]] = Field(description="Home towns per district, for `home_town`")
    llm_available: bool = Field(description="llm.provider key set: course chat and AI feedback work")
    llm_provider: str = Field("openai", description="Language model behind the chat and feedback: openai | gemini | openrouter | groq")
    preference_engine: str = Field("llm", description="AI that reads interests: llm (the llm.provider model) | gemini_decision")
    preference_ai_available: bool = Field(False, description="That engine has its key: `use_llm` works")
    handbook_year: str | None = Field(None, description="The handbook in use now, e.g. 2025/2026. A report whose own "
                                                        "`handbook_year` differs is out of date")


class Health(BaseModel):
    ok: bool
    version: str
    llm_available: bool
    # what the start-up warm-up opened: seconds it took per part, null for a part that failed (the app still works)
    warm: dict[str, float | None] = {}


class ErrorResponse(BaseModel):
    errors: list[str]


class SignUpRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=6, max_length=200)
    name: str = Field("", max_length=120)
    avatar: str = Field("fox", max_length=32)


class SignInRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class AuthUser(BaseModel):
    id: str
    email: str
    name: str = ""
    avatar: str = "fox"


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUser


class SetAvatarRequest(BaseModel):
    avatar: str = Field(min_length=1, max_length=32)
