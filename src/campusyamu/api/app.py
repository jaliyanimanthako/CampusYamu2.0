"""CampusYamu public API (FastAPI), separate from the web front end.

One HTTP API for every client (the web app, the mobile app, anything else).
Interactive docs: /docs  ·  OpenAPI spec: /openapi.json  (both off when CAMPUSYAMU_ENV=production)

    uv run python -m campusyamu.api                 # http://127.0.0.1:8780/docs
    uv run python -m campusyamu.api --host 0.0.0.0 --port 8780

GET  /v1/health                   liveness + whether the language model (llm.provider) is configured
GET  /v1/options                  form values: streams, subjects, grades, districts, towns
GET  /v1/courses                  every course name (for the career-outlook endpoints)
POST /v1/recommendations          run the student pipeline; returns the report
POST /v1/recommendations/stream   the same, as server-sent events: each pipeline step as it finishes, then the report
POST /v1/chat/stream              /v1/chat as server-sent events: the answer's text as it is written, then the result
POST /v1/chat                     one question about one course from the report
GET  /v1/career-outlook?course=   cached career outlook + background research status
POST /v1/career-outlook/research  start career research for one course (runs for minutes; poll the GET)
GET  /v1/me                       the signed-in student: name for greetings, today's use of the paid calls
DELETE /v1/me                     delete the account and everything kept about the student
GET  /v1/me/results               their latest search: the form and the report (saved by /recommendations)
GET  /v1/me/list                  their saved list of courses (the final list, in their order)
PUT  /v1/me/list                  replace the whole list (carries the version it started from: 409 if stale)
DELETE /v1/me/list                clear the list
GET  /v1/me/chats                 their course chats (newest first)
GET  /v1/me/chats/{uni_code}      one chat's messages (paged with ?before=)
DELETE /v1/me/chats/{uni_code}    delete one chat (its messages and summary)

Errors always look like {"errors": ["..."]}. When SUPABASE_URL is set, every /v1
endpoint except /v1/health needs `Authorization: Bearer <Supabase access token>` of a
signed-in student (api/auth.py); /v1/chat then keeps that student's chat memory.
"""

from __future__ import annotations

import asyncio
import json
import os
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Callable

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException as StarletteHTTPException

from campusyamu.core import edition, settings, tracing

from . import schemas as s
from .account_status import AccountStatusCheck
from .auth import AccountExistsError, AuthError, LocalAuthStore, SupabaseAuth
from .live import LiveSite
from .rate_limit import RateLimiter

try:
    VERSION = version("campusyamu")
except PackageNotFoundError:  # running from a source checkout without install
    VERSION = "0.0.0"

ERRORS = {code: {"model": s.ErrorResponse} for code in (400, 401, 404, 409, 422, 429, 500, 502)}
_bearer = HTTPBearer(auto_error=False, description="Supabase access token of the signed-in student")


def _default_service():
    from .service import AdvisorService  # heavy import: graph, SQLite, Neo4j clients

    return AdvisorService()


def cors_origins() -> list[str]:
    env = os.getenv("API_CORS_ORIGINS")
    if env:
        return [o.strip() for o in env.split(",") if o.strip()]
    return list(
        settings.get(
            "api.cors_origins",
            ["http://127.0.0.1:8770", "http://localhost:8770", "http://127.0.0.1:5173", "http://localhost:5173"],
        )
    )


def current_user(request: Request,
                 credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str | None:
    """The signed-in student's id; None when sign-in is off and no local token was sent."""

    auth: SupabaseAuth = request.app.state.auth
    if not auth.enabled:
        if credentials is None:
            return None
        local_auth: LocalAuthStore | None = request.app.state.local_auth
        if local_auth is None:
            raise StarletteHTTPException(401, "Sign-in is not set up on this server")
        try:
            user = local_auth.user_id(credentials.credentials)
        except AuthError as exc:
            raise StarletteHTTPException(401, str(exc)) from exc
    else:
        if credentials is None:
            raise StarletteHTTPException(401, "Sign in first: send Authorization: Bearer <Supabase access token>")
        try:
            user = auth.user_id(credentials.credentials)
        except AuthError as exc:
            raise StarletteHTTPException(401, str(exc)) from exc
    if request.app.state.account_status.deleted(user):
        raise StarletteHTTPException(401, "This account has been deleted")
    if message := request.app.state.account_status.blocked(user):
        raise StarletteHTTPException(403, message)
    site = getattr(request.app.state.service.app, "site", None)
    since = site.signups_paused_since() if site is not None else None
    if since and request.app.state.account_status.created_after(user, since):
        raise StarletteHTTPException(403, "New sign-ups are paused right now. Please try again later.")
    return user


def not_in_maintenance(request: Request) -> None:
    """503 with the admin's message while maintenance is on (the admin panel's switch; api/site.py)."""

    site = getattr(request.app.state.service.app, "site", None)
    if site is not None and (message := site.maintenance()):
        raise StarletteHTTPException(503, message)


def current_profile(request: Request,
                    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict[str, str | None]:
    """The signed-in student's name from the verified token (display_name, first_name); None values if absent."""

    empty: dict[str, str | None] = {"display_name": None, "first_name": None}
    if credentials is None:
        return empty
    auth: SupabaseAuth = request.app.state.auth
    source: Any = auth if auth.enabled else request.app.state.local_auth
    try:
        return source.profile(credentials.credentials)
    except AuthError:
        return empty            # current_user has already rejected a bad token


def rate_limit(kind: str) -> Callable[..., None]:
    """A dependency counting this request against the student's per-minute limit of `kind` (api/rate_limit.py)."""

    def check(request: Request, user: str | None = Depends(current_user)) -> None:
        key = f"user:{user}" if user else f"ip:{request.client.host if request.client else 'unknown'}"
        wait = request.app.state.rate_limiter.hit(kind, key)
        if wait is not None:
            raise StarletteHTTPException(429, f"Too many requests. Please wait {wait} seconds and try again.",
                                         headers={"Retry-After": str(wait)})

    return check


def signed_in_user(user: str | None = Depends(current_user)) -> str:
    """For /v1/me...: these need sign-in even on a development server without it."""

    if user is None:
        raise StarletteHTTPException(400, "Sign-in is off on this server (no SUPABASE_URL), so there is no account")
    return user


LANES = ("search", "chat", "account")


class Service:
    """Runs the service's calls in three lanes, so one kind of wait never holds up the others:

        search   1 thread: searches (and start-up). The pipeline's SQLite connections are bound to this thread.
        chat     api.lanes.chat threads (4): the course chat and starting career research, which wait seconds
                 for the AI; a slow answer no longer stops everyone else's pages
        account  api.lanes.account threads (8): the student's own pages (me, saved results, list, chats, plans,
                 career section, site status): quick database reads that can run side by side

    Only the search lane may touch the course finder; the others use the database (thread-safe), files and the AI."""

    def __init__(self, factory: Callable[[], Any]) -> None:
        self.factory = factory
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="campusyamu-api")    # the search lane
        self.lanes = {
            "search": self.executor,
            "chat": ThreadPoolExecutor(max_workers=max(1, int(settings.get("api.lanes.chat", 4))),
                                       thread_name_prefix="campusyamu-chat-lane"),
            "account": ThreadPoolExecutor(max_workers=max(1, int(settings.get("api.lanes.account", 8))),
                                          thread_name_prefix="campusyamu-account-lane"),
        }
        self.app: Any = None

    async def call(self, fn: Callable[..., Any], *args: Any, lane: str = "search") -> Any:
        return await asyncio.get_running_loop().run_in_executor(self.lanes[lane], partial(fn, *args))

    async def start(self) -> None:
        self.app = await self.call(self.factory)
        warm = getattr(self.app, "warm_up", None)
        if callable(warm):                                    # connections open before the first student asks
            try:
                await self.call(warm)
            except Exception:                                 # never keep the API from starting
                traceback.print_exc()

    async def stop(self) -> None:
        if self.app is not None:
            def close() -> None:
                flush = getattr(self.app, "flush", None)
                if callable(flush):                               # searches still being saved
                    flush()
                for part in (getattr(self.app, "finder", None), getattr(self.app, "chat", None)):
                    if part is not None and hasattr(part, "close"):
                        part.close()
            await self.call(close)
        for executor in self.lanes.values():
            executor.shutdown(wait=False)


def _reply(response: Response, status: int, data: dict[str, Any]) -> Any:
    if status >= 400:
        return JSONResponse(status_code=status, content=data)
    response.status_code = status
    return data


def create_app(service_factory: Callable[[], Any] | None = None, auth: SupabaseAuth | None = None) -> FastAPI:
    service = Service(service_factory or _default_service)
    live = settings.production()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await service.start()
        try:
            yield
        finally:
            await live_site.stop()
            await service.stop()
            tracing.flush()                             # send buffered Langfuse traces

    app = FastAPI(
        title="PodiGuide API",
        version=VERSION,
        summary="Course recommendations, course chat and career outlooks for Sri Lankan state universities "
                f"(UGC {edition.academic_year()} handbook).",
        lifespan=lifespan,
        responses=ERRORS,
        # the live server doesn't hand out a map of its endpoints; the docs are for development
        **({"docs_url": None, "redoc_url": None, "openapi_url": None} if live else {}),
    )
    app.state.service = service

    async def read_site() -> dict[str, Any] | None:
        refresh = getattr(service.app, "refresh_site", None)
        return await service.call(refresh, lane="account") if callable(refresh) else None

    live_site = app.state.live_site = LiveSite(read_site)
    app.state.auth = auth or SupabaseAuth()
    if settings.production():
        # production: Supabase accounts only (one stable user id for plans and payments), no local accounts, and
        # never the Supabase secret key: it belongs to the admin API alone (.env.admin)
        if not app.state.auth.enabled:
            raise RuntimeError("CAMPUSYAMU_ENV=production needs SUPABASE_URL: local accounts are for development only")
        if os.getenv("SUPABASE_SECRET_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY"):
            raise RuntimeError("The student API must not have SUPABASE_SECRET_KEY: keep it in .env.admin, which only "
                               "the admin API loads")
        app.state.local_auth = None
    else:
        app.state.local_auth = LocalAuthStore()

    def account_store() -> Any:
        memory = getattr(service.app, "memory", None)            # the same store as the chats and usage
        return memory.store if memory is not None else None

    app.state.account_status = AccountStatusCheck(account_store)
    app.state.rate_limiter = RateLimiter.from_settings()
    app.add_middleware(CORSMiddleware, allow_origins=cors_origins(), allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
                       allow_headers=["Content-Type", "Authorization"])

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"errors": [str(exc.detail)]},
                            headers=getattr(exc, "headers", None))      # e.g. Retry-After on a 429

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for err in exc.errors():
            loc = ".".join(str(p) for p in err.get("loc", ()) if p not in ("body", "query"))
            errors.append(f"{loc}: {err.get('msg')}" if loc else str(err.get("msg")))
        return JSONResponse(status_code=422, content={"errors": errors})

    @app.exception_handler(Exception)
    async def server_error(_: Request, exc: Exception) -> JSONResponse:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"errors": ["Internal server error"]})

    @app.get("/", include_in_schema=False)
    async def root() -> Response:
        return JSONResponse({"name": "PodiGuide API"}) if live else RedirectResponse("/docs")

    def local_accounts() -> LocalAuthStore:
        if app.state.local_auth is None:
            raise StarletteHTTPException(404, "Local accounts are off on this server: sign in with Supabase")
        return app.state.local_auth

    public = APIRouter(prefix="/v1", tags=["meta"])
    v1 = APIRouter(prefix="/v1", dependencies=[Depends(not_in_maintenance), Depends(current_user),
                                               Depends(rate_limit("all"))])
    busy = [Depends(rate_limit("busy"))]              # the calls that keep the worker busy for a second or more

    @public.get("/health", response_model=s.Health)
    async def health() -> dict[str, Any]:
        web = service.app
        return {"ok": web is not None, "version": VERSION,
                "llm_available": bool(web and web.options.get("llm_available")),
                "warm": dict(getattr(web, "warm", None) or {})}

    @public.get("/site", response_model=s.SiteStatus)
    async def site_status() -> Any:
        """What the app should show about the site, without sign-in: maintenance (with the message), whether
        sign-ups are open, which languages to offer, paused features (with their messages), and the announcements
        showing now (warnings first). Read it at app start and every few minutes; it is cached on the server for 30 s."""
        web = service.app
        return await service.call(web.site_status, lane="account") if web is not None and hasattr(web, "site_status") else {
            "maintenance": {"on": False, "message": None}, "signups_open": True,
            "languages": {"en": True, "si": True, "ta": True}, "paused": {}, "announcements": []}

    @public.get("/site/live", response_class=StreamingResponse,
                responses={200: {"content": {"text/event-stream": {}},
                                 "description": "Server-sent events: `site` now and at every change"}})
    async def site_live() -> StreamingResponse:
        """GET /v1/site as an open line (`text/event-stream`, for the browser's EventSource): the status when it opens,
        then again within about 3 seconds of every change, so announcements show without a refresh.

            event: site
            data: {the same object as GET /v1/site}

        No sign-in. 503 when too many lines are open or the server is stopping: use GET /v1/site and try again later."""
        if live_site.full():
            raise StarletteHTTPException(503, "No open line free right now: use GET /v1/site")
        return StreamingResponse(live_site.events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @public.get("/announcements", response_model=list[s.RecentAnnouncement], dependencies=[Depends(not_in_maintenance)])
    async def announcements() -> Any:
        """The announcements showing now and those that ended in the last 30 days, newest first (at most 50), for the
        app's announcements list. No sign-in; cached on the server for 30 s. The banners use GET /v1/site."""
        web = service.app
        return await service.call(web.announcements, lane="account") if hasattr(web, "announcements") else []

    @public.post("/auth/signup", response_model=s.AuthResponse, status_code=201, tags=["auth"],
                 dependencies=[Depends(not_in_maintenance)])
    async def auth_signup(body: s.SignUpRequest) -> dict[str, Any]:
        """Create a local student account (when Supabase Auth is not configured)."""
        try:
            return local_accounts().signup(body.email, body.password, body.name, body.avatar)
        except AccountExistsError as exc:
            raise StarletteHTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise StarletteHTTPException(422, str(exc)) from exc

    @public.post("/auth/signin", response_model=s.AuthResponse, tags=["auth"], dependencies=[Depends(not_in_maintenance)])
    async def auth_signin(body: s.SignInRequest) -> dict[str, Any]:
        """Sign in with a local student account (when Supabase Auth is not configured)."""
        try:
            return local_accounts().signin(body.email, body.password)
        except AuthError as exc:
            raise StarletteHTTPException(401, str(exc)) from exc

    @v1.post("/auth/avatar", response_model=s.AuthUser, tags=["auth"])
    async def auth_set_avatar(body: s.SetAvatarRequest, user: str = Depends(signed_in_user)) -> dict[str, Any]:
        """Set the local student's avatar once after account creation."""
        try:
            return local_accounts().set_avatar(user, body.avatar)
        except AccountExistsError as exc:
            raise StarletteHTTPException(409, str(exc)) from exc
        except AuthError as exc:
            raise StarletteHTTPException(401, str(exc)) from exc

    @public.get("/plans", response_model=list[s.Plan], tags=["account"])
    async def plans() -> Any:
        """The plans on offer, for a pricing page: name, prices, and per-day / per-month limits of each paid call.
        No sign-in needed. GET /v1/me says which plan the student is on."""
        return await service.call(service.app.plans, lane="account")

    @v1.get("/options", response_model=s.Options, tags=["form"])
    async def options() -> dict[str, Any]:
        """Values for the student form. Load once at app start."""
        return {**service.app.options, "handbook_year": edition.academic_year()}

    @v1.get("/courses", response_model=list[str], tags=["form"])
    async def courses() -> list[str]:
        return sorted(service.app.course_names)

    @v1.post("/recommendations", response_model=s.RecommendationResponse, tags=["recommendations"],
             dependencies=busy)
    async def recommendations(body: s.RecommendationRequest, response: Response,
                              user: str | None = Depends(current_user)) -> Any:
        """Eligible courses in bands plus ranked suggestions. Takes ~1 s, or 20–40 s with `use_llm`."""
        status, data = await service.call(service.app.run, body.model_dump(), user)
        return _reply(response, status, data)

    def sse_response(work: Callable[[Callable[[str, dict[str, Any]], None]], Any],
                     lane: str = "search") -> StreamingResponse:
        """Run `work(send)` on the worker thread; every send(event, data) becomes one server-sent event,
        and the (status, data) it returns becomes the final `result` event: data plus `http_status`
        (a separate field, since the chat result has its own `status`)."""

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()

        def send(kind: str, data: dict[str, Any]) -> None:          # called on the worker thread
            loop.call_soon_threadsafe(queue.put_nowait, (kind, data))

        async def run() -> None:
            try:
                status, data = await service.call(work, send, lane=lane)
                result = {**data, "http_status": status}
            except Exception:                                     # report it in the stream; keep the server up
                traceback.print_exc()                             # the details go to the server log only
                result = {"http_status": 500, "errors": ["Something went wrong. Please try again."]}
            await queue.put(("result", result))

        task = asyncio.create_task(run())

        async def events():
            # If the client disconnects, the work still finishes on the worker thread (results are saved).
            while True:
                kind, data = await queue.get()
                yield f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"
                if kind == "result":
                    break
            await task

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @v1.post("/recommendations/stream", tags=["recommendations"], response_class=StreamingResponse,
             dependencies=busy,
             responses={200: {"content": {"text/event-stream": {}},
                              "description": "Server-sent events: `progress` per finished step, then one `result`"}})
    async def recommendations_stream(body: s.RecommendationRequest,
                                     user: str | None = Depends(current_user)) -> StreamingResponse:
        """POST /v1/recommendations with live progress, for the analysing screen. Same input, limits and saving.

        The response is `text/event-stream`:

            event: progress
            data: {"step": "eligibility", "status": "done", "courses_checked": 126, "eligible": 55}

        `step` is eligibility, travel, zscore, interests or ranking; `status` is running, done or skipped
        (zscore also sends `done` and `total` courses). It ends with exactly one

            event: result
            data: {"http_status": 200, "report": {...}, "used_llm": false}  (or {"http_status": 400, "errors": [...]})
        """
        form = body.model_dump()
        return sse_response(lambda send: service.app.run(form, user, lambda event: send("progress", event)))

    @v1.post("/chat", response_model=s.ChatResponse, tags=["chat"], dependencies=busy)
    async def chat(body: s.ChatRequest, response: Response, user: str | None = Depends(current_user)) -> Any:
        """Answer one question about one course, from the handbook and the student's results.

        Send `course` as the course row from the recommendations report. Signed in, the server keeps
        the chat (memory per student and course) and `history` is ignored; with sign-in off, send the
        earlier turns in `history`. If `career.job.state` is `running`, poll GET /v1/career-outlook.
        """
        status, data = await service.call(service.app.ask, body.model_dump(), user, lane="chat")
        return _reply(response, status, data)

    @v1.post("/chat/stream", tags=["chat"], response_class=StreamingResponse, dependencies=busy,
             responses={200: {"content": {"text/event-stream": {}},
                              "description": "Server-sent events: `token` pieces of the answer, then one `result`"}})
    async def chat_stream(body: s.ChatRequest, user: str | None = Depends(current_user)) -> StreamingResponse:
        """POST /v1/chat, with the answer streamed as it is written. Same input, limits, memory and result.

        The response is `text/event-stream`:

            event: token
            data: {"text": "Yes, Architecture at Moratuwa needs an aptitude test [S1]"}

        (append each `text` in order), then exactly one

            event: result
            data: {"http_status": 200, "answer": "...", "status": "answered", "sources": [...], ...}

        with the same fields as POST /v1/chat plus `http_status` (or {"http_status": 4xx, "errors": [...]}). Use `result.answer` as
        the final text. A message outside the chat's scope gets its refusal in the result with no tokens.
        """
        payload = body.model_dump()
        return sse_response(lambda send: service.app.ask(payload, user, lambda text: send("token", {"text": text})),
                            lane="chat")

    @v1.get("/career-outlook", response_model=s.CareerStatus, tags=["career"])
    async def career_outlook(course: str = Query(min_length=1, examples=["Quantity Surveying"])) -> Any:
        """Cached career outlook and research-job status for one course. Poll every few seconds while running."""
        return await service.call(service.app.career, course, lane="account")

    @v1.post("/career-outlook/research", response_model=s.CareerResearchResponse, status_code=202,
             dependencies=busy,
             tags=["career"])
    async def career_research(body: s.CareerResearchRequest, response: Response,
                              user: str | None = Depends(current_user)) -> Any:
        """Start web research for one course in the background (paid; minutes). 409 if another is running."""
        status, data = await service.call(service.app.start_career, body.model_dump(), user, lane="chat")
        return _reply(response, status, data)

    @v1.get("/me", response_model=s.Me, tags=["account"])
    async def me(user: str = Depends(signed_in_user),
                 profile: dict[str, str | None] = Depends(current_profile)) -> Any:
        """The signed-in student: their name for greetings (first_name is the first word of display_name, e.g.
        "Jaliya" from "Jaliya Nimantha"; null when the sign-in has no name) and today's use of the paid calls
        (limits reset at midnight, Sri Lanka time)."""
        return {**await service.call(service.app.me, user, lane="account"), **profile}

    @v1.delete("/me", response_model=s.Deleted, tags=["account"],
               responses={403: {"model": s.ErrorResponse, "description": "A suspended or an admin account"},
                          503: {"model": s.ErrorResponse, "description": "Not possible on this server"}})
    async def delete_me(body: s.DeleteAccount, response: Response, user: str = Depends(signed_in_user)) -> Any:
        """Delete the student's own account for good: the sign-in, results, list, chats, remembered facts and usage.
        It can't be undone. Afterwards their token gets 401, so sign out in the app. They may sign up again with the
        same email, as a new student."""
        accounts = app.state.account_status
        accounts.mark_deleted(user)                       # first: no other request of theirs starts meanwhile
        try:
            supabase = app.state.auth.enabled
            status, data = await service.call(service.app.delete_account, user, supabase, lane="account")
            if status < 400 and not supabase:
                local_accounts().delete(user)
        except BaseException:
            accounts.mark_deleted(user, False)
            raise
        if status >= 400:
            accounts.mark_deleted(user, False)
        return _reply(response, status, data)

    @v1.get("/me/results", response_model=s.SavedResults, tags=["account"])
    async def my_results(response: Response, user: str = Depends(signed_in_user)) -> Any:
        """The student's latest search (saved by POST /v1/recommendations): fill the form and show the report
        again after a reload or on another device. 404 before the first search."""
        status, data = await service.call(service.app.results, user, lane="account")
        return _reply(response, status, data)

    @v1.get("/me/list", response_model=s.CourseList, tags=["account"])
    async def my_list(user: str = Depends(signed_in_user)) -> Any:
        """The student's saved list of courses, in their order. Never 404: before the first save it is empty with
        `version` 0. `not_in_results` names codes that a newer search no longer contains."""
        return await service.call(service.app.course_list, user, lane="account")

    @v1.put("/me/list", response_model=s.CourseList, tags=["account"],
            responses={409: {"description": "Saved elsewhere since `base_version`: `errors` plus `current`, "
                                            "the list to show now"}})
    async def save_my_list(body: s.CourseListSave, response: Response, user: str = Depends(signed_in_user)) -> Any:
        """Replace the whole list (the order is the student's preference order). Send `base_version` = the version
        last received (0 for a first save); a save from a stale screen gets 409 with the current list in `current`.
        Sending the saved list again changes nothing. 400: a code not in the student's results, a repeated code, or
        more than 125 codes (the UGC application's limit). Free: no daily limit."""
        status, data = await service.call(service.app.save_course_list, user, body.model_dump(), lane="account")
        return _reply(response, status, data)

    @v1.delete("/me/list", response_model=s.Deleted, tags=["account"])
    async def delete_my_list(user: str = Depends(signed_in_user)) -> Any:
        """Clear the saved list (also fine when none is saved)."""
        status, data = await service.call(service.app.delete_course_list, user, lane="account")
        return data

    @v1.get("/me/notifications", response_model=s.Notifications, tags=["account"])
    async def my_notifications(user: str = Depends(signed_in_user), limit: int = Query(50, ge=1, le=100)) -> Any:
        """The student's notifications, newest first, and how many are unread. Read-only for students: only admins
        (and the admin actions themselves) create them."""
        return await service.call(service.app.notifications, user, limit, lane="account")

    @v1.post("/me/notifications/read", response_model=s.UnreadCount, tags=["account"])
    async def read_my_notifications(body: s.NotificationsRead, response: Response,
                                    user: str = Depends(signed_in_user)) -> Any:
        """Mark one notification read (`{"id": "..."}`) or all (`{"all": true}`); returns the new unread count.
        Marking a read one again changes nothing. 404: the student has no such notification."""
        status, data = await service.call(service.app.read_notifications, user, str(body.id) if body.id else None,
                                          lane="account")
        return _reply(response, status, data)

    @v1.get("/me/chats", response_model=list[s.ChatSummary], tags=["account"])
    async def my_chats(user: str = Depends(signed_in_user)) -> Any:
        """The student's course chats, most recent first. Open one with GET /v1/me/chats/{uni_code}."""
        return await service.call(service.app.chats, user, lane="account")

    @v1.get("/me/chats/{uni_code}", response_model=s.ChatHistory, tags=["account"])
    async def my_chat(uni_code: str, response: Response, user: str = Depends(signed_in_user),
                      before: int | None = Query(None, ge=1, description="Only messages with a smaller seq"),
                      limit: int = Query(50, ge=1, le=200)) -> Any:
        """One course chat's saved messages (newest `limit`, oldest first): show them when the chat opens."""
        status, data = await service.call(service.app.chat_history, user, uni_code, before, limit, lane="account")
        return _reply(response, status, data)

    @v1.delete("/me/chats/{uni_code}", response_model=s.Deleted, tags=["account"])
    async def delete_my_chat(uni_code: str, response: Response, user: str = Depends(signed_in_user)) -> Any:
        """Delete one course chat for good: its messages and summary. Student facts stay."""
        status, data = await service.call(service.app.delete_chat, user, uni_code, lane="account")
        return _reply(response, status, data)

    app.include_router(public)
    app.include_router(v1)
    return app
