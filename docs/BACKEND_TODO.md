# Backend TODO & Frontend–Backend Dependencies

Created: 2026-12-26 (for **PodiGuide**)

This doc lists the backend improvements identified during the pre-launch review, plus which items have a **frontend dependency** once implemented.

---

## 1. Disable interactive API docs in production (Security — High)

> **Done 2026-12-28:** `/docs`, `/redoc` and `/openapi.json` are off when `CAMPUSYAMU_ENV=production`; `/` returns a short JSON.

**Where:** `src/campusyamu/api/app.py` (around lines 231–282)

- Currently `/docs`, `/redoc`, and `/openapi.json` are exposed unconditionally in production, and `/` redirects to `/docs`.
- **Change:** When `settings.production()` is true, pass `docs_url=None, redoc_url=None, openapi_url=None` to `FastAPI(...)` and return a simple JSON status (or 404) at `/` instead of redirecting to `/docs`.
- **Frontend dependency:** None. The frontend only reads `/openapi.json` in dev via `npm run gen:api`.

---

## 2. Add HTTP security headers (Security — High)

> **Done on the server (Caddy) 2026-12-25.** The CSP only reports for now; switch it to enforcing after about a week without warnings.

**Where:** Reverse proxy / Nginx (recommended) or FastAPI middleware in `src/campusyamu/api/app.py`

- Set:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: strict-origin-when-cross-origin`
  - `Strict-Transport-Security: max-age=31536000; includeSubDomains` (HTTPS only)
  - `Content-Security-Policy` on the frontend response
- **Frontend dependency:** Low. If adding a strict CSP on the frontend HTML, make sure it allows:
  - `script-src 'self' 'unsafe-inline'` (needed for the small theme init script in `frontend/index.html` and `/config.js`)
  - `style-src 'self' 'unsafe-inline' https://fonts.googleapis.com`
  - `font-src 'self' https://fonts.gstatic.com`
  - `connect-src 'self' <SUPABASE_URL> <API_URL>`
  - `img-src 'self' data:`

---

## 3. Structured logging & error monitoring (Production — Medium)

**Where:** `src/campusyamu/api/app.py` (line 276 `server_error`, line 357 `sse_response`), `src/campusyamu/api/service.py`

- Currently unhandled exceptions only call `traceback.print_exc()` to stdout/stderr.
- **Change:** Switch to structured logging (JSON or consistent format with request ID + user ID), and consider adding Sentry/error alerting for 500s.
- **Frontend dependency:** None (optional: echo an `X-Request-ID` header so frontend error reports can reference it).

---

## 4. Worker concurrency & capacity (Performance — Medium)

> **Done 2026-12-25:** searches, chats and account pages run in three separate lanes. More API processes stay a later option.

**Where:** `src/campusyamu/api/service.py` / worker executor and `src/campusyamu/api/rate_limit.py`

- As noted in `rate_limit.py`, heavy endpoints (`/recommendations`, `/chat`, `/career-outlook/research`) currently share a single worker thread. Under load, several concurrent AI calls can queue up and trigger the frontend's `95s` timeout (`HEAVY_TIMEOUT_MS`).
- **Change:** Evaluate running multiple worker threads / async I/O for LLM HTTP calls. If scaling to multiple API processes/instances later, move rate-limiting counters out of process memory into Redis/Postgres.
- **Frontend dependency:** None.

---

## 5. SSE stream disconnect recovery check (Reliability — Low)

**Where:** `src/campusyamu/api/app.py` (line 364)

- Good news: when a client disconnects mid-stream, the backend already keeps running the job and saves the report for signed-in users.
- **Frontend dependency:** **Optional.** If the frontend later adds automatic recovery on SSE drop (calling `GET /v1/me/results` to check for a newly saved report), it would help to include a `saved_at` timestamp comparison (already returned by `GET /v1/me/results`?). No breaking backend change needed as long as `GET /v1/me/results` returns `saved_at`.

---

## 6. Brand rename follow-up: CampusYamu → PodiGuide (Minor)

Already updated in the backend user-facing API strings:
- `src/campusyamu/api/app.py` (`title="PodiGuide API"`)
- `src/campusyamu/api/auth.py`
- `src/campusyamu/api/site.py`
- `src/campusyamu/api/account_status.py`

Still using `CampusYamu` (safe to update whenever convenient):
- `User-Agent` headers in `src/campusyamu/agents/` (`CampusYamu-CareerResearch/0.1`, `CampusYamu-PreferenceAgent/0.1`, `CampusYamu-RankingFeedback/0.1`, `CampusYamu-CareerAnalytics/0.1`).
- CLI descriptions/docstrings in `src/campusyamu/api/__main__.py`, `app.py`, `service.py`.
- Note: Keep the Python package name `campusyamu` as-is unless you want a full repo refactor.

- **Frontend dependency:** None.

---

## 7. CORS origins for new PodiGuide domain (Production — Check before launch)

**Where:** `CORS_ORIGINS` env var / `src/campusyamu/api/app.py` (`cors_origins()`)

- Verify that `CORS_ORIGINS` in the production environment explicitly includes:
  - `https://podiguide.lk`
  - `https://www.podiguide.lk` *(if using `www`)*
- Test after Google OAuth login redirect back to `https://podiguide.lk` to confirm API requests succeed with no CORS errors in the browser console.
- **Frontend dependency:** **Yes** — if missing, all browser API calls from the live domain will fail with CORS errors.

---

## 8. Admin panel access (SSH tunnel only — confirm public blocking)

> **Done 2026-12-25:** `/ctrl` and `/admin/v1` answer 404 on the public site.

- Admin view (`/ctrl`) and `/admin/v1` are intended to be accessed **only via SSH tunnel**, never on public URLs.
- **Check:** Confirm the reverse proxy / firewall blocks `/ctrl` and `/admin/v1` on the public domain (and keeps the admin API bound to `127.0.0.1` only).
- **Frontend dependency:** None — `AdminView` is already lazy-loaded as a separate chunk (`AdminView-*.js`), so public users never download it unless they navigate to `/ctrl`.

---

## 9. PDPA (Sri Lanka Data Protection Act No. 9 of 2022) readiness (High)

> **`DELETE /v1/me` is built (2026-12-28), ready for the button:** see [API.md, 6.18](API.md#618-delete-v1me). It needs no secret key.
> Data export and the retention limits below are still open.

- **Account deletion (`DELETE /v1/me`):** Add an authenticated endpoint to delete the user's Supabase Auth account (all related tables already have `ON DELETE CASCADE`, so results, lists, chats, and facts are wiped automatically).
  - **Note:** Keep `SUPABASE_SECRET_KEY` out of the student API if possible (or use a controlled deletion queue/service endpoint triggered via admin/internal worker).
- **Data export (Good to have):** Either a `GET /v1/me/export` JSON endpoint or a documented manual process via `info@podiguide.lk`.
- **PII minimization & retention:** Avoid logging emails/raw names/marks in application logs or Langfuse traces, and set a retention limit for traces/logs (e.g. 30–90 days).
- **Incident response note:** Document who notifies affected users and the Data Protection Authority if a breach occurs.
- **Frontend dependency:** **Yes** — once `DELETE /v1/me` exists, the frontend will wire up a **Delete my account** button with confirmation in `AccountView.tsx`.

---

## 10. Announcements history & per-user notifications (Feature)

> **Backend built 2026-12-28.** Student: `GET /v1/me/notifications`, `POST /v1/me/notifications/read`,
> `GET /v1/announcements` (docs/API.md 6.19 to 6.21). Admin: `POST /admin/v1/users/{id}/notifications`, plus automatic
> ones for extra calls and plan changes (docs/ADMIN_API.md section 12). Run `20261228000000_notifications.sql` in
> Supabase before deploying. Messages to all users are announcements. Not built: "plan expiring soon" reminders.

- **Strict admin-only authorization:** Ensure **only admins** (via the SSH-tunnel `/admin/v1` API) can create, edit, end, or send announcements and notifications. Any non-admin / student token attempting write endpoints must receive `403 Forbidden` (never expose announcement creation on the student `/v1` API).
- **Student read endpoints (`/v1`):**
  - **Announcements:** `GET /v1/site` already returns active announcements (`text_en`, `text_si`, `text_ta`, `level`, `dismissible`). Optionally add `GET /v1/announcements` returning active + recent past announcements (so students can see them in the notifications popup even after dismissing the banner).
  - **Per-user notifications (new table + endpoints):**
    - `GET /v1/me/notifications` — list notifications for the signed-in student (`id`, `title`, `body`, `level`, `created_at`, `read_at`) plus `unread_count`.
    - `POST /v1/me/notifications/read` (or `/{id}/read`) — mark one or all notifications as read.
    - Trigger examples: bonus quota granted, plan changed/expiring, account warnings, handbook updated.
- **Admin endpoint (`/admin/v1`):** Add an admin endpoint to send a notification to one user (or all users) with audit logging.
- **Frontend dependency:** **Yes** — once the read/mark-read endpoints exist, the frontend will wire up the bell icon popup/section in `Shell.tsx` (see `docs/CHATHURA_TODO.md` #3).

---

## Quick Dependency Summary

| Item | Needs frontend change? | Coordination needed |
|---|---|---|
| 1. Disable `/docs` in prod | No | None |
| 2. Security headers / CSP | Only if strict CSP | Share CSP allow-list |
| 3. Structured logging / Sentry | No | Optional `X-Request-ID` |
| 4. Worker concurrency / Redis RL | No | None |
| 5. Stream disconnect recovery | Optional | Confirm `GET /v1/me/results` returns `saved_at` |
| 6. Remaining `CampusYamu` UAs/docs | No | None |
| 7. `CORS_ORIGINS` for new domain | Required for launch | Set exact live frontend origin |
| 8. Admin SSH-only access | No | Confirm `/ctrl` & `/admin/v1` blocked publicly |
| 9. PDPA: `DELETE /v1/me` & retention | **Yes** | Confirm endpoint shape for account deletion |
| 10. Announcements & notifications API (admin-only writes) | **Yes** | Confirm `GET /v1/me/notifications` & mark-read payloads |
