# CampusYamu architecture

CampusYamu turns the UGC *Student Handbook 2024/2025* into an admissions advisor:
which courses a student can apply for, how their Z-score compares with past
cut-offs, how far each campus is from home, which courses fit their interests,
and in what order to list them. Every number comes from data the project builds
and checks; language models only read free text (interests, questions) and word
explanations.

## Student pipeline (LangGraph)

`src/campusyamu/pipeline/graph.py` — one run per student, used by the CLI and the API.

```mermaid
flowchart TD
    A[validate_profile] -->|bad input| Z([end with errors])
    A --> B[find_courses]
    B -->|one Send per course| C[analyze_course x N<br/>Z-score agent]
    B -->|if interests given| D[score_preferences<br/>preference agent]
    C --> E[assemble]
    D --> E
    B -->|nothing to analyse| E
    E --> F[course_details<br/>handbook section per course]
    F --> G[rank_suggestions<br/>3 orders + what-if]
    G --> H[explain_rankings<br/>feedback per course]
    H --> Y([report])
```

| Node | Agent | What it does | LLM |
| --- | --- | --- | --- |
| validate_profile | course_finder | A/L subjects and grades, admission district (§1.5), home town | – |
| find_courses | course_finder + knowledge_graph + travel_time | A/L eligibility from the graph's rules, O/L checks, aptitude tests, teaching site and travel time per offering | – |
| analyze_course | zscore | past cut-offs for the admission district, calibrated estimate ± uncertainty, band | – |
| score_preferences | preference | interests → categories; match (1–10), mismatch (−1…−10), net per course | 1 call (keyword fallback) |
| assemble | – | bands, interest groups, preference score per row | – |
| course_details | course_details | the course's own handbook block (programmes, duration, medium, notes) | – |
| rank_suggestions | ranking | order 1 Z-score, order 2 interests + cut-off, order 3 + distance; what-if re-ranking | – |
| explain_rankings | ranking.feedback | summary, a note per course, "if you care more about…" advice | 1 call (template fallback) |

### The student's own order (`agents/my_order/`)

After the pipeline, a student can build their own order from their courses and have it checked
(`POST /v1/recommendations/my-order`, or `make my-order ORDER="008B 008C 008G"` in the terminal). It works on the
saved report, so nothing in the pipeline runs again. The student keeps their order: there is no suggested order,
only a suggestion per course (move up, keep, move down, your choice) with the trade-off behind it.

- `analysis.py` (no LLM) holds the rules. It applies the handbook's selection rule (§3.1 point 14: the highest
  course on the list that the Z-score reaches) and finds:
  - courses that are never given where they are, compared with the course that blocks them or, when it comes
    first, the likely placement; those that match the interests are worth moving, the rest are harmless;
  - the likely placement (the first strong course);
  - an interest whose courses all come after the likely placement;
  - a much closer option about as good;
  - a missing safety net, interest matches listed too low or missing, a short list, aptitude tests, O/L checks.

  From these it builds `decisions`: the rules' suggestion per course, in priority order. Interests come first:
  a likely placement outside the interests goes down, and interest courses that are never given go up. Then how
  likely: ambitious interest courses go to the top, because later rounds only move a student up. Distance comes
  last, only between interest courses.
- The numbers come from the Z-score analysis: past cut-offs per year (`cutoff_history` in each report row, or
  `history.py` for reports saved before that), the forecast ± range, its confidence, and the years at or above.
  Chances are only ever words.
- `feedback.py` holds the judgement. One call to `models.<provider>.my_order` (`gpt-6.1-terra`, strict schema)
  gets the student, full facts for the courses that matter and one line for the rest. It weighs interests, past
  cut-offs and distance, and returns a summary and up to 15 suggestions with two-sided reasons. Each suggestion
  is checked before it is shown: a known course, once; "move up" only for a course that matches the interests;
  no percentage or odds; every decimal one of the facts. One that fails is dropped, and the rules' suggestion
  for that course is used. Without a key, the rules' suggestions are used.
- The promotion note (§4.2) and the deadline note (§5 C) are fixed text. Signed in, the check is saved in
  `student_orders`.

## Components

```
src/campusyamu/
├── core/              paths.py (every file location), settings.py (config/settings.yaml), openai_client.py
├── knowledge_graph/   handbook → tables/prose → A/L rules → NetworkX graph; eligibility checker; Neo4j export; graph chatbot
├── handbook_search/   parent/child chunks, OpenAI, Gemini and OpenRouter embeddings, Neo4j vector + BM25, RRF, optional cross-encoder rerank
├── agents/
│   ├── course_finder/   step 1: courses a student can apply for
│   ├── zscore/          historical cut-off analysis (SQLite)
│   ├── travel_time/     home town × campus road matrix (SQLite), teaching-site placement
│   ├── course_details/  handbook block per course, found by course code
│   ├── preference/      interest categories, match/mismatch marks
│   ├── ranking/         suggestion orders, what-if sensitivity, feedback
│   ├── my_order/        the student's own order checked against how UGC selects (after the pipeline)
│   └── career_trends/   web research (Tavily/Firecrawl, Reddit) + research agent + cited future SWOT
├── pipeline/          the LangGraph student pipeline + CLI
└── web/               stdlib HTTP server, single-page UI, course chat, career-outlook cache
```

## Data

```
data/
├── raw/          as received: handbook PDF/Markdown + UGC tables, travel CSVs, Z-score DB
├── reference/    owner-curated: owner_interpretations, A/L subject list, course categories, travel decisions
├── processed/    built by the pipelines: knowledge_graph/ (graph, rules, chunks, embeddings), travel/travel_times.db
└── cache/        career_paths_cache.json, career_outlooks/<course>.json (web research, reused across students)
outputs/          reports and run outputs (gitignored)
config/           settings.yaml — weights, thresholds, default models, web port
```

`data/processed/knowledge_graph/source_registry.json` records each raw source's
path and SHA-256; the build refuses to use a changed source until it is
re-registered (`make kg`).

`data/raw/handbook/edition.json` says which handbook edition is live: academic
year, PDF page count, the row count each table must have, and the expected
parser and reference-student results (the tests compare against these). Without
it the 2024/25 edition is assumed. The registry, the parsers, the prompts and the
tests read it instead of hard-coding a year (`core/edition.py`). Parser tests that
check known handbook text use the frozen copy in `tests/fixtures/handbook_2024_2025/`.

### Yearly handbook update (`admin_panel/`)

Each year's UGC book (published before applications) holds that year's courses
and the previous year's cut-offs. One resumable workflow (`admin_panel/workflow.py`)
takes it from PDF to live; each run goes as far as it can and says why it stopped:
(the same workflow is behind the admin API, `admin_api/`, `make admin-api`, for the admin UI: see
[ADMIN_API.md](ADMIN_API.md); one handbook job runs at a time, shared lock in `admin_panel/lock.py`)

```
make handbook-update BOOK=~/Downloads/new_book.pdf   # start
make handbook-review YEAR=2026_2027                  # you: AI-reader findings, AI rules, new courses' categories
make handbook-update YEAR=2026_2027                  # continue (GO_LIVE=1 at the end; YES=1 for a paid step over the limit)
make handbook-status YEAR=2026_2027                  # where it is, what it waits for
make handbook-rollback RELOAD=1                      # restore the previous edition (and reload Neo4j)
```

Stages: preflight (keys, Neo4j, disk) → convert → AI second reader (paid) → rules
(code parsers + last year's rule where the text is unchanged) → AI rules for changed
sections (paid; failing rules go back to the AI) → **your review** → build (graph,
viewer, travel, search chunks, embeddings) → tests on the build → **go live?** (what
changes for students) → backup + swap → Neo4j load. Everything before the swap runs
with `CAMPUSYAMU_HOME` set to `data/staging/<year>/build/`, so the live app never sees
a half-updated edition. Paid steps run on their own while the estimate stays under
`handbook_update.spend_limit_usd` (settings.yaml, with a price list); above it, or for
a model without a price, they ask. The single steps (`handbook-convert`, `-verify`,
`-publish`, …) remain for debugging.

* **Convert** — tables are read from the PDF's table layout, the body through
  pymupdf4llm plus deterministic clean-up, the cut-offs from the rotated pages.
  On the live year it doubles as an answer key against the hand-made files
  (tables, rule sections, search sections, course cards: `make handbook-test`).
* **Verify** — gpt-4o compares page images with the staged data and must quote
  the page; claims the PDF text or the staged data contradict are dropped.
  `make handbook-calibrate` plants errors in the live year to measure it.
* **Publish** — refuses when the converter found problems; runs the whole free
  pipeline in a temporary copy first, then backs up everything it changes,
  installs the staged files and `edition.json`, drops name-mapping aliases of
  courses that are gone and imports cut-offs for a year not yet in
  `z_scores.db`. Finish lists what needs a person: interest categories for new
  courses, offerings without a confirmed campus, a changed Arts section.
* **A/L rules written by the AI** (`admin_panel/rules_review.py`, `knowledge_graph/rule_sanity.py`) —
  two models agreeing is not enough (in 2025/26 both accepted a Law rule nobody could satisfy). A
  section whose requirement text is word for word last year's reuses last year's accepted rule
  (carry-over, re-validated on the new lines). Every AI rule must pass behavioural checks — its grade
  counts fit three subjects, at least one student qualifies (per course) — inside the extraction loop
  (a failure goes back to the model) and again at finish (a failure is sent back to the AI). Then the
  owner approves each remaining AI rule; approvals are in `rule_approvals.json` and stop counting when
  the rule changes. Code-parsed and carried-over rules need no approval.

## Rules and provenance

* **A/L eligibility** — handbook prose is parsed deterministically where possible;
  remaining clauses were proposed by a model, verified, and accepted only when a
  behavioural check over every subject/grade combination agrees
  (`knowledge_graph/al_rule_semantics.py`). Ambiguous wording is settled by the
  project owner in `data/reference/owner_interpretations.json`, with test cases.
* **Arts stream** — §2.2.1.1 basket rules are executed directly (`arts_rules.py`).
* **"N other subjects"** — such clauses are checked jointly with the grade clauses,
  so one subject cannot satisfy both.
* Every eligibility answer cites the handbook section and page.

## Language-model use and guardrails

| Where | Input | Output | Guardrails |
| --- | --- | --- | --- |
| preference | student's interests | categories + marks per eligible course | strict JSON schema with enums; unknown ids dropped; missing marks filled from reviewed category marks |
| ranking feedback | computed what-if facts | summary + note per course | may only reference given courses; template fallback |
| course chat | question + course section + student's facts + handbook search + career outlook | cited answer | answer only from numbered sources; never promise admission; unknown source ids dropped |
| career research | course name | cited 5-year SWOT | runs only when a student asks; evidence-referenced findings, guardrails in `career_trends/analysis_guardrails.py` |
| knowledge graph | handbook clauses | rule proposals | offline, owner-reviewed; not used at request time |

Every prompt lives in `src/campusyamu/prompts/` (one module per area); `python -m campusyamu.prompts` lists them and `python -m campusyamu.prompts <name>` prints one exactly as sent.

All structured calls go through `core/llm.py`; the one exception is the streamed course-chat answer, which goes through LangChain (`core/chat_stream.py`: ChatOpenAI, ChatGoogleGenerativeAI, ChatGroq, OpenRouter via ChatOpenAI) so its text can reach the student as it is written.
`core/llm.py` builds OpenAI Responses API requests (`store: false`);
with `llm.provider: gemini` in `config/settings.yaml` they are translated to Gemini `generateContent`
(structured output via `responseJsonSchema`, function calling with thought signatures kept), with
`llm.provider: openrouter` or `groq` to Chat Completions (`response_format` JSON schema, `tools`), and the
replies translated back, so callers never branch. Keys live in `.env`; models are
`models.<provider>.<role>` in `config/settings.yaml`. Handbook search keeps every provider's vectors
(one Neo4j index each) and queries the `llm.embedding_provider` one (Groq has no embeddings).

Tracing (`core/tracing.py`, optional): with `LANGFUSE_*` keys in `.env`, `llm.post_responses`,
`llm.chat_completions`, the embedders and Gemini Decision each record one Langfuse generation
(named from the caller's user agent, e.g. `CourseChat: course_answer`; tokens and cost included),
nested under one trace per API request (`chat`, `recommendations`, `career research`) that carries
the student's id. Thread pools hand work over with `tracing.bind(fn)` so it stays in that trace.

## API and web page

`python -m campusyamu.api` (port 8780) is the only backend: a FastAPI service
(`src/campusyamu/api/`) with `GET /v1/options`, `GET /v1/courses`,
`POST /v1/recommendations` (the pipeline), `POST /v1/chat` (course chat), their server-sent-event versions
`POST /v1/recommendations/stream` (each pipeline step as it finishes) and `POST /v1/chat/stream` (the answer
as it is written; both end with one `result` event carrying `http_status`),
`GET /v1/career-outlook` and `POST /v1/career-outlook/research` (background job).
`api/service.py` (`AdvisorService`) holds the logic; `api/app.py` runs every call on
one worker thread (the pipeline's SQLite connections are bound to it) and career
research in a background thread. Full client guide: [API.md](API.md).

Course research (`web/course_research.py`, `make research COURSE=… UNI=…`) runs three sub-agents in
parallel for one offering: the career-trends agent (web + Reddit, cited SWOT; cached per course), the
university-website agent (`web/university_pages.py`: a search limited to the owner-reviewed domains in
`data/reference/university_domains.json`, read by the LLM into an applicant profile) and the specialisation
agent (one official-site search per specialisation, in parallel, then a card each; names from the handbook,
else from the website profile). Website and specialisations are cached per offering in
`data/cache/university_pages/`. The course chat starts it when the student asks for research and reads
the cache as sources W and D (`chat.website.enabled` in settings).

Chat guardrails: the course chat only answers questions about its course and the university selection
process (all its sources: handbook, the student's results, website and career research), nothing from other
domains. `web/guardrail.py` refuses obvious manipulation phrases at once, then asks one Gemini Decision
question (in_scope / out_of_scope / manipulation, `models.guardrail`, `guardrail:` in settings) in parallel with
the memory recall, rewrite and handbook search; below `guardrail.allow_min` the student gets a fixed refusal
(status `out_of_scope`) with no answer call and nothing saved to memory. It fails open, and the chat prompt
repeats the scope rules (and stays neutral between courses) as a second layer.

Chat memory (`src/campusyamu/memory/`, settings `memory:`) keeps each signed-in student's course chats on
the server: one conversation per student per offering, every message, a running summary of older turns,
and a short list of lasting student facts shared by all their chats. Per question the chat gets the facts,
the summary and the newest turns that fit `memory.recent_tokens`; a follow-up is rewritten to stand alone for
the handbook search; afterwards the turn is saved and, in a background thread, older turns are folded into
the summary and new facts are extracted (small `models.memory` calls; prompts in `prompts/memory.py`). The
store is Supabase Postgres when `SUPABASE_DB_URL` is set (tables: `supabase/migrations/`), otherwise a SQLite
file. Sign-in is Supabase Auth: with `SUPABASE_URL` set, every /v1 endpoint except /v1/health needs the
student's access token (`api/auth.py`, checked locally against the project's signing keys), `/v1/chat` uses
that student's memory, `/v1/me/chats...` returns their saved chats, and `api/limits.py` caps the paid calls
per student per day (`limits:` in settings; counts in `daily_usage`). Without `SUPABASE_URL` the API is open
(local development) and the chat uses the client's `history`. Try memory from the terminal with
`uv run python -m campusyamu.memory chat --user <uuid> --uni-code 008G`.

`python -m campusyamu.web` (port 8770) only serves the page
(`web/static/index.html`); the page calls the API at `API_BASE_URL`, like the mobile app.
