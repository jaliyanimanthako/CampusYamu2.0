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
11. [Suggested screens](#11-suggested-screens)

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
| `GET /health` | up, version, live edition, sign-in mode (no token) | `Health` |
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
| `GET /audit?limit=100` | what admins did, newest first | `AuditEntry[]` |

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

`GET /audit?limit=100` lists what admins did, newest first:

```json
[{"at": "2026-12-01T10:16:02+05:30", "admin": "8d0f5c2e-…", "via": "supabase", "email": "admin@example.com",
  "action": "rule.decide", "detail": {"year": "2026_2027", "id": "al-extraction:2.2.8.27", "decision": "approved", "note": ""}}]
```

The actions are `book.upload`, `finding.tick`, `rule.decide`, `category.confirm`, `run.start`, `run.continue`,
`run.go_live` and `edition.switch`. Reads aren't recorded, and neither are refused requests.

## 11. Suggested screens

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
