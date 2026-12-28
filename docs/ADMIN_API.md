# CampusYamu admin API

The API behind the admin UI: the yearly handbook update (PDF to live), its review, saved editions, usage and costs, and a
log of what admins did. It is separate from the student API ([API.md](API.md)). It runs as its own server, is
used only by admins, and is never on the public internet.

- Base URL (local): `http://127.0.0.1:8790`. All paths start with `/admin/v1`.
- Interactive docs: `http://127.0.0.1:8790/docs`.
- OpenAPI spec: `/admin/v1/openapi.json`. Every model has field descriptions and examples, so you can generate a
  client from it as you did for the student API.
- A working example of every call is in the mockup admin page: [ui-mockup/public/admin.js](../ui-mockup/public/admin.js).

## Contents
1. [Running it](#1-running-it)
2. [Sign-in](#2-sign-in)
3. [Conventions](#3-conventions)
4. [Endpoints](#4-endpoints)
5. [The yearly update: stages and what the UI shows](#5-the-yearly-update-stages-and-what-the-ui-shows)
6. [Runs: starting work and showing its output](#6-runs-starting-work-and-showing-its-output)
7. [The review](#7-the-review)
8. [Editions (the safety switch)](#8-editions-the-safety-switch)
9. [Usage and costs](#9-usage-and-costs)
10. [Audit log](#10-audit-log)
11. [Setup: database, Supabase secret key, production](#11-setup-database-supabase-secret-key-production)
12. [Users](#12-users)
13. [Plans and billing](#13-plans-and-billing)
14. [Site and costs](#14-site-and-costs)
15. [Suggested screens](#15-suggested-screens)
16. [Deploy](#16-deploy)

---

## 1. Running it

**With Docker (recommended for front-end work).** You need Docker and the project checkout. You don't need Python.

```bash
cp .env.example .env           # then fill it in (ask the backend owner for the values)
# sign-in page: SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY (same Supabase project as the student app)
# scripts / curl: ADMIN_TOKEN=<output of: python3 -c "import secrets; print(secrets.token_urlsafe(32))">
make docker-admin              # or: docker compose up -d --wait admin-api
#   -> http://127.0.0.1:8790/docs   (logs: docker compose logs -f admin-api;  stop: docker compose stop admin-api)
```

- **Sign-in is required.** The container must listen on all its interfaces, so it refuses to start without
  `ADMIN_TOKEN` or `SUPABASE_URL` in `.env`. If it keeps restarting, check `docker compose logs admin-api`.
- **Port:** published as `127.0.0.1:8790` only, so other machines can't reach it.
- **Shared data:** it uses the project's `data/` folder, which the student API container also mounts. After an update
  or an edition switch, run `docker compose restart api` so the student API reads the new edition.
- **Same image:** it is the student API's image (`docker compose build admin-api` after code changes).
- **Neo4j and Langfuse:** reached as from the student API container (`host.docker.internal`, set in `docker-compose.yml`).
- **One job at a time:** don't run `make handbook-update` on the host while a run is going in the container. On macOS
  the two can't see each other's lock.

**Without Docker:** the backend owner starts it in the project folder:

```bash
make admin-api                 # http://127.0.0.1:8790/docs
```

Settings live in `config/settings.yaml`, under `admin_api:` (`host`, `port`, `cors_origins`). Secrets live in `.env`.

- **Browser access:** the admin UI's origin must be allowed, for example `ADMIN_API_CORS_ORIGINS=http://localhost:5174` in `.env`.
  By default no browser origin is allowed.
- **Address:** with no sign-in set up, the API listens only on 127.0.0.1 and refuses any other `--host`. With sign-in
  set up, it may listen elsewhere, but keep it on a private network, VPN or SSH tunnel.
- **Data:** the update reads and writes the project's `data/` (and runs `tests/`). With Docker, both are mounted
  from the project checkout.

## 2. Sign-in

Every endpoint except `GET /admin/v1/health` and `GET /admin/v1/auth/config` needs an admin:

```
Authorization: Bearer <token>
```

| Who | Token | Notes |
|---|---|---|
| **People** (the admin UI) | The Supabase access token of a signed-in account with `app_metadata.role = "admin"` | They sign in on the admin UI's sign-in page (below). Same Supabase project and SDK as the student app. The SDK keeps the token fresh: always send the current `session.access_token`. |
| **Machines** (scripts, `curl`, the mockup in test mode) | `ADMIN_TOKEN` from `.env` | Never put it in browser code. |

### The sign-in page

Admins sign in with the **email and password** of their Supabase account. There is no "create an account" on the admin
side: a person becomes an admin only through the SQL below.

`GET /admin/v1/auth/config` needs no token and gives the page what it needs to sign in (public values only: the
publishable key is made for browsers):

```json
{"sign_in": "supabase+token", "methods": ["password"],
 "supabase_url": "https://abcd1234.supabase.co", "supabase_key": "sb_publishable_..."}
```

`methods` is `[]` when the server has no Supabase sign-in set up (`SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in its
`.env`). Then there is nothing to sign in with, and only `ADMIN_TOKEN` works.

```ts
import { createClient } from "@supabase/supabase-js";

const cfg = await (await fetch(`${BASE}/admin/v1/auth/config`)).json();
// its own storageKey, so the admin session is kept apart from a student session in the same browser
const sb = createClient(cfg.supabase_url, cfg.supabase_key, { auth: { storageKey: "cy.admin.auth" } });

async function signIn(email: string, password: string) {
  const { error } = await sb.auth.signInWithPassword({ email, password });
  if (error) throw new Error(/invalid login credentials/i.test(error.message) ? "Wrong email or password." : error.message);
  const me = await adminFetch("/me");                   // 403: signed in, but not an admin
  if (me.status === 403) { await sb.auth.signOut({ scope: "local" }); throw new Error("This account is not an admin."); }
  return me.json();                                     // {id, via: "supabase", email}
}

async function adminFetch(path: string, init: RequestInit = {}) {
  const { data } = await sb.auth.getSession();          // refreshed by the SDK before it runs out
  const res = await fetch(`${BASE}/admin/v1${path}`, { ...init, headers: { ...init.headers,
    Authorization: `Bearer ${data.session?.access_token ?? ""}` } });
  if (res.status === 401) await sb.auth.signOut({ scope: "local" });   // expired or removed: back to sign-in
  return res;
}
// Sign out button: sb.auth.signOut({ scope: "local" })  (this browser only; "global" would end every session)
// On page load: sb.auth.getSession(); no session -> sign-in page; a session -> GET /me, then the admin UI.
```

The mockup admin page ([ui-mockup/public/admin.js](../ui-mockup/public/admin.js)) does exactly this, in plain JS.

**Making someone an admin.** The backend owner runs this in the Supabase SQL editor:

```sql
update auth.users set raw_app_meta_data = coalesce(raw_app_meta_data, '{}'::jsonb) || '{"role": "admin"}'::jsonb
where lower(email) = lower('someone@example.com') returning email, raw_app_meta_data;
```

The person then signs out and in again. The role is read from the token, so an old token doesn't have it yet.
Only `app_metadata` counts: users can edit their own `user_metadata`, so a role there is ignored.

**What to do with the answers:**

| Status | Meaning | UI |
|---|---|---|
| 401 | No token, a wrong token or an expired one (`WWW-Authenticate: Bearer`) | Send the person to sign-in, or refresh the session and retry once |
| 403 | Signed in, but not an admin | "This account is not an admin." Don't retry |

**Checking access after sign-in:** `GET /admin/v1/me` gives `{"id": "<user id>", "via": "supabase", "email": "…"}`.
It returns 403 for non-admins, so call it once after sign-in to decide whether to show the admin UI.

`GET /admin/v1/health` also needs no token and tells you how sign-in is set up: `"sign_in": "supabase" | "token" |
"supabase+token" | "local-only"`.

## 3. Conventions

- **Errors** always look like `{"errors": ["..."]}`. The messages are written for people, so you can show them as they are.

| Status | When |
|---|---|
| 400 | The request can't work, for example `start` without a `book`, an unknown book, or an upload that isn't a PDF |
| 413 | The uploaded PDF is too large |
| 404 | Unknown update year, finding, rule, course, run or saved edition |
| 409 | Refused right now: another job is running, or a rule that fails an automatic check can't be approved |
| 422 | Bad input: wrong type or value, or a missing required parameter |
| 502 | Only through the mockup server, when the admin API isn't running |

- **Years:** use the key form `2025_2026` in URLs and bodies. Show the display form `2025/2026` (the `year` fields) to people.
- **Ids in paths:** always `encodeURIComponent` them. Finding ids contain `#` and `:`, for example `body:2.2.4.5:p77#0`.
  Rule ids contain `:` and `.`, for example `al-extraction:2.2.8.27`.
- **Times** are the server's local time, `YYYY-MM-DD HH:MM:SS`, except in the audit log, which uses ISO 8601 with offset.
- **Money** is always US dollars (`*_usd`, `cost`).
- **Long work** (an update, a switch) is never one request: it is a *run* you start (202) and then follow. See section 6.

## 4. Endpoints

| Method and path | Purpose | Answer |
|---|---|---|
| `GET /health` | up, version, live edition, sign-in mode, database, user admin set (no token) | `Health` |
| `GET /setup` | is everything set up: database and its tables, Supabase secret key, sign-in; what to fix | `Setup` |
| `GET /auth/config` | what the sign-in page needs: Supabase URL and publishable key (no token) | `AuthConfig` |
| `GET /me` | the signed-in admin | `AdminUser` |
| `GET /status?year=` | where an update is (default: the newest) | `Status` |
| `GET /review?year=` | everything waiting for a decision (`year` is required) | `Review` |
| `POST /review/findings/{id}?year=` | `{verdict: "real"\|"ok", note}`: tick an AI-reader finding | `Done` |
| `POST /review/rules/{id}?year=` | `{decision: "approved"\|"rejected", note}` | `Done` (with `status`) |
| `POST /review/categories/{code}?year=` | confirm a new course's drafted interest marks | `Done` |
| `POST /books?name=x.pdf` | upload a handbook PDF; **the body is the file** (`Content-Type: application/pdf`) | 201 `Book` |
| `GET /books` | the uploaded PDFs, newest first | `Book[]` |
| `POST /runs` | `{action: "start"\|"continue"\|"go_live", year, book, yes, no_neo4j, force, reverify}` | 202 `Run` |
| `GET /runs/current` | the running run, or the last one (`null` if none yet) | `Run \| null` |
| `GET /runs/{id}?since=0` | one run, with output lines from `since` | `Run` |
| `GET /runs/{id}/events?since=0` | its output, live (server-sent events) | `text/event-stream` |
| `GET /editions` | the live edition and the saved ones | `Editions` |
| `POST /editions/{name}/switch` | `{reload_neo4j: true}`: put a saved edition live | 202 `Run` |
| `GET /usage?days=30&year=` | usage and costs from Langfuse | `Usage` |
| `GET /audit?limit=100&action=&admin=&user=&since=` | what admins did, newest first (filters: section 10) | `AuditEntry[]` |
| `GET /users?q=&role=&status=&page=1&per_page=50` | the user directory (section 12) | `UserList` |
| `GET /users/{id}` | one user: profile, usage, grants, saved search, chats, audit | `UserDetail` |
| `POST /users/{id}/role` | `{role: "admin"\|"student", reason}` | `UserActionResult` |
| `POST /users/{id}/suspend` | `{reason, days?}`: suspend (none = until reactivated) | `UserActionResult` |
| `POST /users/{id}/reactivate` | `{reason}` | `UserActionResult` |
| `POST /users/{id}/sign-out` | `{reason}`: sign out of every session | `UserActionResult` |
| `POST /users/{id}/usage/reset` | `{action, reason}`: today's count of one action back to 0 | `UserActionResult` |
| `POST /users/{id}/quota-grants` | `{action, extra, days, reason}`: extra calls a day for a while | 201 `UserActionResult` |
| `POST /users/{id}/quota-grants/{grant}/revoke` | `{reason}`: stop a grant early | `UserActionResult` |
| `POST /users/{id}/notifications` | `{title_en, body_en, title_si?, body_si?, title_ta?, body_ta?, level?, reason}`: a message to this student (section 12) | 201 `UserActionResult` |
| `POST /users/{id}/subscriptions` | `{plan_id, days, trial?, reason}`: put a student on a plan (section 13) | 201 `UserActionResult` |
| `POST /users/{id}/subscriptions/{sub}/extend` | `{days, reason}` | `UserActionResult` |
| `POST /users/{id}/subscriptions/{sub}/cancel` | `{reason}`: ends now, back on the default plan | `UserActionResult` |
| `GET /plans` | every plan, with how many subscriptions count now | `AdminPlan[]` |
| `POST /plans` | `{id, name, price_lkr?, price_usd?, billing_interval?, limits, sort?, reason}` | 201 `AdminPlan` |
| `POST /plans/{id}` | change a plan: only the fields sent, plus `reason` | `AdminPlan` |
| `GET /billing/summary` | who is on which plan, ending in 7 days, ended in 30 | `BillingSummary` |
| `GET /site` | every switch, the announcements, AI spend against the budget (section 14) | `SiteOverview` |
| `POST /site/maintenance` | `{on, message?, reason}` | `SiteOverview` |
| `POST /site/signups` | `{paused, reason}` | `SiteOverview` |
| `POST /site/languages` | `{si, ta, reason}` | `SiteOverview` |
| `POST /site/features/{feature}` | `{paused, message?, reason}`: chat, ai_recommendations, research | `SiteOverview` |
| `POST /announcements` | `{text_en, text_si?, text_ta?, level, starts_at?, ends_at?, dismissible, reason}` | 201 announcement |
| `POST /announcements/{id}` | change it (only the fields sent), or `{end_now: true, reason}` | announcement |
| `GET /costs?days=30` | AI spend per day, feature and model; budget status; the budget's alerts | `Costs` |
| `POST /costs/budget` | `{daily_usd?, monthly_usd?, alert_at?, auto_pause?, reason}` | `Costs` |
| `GET /deploy` | the server's version, what is new on `uat/all`, the deploy going on, the last 10 (section 16) | `Deploy` |
| `POST /deploy/check` | look for changes on `uat/all` | 202 `Deploy` |
| `POST /deploy` | `{commit, migrations_run?}`: deploy now | 202 `Deploy` |

Every `POST` that changes something is recorded in the audit log (section 10).

### Examples

`GET /admin/v1/status?year=2026_2027`:
```json
{
  "live_year": "2025/2026",
  "years": [{"key": "2026_2027", "year": "2026/2027", "stage": "review", "waiting": true}],
  "stages": ["preflight", "convert", "verify", "rules", "ai_rules", "review", "build", "tests", "go_live", "swap", "load", "done"],
  "limit_usd": 5.0,
  "year": "2026/2027", "key": "2026_2027", "stage": "review",
  "waiting": "waiting for your review: 2 AI-reader findings to tick; 3 rules written by the AI to approve",
  "spent_usd": 0.91, "book": "/srv/books/student_handbook_2026.pdf",
  "log": [{"at": "2026-12-01 10:02:11", "stage": "ai_rules", "message": "done"}],
  "change_summary": null, "todo": null, "backup": null, "tests": null,
  "carried_over": ["2.2.2.7 Accounting Information Systems"],
  "review_open": true
}
```

`POST /admin/v1/runs` with `{"action": "continue", "year": "2026_2027"}` returns `202`:
```json
{"id": "20261201-101500-a1b2", "kind": "update", "args": ["update", "--year", "2026_2027"],
 "started": "2026-12-01 10:15:00", "started_by": "8d0f5c2e-…", "state": "running", "code": null,
 "finished": null, "total_lines": 0}
```

`POST /admin/v1/review/rules/al-extraction%3A2.2.8.30?year=2026_2027` with `{"decision": "approved"}` returns `409`:
```json
{"errors": ["this rule fails an automatic check and cannot be approved: no student can qualify"]}
```

## 5. The yearly update: stages and what the UI shows

One update per handbook year (`2026_2027`). It moves through these stages in order. `GET /status` gives the current
`stage` and, when it has stopped, `waiting` (why).

| Stage | Label | What happens | Can stop for |
|---|---|---|---|
| `preflight` | Preflight | Checks the PDF, keys and tools | A missing PDF or key |
| `convert` | Convert | Reads the PDF into tables and text (no AI) | Converter problems (fix them, or `force`) |
| `verify` | AI reader | An AI second reader compares PDF pages with our data (**paid**) | Cost over the limit (`yes`) |
| `rules` | Rules | Code parsers and last year's identical rules | (nothing) |
| `ai_rules` | AI rules | Two AI models write the remaining eligibility rules (**paid**) | Cost over the limit (`yes`); sections the AI can't solve |
| `review` | Your review | **A person decides** (section 7) | Open findings, rules or categories |
| `build` | Build | Builds the knowledge base in a staging folder | A rule changed after the review |
| `tests` | Tests | Runs the test suite on the staged build | Failing tests (fix them, or `force`) |
| `go_live` | Go live? | **A person decides** to put it live | Always: waits for `go_live` |
| `swap` | Swap | Saves the live edition, then puts the build live | (nothing) |
| `load` | Neo4j | Loads Neo4j (search, graph, travel times) | Neo4j not running (or `no_neo4j`) |
| `done` | Done | Summary: what changes for students, and to-dos | (nothing) |

**Which button to show:**

| Situation (from `GET /status` and `GET /runs/current`) | Show |
|---|---|
| `runs/current.state == "running"` | The live output (section 6). Disable every action button. |
| No update yet (`year == null`), or the last one is `done` | "Start a new handbook": upload the PDF, show its year, then **Start** (see "Starting with a new handbook" below) |
| `stage == "review"` and `review_open` | The review (section 7), then **Continue** once `open` is all zeros |
| `stage == "go_live"` and `waiting` | `change_summary`, then **Go live** (`action: "go_live"`) after a confirm dialog |
| Any other `waiting` | The `waiting` text and **Continue** (`action: "continue"`) |
| `stage == "done"` | `change_summary`, `tests`, `todo`. If `live_year` ≠ `year`, say another edition is live (section 8). |

**Starting with a new handbook.**

1. Upload the PDF the admin picked:
   ```js
   const res = await fetch(`${BASE}/admin/v1/books?name=${encodeURIComponent(file.name)}`, {
     method: "POST", body: file, headers: { "Content-Type": "application/pdf", Authorization: `Bearer ${token}` } });
   const book = await res.json();   // 201 {"name": "student_handbook_2026.pdf", "size": 35651584, "uploaded": "…", "year": "2026/2027"}
   ```
   - **Answers:** 400 "this is not a PDF file" (the file's first bytes are checked, not just its name), or 413 when it
     is over 100 MB (`admin_api.max_upload_mb`).
   - **Names:** cleaned, and an existing file is never overwritten (`-2`, `-3`, … are added).
2. Show what was uploaded: "the 2026/2027 handbook, 34.0 MB". If `year` is `null`, the PDF has no handbook year in
   it, so warn that it is probably not the UGC handbook.
3. Start with the book's name: `POST /runs {"action": "start", "book": "student_handbook_2026.pdf"}`. A full path
   on the server works too, for local use. Earlier uploads are listed by `GET /books`.

**Command-line hints in `waiting`.** The text is shared with the command line, so it may end with a hint like
`make handbook-update YEAR=2026_2027 YES=1`. Hide the hint and offer the matching option instead:

| Hint | Request body |
|---|---|
| `YES=1` | `"yes": true`: approve a paid step over the spending limit (`limit_usd`) or with an unknown price. Show the amount from the text and ask first. |
| `GO_LIVE=1` | `"action": "go_live"` |
| `FORCE=1` | `"force": true`: go past converter problems or failing tests. Make it a deliberate, separate button. |
| `NO_NEO4J=1 to load it later` | `"no_neo4j": true`: skip the Neo4j load for now |
| `continue without NO_NEO4J` | `"no_neo4j": false`: Neo4j is running now, so load it |
| `REVERIFY=1 to read again` (an output line, not a stop) | `"reverify": true`: run the paid AI reader again |

Money: `spent_usd` against `limit_usd` makes a good progress bar. The paid steps are listed under `GET /usage?year=` →
`handbook_update.steps`.

## 6. Runs: starting work and showing its output

An update or a switch runs for minutes or hours, so it is a **run**: a separate process on the server.

1. `POST /runs` (or `POST /editions/{name}/switch`) answers **202** at once with the `Run`.
2. Follow its output with `GET /runs/{id}/events`, as server-sent events:
   ```
   id: 12
   event: line
   data: {"n": 12, "text": "  ✓ rules: 120 sections"}

   event: done
   data: {"state": "finished", "code": 0}
   ```
3. On `done`, read `GET /status` again: the run has moved the update on, or it stopped with a new `waiting`.

```js
// fetch-based SSE: EventSource can't send an Authorization header (and a token in the URL would end up in logs).
// The mockup page reads it the same way (follow() in ui-mockup/public/admin.js).
async function follow(runId, token, onLine) {
  let since = 0;
  for (;;) {                                         // reconnect until "done"
    const res = await fetch(`${BASE}/admin/v1/runs/${encodeURIComponent(runId)}/events?since=${since}`,
                            { headers: { Authorization: `Bearer ${token}` } });
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut); buffer = buffer.slice(cut + 2);
        const event = /^event: (.*)$/m.exec(block)?.[1];
        const data = JSON.parse(/^data: (.*)$/m.exec(block)?.[1] || "null");
        if (event === "line") { onLine(data.text); since = data.n + 1; }
        if (event === "done") return data;           // {state, code}
      }
    }
  }
}
```

**Reconnecting:** pass `?since=<next line>`, or send `Last-Event-ID`. Lines already
shown aren't sent again. **Polling** works too: `GET /runs/{id}?since=n` returns `lines` from `n`, plus `state`.

**Run fields:**
- `state`: `running`, `finished` (exit 0), `failed`, or `interrupted` (the API restarted while it ran; continuing
  the update picks up from the last finished stage).
- `code`: `0` done, or stopped and waiting for you; `1` stopped (for a switch: the files were switched but Neo4j was
  not reloaded, and the output says what to run); `2` error; `3` busy (another handbook job holds the lock).

**One at a time:** only one handbook job runs at once, whether it was started here or on the server's command line
(`make handbook-update`). Starting another returns **409**, with what is running and since when. Review decisions
also return 409 while a run is going. On page load, check `GET /runs/current` and re-attach to a running run.

## 7. The review

`GET /review?year=` (the first call after a build can take about 30 seconds; it is cached after that):

```json
{
  "available": true,
  "findings": [{"id": "body:2.2.4.5:p77#0", "page": 77, "title": "2.2.4.5 Physical Science", "kind": "missing",
                "item": "Duration", "explanation": "…", "extracted": "…", "pdf": "…", "ack": null}],
  "cards": [{"id": "al-extraction:2.2.8.27", "title": "…", "status": "pending", "review_status": "unverified",
             "blocked": false, "text": "<handbook section, Markdown>", "plain": ["C or better in English", "…"],
             "eligible": ["Sinhala A, Tamil A, English A (Arts stream)"], "not_eligible": ["…"],
             "issues": [{"level": "warning", "message": "…"}]}],
  "categories": [{"code": "141", "name": "Sports Science", "marks": {"sports_health": 10, "science_research": 6},
                  "accepted": false, "copied_from": "082 Sports Science and Management"}],
  "open": {"findings": 1, "cards": 1, "categories": 1}
}
```

Three lists, best shown as tabs with the `open` counts. The review is complete when `open` is `0 / 0 / 0`, and then
**Continue** builds and tests.

- **AI-reader findings:** our data next to what the AI read on the PDF page. Show `extracted` and `pdf` side by side.
  The person answers `real` ("a real problem, and I fixed it") or `ok` ("not a problem"). Decided once `ack` is set.
- **Rules written by the AI:** the handbook text (`text`, Markdown) next to the rule in plain English (`plain`; a line
  starting `EITHER option` or `OR option` begins an alternative, and lines indented by four spaces belong to it), with example students who qualify or don't (`*` marks a subject the
  section doesn't list) and `issues`.
  - `blocking` issues: `blocked: true` means the rule can **only be rejected**. Disable Approve; the server
    returns 409 anyway.
  - `review_status: "unverified"`: only one model wrote it. Point this out.
  - `status`: `pending` (to decide), `approved`, `rejected` (goes back to the AI on Continue), or `stale` (approved,
    but the rule changed since: decide again).
- **New courses' categories:** interest marks (0–10) for courses new this year, drafted from the most similar course
  (`copied_from`). Confirm with `POST /review/categories/{code}`. To change the marks, the backend owner edits
  `data/reference/course_categories.json`.

Hide decided items by default and offer "Show decided". Hide an item as soon as it is clicked, then confirm with
`GET /review`.

## 8. Editions (the safety switch)

`GET /editions` lists the edition students use now (`live_year`) and every saved edition, newest first. Every
publish and every switch saves the live edition first, and saved editions are never deleted:

```json
{"live_year": "2024/2025",
 "editions": [{"name": "2025_2026__20261129-233940", "academic_year": "2025/2026", "created": "2026-11-29 23:39:40",
               "reason": "live before switching to 2024/2025 (saved 2026-11-29 23:22:18)", "files": 30}]}
```

`POST /editions/{name}/switch` with `{"reload_neo4j": true}` puts one live as a **run** (follow it as in section 6).
It restores the handbook text, the knowledge graph and rules, name mappings, travel data and cut-offs; interest
categories stay as they are.

Ask for confirmation first, naming both years, for example "Replace live 2025/2026 with 2024/2025 saved on
29 Nov?". Afterwards, remind the person that the **student API must be restarted** to use the switched edition.

## 9. Usage and costs

`GET /usage?days=30&year=2026_2027` reads Langfuse on the server; the Langfuse keys never leave it. If Langfuse is
off or rejects its keys, the answer is still **200**, with `unavailable` (the reason) and no numbers: show the reason.

| Field | Contents |
|---|---|
| `totals` | `cost_today`, `cost_7d`, `cost_period`; `students_today`, `students_7d`, `students_period`; `chats_7d`, `recommendations_7d`, `career_7d` |
| `daily[]` | One entry per day: `date`, `cost`, `runs`, `students`, `by_feature {feature: cost}`. Good for a stacked bar chart. |
| `features[]` | `feature` (Course chat, Recommendations, Career research, Handbook update, …), `audience` (`students` or `admin`), `runs`, `cost`, `avg_cost`, `p95_latency_s` |
| `models[]` | `model`, `calls`, `input_tokens`, `output_tokens`, `cost` |
| `students[]` | Top 10: `student` (account id; show it shortened, not as a name), `chat`, `recommendations`, `career`, `cost`, `last_day` |
| `health` | `calls`, `errors`, `warnings`, `problems [{level, feature, count}]` |
| `handbook_update` | With `?year=`: `estimate_usd`, `steps [{step, estimate_usd, at, approximate?}]`, and `actual {cost, calls, by_model}` (what Langfuse recorded) |

A step with `estimate_usd: null` had no price when it ran ("unknown"). One with `approximate` was filled in later:
show "≈" and use the text as a tooltip.

## 10. Audit log

`GET /audit?limit=100` lists what admins did, newest first. The entries are kept in the `admin_audit` table of the
database the student API uses (Supabase Postgres with `SUPABASE_DB_URL`). If that can't be written, an entry goes to
`data/admin_audit.log` instead, so nothing is lost, and entries from before the table existed stay listed. Filters
(table entries only): `action` (e.g. `user.*` for every user action), `admin` (an admin's user id), `user` (the
student it was about), `since` (an ISO date). User actions also carry `target_user` and `reason`.

```json
[{"at": "2026-12-01T10:16:02+05:30", "admin": "8d0f5c2e-…", "via": "supabase", "email": "admin@example.com",
  "action": "rule.decide", "detail": {"year": "2026_2027", "id": "al-extraction:2.2.8.27", "decision": "approved", "note": ""}}]
```

The actions are `book.upload`, `finding.tick`, `rule.decide`, `category.confirm`, `run.start`, `run.continue`,
`run.go_live` and `edition.switch`. Reads aren't recorded, and neither are refused requests.

## 11. Setup: database, Supabase secret key, production

The admin API uses the **same database as the student API** (`SUPABASE_DB_URL`, or `data/memory/chat_memory.db`
in development) for the audit log and, from the next phases, users, usage and plans.

1. **Tables:** run each file in `supabase/migrations/` in the Supabase SQL Editor (newest:
   `20261202000000_admin_audit_account_status.sql`). SQLite creates them itself.
2. **Secret key** (changing roles, suspending accounts): Supabase dashboard -> Project Settings -> API Keys ->
   Secret keys -> create one (`sb_secret_...`). Put it in **`.env.admin`** as `SUPABASE_SECRET_KEY` (copy
   `.env.admin.example`). Only the admin API loads that file (`make admin-api`; in Docker only the `admin-api`
   service gets it). Never in `.env`, the student API, the web server or a browser.
3. **Check:** `GET /setup` (signed in) answers `ready: true`, or lists what to fix in `problems`.
4. **Production server:** `CAMPUSYAMU_ENV=production`. Then the student API refuses to start without Supabase
   sign-in, never creates local accounts (`POST /v1/auth/signup` answers 404), and refuses to start if it can see
   `SUPABASE_SECRET_KEY`. The admin API refuses to start without admin sign-in or without `SUPABASE_DB_URL`.

**Suspended accounts:** the student API checks the `account_status` table on every signed-in request (cached for a
minute) and answers `403 "This account is suspended…"`, even while the student's sign-in token is still valid.
Suspending from the admin panel comes in the next phase.

## 12. Users

The directory and the actions on an account. Reads come from Supabase's own user table (`auth.users`, through
`SUPABASE_DB_URL`) joined with ours; without Supabase Postgres the user endpoints answer 503. Changes to the account
(role, ban) go through Supabase's admin endpoints, so they need `SUPABASE_SECRET_KEY` (section 11).

**Directory:** `GET /users?q=anna&role=student&status=active&plan=plus&page=1&per_page=50` (newest first, `q` matches
email or name; `plan` keeps those on that plan now). Each user: `id, email, name, avatar_url` (Google picture), `avatar` (the app's animal), `providers` (email,
google), `role` (admin | student), `status` (active | suspended), `suspended_until`, `status_reason`, `created_at`,
`last_sign_in_at`, `last_active` (YYYY-MM-DD of their latest paid call, chat or saved search), `plan` (their plan
now). `total` counts every
match, for paging.

**Detail:** `GET /users/{id}` adds `usage` (`today` per action `{used, limit, bonus}`, `last_7_days`, `last_30_days`,
`by_day`), `quota_grants`, `saved_search` (stream, Z-score, district), `chats` (count, last), `supabase_banned_until`,
`audit` (every admin action on this user), `plan` (`id, name, source: subscription | default, status, ends_at`) and
`subscriptions` (all of them, newest first). Each usage entry has `used, limit, bonus` (today) and `month_used,
month_limit` (0 = no limit).

**Shared accounts (measure only):** `GET /users/sharing?min_profiles=3&days=90&limit=50` lists accounts that searched
with several different students' results, most first. Nothing is blocked; a person decides. Each saved search leaves
two short hashes (never the marks; `search_prints` table, `campusyamu.api.account_sharing`): `profiles` counts
different results (any change of grades or Z-score, so one student trying "what if" adds some too); `cores` counts
different stream + A/L subject names + district, which one student can't change, so `cores` above 1 is the strong
sign. Each entry: `user` (as in the directory; only `id` if the account can't be read), `profiles`, `cores`,
`searches`, `first_seen`, `last_seen`. 503 until the `20261225000000_search_prints.sql` migration has been run
(searches are still saved before that). The Users screen shows it under the directory.

**Actions:** every one takes a `reason` (3+ characters, kept in the audit log with the user it was about) and answers
`{done, user, notes}`. `done: false` means nothing needed changing. `notes` says what happened and when it takes
effect: show them.

| Action | Effect | Refused (409) |
|---|---|---|
| role → admin | admin access at their next sign-in | a suspended account (reactivate first) |
| role → student | admin access stops **within a minute**, even with a sign-in still open | your own role; the last admin |
| suspend | the student app refuses them **within a minute**; Supabase ban; signed out everywhere | yourself; an admin (remove the role first) |
| reactivate | let in again within a minute; ban lifted | — |
| sign-out | can't refresh their sign-in: signed out when it runs out (≤ 1 hour); suspend to stop them at once | — |
| usage reset | today's count of one action → 0 | unknown action (400) |
| quota grant | `extra` calls a day for `days` (≤ 90), added to the daily limit; shown as `bonus` in their usage | an action with no limit (400) |
| notification | a message to this one student, shown in the app's bell | a blank English text, or a Sinhala / Tamil title without its text (400) |

**Notifications:** `POST /users/{id}/notifications` writes to one student; for everyone, use an announcement (section
14). English is required (title up to 120 characters, text up to 1000), Sinhala and Tamil are optional. The `reason`
stays in the audit log (`user.notify`) and is never shown to the student. A sent notification can't be edited or taken
back. The student is also told automatically when an admin gives extra calls, or gives, extends or ends a plan; the last
of the `notes` says whether that worked. Needs the `20261228000000_notifications.sql` migration: until it has been run,
sending answers 503, while extra calls and plan changes still work without telling the student.

Removed admins are refused because the admin API re-reads the role from `auth.users` (cached for a minute) for every
Supabase sign-in, instead of trusting only the token. The machine token (`ADMIN_TOKEN`) isn't affected.

**Suggested screens (`/ctrl`):** a Users table (search box, role and status filters, paging) → a user page with the
profile, usage bars per action (used / limit, bonus marked), grants, saved search, chats count and the audit history,
and buttons Make admin / Remove admin, Suspend (days or until reactivated) / Reactivate, Sign out everywhere, Reset
today's usage, Give extra quota. Each button opens a small dialog that asks for the reason; show the `notes` after.

## 13. Plans and billing

**Plans** (`plans` table) set the limits of each paid call per day and per month (`{"day": 150, "month": 3000}`;
`null` = no limit of that kind), plus a name, prices (`price_lkr`, `price_usd`, `billing_interval`) and an order for a
pricing page. Exactly one plan is the **default**: every student without a subscription is on it. The first time plans
are used, `free` is made from settings.yaml `limits` (per day), so nothing changes until you edit it. Limit changes
count at once for everyone on the plan.

- `id` is a slug kept forever (`plus`, `pro`). Every plan lists limits for every paid call.
- **Archive** a plan (`active: false`): no new subscriptions; those it has keep it until they end.
- The default plan can't be archived. To change which plan is the default, make another plan the default
  (`is_default: true`); the old one stops being it.

**Subscriptions** (`subscriptions` table) put a student on a plan until a date. For now an admin gives them
(scholarships, beta testers, support): `POST /users/{id}/subscriptions {plan_id, days, trial?, reason}`. A new one
replaces the student's current one. **Extend** adds days (from the end, or from today if it has ended). **Cancel** ends
it now. Nothing renews by itself yet: when a subscription ends, the student is back on the default plan, and nothing is
deleted. A subscription counts while it is `active` or `trialing` and its period hasn't ended, or while `past_due`
within `plans.grace_days` (settings.yaml, default 3) after it (that is for the payment gateway later).

**What students see:** `GET /v1/me` has `plan` (`id, name, source, status, ends_at`) and per-action usage with
`month_used, month_limit`. `GET /v1/plans` (no sign-in) lists the plans on offer for a pricing page. At a limit the
message names the plan: "Daily limit reached: 60 chat questions a day on the Free plan. Try again tomorrow." or
"Monthly limit reached: … It resets on 1 January."

**Billing summary:** `GET /billing/summary`: subscriptions per plan (by status), how many were given by an admin,
those ending in the next 7 days (with emails), how many ended in the last 30. `revenue` is `null` until a payment
gateway is connected.

**Suggested screens (`/ctrl`):** a Plans page (a card per plan: limits per day and month, prices, subscribers; edit in
a form that asks for a reason; a "Default" badge and a "Make default" action; archive) and a Billing page (the
summary, with the ending-soon list linking to each user). On the user page: the current plan with its end date, and
Give plan / Extend / Cancel buttons.

## 14. Site and costs

**Switches** (`app_flags`; the student API reads them with a 30-second cache, so a change counts within half a minute):

| Switch | What students get |
|---|---|
| maintenance `{on, message}` | every `/v1` call answers **503** with the message, except `/v1/health`, `/v1/site` and `/v1/plans` (the app can still show the notice). The admin API keeps working |
| sign-ups paused | accounts created after the pause get **403** "New sign-ups are paused…". With the "Before User Created" hook on, Supabase refuses to create any new account during the pause (email, Google or a direct call). Set up once: run `20261228010000_block_signups_while_paused.sql`, then Supabase dashboard → Authentication → Hooks → Before User Created → Postgres function `refuse_signups_while_paused` |
| languages `{si, ta}` | `GET /v1/site` tells the app which interface languages to offer (English always) |
| a paid feature paused | chat and research answer **503** with the message; AI recommendations still search, matching interests by keywords, with the message in the report's notes |

**Announcements:** site-wide notices with English text (Sinhala and Tamil optional; the app falls back to English), a
level (info or warning), a start, an optional end, and whether students may dismiss them. `end_now: true` stops one.
Students on the site see a new one as a popup within a few seconds (`GET /v1/site/live`): a warning at once, a normal one
when they aren't typing. `GET /v1/site` gives the app the ones showing now, warnings first. An ended one stays in the app's announcements list
(`GET /v1/announcements`) for 30 days, so correct the text of a wrong one before ending it.

**AI costs:** the student API records every AI call in `llm_spend` (day in Sri Lanka time, feature, model, calls,
tokens, USD from settings.yaml `tracing.prices`). This doesn't wait for Langfuse, so budgets act within a minute.
`GET /costs` adds it up per day, feature and model, and lists models without a price, whose tokens are counted but not
their cost. Handbook updates aren't included, since they show their own costs.

**Budget:** `POST /costs/budget {daily_usd, monthly_usd, alert_at: [50, 80, 100], auto_pause: ["research"]}`. At most
once a minute after an AI call, the spend is compared with it. Each level crossed writes one `cost.alert` to the audit
log. At 100%, the `auto_pause` features are paused with `by: "budget"` until the day or month resets, and that
records `cost.auto_pause`. A pause an admin set is never touched. `GET /site` → `costs.level` is `ok`, `warning` or
`over`.

**Suggested screens (`/ctrl`):**
- **Top banner:** when `costs.level` isn't `ok`, or maintenance is on.
- **Site page:** toggles for maintenance (with a message), sign-ups, and Sinhala / Tamil. One row per paid feature
  with Pause/Resume and a message, showing "paused by budget until …" when the budget paused it. Each toggle asks for
  a reason.
- **Announcements:** a list with Create / Edit / End now, and three text boxes (EN / SI / TA).
- **Costs page:** a cost-per-day chart, tables by feature and by model, a warning for unpriced models, the budget form,
  and the alerts list.

## 15. Suggested screens

The mockup admin page (`make admin-api`, then `npm start` in `ui-mockup`, then `http://localhost:5173/admin`) shows
one way to lay this out:

1. **Handbook update:** the year, a stage stepper (`stages`, with review and go-live marked as human steps), money
   spent against the limit, the waiting message with its buttons, and the live output.
2. **Your review:** three tabs with counts (section 7).
3. **What changes for students:** `change_summary`, tests and to-dos, after the build.
4. **Editions:** the switch (section 8).
5. **Usage and costs:** KPI cards, cost per day, and tables by feature, model and student (section 9).

The mockup is for checking only. It runs behind a small server that adds `ADMIN_TOKEN`; the real UI signs in with
Supabase instead.

## 16. Deploy

Puts the newest `uat/all` live without waiting for 23:00. The admin API never controls the server: it leaves a request,
and the server does the same run as at night, with its health check and rollback ([DEPLOY.md](DEPLOY.md)).

**Flow for the UI:**

1. `GET /deploy` when the card opens. If `pending.checked_at` is older than about 10 minutes, `POST /deploy/check`.
2. Show `pending.server`, `pending.commits` and `warnings`. **Deploy now** is on when `can_deploy`; otherwise show `why_not`.
3. `pending.by_hand` lists what the deploy does **not** do. When `migrations` is not empty, the admin must tick "I ran
   these in Supabase" (`migrations_run: true`); without it the answer is 409. Show `settings` and `systemd` as reminders.
4. After a confirm dialog: `POST /deploy {commit: pending.newest.commit, migrations_run}`.
5. Ask `GET /deploy` every 3 seconds while `state` is `requested` or `running`, and show `running.label`.
   **The deploy restarts the admin API and the page's own server**: calls fail for a while. Show "restarting…" and keep asking.
6. When `state` is `idle` again, show `last`: `deployed`, `rolled_back` (the old version is running), `blocked` (nothing
   was changed) or `failed` (check the server), with its `message`.

`state: "unavailable"` means this machine doesn't deploy (a Mac): hide the buttons. A request nobody picks up within a
minute gives a warning that the server's watcher is off. Every request is in the audit log: `deploy.check` and
`deploy.request` (from, to, number of commits, migrations).
