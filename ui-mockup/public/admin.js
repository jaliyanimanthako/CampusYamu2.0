// CampusYamu admin: the yearly handbook update (PDF -> checked knowledge base -> live).
// Talks to the admin API (campusyamu.admin_api, make admin-api) through the mockup server, which forwards
// /admin/v1/* to it. A working example of the admin API for the final admin UI. Same look as the student app.
//
// Sign-in (GET /auth/config says which): with Supabase set up, admins sign in here with their Supabase email and
// password (supabase-js, loaded in admin.html), every call sends `Authorization: Bearer <access token>`, and
// GET /me answers 403 for an account that is not an admin. Without it ("test mode"), there is no sign-in screen
// and the mockup server adds ADMIN_TOKEN on its side (the token never reaches this page).

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const API = "/admin/v1";

// ---------------------------------------------------------------- sign-in
// auth.sb: the Supabase client when admins sign in here (null in test mode). auth.user: GET /me once signed in.
// auth.round: +1 at every sign-out, so answers to requests sent before it are ignored.
const auth = { config: null, problem: "", sb: null, user: null, error: "", email: "", round: 0 };
const signInPage = () => Boolean(auth.sb);

// The signed-in admin's access token (supabase-js refreshes it before it runs out).
async function authHeaders() {
  if (!auth.sb) return {};
  const { data } = await auth.sb.auth.getSession();
  return data.session?.access_token ? { authorization: `Bearer ${data.session.access_token}` } : {};
}

// Every request to the admin API goes through here. 401 (sign-in ended) or 403 (not an admin) -> sign-in screen.
async function call(path, init = {}) {
  const round = auth.round;
  const res = await fetch(API + path, { ...init, headers: { ...(await authHeaders()), ...(init.headers || {}) } });
  if (signInPage() && round === auth.round && (res.status === 401 || res.status === 403)) {
    const data = await res.clone().json().catch(() => ({}));
    signOut(res.status === 401 ? "Your sign-in has ended. Sign in again." : (data.errors || []).join("; "));
  }
  return res;
}

// One call to the admin API. Errors come back as {"errors": ["..."]} (401/403 sign-in, 404, 409 busy, 422 input).
async function api(path, body) {
  const res = await call(path, body ? { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) } : {});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data.errors || []).join("; ") || res.statusText);
  return data;
}

// Start: how admins sign in (GET /auth/config, no sign-in needed), then the sign-in screen or the panel.
async function boot() {
  try {
    const res = await fetch(`${API}/auth/config`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error((data.errors || []).join("; ") || res.statusText);
    auth.config = data;
  } catch (err) {
    auth.problem = err.message;
    return render();
  }
  if ((auth.config.methods || []).includes("password")) {
    if (!window.supabase) { auth.problem = "The sign-in library did not load (no internet?). Reload the page."; return render(); }
    auth.sb = window.supabase.createClient(auth.config.supabase_url, auth.config.supabase_key,
      { auth: { storageKey: "cy.admin.auth", persistSession: true, autoRefreshToken: true } });   // apart from the student app's
    auth.sb.auth.onAuthStateChange((event) => {                   // signed out in another tab, or the session ran out
      if (event === "SIGNED_OUT" && auth.user) { auth.user = null; clearPanel(); render(); }
    });
    const { data } = await auth.sb.auth.getSession();
    if (!data.session) return render();                         // the sign-in screen
  }
  await enter();
}

// Signed in (or test mode): check the account with GET /me, then load the panel.
async function enter() {
  try {
    auth.user = await api("/me");
  } catch (err) {
    if (signInPage()) return render();                          // call() has signed out and kept the reason
    auth.user = { id: "", via: "test" };                         // test mode: the panel shows the error itself
  }
  await refresh();
  if (ui.view === "usage") loadUsage();
}

async function signIn(email, password) {
  const { error } = await auth.sb.auth.signInWithPassword({ email, password });
  if (error) {
    auth.error = /invalid login credentials/i.test(error.message) ? "Wrong email or password." : error.message;
    return render();
  }
  auth.error = "";
  await enter();
}

// Back to the sign-in screen; `message` says why (empty when the admin chose to sign out).
async function signOut(message = "") {
  if (!auth.sb) return;
  const wasIn = Boolean(auth.user);
  auth.round += 1;
  auth.error = message;
  auth.user = null;
  clearPanel();
  render();
  if (wasIn || message) await auth.sb.auth.signOut({ scope: "local" }).catch(() => {});   // this browser only
}

function clearPanel() {
  ui.stream?.abort();
  Object.assign(ui, { status: null, review: null, run: null, lines: [], following: false, editions: null, usage: null, book: null });
}
const q = (params) => {                             // ?a=1&b=2, leaving out empty values
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== "")).toString();
  return s ? `?${s}` : "";
};

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => el.classList.remove("show"), 3800);
}

// ---------------------------------------------------------------- theme (same choice as the student app)
const DARK = matchMedia("(prefers-color-scheme: dark)");
const isDark = () => document.documentElement.dataset.theme === "dark" || (!document.documentElement.dataset.theme && DARK.matches);
const SUN = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>`;
const MOON = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>`;
function toggleTheme() {
  const next = isDark() ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("cy.theme", next); } catch {}
  render();
}

// ---------------------------------------------------------------- state
const STAGES = {
  preflight: "Preflight", convert: "Convert", verify: "AI reader", rules: "Rules", ai_rules: "AI rules",
  review: "Your review", build: "Build", tests: "Tests", go_live: "Go live?", swap: "Swap", load: "Neo4j", done: "Done",
};
const HUMAN = new Set(["review", "go_live"]);
const ui = { status: null, review: null, tab: "cards", lines: [], run: null, following: false, loadingReview: false, notes: {}, showDecided: false, editions: null, reloadNeo4j: true,
  view: location.hash === "#usage" ? "usage" : "update", usage: null, days: 30, loadingUsage: false };
const yearKey = () => ui.status?.key || (ui.status?.year || "").replace("/", "_");
const running = () => ui.run?.state === "running";

async function refresh({ review = true } = {}) {
  try {
    const [status, run] = await Promise.all([api(`/status${q({ year: ui.status?.key })}`), api("/runs/current")]);
    ui.status = status;
    ui.run = run;
  } catch (err) {
    ui.status = { error: err.message };
  }
  render();
  loadEditions();
  if (review && ui.status?.year) await loadReview();
  if (running() && !ui.following) follow(ui.run.id);
}

async function loadEditions() {
  try { ui.editions = await api("/editions"); } catch (err) { ui.editions = { error: err.message }; }
  render();
}

async function loadReview() {
  ui.loadingReview = true;
  render();
  try { ui.review = await api(`/review${q({ year: yearKey() })}`); } catch (err) { ui.review = { available: false, error: err.message }; }
  ui.loadingReview = false;
  render();
}

// A run's output, live: server-sent events from GET /runs/{id}/events ("line" events, then "done"), read with
// fetch because EventSource cannot send the sign-in header. A dropped connection asks again from the last line
// it has (?since=), up to 5 times in a row.
async function follow(runId) {
  if (ui.following) return;
  ui.following = true;
  ui.stream = new AbortController();
  const field = (block, name) => block.split("\n").filter((l) => l.startsWith(`${name}:`)).map((l) => l.slice(name.length + 1).trimStart()).join("\n");
  for (let tries = 0; ui.following && tries < 5; tries++) {
    try {
      const res = await call(`/runs/${encodeURIComponent(runId)}/events${q({ since: ui.lines.length })}`,
        { headers: { accept: "text/event-stream" }, signal: ui.stream.signal });
      if (!res.ok || !res.body) throw new Error(res.statusText);
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        for (let end; (end = buffer.indexOf("\n\n")) >= 0;) {
          const block = buffer.slice(0, end);
          buffer = buffer.slice(end + 2);
          const event = field(block, "event");
          if (event === "line") { ui.lines.push(JSON.parse(field(block, "data")).text); renderConsole(); tries = 0; }
          if (event === "done") { ui.following = false; reader.cancel().catch(() => {}); return refresh(); }
        }
      }
    } catch (err) {
      if (err.name === "AbortError" || !ui.following) return;      // signed out, or the page moved on
    }
    await new Promise((r) => setTimeout(r, 1500));
  }
  if (ui.following) { ui.following = false; refresh(); }
}

// POST /runs (start | continue | go_live) or POST /editions/{name}/switch: 202 with the run, then follow it.
async function startRun(path, body) {
  try {
    ui.lines = [];
    ui.run = await api(path, body);
    render();
    follow(ui.run.id);
  } catch (err) { toast(err.message); }
}

// POST /books: the request body is the PDF itself; the answer has the year read from it.
async function uploadBook(file) {
  if (!file) return toast("Choose the handbook PDF first");
  ui.uploading = true; render();
  try {
    const res = await call(`/books${q({ name: file.name })}`, { method: "POST", body: file, headers: { "content-type": "application/pdf" } });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error((data.errors || []).join("; ") || res.statusText);
    ui.book = data;
  } catch (err) { toast(err.message); }
  ui.uploading = false; render();
}

async function act(path, body, done) {
  try {
    await api(`${path}${q({ year: yearKey() })}`, body);
    if (done) toast(done);
    await refresh();
  } catch (err) { toast(err.message); }
}

// ---------------------------------------------------------------- view
function topbar() {
  const live = ui.status?.live_year;
  const inside = Boolean(auth.user);
  const who = !inside ? ""
    : auth.user.via === "supabase" ? `<span class="chip plain" title="Signed in as an admin">${esc(auth.user.email || "Admin")}</span>
        <button class="btn outline sm" id="signout" type="button">Sign out</button>`
    : `<span class="chip plain" title="No sign-in: the mockup server adds ADMIN_TOKEN. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY for the sign-in screen.">Test mode · no sign-in</span>`;
  return `<header class="topbar"><div class="wrap"><div class="nav-inner">
    <a class="brand" href="/admin" aria-label="CampusYamu admin"><img class="mark" src="/brand/logo-mark.svg" alt="" /><span>campus<b>yamu</b></span>
      <span class="chip ink admin-tag">Admin</span></a>
    ${inside ? `<nav class="nav">
      <a href="#update" class="${ui.view === "update" ? "active" : ""}">Handbook update</a>
      <a href="#usage" class="${ui.view === "usage" ? "active" : ""}">Usage &amp; costs</a>
    </nav>` : ""}
    <div class="nav-right">
      ${live ? `<span class="chip plain">Live: ${esc(live)}</span>` : ""}
      ${who}
      <button class="icon-btn" id="theme" type="button" aria-label="Light or dark">${isDark() ? SUN : MOON}</button>
    </div></div></div></header>`;
}

// No "create an account" here: people become admins only through the SQL in docs/ADMIN_API.md.
function signInView() {
  return `<main class="wrap auth-page"><section class="auth"><div class="card split">
    <div class="side">
      <span class="label">CampusYamu admin</span>
      <h1>Sign in to the<br><span class="accent">admin panel.</span></h1>
      <p class="sub">The yearly handbook update, saved editions, and usage &amp; costs. Use an account that has been made an admin.</p>
      <form id="signin" novalidate>
        <div class="field"><label for="email">Email</label><input class="input" id="email" type="email" autocomplete="username" placeholder="you@example.com" value="${esc(auth.email)}" required></div>
        <div class="field"><label for="pw">Password</label><input class="input" id="pw" type="password" autocomplete="current-password" placeholder="••••••••" required></div>
        <button class="btn block" type="submit">Sign in</button>
        ${auth.error ? `<p class="warn-text" role="alert">${esc(auth.error)}</p>` : ""}
        <span class="faint">No admin account? Ask the project owner to make yours an admin.</span>
      </form>
    </div>
    <div class="side fig-side"><div class="fig signin-art" aria-hidden="true"><img src="/figures/signin-journey-long.png" width="887" height="1774" alt="" decoding="async"></div></div>
  </div></section></main>`;
}

function stepper(s) {
  const at = Object.keys(STAGES).indexOf(s.stage);
  return `<div class="stepper">${Object.entries(STAGES).map(([id, label], i) => {
    const cls = [s.stage === "done" || i < at ? "done" : i === at ? "current" : "", HUMAN.has(id) ? "human" : "",
      i === at && running() ? "running" : ""].join(" ");
    const mark = s.stage === "done" || i < at ? "✓" : HUMAN.has(id) ? "👤" : i + 1;
    return `<div class="step ${cls}" title="${HUMAN.has(id) ? "needs you" : ""}"><span class="dot">${mark}</span>${esc(label)}</div>`;
  }).join("")}</div>`;
}

function hero() {
  const s = ui.status;
  if (!s) return `<section class="card"><span class="spinner"></span> Loading…</section>`;
  if (s.error) return `<section class="card"><div class="waiting failed">${esc(s.error)}</div></section>`;
  const b = ui.book;                                 // the uploaded PDF (POST /books), waiting for Start
  const mb = (n) => `${(Number(n || 0) / 1048576).toFixed(1)} MB`;
  const startRow = b
    ? `<div class="start-row"><div class="box book-box"><span class="label">Uploaded</span><b>${esc(b.name)}</b> · ${mb(b.size)} ·
        ${b.year ? `the <b>${esc(b.year)}</b> handbook` : `<span class="warn-text">no handbook year found in it: is this the UGC handbook?</span>`}</div>
        <button class="btn outline" id="book-clear" type="button">Choose another</button>
        <button class="btn" id="start" type="button" ${running() ? "disabled" : ""}>Start ${b.year ? `${esc(b.year)} ` : ""}update <span class="arr">→</span></button></div>`
    : `<div class="start-row"><input class="input" type="file" id="book-file" accept="application/pdf,.pdf" />
        <button class="btn" id="upload" type="button" ${ui.uploading ? "disabled" : ""}>${ui.uploading ? `<span class="spinner"></span> Uploading…` : "Upload PDF"}</button></div>`;
  if (!s.year) {
    return `<section class="card"><span class="label">Yearly handbook update</span><h1>No update in progress</h1>
      <p class="muted">Give the new UGC handbook PDF. The update runs until it needs you (your review, then "go live?"),
      and nothing live changes before you say go.</p>${startRow}<div class="console" id="console"></div></section>`;
  }
  const spent = Number(s.spent_usd || 0), limit = Number(s.limit_usd || 0);
  const pct = limit ? Math.min(100, (spent / limit) * 100) : 0;
  const failed = (s.waiting || "").startsWith("failed:");
  const open = ui.review?.open;
  const reviewDone = s.stage === "review" && open && !(open.findings + open.cards + open.categories);
  const switching = ui.run?.kind === "switch";
  const message = running() ? (switching ? "Switching the live edition… the output appears below." : "Running… the output appears below.")
    : s.stage === "done" && s.live_year && s.live_year !== s.year
      ? `${s.year} update finished, but ${s.live_year} is live now (switched under Editions below).`
    : s.stage === "done" ? `${s.year} is live.`
    : reviewDone ? "Your review is complete. Press Continue to build the knowledge base, run the tests and see what changes for students."
    : (s.waiting || "Ready to continue.").replace(/\n\s*(run )?make handbook-\S+.*$/s, "");
  const cls = running() ? "" : failed ? "failed" : s.stage === "done" || reviewDone ? "done" : "";
  const icon = running() ? `<span class="spinner"></span>` : failed ? "⛔" : s.stage === "done" || reviewDone ? "✓" : "⏸";
  const goLive = s.stage === "go_live" && !running();
  return `<section class="card">
    <div class="hero-row">
      <div><span class="label">Yearly handbook update</span><h1>${esc(s.year)}</h1>
        <div class="hero-meta"><span class="chip">${esc(STAGES[s.stage] || s.stage)}</span>
          ${s.book ? `<span class="chip plain" title="${esc(s.book)}">${esc(s.book.split("/").pop())}</span>` : ""}
          ${(s.years || []).length > 1 ? `<select class="select" id="year" style="height:32px;width:auto;border-radius:999px;font-size:13px">
            ${s.years.map((y) => `<option value="${esc(y.key)}" ${y.key === s.key ? "selected" : ""}>${esc(y.year)}</option>`).join("")}</select>` : ""}
        </div></div>
      <div class="money"><span class="mono muted">Paid steps</span><b class="num">$${spent.toFixed(2)} <span class="faint">of $${limit.toFixed(2)}</span></b>
        <div class="bar"><i class="${spent > limit ? "over" : ""}" style="width:${pct}%"></i></div></div>
    </div>
    <div class="waiting ${cls}"><span class="w-icon">${icon}</span><span>${esc(message)}</span></div>
    ${stepper(s)}
    <div class="actions">
      ${s.stage === "done" ? "" : goLive
        ? `<button class="btn good" id="golive" type="button">Go live now <span class="arr">→</span></button>`
        : `<button class="btn" id="continue" type="button" ${running() ? "disabled" : ""}>Continue <span class="arr">→</span></button>`}
      ${s.stage === "done" ? "" : `<label class="check"><input type="checkbox" id="yes" /> Approve the next paid step if it asks</label>
      <label class="check"><input type="checkbox" id="noneo" /> Skip Neo4j (load it later)</label>`}
    </div>
    ${s.stage === "done" ? `<details style="margin-top:16px"><summary class="muted">Start another book</summary>${startRow}</details>` : ""}
    <div class="console" id="console"></div>
  </section>`;
}

// the handbook text as a reader sees it: no Markdown bold marks or list dashes
const plainText = (text) => String(text || "").replace(/\*\*/g, "").replace(/^\s*-\s+/gm, "• ").replace(/^\s*•\s*$/gm, "");

function ruleLines(lines) {
  return `<ul class="rule-lines">${lines.map((line) => {
    if (/^(EITHER|OR) option/.test(line.trim())) return `<li class="option">${esc(line.trim())}</li>`;
    return `<li class="${line.startsWith("    ") ? "sub" : ""}">${esc(line.trim())}</li>`;
  }).join("")}</ul>`;
}

function noteInput(id) {
  return `<input class="input note" data-note="${esc(id)}" placeholder="Note (optional)" value="${esc(ui.notes[id] || "")}" />`;
}

const isDecided = {
  findings: (f) => Boolean(f.ack),
  cards: (c) => c.status === "approved" || c.status === "rejected",
  categories: (c) => Boolean(c.accepted),
};

function allDone(hidden) {
  return `<div class="empty">Nothing left to decide here.${hidden ? ` ${hidden} decided item${hidden > 1 ? "s are" : " is"} hidden: tick “Show decided” to see or change them.` : ""}</div>`;
}

function findingsView(list, hidden) {
  if (!list.length) return hidden ? allDone(hidden) : `<div class="empty">The AI second reader found nothing to check.</div>`;
  return list.map((f) => {
    const ack = f.ack;
    return `<div class="item ${ack ? "decided" : ""}">
      <div class="item-head"><h3>p.${esc(f.page)} · ${esc(f.title)}</h3><div class="chips">
        <span class="chip plain">${esc(f.kind)}</span>
        ${ack ? `<span class="chip ${ack.verdict === "real" ? "ok" : ""}">${ack.verdict === "real" ? "Real problem, fixed" : "Not a problem"}</span>` : `<span class="chip ink">To tick</span>`}
      </div></div>
      <div class="muted"><b>${esc(f.item)}</b> — ${esc(f.explanation)}</div>
      ${f.extracted || f.pdf ? `<div class="two"><div class="box"><span class="label">Our data</span><div class="quote">${esc(f.extracted) || "—"}</div></div>
        <div class="box"><span class="label">The PDF (as the AI read it)</span><div class="quote">${esc(f.pdf) || "—"}</div></div></div>` : ""}
      ${ack?.note ? `<div class="faint">Note: ${esc(ack.note)}</div>` : ""}
      <div class="decide">${noteInput(f.id)}
        <button class="btn sm outline" data-ack="${esc(f.id)}" data-verdict="ok" type="button">Not a problem</button>
        <button class="btn sm" data-ack="${esc(f.id)}" data-verdict="real" type="button">Real problem (fixed)</button></div>
    </div>`;
  }).join("");
}

const STATUS_CHIP = {
  pending: `<span class="chip ink">To decide</span>`, approved: `<span class="chip ok">Approved</span>`,
  rejected: `<span class="chip no">Rejected — back to the AI</span>`, stale: `<span class="chip ink">Changed since you approved it</span>`,
};

function cardsView(list, hidden) {
  if (!list.length && hidden) return allDone(hidden);
  if (!list.length) return `<div class="empty">No rules written by the AI: every section came from the code parsers or last year.</div>`;
  return list.map((c) => `<div class="item ${c.status === "approved" ? "decided" : ""}">
    <div class="item-head"><h3>${esc(c.title)}</h3><div class="chips">
      ${STATUS_CHIP[c.status] || ""}
      ${c.review_status === "unverified" ? `<span class="chip plain" title="The second model did not write a rule; read it carefully">One model only</span>` : ""}
      ${c.blocked ? `<span class="chip no">Fails the checks</span>` : ""}</div></div>
    <div class="two">
      <div class="box"><span class="label">Handbook says</span><div class="quote">${esc(plainText(c.text))}</div></div>
      <div class="box"><span class="label">The rule, as the app will apply it</span>${ruleLines(c.plain)}</div>
    </div>
    ${c.eligible.length || c.not_eligible.length ? `<div class="box"><span class="label">Example students <span class="faint" style="text-transform:none;letter-spacing:0">(* = a subject this section does not list)</span></span>
      <div class="examples">${c.eligible.map((s) => `<div class="yes">${esc(s)}</div>`).join("")}${c.not_eligible.map((s) => `<div class="no">${esc(s)}</div>`).join("")}</div></div>` : ""}
    ${c.issues.map((i) => `<div class="issue ${i.level}">${i.level === "blocking" ? "⛔ " : i.level === "warning" ? "⚠ " : "ℹ "}${esc(i.message)}</div>`).join("")}
    <div class="decide">${noteInput(c.id)}
      <button class="btn sm outline" data-decide="${esc(c.id)}" data-decision="rejected" type="button">Reject</button>
      <button class="btn sm good" data-decide="${esc(c.id)}" data-decision="approved" type="button" ${c.blocked ? "disabled" : ""}>Approve</button></div>
  </div>`).join("");
}

function categoriesView(list, hidden) {
  if (!list.length && hidden) return allDone(hidden);
  if (!list.length) return `<div class="empty">Every course already has its interest categories.</div>`;
  return list.map((c) => {
    const marks = Object.entries(c.marks).sort((a, b) => b[1] - a[1]);
    return `<div class="item ${c.accepted ? "decided" : ""}">
      <div class="item-head"><h3>${esc(c.code)} ${esc(c.name)}</h3><div class="chips">${c.accepted ? `<span class="chip ok">Confirmed</span>` : `<span class="chip ink">To confirm</span>`}</div></div>
      <div class="marks">${marks.map(([k, v]) => `<div class="mark"><span>${esc(k.replace(/_/g, " "))}</span><span class="bar"><i style="width:${v * 10}%"></i></span><b class="num">${v}</b></div>`).join("")}</div>
      ${c.copied_from ? `<div class="faint">Drafted from the most similar course: ${esc(c.copied_from)}. To change the marks, edit data/reference/course_categories.json.</div>` : ""}
      ${c.accepted ? "" : `<div class="decide"><button class="btn sm" data-category="${esc(c.code)}" type="button">Confirm these marks</button></div>`}
    </div>`;
  }).join("");
}

function reviewSection() {
  const r = ui.review;
  if (!ui.status?.year) return "";
  if (ui.loadingReview && !r) return `<section class="card"><span class="spinner"></span> Loading the review (the first time takes about half a minute)…</section>`;
  if (!r?.available) return "";
  const open = r.open || { findings: 0, cards: 0, categories: 0 };
  const total = open.findings + open.cards + open.categories;
  const count = (n) => `<span class="count ${n ? "" : "zero"}">${n}</span>`;
  const all = { findings: r.findings, cards: r.cards, categories: r.categories }[ui.tab] || [];
  const decided = all.filter(isDecided[ui.tab]).length;
  const shown = ui.showDecided ? all : all.filter((x) => !isDecided[ui.tab](x));
  const hidden = ui.showDecided ? 0 : decided;
  const body = ui.tab === "findings" ? findingsView(shown, hidden) : ui.tab === "categories" ? categoriesView(shown, hidden) : cardsView(shown, hidden);
  return `<section class="card">
    <div class="item-head"><div><span class="label">Your review</span><h2>${total ? `${total} item${total > 1 ? "s" : ""} need your decision` : "Review complete"}</h2></div>
      ${ui.loadingReview ? `<span class="spinner"></span>` : ""}</div>
    <p class="muted" style="margin:8px 0 0">Rules from the code parsers and rules carried over from last year (same text) need no approval.
      ${total ? "When everything is decided, press Continue." : ui.status.stage === "review" ? "Press Continue to build and test." : ""}</p>
    <div class="tabs">
      <button class="tab ${ui.tab === "findings" ? "active" : ""}" data-tab="findings" type="button">AI-reader findings ${count(open.findings)}</button>
      <button class="tab ${ui.tab === "cards" ? "active" : ""}" data-tab="cards" type="button">Rules written by the AI ${count(open.cards)}</button>
      <button class="tab ${ui.tab === "categories" ? "active" : ""}" data-tab="categories" type="button">New courses' categories ${count(open.categories)}</button>
      ${decided ? `<label class="check show-decided"><input type="checkbox" id="show-decided" ${ui.showDecided ? "checked" : ""} /> Show decided (${decided})</label>` : ""}
    </div>
    <div class="items">${body}</div>
  </section>`;
}

function editionsSection() {
  const e = ui.editions;
  if (!e || e.error) {
    if (!e) return "";
    const stale = /Unknown admin route/.test(e.error);       // the page is newer than the running server
    return `<section class="card"><span class="label">Editions</span><p class="muted">${stale
      ? "The mockup server is older than this page: stop it (Ctrl+C) and run <code>npm start</code> again in ui-mockup."
      : esc(e.error)}</p></section>`;
  }
  const busy = running();
  const day = (t) => esc(String(t || "").slice(0, 16));
  const rows = (e.editions || []).map((x) => [
    `<b>${esc(x.academic_year)}</b>`, day(x.created), `<span class="muted">${esc(x.reason)}</span>`,
    `<button class="btn sm outline" data-switch="${esc(x.name)}" data-switch-year="${esc(x.academic_year)}" data-switch-at="${day(x.created)}"
      type="button" ${busy ? "disabled" : ""}>Switch to this edition</button>`]);
  return `<section class="card">
    <div class="item-head"><div><span class="label">Safety</span><h2>Editions</h2></div><span class="chip ok">Live: ${esc(e.live_year || "—")}</span></div>
    <p class="muted" style="margin:8px 0 0">Every publish and every switch saves the live edition here first. Switching puts a saved
      edition back exactly as it was: handbook text, knowledge graph and rules, name mappings, travel data and cut-offs
      (interest categories stay as they are). The live edition is saved before it is replaced, so you can always switch back,
      and saved editions are never deleted.</p>
    ${rows.length ? table(["Year", "Saved", "Why it was saved", ""], rows) : `<div class="empty">No saved editions yet: the first publish makes one.</div>`}
    <div class="actions"><label class="check"><input type="checkbox" id="switch-reload" ${ui.reloadNeo4j ? "checked" : ""} />
      Reload Neo4j too, so the app and Neo4j match (Neo4j must be running)</label>
      ${busy ? `<span class="muted"><span class="spinner"></span> A step is running: switching waits until it finishes.</span>` : ""}</div>
  </section>`;
}

function resultsSection() {
  const s = ui.status;
  if (!s?.year || (!s.change_summary && !s.todo && !s.tests)) return "";
  return `<section class="card">
    ${s.change_summary ? `<span class="label">What changes for students</span><ul class="summary">${s.change_summary.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${s.tests ? `<p style="margin-top:14px"><span class="chip ${s.tests.failures?.length ? "no" : "ok"}">Tests: ${esc(s.tests.summary || "—")}</span></p>` : ""}
    ${s.todo ? `<div style="margin-top:16px"><span class="label">Still for you</span><ul class="summary">${s.todo.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
    ${s.backup ? `<p class="faint" style="margin-top:12px">Backup of the previous edition: ${esc(s.backup)} (make handbook-rollback RELOAD=1 to go back)</p>` : ""}
  </section>`;
}

function renderConsole() {
  const el = $("#console");
  if (!el) return;
  el.innerHTML = ui.lines.map((line) => {
    const cls = /^\s*✓/.test(line) ? "ok" : /^\s*[!$]/.test(line) ? "warn" : /⏸|error/i.test(line) ? "stop" : "";
    return `<div class="${cls}">${esc(line)}</div>`;
  }).join("");
  el.scrollTop = el.scrollHeight;
}

// ---------------------------------------------------------------- usage & costs (from the local Langfuse)
const FEATURE_COLOR = {
  "Course chat": "var(--blue)", Recommendations: "var(--lav)", "Career research": "var(--mustard)",
  "Handbook update": "var(--navy)", "Graph chatbot": "#8FA6FF", "Model checks": "var(--faint)", Other: "var(--line)",
};
const money = (v) => { const n = Number(v || 0); return n >= 1 ? `$${n.toFixed(2)}` : n > 0 ? `$${n.toFixed(4)}` : "$0.00"; };
const int = (v) => Number(v || 0).toLocaleString();

async function loadUsage() {
  ui.loadingUsage = true;
  render();
  try { ui.usage = await api(`/usage${q({ days: ui.days, year: ui.status?.key })}`); }
  catch (err) { ui.usage = { unavailable: err.message }; }
  ui.loadingUsage = false;
  render();
}

function chart(daily) {
  const w = 1000, h = 230, pad = 30, n = daily.length;
  const max = Math.max(...daily.map((d) => d.cost), 0.0001);
  const bw = (w - pad * 2) / n;
  const bars = daily.map((d, i) => {
    let y = h - pad;
    const parts = Object.entries(d.by_feature || {}).filter(([, c]) => c > 0).map(([f, c]) => {
      const bh = (c / max) * (h - pad * 2);
      y -= bh;
      return `<rect x="${pad + i * bw + bw * 0.15}" y="${y}" width="${bw * 0.7}" height="${Math.max(bh, 0)}" rx="3" fill="${FEATURE_COLOR[f] || "var(--line)"}"><title>${esc(f)}: ${money(c)}</title></rect>`;
    }).join("");
    const label = i % Math.ceil(n / 8) === 0 || i === n - 1 ? `<text x="${pad + i * bw + bw / 2}" y="${h - 8}" text-anchor="middle">${esc(d.date.slice(5))}</text>` : "";
    return `<g><title>${esc(d.date)}: ${money(d.cost)}, ${d.runs} runs, ${d.students} students</title>${parts}${label}</g>`;
  }).join("");
  return `<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="Cost per day">
    <line x1="${pad}" x2="${w - pad}" y1="${h - pad}" y2="${h - pad}" />
    <text x="${pad}" y="14">highest day: ${money(max)}</text>${bars}</svg>`;
}

function table(head, rows) {
  if (!rows.length) return `<div class="empty">Nothing recorded in this period.</div>`;
  return `<div class="tbl-wrap"><table class="tbl"><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function usageView() {
  const u = ui.usage;
  const head = `<section class="card"><div class="hero-row">
      <div><span class="label">From your local Langfuse</span><h1>Usage &amp; costs</h1>
        <p class="muted" style="margin:4px 0 0">Every AI call the app makes while Langfuse runs: students' recommendations, course chat and
        career research, and your handbook updates.</p></div>
      <div class="actions" style="margin:0">
        ${[7, 30, 90].map((d) => `<button class="tab ${ui.days === d ? "active" : ""}" data-days="${d}" type="button">${d} days</button>`).join("")}
        ${u?.langfuse ? `<a class="btn sm outline" href="${esc(u.langfuse)}" target="_blank" rel="noopener">Open in Langfuse ↗</a>` : ""}
        <button class="icon-btn" id="reload-usage" type="button" aria-label="Refresh" title="Refresh">↻</button>
      </div></div>
    ${ui.loadingUsage ? `<p class="muted"><span class="spinner"></span> Reading Langfuse…</p>` : ""}
    ${u?.unavailable ? `<div class="waiting failed"><span class="w-icon">⛔</span><span>${esc(u.unavailable)}
Langfuse has to run while students use the app: calls made while it is off are not recorded.</span></div>` : ""}
  </section>`;
  if (!u || u.unavailable) return head;
  const t = u.totals;
  const kpis = [
    ["Cost today", money(t.cost_today)], ["Cost, last 7 days", money(t.cost_7d)], [`Cost, ${u.days} days`, money(t.cost_period)],
    ["Students today", int(t.students_today)], ["Students, 7 days", int(t.students_7d)], [`Students, ${u.days} days`, int(t.students_period)],
    ["Chat questions, 7 days", int(t.chats_7d)], ["Recommendations, 7 days", int(t.recommendations_7d)],
    ["Career research, 7 days", int(t.career_7d)], ["Errors / warnings", `${int(u.health.errors)} / ${int(u.health.warnings)}`],
  ];
  const legend = Object.keys(FEATURE_COLOR).filter((f) => u.features.some((x) => x.feature === f))
    .map((f) => `<span class="legend"><i style="background:${FEATURE_COLOR[f]}"></i>${esc(f)}</span>`).join("");
  const hb = u.handbook_update;
  return `${head}
  <section class="kpis">${kpis.map(([k, v]) => `<div class="card kpi"><span class="mono muted">${esc(k)}</span><b class="num">${v}</b></div>`).join("")}</section>
  <section class="card"><div class="item-head"><h2>Cost per day</h2><div class="legends">${legend}</div></div>${chart(u.daily)}</section>
  <section class="card"><h2>By feature</h2>${table(["Feature", "For", "Runs", "Cost", "Per run", "Slowest 5% take"],
    u.features.map((f) => [`<span class="legend"><i style="background:${FEATURE_COLOR[f.feature] || "var(--line)"}"></i>${esc(f.feature)}</span>`,
      esc(f.audience), int(f.runs), money(f.cost), money(f.avg_cost), f.p95_latency_s ? `${Number(f.p95_latency_s).toFixed(1)} s` : "—"]))}</section>
  <div class="two">
    <section class="card"><h2>By model</h2>${table(["Model", "Calls", "Tokens in / out", "Cost"],
      u.models.map((m) => [esc(m.model), int(m.calls), `${int(m.input_tokens)} / ${int(m.output_tokens)}`, money(m.cost)]))}</section>
    <section class="card"><h2>Students</h2><p class="faint" style="margin:4px 0 0">Most costly first; short account ids, not names.</p>
      ${table(["Student", "Chat", "Recs", "Career", "Cost", "Last active"],
        u.students.map((s) => [`<code>${esc(String(s.student).slice(0, 8))}</code>`, int(s.chat), int(s.recommendations), int(s.career), money(s.cost), esc(s.last_day)]))}</section>
  </div>
  <section class="card"><h2>Health</h2><p class="muted" style="margin:4px 0 0">${int(u.health.calls)} AI calls in ${u.days} days.</p>
    ${u.health.problems.length ? table(["Level", "Feature", "Calls"], u.health.problems.map((p) => [esc(p.level), esc(p.feature), int(p.count)]))
      : `<div class="empty">No failed or flagged calls.</div>`}</section>
  ${hb ? `<section class="card"><h2>Handbook update ${esc(hb.year)}: estimate and actual</h2>
    <div class="kpis three" style="margin-top:14px"><div class="kpi box"><span class="mono muted">Estimated by the workflow</span><b class="num">${money(hb.estimate_usd)}</b></div>
      <div class="kpi box"><span class="mono muted">Recorded by Langfuse</span><b class="num">${hb.actual ? money(hb.actual.cost) : "—"}</b></div>
      <div class="kpi box"><span class="mono muted">AI calls recorded</span><b class="num">${hb.actual ? int(hb.actual.calls) : "—"}</b></div></div>
    ${hb.actual && !hb.actual.calls ? `<p class="faint">Nothing recorded for this update: Langfuse was not running (or its keys did not match) while it ran.</p>` : ""}
    ${table(["Paid step", "Estimate", "When"], (hb.steps || []).map((x) => [esc(x.step),
      x.estimate_usd == null ? `<span class="muted" title="A model had no price when this step ran">unknown (no price then)</span>`
        : x.approximate ? `<span title="${esc(x.approximate)}">≈ ${money(x.estimate_usd)} <span class="faint">(filled in later)</span></span>`
        : money(x.estimate_usd), esc(x.at)]))}</section>` : ""}`;
}

function render() {
  if (!auth.user) {                                   // starting, the admin API not answering, or signed out
    const body = auth.problem ? `<main class="wrap"><section class="card"><p class="warn-text">${esc(auth.problem)}</p>
        <p class="muted">Start the admin API (make docker-admin or make admin-api), then reload this page.</p></section></main>`
      : signInPage() ? signInView() : `<main class="wrap"><section class="card"><p class="muted">Loading…</p></section></main>`;
    $("#app").innerHTML = `${topbar()}${body}`;
    if (signInPage()) (auth.email ? $("#pw") : $("#email"))?.focus();
    return;
  }
  const focus = document.activeElement?.dataset?.note;
  const body = ui.view === "usage" ? usageView() : `${hero()}${reviewSection()}${resultsSection()}${editionsSection()}`;
  $("#app").innerHTML = `${topbar()}<main class="wrap">${body}</main>`;
  renderConsole();
  if (focus) { const el = document.querySelector(`[data-note="${CSS.escape(focus)}"]`); el?.focus(); el?.setSelectionRange(el.value.length, el.value.length); }
}

// ---------------------------------------------------------------- events
document.addEventListener("input", (e) => { if (e.target.dataset.note) ui.notes[e.target.dataset.note] = e.target.value; });
document.addEventListener("change", (e) => {
  if (e.target.id === "year") { ui.status.key = e.target.value; ui.review = null; refresh(); }
  if (e.target.id === "show-decided") { ui.showDecided = e.target.checked; render(); }
  if (e.target.id === "switch-reload") ui.reloadNeo4j = e.target.checked;
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "signin") return;
  e.preventDefault();
  auth.email = $("#email").value.trim();
  const password = $("#pw").value;
  if (!auth.email || !password) { auth.error = "Enter your email and password."; return render(); }
  const btn = e.target.querySelector("button[type=submit]");
  btn.disabled = true;
  btn.textContent = "Signing in…";
  await signIn(auth.email, password);
});
document.addEventListener("click", (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.id === "theme") return toggleTheme();
  if (t.id === "signout") return signOut();
  if (t.dataset.days) { ui.days = Number(t.dataset.days); return loadUsage(); }
  if (t.id === "reload-usage") return loadUsage();
  if (t.dataset.tab) { ui.tab = t.dataset.tab; return render(); }
  const opts = { yes: $("#yes")?.checked, no_neo4j: $("#noneo")?.checked };
  if (t.id === "continue") return startRun("/runs", { action: "continue", year: yearKey(), ...opts });
  if (t.id === "golive") {
    if (!confirm(`Put ${ui.status.year} live now? The current live edition is backed up first.`)) return;
    return startRun("/runs", { action: "go_live", year: yearKey(), ...opts });
  }
  if (t.id === "upload") return uploadBook($("#book-file")?.files?.[0]);
  if (t.id === "book-clear") { ui.book = null; return render(); }
  if (t.id === "start" && ui.book) {
    const book = ui.book.name;
    ui.book = null;
    ui.status = { ...ui.status, key: null };
    return startRun("/runs", { action: "start", book, ...opts });
  }
  const note = (id) => ui.notes[id] || "";
  const mark = (list, match, change) => {           // hide it at once; the refresh that follows confirms it
    const item = (ui.review?.[list] || []).find(match);
    if (item) { Object.assign(item, change); render(); }
  };
  if (t.dataset.switch) {
    const live = ui.editions?.live_year || "the live edition";
    const msg = `Replace live ${live} with ${t.dataset.switchYear} saved on ${t.dataset.switchAt}?\n\n`
      + `The live ${live} is saved first, so you can switch back the same way.`
      + (ui.reloadNeo4j ? "\nNeo4j is reloaded too." : "\nNeo4j is NOT reloaded (the box is unticked).")
      + "\nRestart the API afterwards.";
    if (!confirm(msg)) return;
    startRun(`/editions/${encodeURIComponent(t.dataset.switch)}/switch`, { reload_neo4j: ui.reloadNeo4j })
      .then(() => document.querySelector("#console")?.scrollIntoView({ behavior: "smooth", block: "center" }));
    return;
  }
  if (t.dataset.ack) mark("findings", (f) => f.id === t.dataset.ack, { ack: { verdict: t.dataset.verdict, note: note(t.dataset.ack) } });
  if (t.dataset.decide) mark("cards", (c) => c.id === t.dataset.decide, { status: t.dataset.decision });
  if (t.dataset.category) mark("categories", (c) => c.code === t.dataset.category, { accepted: true });
  if (t.dataset.ack) return act(`/review/findings/${encodeURIComponent(t.dataset.ack)}`, { verdict: t.dataset.verdict, note: note(t.dataset.ack) }, "Ticked");
  if (t.dataset.decide) {
    const decision = t.dataset.decision;
    return act(`/review/rules/${encodeURIComponent(t.dataset.decide)}`, { decision, note: note(t.dataset.decide) },
      decision === "approved" ? "Rule approved" : "Rule rejected: it goes back to the AI when you continue");
  }
  if (t.dataset.category) return act(`/review/categories/${encodeURIComponent(t.dataset.category)}`, {}, "Categories confirmed");
});
DARK.addEventListener("change", render);

window.addEventListener("hashchange", () => {
  ui.view = location.hash === "#usage" ? "usage" : "update";
  render();
  if (auth.user && ui.view === "usage" && !ui.usage) loadUsage();
});
boot();
