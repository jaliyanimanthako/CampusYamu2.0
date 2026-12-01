# CampusYamu UI mockup

A clickable mockup of the student app on top of the `/v1` API. Friendly app style matching
the illustrations: navy `#14185C`, royal blue `#4F6FE8`, lavender `#C9B8F5`, mustard `#F2B84B`
(highlights only) on `#FAF9FF`, with `#ECE4FD` figure panels. Plus Jakarta Sans, rounded white
cards, pill chips, a navy bottom bar on phones. Flat colours only. Plain Node.js, no dependencies.

```bash
cd ui-mockup
npm start                 # http://localhost:5173, mock /v1 data (from a real saved report)
npm run live              # forwards /v1 to the real API on :8780 (run `make api` with sign-in off)
```

Admin (desktop): `http://localhost:5173/admin` — the yearly handbook update, for checking it on this machine
(the final admin UI is built separately against the same API). It needs the **admin API** running too:
`make admin-api`, or `make docker-admin` (http://127.0.0.1:8790/docs, `src/campusyamu/admin_api/`). This server forwards
`/admin/v1/*` to it, answers only requests from this machine, and `CAMPUSYAMU_ADMIN_API` points it at another admin API.
**Sign-in:** with `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in the project `.env`, the page opens on a sign-in
screen: email and password of a Supabase account made an admin (SQL in `docs/ADMIN_API.md`, section 2), with the
admin's email and **Sign out** in the top bar; an account that is not an admin is turned away. Without them it is in
**test mode** (no sign-in screen): this server adds `Authorization: Bearer <ADMIN_TOKEN>` from `.env` on its side, so
the token never reaches the browser. The page shows the stages and the money spent and
lets you do the review in the browser: tick the AI-reader findings, approve or reject each rule written by the AI
(handbook text, the rule in plain English, example students, automatic-check warnings) and confirm new courses'
interest categories. **Start another book** uploads the PDF (`POST /admin/v1/books`) and shows its year first. **Continue** and **Go live** start a run (`POST /admin/v1/runs`) and show its output live
(`/admin/v1/runs/{id}/events`, read with `fetch` so the sign-in header goes with it). Files: `public/admin.html`, `public/admin.js` (a working example
of every admin API call), `public/admin.css` (on top of `styles.css`).

Editions (bottom of the update page): the saved editions in `data/archive`; **Switch to this edition** puts one
back live (`POST /admin/v1/editions/{name}/switch`, a run streamed like Continue). The live
edition is saved first, so every switch can be undone the same way; saved editions are never deleted.

Usage & costs (`/admin#usage`): what the AI calls cost and how students use the app, read from the local
Langfuse (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` in the project `.env`; the keys stay in
the Python bridge and never reach the page). It shows cost today / 7 days / the period, active students,
chats, recommendations and career research, a cost-per-day chart by feature, tables by feature, model and
student (top 10, short ids), errors and warnings, and the handbook update's own estimate next to what Langfuse
recorded. Numbers come from Langfuse's v2 metrics API (`observations` view) via
`GET /admin/v1/usage?days=N` (`src/campusyamu/admin_panel/usage.py`).

Screens: language (සිංහල / தமிழ் / English, first visit only) → landing page (what CampusYamu is,
with Sign in as a button) → sign-in (split card with figure) → results form (4 steps, live Z-score dial) →
analysing (live checklist of the five backend steps) → courses by admission band →
ranked order (timeline, three lists, reorders with motion) → course detail (cut-off chart,
handbook block, chat with citations and career-research progress) → account (daily limits, saved chats).

- `server.js`: static files, `/figures.json` (which figures exist), and a mock `/v1`
  (options, recommendations, chat, career-outlook, me).
- `mock/report.json`: trimmed copy of `outputs/student_report.json`.
- `public/styles.css`: the design tokens (`:root`) and components.
- Dark mode: a deep navy page (`#0B0E2B`) with lifted navy cards and light lavender-white text, in
  the same flat palette. Main buttons turn lavender with navy text. Navy as a fill (`--navy`, e.g.
  the advice card, banners, the phone tab bar) is a separate token from navy as text (`--ink`), so
  both work in either mode. It follows the device until the student picks Light or Dark with the
  sun/moon button in the top bar or under Appearance on the account page (saved as `cy.theme`;
  `index.html` applies it before the first paint). Illustrations switch to their royal-blue (where one exists)
  `<name>.dark.webp` copies (see `public/figures/README.md`). On phones the top bars show the logo mark only, so all the buttons fit.
- `public/app.js`: the screens; every call uses the real `/v1` request and response shapes.
- Landing page (`views.home` in `app.js`, `#/home`): hero, a "how it works" panel that stays
  pinned while you scroll and brings the four steps up one at a time (each with a student figure and a small
  preview card of that part of the app: the form, the checks, course chances, a chat answer), one "Every field, every university, in one place." panel: a ring of nine course-area picture tiles (clicking one turns the ring and shows it large in the centre; it steps on its own until clicked; on narrow screens the card sits above a 3×3 grid) and, beside it, that field's own numbers (courses, universities, course offerings, student places in 2024/25; `AREA_STATS`, counted from `graph_data.json` with every course sorted into one field), with the handbook totals in a strip along the bottom, a chat preview,
  FAQ and a closing banner. The chat preview uses a compact card with a matching student sitting
  on its top-right rim (`chat-companion.png`, transparent in both themes); reserved space keeps
  the figure clear of the text on phones and desktops. Layout ideas from choreolabs.com, in the app's own style. The numbers
  are real counts from `data/processed/knowledge_graph/graph_data.json` (`LANDING_STATS`).
  Signed-out visitors land here; signed-in students go straight to their courses.
- `public/i18n.js`: all interface text in Sinhala, Tamil and English (`t(key)`). The choice is
  remembered in `localStorage` (`cy.lang`) and can be changed from the globe button in the top bar,
  on sign-in, or on the account page. Course and university names, handbook text, advice and chat
  answers stay as the API sends them (English). Sinhala/Tamil letters use Noto Sans Sinhala/Tamil.
  The Sinhala and Tamil wording is a first draft for a native speaker to check.
- `public/figures/`: drop illustrations here; names and slots are in its README.
- `public/brand/`: the logo. A "Y" that is a fork in the road (Yamu, "let's go"; choosing a
  course) with a mustard AI sparkle on the branch to take. `logo-mark.svg` (icon, also the
  favicon), `logo.svg` (icon + wordmark), `logo-mono.svg` (white, for dark backgrounds),
  `app-icon.svg` / `app-icon-512.png` / `apple-touch-icon.png` (full-bleed square icons).
  The wordmark in the SVGs is live text in Plus Jakarta Sans ExtraBold; convert it to outlines
  in a design tool before using the files outside the app.

ASCII poster edition (a backup UI idea, separate from this mockup): `ui-mockup/ascii/`, served at
`http://localhost:5173/ascii/` (home) and `http://localhost:5173/ascii/app.html` (the app), or open the files from
disk. See `ascii/README.md`.

Sign-in is faked here. The real app signs in with Supabase and sends `Authorization: Bearer <token>`.
