"""CampusYamu admin API (FastAPI): the admin's side of the app, separate from the student API.

It runs as its own process (default http://127.0.0.1:8790), never inside the student API: its actions spend
money (OpenAI), put a new handbook live and switch editions, and a handbook update runs for minutes while it
rewrites the files the student API reads. The logic lives in campusyamu.admin_panel (workflow, publish, review,
usage); these routes only call it. Same conventions as the student API: errors are {"errors": ["..."]},
interactive docs at /docs, the spec at /admin/v1/openapi.json.

    uv run python -m campusyamu.admin_api            # make admin-api  ->  http://127.0.0.1:8790/docs

GET /admin/v1/health    up, version, live edition, how admins sign in (no sign-in needed)
GET /admin/v1/auth/config  what a sign-in page needs: Supabase URL + publishable key (no sign-in needed)
GET /admin/v1/me        the signed-in admin
GET /admin/v1/status    where a yearly update is (?year=2025_2026; default: the newest)
GET /admin/v1/review    everything waiting for your decision (?year=2025_2026)
POST /admin/v1/review/findings/{id}      {verdict: real|ok, note}       (id URL-encoded: it contains '#')
POST /admin/v1/review/rules/{id}         {decision: approved|rejected, note}
POST /admin/v1/review/categories/{code}  confirm a new course's drafted interest marks
POST /admin/v1/books?name=x.pdf          upload a handbook PDF (the body is the file; 201)
GET  /admin/v1/books                     the uploaded PDFs, newest first
POST /admin/v1/runs                      start | continue | go_live an update (202, one run at a time)
GET  /admin/v1/runs/current              the running or last run
GET  /admin/v1/runs/{id}?since=0         one run, with its output lines from `since`
GET  /admin/v1/runs/{id}/events          its output live (server-sent events: line ... then done)
GET  /admin/v1/editions                  the live edition and the saved ones
POST /admin/v1/editions/{name}/switch    put a saved edition live (a run; the live one is saved first)
GET  /admin/v1/usage?days=30&year=       usage & costs from Langfuse
GET  /admin/v1/deploy                    what the server runs, what is new on uat/all, the last deploys
POST /admin/v1/deploy/check, /deploy     ask the server to look for changes / to deploy them
GET  /admin/v1/audit?limit=100           what admins did, newest first
Every change is written to data/admin_audit.log (audit.py).

Every endpoint but /health and /auth/config needs an admin: `Authorization: Bearer <ADMIN_TOKEN or a Supabase token of an account
with app_metadata.role "admin">`; without either set up, only requests from this machine (admin_api/auth.py).
"""

from __future__ import annotations

import asyncio
import json
import os
import traceback
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from campusyamu.core import edition, settings

from . import audit, books
from . import schemas as s
from .auth import Admin, AdminAuth, AdminAuthError
from .deploys import DeployRefused, Deploys
from .runs import Runs
from .supabase_admin import SupabaseAdmin
from .plans_admin import PlanAdmin
from .site_admin import SiteAdmin
from .users import AdminRecheck, UserAdmin, UserAdminError

# tables the admin panel reads or writes in the shared database (supabase/migrations/ creates them in Postgres)
REQUIRED_TABLES = ("daily_usage", "student_results", "chat_conversations", "admin_audit", "account_status",
                   "quota_grants", "plans", "subscriptions", "app_flags", "announcements", "llm_spend", "student_lists",
                   "search_prints", "notifications")

try:
    from importlib.metadata import PackageNotFoundError, version

    VERSION = version("campusyamu")
except PackageNotFoundError:  # running from a source checkout without install
    VERSION = "0.0.0"

PREFIX = "/admin/v1"
ERRORS = {code: {"model": s.ErrorResponse} for code in (400, 401, 403, 404, 409, 422, 500)}
YEAR = r"^\d{4}_\d{4}$"
EDITION = r"^\d{4}_\d{4}__\d{8}-\d{6}(-\d+)?$"
_bearer = HTTPBearer(auto_error=False, description="ADMIN_TOKEN, or the Supabase access token of an admin account")


def current_admin(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Admin:
    """The admin making the request; 401 when not signed in, 403 when signed in but not an admin."""

    auth: AdminAuth = request.app.state.auth
    try:
        admin = auth.check(credentials.credentials if credentials else None,
                           request.client.host if request.client else None)
    except AdminAuthError as exc:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        raise HTTPException(status_code=exc.status, detail=exc.message, headers=headers) from exc
    if admin.via == "supabase" and (refused := request.app.state.admin_recheck.refused(admin.id)):
        raise HTTPException(status_code=403, detail=refused)    # removed or suspended since the token was issued
    return admin


def cors_origins() -> list[str]:
    """Browser origins allowed to call the admin API: none unless set (ADMIN_API_CORS_ORIGINS in .env wins)."""

    env = os.getenv("ADMIN_API_CORS_ORIGINS")
    if env:
        return [o.strip() for o in env.split(",") if o.strip()]
    return list(settings.get("admin_api.cors_origins", []) or [])


def create_app(auth: AdminAuth | None = None, runs: Runs | None = None, store: Any = None,
               user_admin: Any = None, deploys: Deploys | None = None) -> FastAPI:
    """`store`: the database shared with the student API (memory.store.open_store(); the entry point passes it).
    Without one (tests, a bare create_app()) the audit log stays in data/admin_audit.log and user data is off.
    `user_admin`: Supabase's admin endpoints (supabase_admin.SupabaseAdmin, needs SUPABASE_SECRET_KEY)."""

    app = FastAPI(
        title="CampusYamu admin API",
        version=VERSION,
        summary="The yearly handbook update (PDF to live), its review, saved editions and usage & costs.",
        responses=ERRORS,
        docs_url="/docs",
        openapi_url=f"{PREFIX}/openapi.json",
    )
    app.state.auth = auth or AdminAuth()
    app.state.runs = manager = runs or Runs()
    app.state.store = store
    app.state.user_admin = user_admin if user_admin is not None else SupabaseAdmin()
    app.state.users = UserAdmin(store, app.state.user_admin)
    app.state.plans = PlanAdmin(store, app.state.users)
    app.state.site = SiteAdmin(store)
    app.state.deploys = deploys or Deploys()
    app.state.admin_recheck = AdminRecheck(store)
    if store is not None:
        audit.configure(store)
    origins = cors_origins()
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "OPTIONS"],
                           allow_headers=["Content-Type", "Authorization"])

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"errors": [str(exc.detail)]},
                            headers=getattr(exc, "headers", None))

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
    async def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    meta = APIRouter(prefix=PREFIX, tags=["meta"])
    signed_in = [Depends(current_admin)]
    account = APIRouter(prefix=PREFIX, tags=["meta"], dependencies=signed_in)
    update = APIRouter(prefix=PREFIX, tags=["handbook update"], dependencies=signed_in)

    @meta.get("/health", response_model=s.Health)
    def health() -> dict[str, Any]:
        return {"ok": True, "version": VERSION, "live_year": edition.academic_year(), "sign_in": app.state.auth.mode,
                "database": store.kind if store is not None else None,
                "user_admin": app.state.user_admin.enabled}

    @meta.get("/auth/config", response_model=s.AuthConfig)
    def auth_config() -> dict[str, Any]:
        """For the admin sign-in page: sign in with `supabase.createClient(supabase_url, supabase_key)` and
        `auth.signInWithPassword({email, password})`, then send `Authorization: Bearer <session.access_token>`
        on every call. Then call GET /me: 403 means the account is not an admin. Public values only."""

        return app.state.auth.page_config()

    @account.get("/setup", response_model=s.Setup)
    def setup() -> dict[str, Any]:
        """Is everything the admin panel needs set up? Checks the database (and that its tables exist: a Supabase
        migration not run shows up here), the Supabase secret key (one tiny read from Supabase), admin sign-in and
        production mode. `problems` lists what to fix, in words."""

        problems: list[str] = []
        db: dict[str, Any] = {"kind": None, "reachable": False, "missing_tables": []}
        if store is None:
            problems.append("No database: start the admin API with `python -m campusyamu.admin_api` (make admin-api)")
        else:
            db["kind"] = store.kind
            try:
                db["missing_tables"] = store.missing_tables(list(REQUIRED_TABLES))
                db["reachable"] = True
            except Exception as exc:
                problems.append(f"The database can't be reached: {exc}")
            if db["missing_tables"]:
                problems.append("Run the Supabase migrations in supabase/migrations/ (SQL Editor); missing tables: "
                                + ", ".join(db["missing_tables"]))
            if settings.production() and store.kind != "postgres":
                problems.append("Production uses SQLite: set SUPABASE_DB_URL")
        user_admin = app.state.user_admin
        key = "not set"
        if user_admin.enabled:
            key = user_admin.check()
            if key != "ok":
                problems.append(f"SUPABASE_SECRET_KEY doesn't work: {key}")
        else:
            problems.append("SUPABASE_SECRET_KEY is not set (in .env.admin): needed to change roles and suspend accounts")
        sign_in = app.state.auth.mode
        if "supabase" not in sign_in:
            problems.append("Admin sign-in with Supabase is off (SUPABASE_URL)")
        from campusyamu.core import tracing

        return {"production": settings.production(), "sign_in": sign_in, "database": db, "user_admin": key,
                "ready": not problems, "problems": problems, "tracing": tracing.connection()}

    @account.get("/me", response_model=s.AdminUser)
    def me(admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        return {"id": admin.id, "via": admin.via, "email": admin.email}

    @update.get("/status", response_model=s.Status, response_model_exclude_none=False)
    def status(year: str | None = Query(None, description="The update, e.g. 2025_2026 (default: the newest)",
                                        pattern=r"^\d{4}_\d{4}$")) -> dict[str, Any]:
        from campusyamu.admin_panel import ui_api

        return ui_api.status(year)

    review = APIRouter(prefix=f"{PREFIX}/review", tags=["review"], dependencies=signed_in)
    year_q = Query(description="The update, e.g. 2025_2026", pattern=YEAR)

    def call(fn, *args):
        """Run an admin_panel action: unknown things are 404, refusals (e.g. a rule that fails a check) 409."""

        from campusyamu.admin_panel import ui_api

        reason = manager.busy()
        if reason and fn is not ui_api._state:                    # no decisions while a step changes the build
            raise HTTPException(status_code=409, detail=f"{reason}. Decide when it has finished.")
        try:
            return fn(*args)
        except ui_api.NotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @review.get("", response_model=s.Review)
    def get_review(year: str = year_q) -> dict[str, Any]:
        """The AI-reader findings to tick, the rules written by the AI to approve, and new courses' interest
        categories to confirm. The first call after a build can take about half a minute (cached after)."""

        from campusyamu.admin_panel import ui_api

        call(ui_api._state, year)
        return ui_api.review(year)

    @review.post("/findings/{finding_id:path}", response_model=s.Done)
    def tick_finding(finding_id: str, body: s.FindingDecision, year: str = year_q,
                     admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        from campusyamu.admin_panel import ui_api

        out = call(ui_api.ack, year, finding_id, body.verdict, body.note)
        audit.record(admin, "finding.tick", {"year": year, "id": finding_id, "verdict": body.verdict, "note": body.note})
        return out

    @review.post("/rules/{rule_id}", response_model=s.Done)
    def decide_rule(rule_id: str, body: s.RuleDecision, year: str = year_q,
                    admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Approve a rule (it goes live with the update) or reject it (back to the AI when the update continues).
        A rule that fails an automatic check cannot be approved: 409."""

        from campusyamu.admin_panel import ui_api

        out = call(ui_api.decide, year, rule_id, body.decision, body.note)
        audit.record(admin, "rule.decide", {"year": year, "id": rule_id, "decision": body.decision, "note": body.note})
        return out

    @review.post("/categories/{code}", response_model=s.Done)
    def confirm_category(code: str, year: str = year_q, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Save the drafted interest marks for a new course (data/reference/course_categories.json)."""

        from campusyamu.admin_panel import ui_api

        out = call(ui_api.category, year, code)
        audit.record(admin, "category.confirm", {"year": year, "code": code})
        return out

    runs_r = APIRouter(prefix=f"{PREFIX}/runs", tags=["runs"], dependencies=signed_in)

    def found(run_id: str):
        run = manager.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"no run {run_id}")
        return run

    @runs_r.post("", response_model=s.Run, status_code=202)
    def start_run(body: s.RunRequest, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Start a new handbook, continue an update from where it waits, or put the build live. Answers at once
        (202); follow the output with GET /runs/{id}/events. 409 while another handbook job runs (from here or
        from make handbook-update)."""

        from campusyamu.admin_panel import lock, ui_api

        args = ["update"]
        if body.action == "start":
            if not body.book:
                raise HTTPException(status_code=400, detail="start needs `book`: the name of an uploaded PDF "
                                    "(POST /books) or its path on the server")
            pdf = books.resolve(body.book)
            if not pdf.is_file():
                raise HTTPException(status_code=400, detail=f"no uploaded book or PDF called {body.book}")
            args += ["--book", str(pdf)] + (["--year", body.year] if body.year else [])
        else:
            if not body.year:
                raise HTTPException(status_code=400, detail=f"{body.action} needs `year`, e.g. 2026_2027")
            call(ui_api._state, body.year)
            args += ["--year", body.year] + (["--go-live"] if body.action == "go_live" else [])
        args += [flag for flag, on in (("--yes", body.yes), ("--no-neo4j", body.no_neo4j), ("--force", body.force),
                                       ("--reverify", body.reverify)) if on]
        try:
            run = manager.start("update", args, admin.id)
        except lock.Busy as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        audit.record(admin, f"run.{body.action}", {"run": run.id, "args": args})
        return run.public()

    books_r = APIRouter(prefix=f"{PREFIX}/books", tags=["handbook update"], dependencies=signed_in)

    @books_r.post("", response_model=s.Book, status_code=201, openapi_extra={"requestBody": {
        "required": True, "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}})
    async def upload_book(request: Request, name: str = Query(max_length=200, description="The file's name, "
                          "e.g. student_handbook_2026.pdf (cleaned; an existing file is never overwritten)"),
                          admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Upload the new handbook: the request body is the PDF itself (Content-Type: application/pdf), for
        example `fetch(url, {method: "POST", body: file, headers: {"Content-Type": "application/pdf"}})`.
        Checked to be a PDF, at most admin_api.max_upload_mb (100 MB; 413 above). Answers with the year read from
        the book, so the admin can confirm it before starting the update with its `name`."""

        limit = books.max_bytes()
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise HTTPException(status_code=413, detail=f"the PDF is larger than {limit // (1024 * 1024)} MB")
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(status_code=413, detail=f"the PDF is larger than {limit // (1024 * 1024)} MB")
            chunks.append(chunk)
        try:
            out = await run_in_threadpool(books.save, name, chunks)
        except books.BadBook as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        audit.record(admin, "book.upload", {"name": out["name"], "size": out["size"], "year": out["year"]})
        return out

    @books_r.get("", response_model=list[s.Book])
    def list_books() -> list[dict[str, Any]]:
        """The uploaded handbook PDFs (data/incoming), newest first."""

        return books.listing()

    @runs_r.get("/current", response_model=s.Run | None)
    def current_run() -> dict[str, Any] | None:
        """The running run, or the last one (null when there has been none)."""

        run = manager.latest()
        return run.public() if run else None

    @runs_r.get("/{run_id}", response_model=s.Run)
    def get_run(run_id: str, since: int | None = Query(None, ge=0, description="Include output lines from here")) -> dict[str, Any]:
        return found(run_id).public(since)

    @runs_r.get("/{run_id}/events", responses={200: {"content": {"text/event-stream": {}}}})
    async def run_events(run_id: str, request: Request, since: int = Query(0, ge=0),
                         last_event_id: str | None = Header(None)) -> StreamingResponse:
        """The run's output as server-sent events, from line `since` (or after Last-Event-ID on reconnect):

            id: 12
            event: line
            data: {"n": 12, "text": "  ✓ rules: 120 sections"}

        and when it ends:

            event: done
            data: {"state": "finished", "code": 0}
        """

        run = found(run_id)
        start = int(last_event_id) + 1 if (last_event_id or "").isdigit() else since

        async def events():
            n = start
            while True:
                while n < len(run.lines):
                    yield f"id: {n}\nevent: line\ndata: {json.dumps({'n': n, 'text': run.lines[n]}, ensure_ascii=False)}\n\n"
                    n += 1
                if run.state != "running":
                    yield f"event: done\ndata: {json.dumps({'state': run.state, 'code': run.code})}\n\n"
                    return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(0.4)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    safety = APIRouter(prefix=PREFIX, tags=["editions"], dependencies=signed_in)

    @safety.get("/editions", response_model=s.Editions)
    def editions() -> dict[str, Any]:
        """The edition students use now, and every saved edition you can switch to (data/archive, newest first).
        Every publish and every switch saves the live edition first; saved editions are never deleted."""

        from campusyamu.admin_panel import ui_api

        return ui_api.editions()

    @safety.post("/editions/{name}/switch", response_model=s.Run, status_code=202)
    def switch_edition(name: str, body: s.SwitchRequest | None = None,
                       admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Put a saved edition live, exactly as it was saved: handbook text, knowledge graph and rules, name
        mappings, travel data and cut-offs (interest categories stay). The live edition is saved first, so this
        can be undone the same way. Runs like an update: follow it with GET /runs/{id}/events. The
        student API uses it from the next search."""

        import re

        from campusyamu.admin_panel import lock, publish

        if not re.match(EDITION, name) or not (publish.ARCHIVE_DIR / name / "manifest.json").is_file():
            raise HTTPException(status_code=404, detail=f"no saved edition {name}")
        reload_neo4j = body.reload_neo4j if body else True
        args = ["rollback", "--backup", str(publish.ARCHIVE_DIR / name)] + (["--reload"] if reload_neo4j else [])
        try:
            run = manager.start("switch", args, admin.id)
        except lock.Busy as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        audit.record(admin, "edition.switch", {"edition": name, "reload_neo4j": reload_neo4j, "run": run.id})
        return run.public()

    @safety.get("/audit", response_model=list[s.AuditEntry], tags=["meta"])
    def audit_log(limit: int = Query(100, ge=1, le=1000),
                  action: str | None = Query(None, description="e.g. rule.decide, or user.* for every user action"),
                  admin: str | None = Query(None, description="The admin's user id"),
                  user: str | None = Query(None, description="The student the action was about"),
                  since: str | None = Query(None, description="ISO date or time, e.g. 2026-12-01")) -> list[dict[str, Any]]:
        """What admins did (decisions, runs, switches, and later user and plan changes), newest first. Filters
        apply to the entries in the database (entries from before it, in data/admin_audit.log, show only unfiltered)."""

        return audit.recent(limit, action=action, admin_id=admin, target_user=user, since=since)

    usage_r = APIRouter(prefix=PREFIX, tags=["usage & costs"], dependencies=signed_in)

    @usage_r.get("/usage", response_model=s.Usage, response_model_exclude_none=True)
    def usage(days: int = Query(30, ge=1, le=365),
              year: str | None = Query(None, pattern=YEAR, description="Add this update's estimate next to what "
                                       "Langfuse recorded")) -> dict[str, Any]:
        """Every AI call while Langfuse runs: students' recommendations, course chat and career research (by
        student id), and the admin's handbook update. Read from the Langfuse API on this server; the Langfuse keys
        never leave it. 200 with `unavailable` when Langfuse is off or refuses the keys."""

        from campusyamu.admin_panel import ui_api

        return ui_api.usage_view(days, year)

    app.include_router(meta)
    app.include_router(account)
    app.include_router(update)
    app.include_router(review)
    app.include_router(runs_r)
    app.include_router(books_r)
    app.include_router(safety)
    # --- users (section 12 of docs/ADMIN_API.md) ---------------------------------------------------------------
    users_r = APIRouter(prefix=f"{PREFIX}/users", tags=["users"], dependencies=signed_in)
    people: UserAdmin = app.state.users

    def users_call(fn, *args):
        try:
            return fn(*args)
        except UserAdminError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    def after_change(user_id: str) -> None:
        app.state.admin_recheck.forget(user_id)                 # a role change counts at once, not in a minute

    @users_r.get("", response_model=s.UserList)
    def list_users(q: str | None = Query(None, max_length=200, description="Part of an email or name"),
                   role: str | None = Query(None, pattern="^(admin|student)$"),
                   status: str | None = Query(None, pattern="^(active|suspended)$"),
                   page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=100),
                   plan: str | None = Query(None, max_length=30, description="Only students on this plan now")
                   ) -> dict[str, Any]:
        """The user directory, newest first: email, name, sign-in provider, avatar, role, status, plan, created,
        last sign-in and last active. Needs Supabase Postgres (SUPABASE_DB_URL): 503 otherwise."""

        return users_call(people.list, q, role, status, page, per_page, plan)

    @users_r.get("/sharing", response_model=s.SharedAccounts)           # before /{user_id}, or it would match
    def shared_accounts(min_profiles: int = Query(3, ge=2, le=100, description="At least this many different "
                                                  "results searched with"),
                        days: int = Query(90, ge=1, le=3650, description="Results searched with in the last N days"),
                        limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        """Accounts that searched with several different students' results: maybe one account used for many
        students. Measure only (nothing is blocked); a person decides. `cores` above 1 is the strong sign: one
        student can't change their stream, subjects or district. Needs the search_prints migration."""

        return users_call(people.sharing, min_profiles, days, limit)

    @users_r.get("/{user_id}", response_model=s.UserDetail)
    def user_detail(user_id: str) -> dict[str, Any]:
        """One user: profile, role and status, usage today (with limits and bonus) and over 7 / 30 days, quota
        grants, their saved search, chats, and every admin action on them."""

        return users_call(people.detail, user_id)

    @users_r.post("/{user_id}/role", response_model=s.UserActionResult)
    def change_role(user_id: str, body: s.RoleChange, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Make someone an admin, or a student again. 409: removing your own role, or the last admin; making a
        suspended account an admin. A new admin gets access at their next sign-in; a removed one loses it within a
        minute."""

        out = users_call(people.set_role, admin, user_id, body.role, body.reason)
        after_change(user_id)
        return out

    @users_r.post("/{user_id}/suspend", response_model=s.UserActionResult)
    def suspend_user(user_id: str, body: s.Suspension, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Suspend an account (for `days`, or until reactivated): the student app refuses it within a minute,
        Supabase bans it and its sessions are signed out. 409: yourself, or an admin (remove the role first)."""

        out = users_call(people.suspend, admin, user_id, body.reason, body.days)
        after_change(user_id)
        return out

    @users_r.post("/{user_id}/reactivate", response_model=s.UserActionResult)
    def reactivate_user(user_id: str, body: s.Reason, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Lift a suspension (and the Supabase ban)."""

        out = users_call(people.reactivate, admin, user_id, body.reason)
        after_change(user_id)
        return out

    @users_r.post("/{user_id}/sign-out", response_model=s.UserActionResult)
    def sign_out_user(user_id: str, body: s.Reason, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Sign the user out everywhere: their sessions can't be refreshed, so they sign in again when the current
        sign-in runs out (at most an hour). To stop them at once, suspend instead."""

        return users_call(people.sign_out, admin, user_id, body.reason)

    @users_r.post("/{user_id}/usage/reset", response_model=s.UserActionResult)
    def reset_user_usage(user_id: str, body: s.UsageReset, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Set today's count of one action back to 0 (support cases)."""

        return users_call(people.reset_usage, admin, user_id, body.action, body.reason)

    @users_r.post("/{user_id}/quota-grants", response_model=s.UserActionResult, status_code=201)
    def grant_quota(user_id: str, body: s.QuotaGrantRequest, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Give extra calls a day for a while (`extra` per day for `days`, at most 90): added to the daily limit."""

        return users_call(people.grant, admin, user_id, body.action, body.extra, body.days, body.reason)

    @users_r.post("/{user_id}/quota-grants/{grant_id}/revoke", response_model=s.UserActionResult)
    def revoke_quota(user_id: str, grant_id: str, body: s.Reason,
                     admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Stop a grant early."""

        return users_call(people.revoke_grant, admin, user_id, grant_id, body.reason)

    @users_r.post("/{user_id}/notifications", response_model=s.UserActionResult, status_code=201)
    def notify_user(user_id: str, body: s.NotificationCreate, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Send a notification to this one student (English required; Sinhala and Tamil optional). For everyone, use
        an announcement. Needs the notifications migration: 503 until it has been run."""

        return users_call(people.notify, admin, user_id, body.model_dump(exclude={"reason"}), body.reason)

    @users_r.post("/{user_id}/subscriptions", response_model=s.UserActionResult, status_code=201)
    def grant_subscription(user_id: str, body: s.SubscriptionGrant,
                           admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Put a student on a plan for `days` (scholarship, tester, support). It replaces their current subscription;
        the plan's limits count at once. Nothing renews by itself: when it ends they are back on the default plan."""

        return users_call(plans_admin.grant, admin, user_id, body.plan_id, body.days, body.trial, body.reason)

    @users_r.post("/{user_id}/subscriptions/{sub_id}/extend", response_model=s.UserActionResult)
    def extend_subscription(user_id: str, sub_id: str, body: s.SubscriptionExtend,
                            admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Add days to a subscription (from its end, or from today if it has ended)."""

        return users_call(plans_admin.extend, admin, user_id, sub_id, body.days, body.reason)

    @users_r.post("/{user_id}/subscriptions/{sub_id}/cancel", response_model=s.UserActionResult)
    def cancel_subscription(user_id: str, sub_id: str, body: s.Reason,
                            admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """End a subscription now: the student is back on the default plan."""

        return users_call(plans_admin.cancel, admin, user_id, sub_id, body.reason)

    # --- plans and billing (section 13 of docs/ADMIN_API.md) ----------------------------------------------------
    plans_r = APIRouter(prefix=PREFIX, tags=["plans & billing"], dependencies=signed_in)
    plans_admin: PlanAdmin = app.state.plans

    @plans_r.get("/plans", response_model=list[s.AdminPlan])
    def list_plans() -> list[dict[str, Any]]:
        """Every plan (archived ones too) with how many subscriptions count now. The first call makes "free" from
        settings.yaml `limits` when there are no plans yet."""

        return users_call(plans_admin.list)

    @plans_r.post("/plans", response_model=s.AdminPlan, status_code=201)
    def create_plan(body: s.PlanCreate, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """A new plan: id (a slug, kept forever), name, prices, limits for every paid call."""

        fields = body.model_dump(exclude={"id", "reason"}, exclude_none=True)
        if "limits" in fields:
            fields["limits"] = {k: v for k, v in body.model_dump()["limits"].items()}
        return users_call(plans_admin.create, admin, body.id, fields, body.reason)

    @plans_r.post("/plans/{plan_id}", response_model=s.AdminPlan)
    def update_plan(plan_id: str, body: s.PlanUpdate, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Change a plan: only the fields sent. 409: archiving the default plan, or un-defaulting it (make another
        plan the default instead). Limit changes count at once for everyone on the plan."""

        fields = body.model_dump(exclude={"reason"}, exclude_unset=True)
        return users_call(plans_admin.update, admin, plan_id, fields, body.reason)

    @plans_r.get("/billing/summary", response_model=s.BillingSummary)
    def billing_summary() -> dict[str, Any]:
        """Who is on which plan, what ends in the next 7 days, what ended in the last 30. Revenue comes with a
        payment gateway."""

        return users_call(plans_admin.summary)

    # --- site operations (section 14 of docs/ADMIN_API.md) --------------------------------------------------------
    site_r = APIRouter(prefix=PREFIX, tags=["site & costs"], dependencies=signed_in)
    site: SiteAdmin = app.state.site

    @site_r.get("/site", response_model=s.SiteOverview)
    def site_overview() -> dict[str, Any]:
        """Every switch (who set it, when), the announcements, and the AI spend against the budget (`costs.level`
        ok | warning | over: show a banner unless ok)."""

        return users_call(site.overview)

    @site_r.post("/site/maintenance", response_model=s.SiteOverview)
    def set_maintenance(body: s.MaintenanceSwitch, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Maintenance on: the student app answers 503 with the message (health, site and plans still answer)."""

        return users_call(site.maintenance, admin, body.on, body.message, body.reason)

    @site_r.post("/site/signups", response_model=s.SiteOverview)
    def set_signups(body: s.SignupsSwitch, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Pause new sign-ups: accounts created from now on are refused by the student app. Also turn sign-ups off
        in the Supabase dashboard (the notes say where)."""

        return users_call(site.signups, admin, body.paused, body.reason)

    @site_r.post("/site/languages", response_model=s.SiteOverview)
    def set_languages(body: s.LanguagesSwitch, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Which interface languages the app offers besides English."""

        return users_call(site.languages, admin, body.si, body.ta, body.reason)

    @site_r.post("/site/features/{feature}", response_model=s.SiteOverview)
    def set_feature(feature: str, body: s.FeatureSwitch, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Pause or resume a paid feature: chat, ai_recommendations (searches then match interests by keywords) or
        research. Students see the message."""

        return users_call(site.feature, admin, feature, body.paused, body.message, body.reason)

    @site_r.post("/announcements", response_model=dict[str, Any], status_code=201)
    def create_announcement(body: s.AnnouncementCreate, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """A site-wide notice (English required; Sinhala and Tamil optional), from starts_at to ends_at."""

        fields = body.model_dump(exclude={"reason"})
        return users_call(site.announce, admin, fields, body.reason)

    @site_r.post("/announcements/{item_id}", response_model=dict[str, Any])
    def update_announcement(item_id: str, body: s.AnnouncementUpdate,
                            admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Change an announcement (only the fields sent), or stop it now with `end_now: true`."""

        fields = body.model_dump(exclude={"reason", "end_now"}, exclude_unset=True)
        return users_call(site.update_announcement, admin, item_id, fields, body.end_now, body.reason)

    @site_r.get("/costs", response_model=s.Costs)
    def costs(days: int = Query(30, ge=1, le=366)) -> dict[str, Any]:
        """AI spend recorded by the student API: per day, feature and model, against the budget, plus the budget's
        alerts. Langfuse (GET /usage) has the same calls in detail."""

        return users_call(site.costs, days)

    @site_r.post("/costs/budget", response_model=s.Costs)
    def set_budget(body: s.Budget, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Set the AI budget: daily and/or monthly USD, alert levels, features to pause at 100% (until the period
        resets). null budgets switch it off."""

        return users_call(site.budget, admin, body.model_dump(exclude={"reason"}), body.reason)

    # --- deploys (section 16 of docs/ADMIN_API.md) ----------------------------------------------------------------
    deploy_r = APIRouter(prefix=f"{PREFIX}/deploy", tags=["deploy"], dependencies=signed_in)
    server: Deploys = app.state.deploys

    def deploy_call(fn, *args):
        try:
            return fn(*args)
        except DeployRefused as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @deploy_r.get("", response_model=s.Deploy)
    def deploy_state() -> dict[str, Any]:
        """The version the server runs, what is new on uat/all (from the last check), the deploy going on and the last
        ones. Ask again every few seconds while `state` is `requested` or `running`. A deploy restarts this API, so a
        few calls fail meanwhile: keep asking."""

        return server.overview()

    @deploy_r.post("/check", response_model=s.Deploy, status_code=202)
    def deploy_check(admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Look for changes on uat/all. The answer comes a second or two later: `pending.checked_at` changes."""

        return deploy_call(server.check, admin)

    @deploy_r.post("", response_model=s.Deploy, status_code=202)
    def deploy_now(body: s.DeployRequest, admin: Admin = Depends(current_admin)) -> dict[str, Any]:
        """Deploy now: the same run as at 23:00, with its health check and rollback. 409 when nothing is new, a deploy
        is running, `commit` is no longer the newest, or new migrations are not confirmed (`migrations_run`)."""

        return deploy_call(server.deploy, admin, body.commit, body.migrations_run)

    app.include_router(usage_r)
    app.include_router(users_r)
    app.include_router(plans_r)
    app.include_router(site_r)
    app.include_router(deploy_r)
    return app
