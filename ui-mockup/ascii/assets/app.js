// CampusYamu ASCII app, poster edition: screens and router.
// Sign-in → results form → analysing → courses → order → course + chat → account. Mock data only.
// Two poster languages carry every screen: a stretched halftone on night (its colour split = how unsure),
// and navy characters on mustard with a lens that shows the original drawing.
(() => {
  "use strict";
  const { $, $$, esc, pad2, bar, clamp, lerp, ease, mod, rnd, C } = CY;
  const R = window.CY_REPORT, FIG = window.CY_FIGS, reduce = CY.reduce;
  const app = $("#app");

  // ================= mock options (the same lists as the mock server) =================
  const DISTRICTS = ["Ampara", "Anuradhapura", "Badulla", "Batticaloa", "Colombo", "Galle", "Gampaha", "Hambantota", "Jaffna", "Kalutara", "Kandy", "Kegalle", "Kilinochchi",
    "Kurunegala", "Mannar", "Matale", "Matara", "Monaragala", "Mullaitivu", "Nuwara Eliya", "Polonnaruwa", "Puttalam", "Ratnapura", "Trincomalee", "Vavuniya"];
  const TOWNS = {
    Gampaha: ["Divulapitiya", "Ekala", "Gampaha", "Ganemulla", "Ja-ela", "Katunayake", "Kelaniya", "Kotugoda", "Minuwangoda", "Mirigama", "Negombo", "Raddolugama", "Udugampola", "Wattala"],
    Colombo: ["Battaramulla", "Colombo", "Dehiwala", "Homagama", "Kaduwela", "Maharagama", "Malabe", "Moratuwa", "Nugegoda", "Ratmalana", "Sri Jayewardenepura Kotte"],
    Kandy: ["Akurana", "Deltota", "Doluwa", "Gampola", "Kandy", "Katugastota", "Pilimatalawa"],
  };
  const towns = (d) => TOWNS[d] || [d];
  const STREAMS = { "Physical Science": ["Combined Mathematics", "Physics", "Chemistry"], "Biological Science": ["Biology", "Chemistry", "Physics"], Commerce: ["Accounting", "Business Studies", "Economics"],
    Arts: [], "Engineering Technology": ["Engineering Technology", "Science for Technology", "Information & Communication Technology"],
    "Biosystems Technology": ["Biosystems Technology", "Science for Technology", "Agricultural Science"], "Information Communication Technology": ["Information & Communication Technology", "Combined Mathematics", "Physics"] };
  const AL_SUBJECTS = ["Accounting", "Agricultural Science", "Biology", "Biosystems Technology", "Business Studies", "Chemistry", "Combined Mathematics", "Economics", "Engineering Technology",
    "Geography", "History", "Information & Communication Technology", "Physics", "Political Science", "Science for Technology", "Sinhala", "Tamil"];
  const BANDS = {
    strong: ["Strong", "Your Z-score has cleared the cut-off in past years", "b1", "█"],
    competitive: ["Competitive", "Close to the cut-off: could go either way", "b2", "▓"],
    reach: ["Reach", "Somewhat below recent cut-offs", "b3", "▒"],
    unlikely: ["Unlikely", "Well below recent cut-offs", "b4", "░"],
    no_history: ["No history", "No past cut-offs to compare", "b5", "·"],
  };
  const BAND_IDS = Object.keys(BANDS);
  const AGENTS = [
    { k: "Eligibility", d: "subject rules", msg: "Checking your subjects against every course's rules" },
    { k: "Z-score", d: "past cut-offs", msg: "Comparing your Z-score with six years of cut-offs" },
    { k: "Travel", d: "from home", msg: "Measuring the road from your home to each campus" },
    { k: "Interests", d: "what you like", msg: "Matching courses to what you want to study" },
    { k: "Ranking", d: "best order", msg: "Balancing chances, interests and distance" },
  ];
  const RESEARCH = ["Planning searches for this course", "Reading job boards and industry reports", "Scanning student discussions on Reddit",
    "Reading the university's official pages", "Collecting specialisations by department", "Weighing evidence and writing the outlook"];
  const area = (name) => {
    const n = name.toLowerCase();
    if (/tourism|hospitality/.test(n)) return "management";
    if (/medicine|dental|nursing|pharm|health|veterinary|medical|physiotherapy|radiograph|laboratory/.test(n)) return "medicine";
    if (/computer|information|software|data science|ict|artificial/.test(n)) return "it";
    if (/engineer|technology|quantity|architect|design|surveying|town/.test(n)) return "engineering";
    if (/management|commerce|account|business|financ|marketing|estate|logistic/.test(n)) return "management";
    if (/arts|law|language|social|music|dance|drama|media|translation|islamic|buddhist/.test(n)) return "arts";
    return "science";
  };
  const fmtMin = (m) => (m == null ? "—" : m < 60 ? `${Math.round(m)} min` : `${Math.floor(m / 60)}h ${String(Math.round(m % 60)).padStart(2, "0")}m`);
  const allRows = () => Object.values(R.bands).flat();
  const findRow = (uni) => allRows().find((r) => r.uni_code === uni);
  const abbrev = (s) => s.split(/\s+/).filter((w) => /^[A-Z]/.test(w)).map((w) => w[0]).join("").slice(0, 4) || s.slice(0, 3);
  const bandChip = (b) => `<span class="chip ${BANDS[b][2]}">${BANDS[b][0]}</span>`;

  // ================= state (kept for the tab, like a real session) =================
  const ss = {
    get(k, d) { try { const v = sessionStorage.getItem("cy.a." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { sessionStorage.setItem("cy.a." + k, JSON.stringify(v)); } catch {} },
  };
  const P = R.profile;
  const state = {
    signed: ss.get("signed", false),
    hasReport: ss.get("report", false),
    form: ss.get("form", { stream: P.stream, al: P.al_results.map((x) => [...x]), ol: { ...P.ol_results }, cgt: P.common_general_test, z: String(P.z_score),
      adm: P.admission_district, hd: P.admission_district, town: P.home, pref: "something with computers, or design", llm: false }),
    step: 0, band: "strong", uni: null, query: "", showAll: false, ranking: "distance", pending: false,
    usage: ss.get("usage", { chat: { used: 3, limit: 40 }, llm: { used: 0, limit: 5 }, research: { used: 1, limit: 3 } }),
    chats: ss.get("chats", {}),
    jobs: ss.get("jobs", {}),
  };
  const save = () => { ss.set("form", state.form); ss.set("usage", state.usage); ss.set("chats", state.chats); ss.set("jobs", state.jobs); ss.set("signed", state.signed); ss.set("report", state.hasReport); };

  // ================= shell: a floating bar over the posters =================
  const LOGO = `<svg viewBox="0 0 100 100" aria-hidden="true"><rect x="4" y="4" width="92" height="92" rx="26" fill="#4F6FE8"/><path d="M50 80 V54 M50 54 L31 30 M50 54 L64 37" stroke="#fff" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path d="M72 15 L75.5 25.5 L86 29 L75.5 32.5 L72 43 L68.5 32.5 L58 29 L68.5 25.5 Z" fill="#F2B84B"/></svg>`;
  const BRAND = (href) => `<a class="brand" href="${href}">${LOGO}<span>campusyamu<small>poster edition</small></span></a>`;
  const NAV = [["form", "01", "results", "#/form"], ["results", "02", "courses", "#/results"], ["rankings", "03", "order", "#/rankings"], ["me", "04", "account", "#/me"]];
  function shell(active, inner) {
    const link = ([id, n, label, href]) => `<a href="${href}" class="${active === id ? "on" : ""}" ${active === id ? 'aria-current="page"' : ""}><b>${n}</b>${label}</a>`;
    return `<div class="app">
      <header class="bar">${BRAND("#/results")}
        <nav class="pills" aria-label="Sections">${NAV.map(link).join("")}</nav>
        <span class="clock" data-clock>colombo --:--:--</span>${CY.themeBtn()}<a class="avatar" href="#/me" aria-label="Account">S</a></header>
      <main class="page view-in" id="page">${inner}</main>
      <nav class="tabbar" aria-label="Sections">${NAV.map(link).join("")}</nav>
    </div>`;
  }
  const clockFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Colombo", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  const tickClock = () => $$("[data-clock]").forEach((el) => (el.textContent = "colombo " + clockFmt.format(new Date())));
  setInterval(tickClock, 1000);
  function afterRender() {
    $$("[data-decode]").forEach((el) => CY.decode(el));
    CY.countUp(app);
    tickClock();
  }

  // the two poster languages (CY.stretch: night halftone, CY.lens: mustard characters + lens) live in engine.js
  const stretch = CY.stretch, lens = CY.lens;

  // ================= Sri Lanka's coastline (rough longitude/latitude points), for the campus map =================
  const LL = (lon, lat) => [(lon - 80.75) / 1.97, -(lat - 7.88) / 1.97];
  const COAST = [[80.23, 9.83], [80.33, 9.75], [80.3, 9.65], [80.42, 9.55], [80.6, 9.4], [80.82, 9.27], [81.0, 8.95], [81.13, 8.75], [81.23, 8.57], [81.37, 8.3], [81.5, 8.05],
    [81.7, 7.72], [81.82, 7.4], [81.86, 7.1], [81.83, 6.85], [81.7, 6.55], [81.55, 6.38], [81.3, 6.22], [81.12, 6.12], [80.85, 5.98], [80.59, 5.92], [80.4, 5.97], [80.22, 6.03],
    [80.08, 6.22], [79.99, 6.42], [79.9, 6.7], [79.84, 6.93], [79.83, 7.21], [79.79, 7.58], [79.8, 7.95], [79.72, 8.15], [79.85, 8.35], [79.92, 8.6], [79.92, 8.85], [79.75, 8.98],
    [79.6, 9.08], [79.9, 9.05], [80.05, 9.15], [80.08, 9.4], [79.98, 9.62], [79.88, 9.7], [80.05, 9.78]].map(([a, b]) => LL(a, b));
  function insideCoast(x, y) {
    let inside = false;
    for (let i = 0, j = COAST.length - 1; i < COAST.length; j = i++) {
      const [ax, ay] = COAST[j], [bx, by] = COAST[i];
      if ((ay > y) !== (by > y) && x < ((bx - ax) * (y - ay)) / (by - ay) + ax) inside = !inside;
    }
    return inside;
  }
  const UNI_LL = {
    "Gampaha Wickramarachchi Univ. of Indigenous Medicine": [80.03, 7.08], "University of Kelaniya": [79.92, 6.97], "University of Colombo": [79.86, 6.9],
    "University of Sri Jayewardenepura": [79.91, 6.85], "Wayamba University": [80.04, 7.47], "University of Moratuwa": [79.9, 6.79], "University of Peradeniya": [80.6, 7.26],
    "University of Ruhuna": [80.57, 5.94], "Sabaragamuwa University": [80.79, 6.72], "Rajarata University": [80.5, 8.36], "Uva Wellassa University": [81.06, 6.98],
    "Eastern University": [81.59, 7.8], "University of Vavuniya": [80.5, 8.75], "University of Jaffna": [80.02, 9.68], "South Eastern University": [81.85, 7.29],
  };
  const HOME_LL = [79.95, 7.17];
  const SURE = { strong: 0.95, competitive: 0.6, reach: 0.35, unlikely: 0.15, no_history: 0.05 };
  // how sure the estimate is, 0..1: the band, softened by a wide ± band
  const sureOf = (r) => clamp((SURE[r.band] ?? 0.3) * clamp(1.15 - (r.uncertainty ?? 0.1) * 2.5, 0.55, 1), 0, 1);

  // night poster · the island in stretched bars, split like the halftone. Campuses sized by your courses; tap to filter.
  function campusMap(cv, opts) {
    const s = { fps: 30 };
    let ctx, W, H, S, ox, oy, bars = [], rh = 0, hover = null, born = 0;
    const N = 46, counts = {};
    for (const r of allRows()) { const c = (counts[r.university] = counts[r.university] || { name: r.university, n: 0, best: 9 }); c.n++; c.best = Math.min(c.best, BAND_IDS.indexOf(r.band)); }
    const unis = Object.values(counts).filter((u) => UNI_LL[u.name]).map((u) => ({ ...u, ll: UNI_LL[u.name] }));
    const Pm = (lon, lat) => { const [x, y] = LL(lon, lat); return [ox + x * S, oy + y * S]; };
    CY.pointer(cv, s);
    const pick = () => {
      if (!s.ptr) return null;
      let best = null, bd = 20;
      for (const u of unis) { const [x, y] = Pm(...u.ll), d = Math.hypot(x - s.ptr[0], y - s.ptr[1]); if (d < bd) { bd = d; best = u; } }
      return best;
    };
    cv.addEventListener("pointermove", () => { cv.style.cursor = pick() ? "pointer" : "default"; });
    cv.addEventListener("click", (e) => { const b = cv.getBoundingClientRect(); s.ptr = [e.clientX - b.left, e.clientY - b.top]; const h = pick(); opts.onPick(h && h.name !== opts.selected() ? h.name : null); s.paint(); });
    s.resize = () => {
      ({ ctx, W, H } = CY.fit(cv));
      S = Math.min(W * 0.66, H * 0.33); ox = W * 0.5; oy = H * 0.45; rh = (2 * S) / N; bars = [];
      for (let r = 0; r < N; r++) {
        const y = -1 + ((r + 0.5) * 2) / N, runs = []; let inRun = false, x0 = 0;
        for (let x = -0.7; x <= 0.7; x += 0.004) { const inside = insideCoast(x, y); if (inside && !inRun) { inRun = true; x0 = x; } if (!inside && inRun) { inRun = false; runs.push([x0, x]); } }
        if (inRun) runs.push([x0, 0.7]);
        bars.push({ y, runs });
      }
      born = performance.now();
    };
    s.draw = (t) => {
      const lt = CY.light(), ink = lt ? C.navy : "#fff", inkA = (a) => (lt ? `rgba(20,24,92,${a})` : `rgba(255,255,255,${a})`), bg = lt ? C.paper : C.night;
      ctx.globalCompositeOperation = "source-over"; ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);
      const T = t / 1000, grow = reduce ? 1 : clamp((performance.now() - born) / 1400, 0, 1), scan = (T * 7) % (N + 14);
      const sel = opts.selected(); hover = pick();
      const [hx, hy] = Pm(...HOME_LL);
      ctx.strokeStyle = inkA(lt ? 0.28 : 0.2); ctx.lineWidth = 1; ctx.setLineDash([2, 4]); ctx.font = `9.5px ${CY.MONO}`; ctx.fillStyle = inkA(0.5); ctx.textBaseline = "middle";
      for (const kmR of [25, 50, 100, 200]) {
        const r = (kmR / (1.97 * 111)) * S; ctx.beginPath(); ctx.arc(hx, hy, r, 0, Math.PI * 2); ctx.stroke();
        ctx.fillText(`${kmR} km`, hx + r * 0.71 + 3, hy - r * 0.71);
      }
      ctx.setLineDash([]);
      // the bars, three times over in blue, mustard and lavender, added together like the halftone
      ctx.globalCompositeOperation = lt ? "multiply" : "lighter"; ctx.globalAlpha = 0.85;
      for (const [col, dir] of lt ? [[C.blue, -1], [C.mus, 1], [C.navy, 0]] : [[C.blue, -1], [C.mus, 1], [C.lav, 0]]) {
        ctx.fillStyle = col;
        bars.forEach((row, r) => {
          const pr = ease(clamp(grow * 1.6 - (r / N) * 0.6, 0, 1)); if (pr <= 0) return;
          const hot = Math.abs(r - scan) < 1.2, off = dir * (2 + (reduce ? 0 : 1.6 * Math.sin(T * 1.3 + r * 0.4)) + (hot ? 6 : 0));
          const yy = oy + row.y * S, hgt = rh * 0.62;
          for (const [a, b] of row.runs) {
            const mid = (a + b) / 2, half = ((b - a) / 2) * pr, x0 = ox + (mid - half) * S + off, w = Math.max(1, half * 2 * S);
            ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(x0, yy - hgt / 2, w, hgt, hgt / 2); else ctx.rect(x0, yy - hgt / 2, w, hgt); ctx.fill();
          }
        });
      }
      ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
      ctx.fillStyle = ink; ctx.strokeStyle = bg; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(hx, hy, 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      ctx.font = `9.5px ${CY.MONO}`; ctx.fillStyle = ink; ctx.textAlign = "right"; ctx.fillText("HOME", hx - 9, hy); ctx.textAlign = "left";
      for (const u of unis.slice().sort((a, b) => b.n - a.n)) {
        const [x, y] = Pm(...u.ll), zz = 6 + Math.sqrt(u.n) * 3.2, on = u.name === sel, hv = hover === u;
        ctx.fillStyle = on ? (lt ? C.navy : "#fff") : C.mus; ctx.strokeStyle = hv ? ink : lt ? C.navy : C.night; ctx.lineWidth = hv || on ? 2 : 1.4;
        ctx.fillRect(x - zz / 2, y - zz / 2, zz, zz); ctx.strokeRect(x - zz / 2, y - zz / 2, zz, zz);
        if (on) { ctx.fillStyle = lt ? C.mus : C.navy; ctx.font = `bold ${Math.round(zz * 0.55)}px ${CY.MONO}`; ctx.textAlign = "center"; ctx.fillText(String(u.n), x, y + 0.5); ctx.textAlign = "left"; }
      }
      const lab = hover || unis.find((u) => u.name === sel);
      if (lab) {
        const [x, y] = Pm(...lab.ll), left = x < ox, lx = left ? 16 : W - 16;
        ctx.strokeStyle = inkA(0.6); ctx.lineWidth = 1; ctx.setLineDash([2, 3]); ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(left ? lx + 4 : lx - 4, y); ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = ink; ctx.font = `10.5px ${CY.MONO}`; ctx.textAlign = left ? "left" : "right";
        ctx.fillText(lab.name.replace("Univ. of Indigenous Medicine", "UIM").toUpperCase(), lx, y - 7);
        ctx.fillStyle = lt ? C.musT : C.mus; ctx.fillText(`${lab.n} course${lab.n > 1 ? "s" : ""} · best: ${BANDS[BAND_IDS[lab.best]][0].toLowerCase()}`, lx, y + 7);
        ctx.textAlign = "left";
      }
      opts.status(sel ? sel.replace(/^University of /, "").replace(/ University$/, "").replace(/ Univ\. of Indigenous Medicine$/, "") + " ✕" : hover ? "click to filter" : "tap a campus");
    };
    return CY.scene(cv, s);
  }

  // mustard poster · the course field: every course as a character, by margin and time from home; the lens names them
  function courseField(cv, onOpen) {
    const s = { fps: 24 };
    let ctx, W, H, g, pts = [];
    const GLY = { strong: "@", competitive: "#", reach: "+", unlikely: "·", no_history: "?" };
    const rows = allRows();
    CY.pointer(cv, s);
    const place = () => {
      pts = rows.map((r, i) => {
        const m = r.expected_margin ?? 0, xs = Math.sign(m) * Math.sqrt(Math.min(1, Math.abs(m) / 1.8)), ys = Math.sqrt(Math.min(1, (r.car_min ?? 120) / 380));
        const jx = (((i * 37) % 11) / 11 - 0.5) * 8, jy = (((i * 53) % 7) / 7 - 0.5) * 6;
        return { r, x: W * 0.09 + ((xs + 1) / 2) * W * 0.82 + jx, y: H * 0.25 + ys * H * 0.45 + jy };
      });
    };
    s.resize = () => { ({ ctx, W, H } = CY.fit(cv)); g = CY.grid(ctx, W, H, 8, 1.1); place(); };
    const lensAt = (t) => s.ptr || [W * (0.66 + 0.16 * Math.sin(t * 0.00045)), H * (0.47 + 0.13 * Math.sin(t * 0.0007 + 1))];
    const Z = 2.1, Rr = () => Math.min(W, H) * 0.17;
    const under = () => {
      if (!s.ptr) return null;
      const [lx, ly] = s.ptr, r0 = Rr();
      let best = null, bd = 16;
      for (const p of pts) {
        const mx = lx + (p.x - lx) * Z, my = ly + (p.y - ly) * Z;
        if (Math.hypot(mx - lx, my - ly) > r0) continue;
        const d = Math.hypot(mx - s.ptr[0], my - s.ptr[1]); if (d < bd) { bd = d; best = p; }
      }
      return best;
    };
    cv.addEventListener("pointermove", () => { cv.style.cursor = under() ? "pointer" : "none"; });
    cv.addEventListener("click", (e) => { const b = cv.getBoundingClientRect(); s.ptr = [e.clientX - b.left, e.clientY - b.top]; const p = under(); if (p) onOpen(p.r.uni_code); });
    s.draw = (t) => {
      ctx.fillStyle = C.mus; ctx.fillRect(0, 0, W, H);
      const [lx, ly] = lensAt(t), r0 = Rr();
      const B = { g: [], a: [] }, zx = W * 0.09 + 0.5 * W * 0.82;
      for (let j = 0; j < g.rows; j++) for (let i = 0; i < g.cols; i++) {
        const cx = g.ox + i * g.cw + g.cw / 2, cy = g.oy + j * g.lh + g.lh / 2;
        if (cy < H * 0.2 || cy > H * 0.74) continue;
        if (Math.abs(cx - zx) < g.cw / 2) B.a.push(i, j, "│");
        else if (i % 4 === 0 && j % 2 === 0) B.g.push(i, j, "·");
      }
      CY.flush(ctx, g, B, { g: "rgba(20,24,92,.28)", a: "rgba(20,24,92,.6)" });
      ctx.font = `9.5px ${CY.MONO}`; ctx.fillStyle = C.navy; ctx.textBaseline = "middle";
      ctx.textAlign = "center"; ctx.fillText("CUT-OFF", zx, H * 0.18); ctx.textAlign = "left";
      ctx.fillText("← BELOW", W * 0.06, H * 0.18); ctx.textAlign = "right"; ctx.fillText("ABOVE →", W * 0.94, H * 0.18);
      ctx.fillText("NEAR ↑", W * 0.94, H * 0.22); ctx.fillText("FAR ↓", W * 0.94, H * 0.72); ctx.textAlign = "left";
      ctx.font = `12px ${CY.MONO}`; ctx.textAlign = "center";
      for (const p of pts) { if (Math.hypot(p.x - lx, p.y - ly) < r0 / Z + 2) continue; ctx.fillStyle = p.r.band === "strong" ? C.navy : p.r.band === "unlikely" ? "rgba(20,24,92,.55)" : "#3442B8"; ctx.fillText(GLY[p.r.band], p.x, p.y); }
      ctx.save(); ctx.beginPath(); ctx.arc(lx, ly, r0, 0, Math.PI * 2); ctx.clip(); ctx.fillStyle = C.cream; ctx.fill();
      ctx.strokeStyle = "rgba(20,24,92,.18)"; ctx.lineWidth = 1;
      for (let gx = -4; gx <= 4; gx++) { ctx.beginPath(); ctx.moveTo(lx + gx * 18, ly - r0); ctx.lineTo(lx + gx * 18, ly + r0); ctx.stroke(); }
      const zxm = lx + (zx - lx) * Z; ctx.strokeStyle = "rgba(20,24,92,.6)"; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(zxm, ly - r0); ctx.lineTo(zxm, ly + r0); ctx.stroke(); ctx.setLineDash([]);
      const hov = under(), placed = [];
      const inLens = pts.map((p) => ({ p, mx: lx + (p.x - lx) * Z, my: ly + (p.y - ly) * Z })).filter((q) => Math.hypot(q.mx - lx, q.my - ly) <= r0 + 10)
        .sort((a, b) => (a.p === hov ? -1 : b.p === hov ? 1 : a.my - b.my));
      for (const { p, mx, my } of inLens) {
        const on = hov === p;
        ctx.fillStyle = on ? C.blue : C.navy; ctx.font = `${on ? 17 : 14}px ${CY.MONO}`; ctx.textAlign = "center"; ctx.fillText(GLY[p.r.band], mx, my);
        ctx.font = `${on ? "bold " : ""}9.5px ${CY.MONO}`; ctx.textAlign = "left";
        const name = p.r.course_name.length > 20 ? p.r.course_name.slice(0, 19) + "…" : p.r.course_name, tw = ctx.measureText(name).width;
        if (!on && placed.some((b) => mx + 9 < b[2] && mx + 9 + tw > b[0] && Math.abs(my - b[1]) < 11)) continue;   // skip a name that would overlap
        placed.push([mx + 9, my, mx + 9 + tw]);
        ctx.fillText(name, mx + 9, my - 1);
        if (on) { ctx.fillStyle = "rgba(20,24,92,.7)"; ctx.fillText(`${p.r.uni_code} · ${fmtMin(p.r.car_min)} · ${(p.r.expected_margin >= 0 ? "+" : "") + (p.r.expected_margin ?? 0).toFixed(3)}`, mx + 9, my + 10); }
      }
      ctx.restore();
      ctx.strokeStyle = C.navy; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(lx, ly, r0, 0, Math.PI * 2); ctx.stroke();
      ctx.beginPath(); for (let a = 0; a < 4; a++) { const an = (a * Math.PI) / 2; ctx.moveTo(lx + Math.cos(an) * (r0 + 3), ly + Math.sin(an) * (r0 + 3)); ctx.lineTo(lx + Math.cos(an) * (r0 + 10), ly + Math.sin(an) * (r0 + 10)); } ctx.stroke();
      ctx.font = `9.5px ${CY.MONO}`; ctx.fillStyle = C.navy; ctx.textAlign = "left"; ctx.fillText(`×${Z.toFixed(1)}`, lx + r0 * 0.74, ly + r0 * 0.8);
    };
    return CY.scene(cv, s);
  }

  // ================= views =================
  const views = {};

  // ---------- sign in: "paths out." on night, the form on a mustard lens card ----------
  views.signin = () => {
    app.innerHTML = `<div class="auth">
      <header class="bar">${BRAND("index.html")}<a class="back" href="index.html">← home</a><span class="clock" data-clock>colombo --:--:--</span>${CY.themeBtn()}</header>
      <section class="auth-grid view-in">
        <figure class="pc night" style="margin:0"><canvas id="sfig" role="img" aria-label="A graduating student drawn in stretched vertical lines with a blue and mustard colour split"></canvas>
          <span class="o tl">cy/01 — results in</span><span class="o tr">20 universities<br />every course you can apply for</span>
          <span class="o bl"><span class="disp">paths<br />out.</span><span class="cap">your results, every road</span></span></figure>
        <section class="pc mus signcard">
          <div class="lensbox"><canvas class="cv" id="slens" role="img" aria-label="A student drawn in navy characters. A lens follows the pointer and shows the original drawing."></canvas></div>
          <span class="o tl">cy/00 — sign in</span>
          <div class="o tr"><div class="seg" role="group" aria-label="Language" id="lang"><button type="button" aria-pressed="false" lang="si">සිං</button><button type="button" aria-pressed="false" lang="ta">த</button><button type="button" aria-pressed="true">EN</button></div></div>
          <div class="body">
            <h1 class="disp md">hello,<br />again.</h1>
            <form id="signin" novalidate>
              <div class="row2"><div class="field"><label for="email">email</label><input class="input" id="email" type="email" autocomplete="email" value="student@example.com" /></div>
                <div class="field"><label for="pw">password</label><input class="input" id="pw" type="password" autocomplete="current-password" value="mockpassword" /></div></div>
              <div class="row"><button class="btn fill" type="submit" id="go">sign in <kbd>↵</kbd></button><button class="btn" type="button" id="create">create an account</button></div>
              <span class="cap" style="margin:0">mockup · any email works · the real app signs in with supabase</span>
            </form></div></section>
      </section></div>`;
    afterRender();
    stretch($("#sfig"), FIG.graduate, { sure: 0.6, box: [0.04, 0.07, 0.92, 0.58] });
    lens($("#slens"), FIG.buddy, { pad: 0.88, anchor: 0.6, R: 0.24 });
    $$("#lang button").forEach((b) => b.addEventListener("click", () => {
      $$("#lang button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      if (b.lang) CY.toast("This mockup is in English only. The real app has Sinhala and Tamil too.");
    }));
    $("#create").addEventListener("click", () => CY.toast("Accounts are made with Supabase in the real app."));
    $("#signin").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = $("#go"); btn.disabled = true;
      await CY.over(700, () => (btn.textContent = `signing in ${CY.spin()}`));
      state.signed = true; save();
      location.hash = state.hasReport ? "#/results" : "#/form";
    });
  };

  // ---------- results form: a night poster per step, the fields on mustard ----------
  function zdial(cv) {
    const s = { fps: 30 }; let ctx, W, H, g, shown = 0, lastT = 0;
    s.resize = () => { ({ ctx, W, H } = CY.fit(cv)); g = CY.grid(ctx, W, H, 9, 1.0); };
    s.target = () => { const z = parseFloat(state.form.z); return isNaN(z) ? 0 : clamp((z + 1) / 4, 0, 1); };
    s.draw = () => {
      const now = performance.now(), dt = lastT ? Math.min(400, now - lastT) : 16; lastT = now;
      const target = s.target(); shown = reduce ? target : lerp(shown, target, clamp(dt / 260, 0, 1));
      ctx.clearRect(0, 0, W, H);
      const cx = g.cols / 2, cy = g.rows - 1.5, Rd = Math.min(g.cols / 2 - 1, (g.rows - 2) * 1.9);
      const B = { on: [], off: [], n: [], t: [] };
      for (let j = 0; j < g.rows; j++) for (let i = 0; i < g.cols; i++) {
        const dx = i - cx, dy = (j - cy) * 1.9, d = Math.hypot(dx, dy);
        if (dy > 0.5) continue;
        const a = Math.atan2(-dy, -dx) / Math.PI;
        if (d > Rd * 0.72 && d < Rd) { (a <= shown ? B.on : B.off).push(i, j, a <= shown ? (a > shown - 0.04 ? "▓" : "█") : "░"); continue; }
        if (d > Rd * 1.02 && d < Rd * 1.14 && Math.abs(mod(a * 8, 1) - 0.5) > 0.42) { B.t.push(i, j, "'"); continue; }
        const na = shown * Math.PI, nx = -Math.cos(na), ny = -Math.sin(na), along = dx * nx + dy * ny, off = Math.abs(dx * ny - dy * nx);
        if (along > 0 && along < Rd * 0.66 && off < 0.6) B.n.push(i, j, along < 1.2 ? "●" : "•");
      }
      CY.flush(ctx, g, B, { on: C.navy, off: "rgba(20,24,92,.2)", n: C.blue, t: "rgba(20,24,92,.5)" });
    };
    return CY.scene(cv, s);
  }
  const STEPS = ["Stream & subjects", "Scores", "Where you live", "Interests"];
  const STEPPOST = [
    { fig: "science", word: "stream.", cap: "your a/l stream and three subjects" },
    { fig: "analysing", word: "scores.", cap: "your z-score decides your chances" },
    { fig: "buddy", word: "home.", cap: "cut-offs by district · travel from your town" },
    { fig: "arts", word: "likes.", cap: "what you would enjoy studying" },
  ];
  views.form = () => {
    const f = state.form, s = state.step, sp = STEPPOST[s];
    const grades = (name, list, value) => `<div class="seg sq" role="group" aria-label="Grade">${list.map((gr) => `<button type="button" class="grade" data-name="${esc(name)}" data-g="${gr}" aria-pressed="${value === gr}">${gr}</button>`).join("")}</div>`;
    const head = (h, p) => `<header><h2 class="disp sm">${h}</h2><p class="lede">${p}</p></header>`;
    const panels = [
      () => `${head("Stream and subjects.", "Pick your A/L stream, then your three subjects and the grade for each.")}
        <div class="field"><span class="flabel">stream</span><div class="seg" style="margin-top:6px">${Object.keys(STREAMS).map((st) => `<button type="button" class="stream" data-stream="${esc(st)}" aria-pressed="${f.stream === st}">${esc(st)}</button>`).join("")}</div></div>
        <div>${f.al.map(([sub, gr], i) => `<div class="subject"><span class="idx">${pad2(i + 1)}</span>
          <div class="field"><span class="flabel">A/L subject</span><select class="select" data-al="${i}">${AL_SUBJECTS.map((x) => `<option ${x === sub ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
          ${grades("al" + i, ["A", "B", "C", "S", "F"], gr)}</div>`).join("")}</div>`,
      () => `${head("Your scores.", "Your Z-score decides your chances. Leave it empty if you don't have it yet.")}
        <div class="row2"><div class="field"><label for="cgt">common general test</label><input class="input num" id="cgt" type="number" min="0" max="100" value="${esc(f.cgt)}" /><span class="hint">out of 100; you need 30 or more</span></div>
          <div class="field"><label for="z">z-score</label><input class="input num" id="z" type="number" step="0.0001" value="${esc(f.z)}" placeholder="e.g. 1.5600" /><span class="hint">optional</span></div></div>
        <div class="zbox"><div class="zdial"><canvas id="zdial" aria-hidden="true"></canvas><div class="zv num" id="zv"></div></div><div><span class="flabel">what it means</span><p id="zhint" style="margin:6px 0 0"></p></div></div>
        <div class="field"><span class="flabel">O/L grades</span><div class="row3" style="margin-top:8px">${["Science", "English", "Mathematics"].map((sub) => `<div class="field"><span class="hint">${sub}</span>${grades("ol:" + sub, ["A", "B", "C", "S", "W"], f.ol[sub])}</div>`).join("")}</div></div>`,
      () => `${head("Where you live.", "Your admission district sets your cut-offs. Your home town is where travel is measured from.")}
        <div class="field"><label for="adm">admission district</label><select class="select" id="adm">${DISTRICTS.map((d) => `<option ${d === f.adm ? "selected" : ""}>${d}</option>`).join("")}</select></div>
        <div class="row2"><div class="field"><label for="hd">home district</label><select class="select" id="hd">${DISTRICTS.map((d) => `<option ${d === f.hd ? "selected" : ""}>${d}</option>`).join("")}</select></div>
          <div class="field"><label for="town">home town</label><select class="select" id="town">${towns(f.hd).map((d) => `<option ${d === f.town ? "selected" : ""}>${esc(d)}</option>`).join("")}</select></div></div>
        <pre class="route" id="route"></pre>`,
      () => `${head("What you'd like to study.", "In your own words. It helps put the courses you'd enjoy higher up.")}
        <div class="field"><label for="pref">interests</label><textarea class="input" id="pref" maxlength="2000" placeholder="e.g. engineering, design, working with people">${esc(f.pref)}</textarea></div>
        <div class="tags">${["medicine", "computing", "law", "management", "architecture", "teaching"].map((tg) => `<button type="button" class="tagbtn" data-tag="${tg}">+ ${tg}</button>`).join("")}</div>
        <div class="ai-row"><button type="button" class="switch" role="switch" id="llm" aria-checked="${f.llm}" aria-label="Let AI read your interests"><span class="off">off</span><span class="on">on</span></button>
          <div><b>Let AI read your interests</b><div class="hint">Understands phrasing like "something with animals". Takes 20–40 seconds. ${state.usage.llm.used} / ${state.usage.llm.limit} today.</div></div></div>`,
    ];
    app.innerHTML = shell("form", `
      <div class="form-grid">
        <figure class="pc night stepster" style="margin:0"><canvas id="stepfig" role="img" aria-label="Step ${s + 1} of 4, drawn in stretched lines"></canvas>
          <span class="o tl">cy/01 — your results</span><span class="o tr">step ${pad2(s + 1)} / 04</span>
          <span class="o bl"><span class="disp">${sp.word}</span><span class="cap">${sp.cap}</span></span>
          <div class="stepnav">${STEPS.map((label, i) => `<button type="button" class="${i === s ? "on" : i < s ? "done" : ""}" data-step="${i}" ${i === s ? 'aria-current="step"' : ""}>${pad2(i + 1)}<br />${label}</button>`).join("")}</div></figure>
        <form class="pc mus formcard" id="form" novalidate>
          <div class="top"><span class="lbl">your a/l results</span><span class="lbl">${pad2(s + 1)} / 04</span></div>
          ${state.hasReport && s === 0 ? `<div class="notice"><span class="chip hi">saved</span><span>Your last search is saved. Change anything and run it again.</span><a class="btn sm" style="margin-left:auto" href="#/results">view courses →</a></div>` : ""}
          ${panels[s]()}
          <div class="form-actions"><button type="button" class="btn" id="prev" ${s === 0 ? "disabled" : ""}>← back</button>
            ${s < 3 ? `<button type="submit" class="btn fill">continue →</button>` : `<button type="submit" class="btn fill">find my courses <kbd>↵</kbd></button>`}</div>
        </form>
      </div>`);
    afterRender();
    stretch($("#stepfig"), FIG[sp.fig], { sure: 0.55, box: [0.06, 0.12, 0.88, 0.5] });
    const rerender = () => { save(); views.form(); };
    $$(".stepnav button").forEach((b) => b.addEventListener("click", () => { state.step = +b.dataset.step; rerender(); }));
    $("#prev").addEventListener("click", () => { state.step--; rerender(); });
    $$(".grade").forEach((b) => b.addEventListener("click", () => {
      const n = b.dataset.name, gr = b.dataset.g;
      if (n.startsWith("al")) f.al[+n.slice(2)][1] = gr; else f.ol[n.slice(3)] = gr;
      $$(`.grade[data-name="${CSS.escape(n)}"]`).forEach((x) => x.setAttribute("aria-pressed", String(x === b))); save();
    }));
    $$(".stream").forEach((b) => b.addEventListener("click", () => {
      f.stream = b.dataset.stream; const d = STREAMS[f.stream]; if (d.length === 3) f.al = d.map((sub, i) => [sub, f.al[i][1]]); rerender();
    }));
    $$("[data-al]").forEach((sel) => sel.addEventListener("change", () => { f.al[+sel.dataset.al][0] = sel.value; save(); }));
    $$("[data-tag]").forEach((b) => b.addEventListener("click", () => { const ta = $("#pref"); ta.value = ta.value.trim() ? `${ta.value.trim().replace(/,$/, "")}, ${b.dataset.tag}` : b.dataset.tag; f.pref = ta.value; save(); }));
    $("#llm")?.addEventListener("click", (e) => { f.llm = !f.llm; e.currentTarget.setAttribute("aria-checked", String(f.llm)); save(); });
    $("#adm")?.addEventListener("change", (e) => { f.adm = e.target.value; save(); drawRoute(); });
    $("#hd")?.addEventListener("change", (e) => { f.hd = e.target.value; f.town = towns(f.hd)[0]; rerender(); });
    $("#town")?.addEventListener("change", (e) => { f.town = e.target.value; save(); drawRoute(); });
    $("#pref")?.addEventListener("input", (e) => { f.pref = e.target.value; save(); });
    $("#cgt")?.addEventListener("input", (e) => { f.cgt = e.target.value; save(); });
    const drawRoute = () => { const r = $("#route"); if (r) r.innerHTML = `● <b>${esc(f.town)}, ${esc(f.hd)}</b> ${"─".repeat(16)}▸ every campus\n  travel is measured by road from here\n  cut-offs come from ${esc(f.adm)}`; };
    drawRoute();
    if ($("#zdial")) {
      const dial = zdial($("#zdial"));
      const drawZ = () => {
        const z = parseFloat(f.z), has = !isNaN(z);
        $("#zv").textContent = has ? z.toFixed(4) : "—";
        $("#zhint").textContent = !has ? "No Z-score: every course will show as \"No history\"." : z >= 2 ? "Top of the range: most courses are open to you." : z >= 1.2 ? "A strong score for most science and management courses." : z >= 0.5 ? "Good for many courses; medicine and engineering will be a reach." : "Focus on courses with lower cut-offs and on your interests.";
        dial.paint();
      };
      drawZ();
      $("#z").addEventListener("input", (e) => { f.z = e.target.value; save(); drawZ(); });
    }
    $("#form").addEventListener("submit", (e) => {
      e.preventDefault();
      if (s < 3) { state.step++; rerender(); return; }
      if (new Set(f.al.map((x) => x[0])).size !== 3) { CY.toast("Choose three different A/L subjects."); state.step = 0; rerender(); return; }
      if (f.llm) state.usage.llm.used = Math.min(state.usage.llm.limit, state.usage.llm.used + 1);
      state.pending = true; save(); location.hash = "#/analysing";
    });
  };

  // ---------- analysing: the picture sharpens as the checks finish ----------
  views.analysing = async () => {
    if (!state.pending) { location.hash = "#/form"; return; }
    let prog = 0;
    app.innerHTML = shell("", `
      <section class="an-grid">
        <figure class="pc night" style="margin:0"><canvas id="anfig" role="img" aria-label="Two students with magnifying glasses in stretched lines. The picture sharpens as the checks finish."></canvas>
          <span class="o tl">cy/— checking</span><span class="o tr"><i class="blink">●</i> <span id="pill">analysing</span></span>
          <span class="o bl"><span class="disp an-count num" id="cnt">000</span><span class="cap">courses checked · of 126 · sharper as we go</span></span></figure>
        <section class="pc mus"><span class="o tl">five checks</span><span class="o tr num" id="pct">0%</span>
          <div class="agents">${AGENTS.map((a, i) => `<div class="agent"><span class="n">${pad2(i + 1)}</span><span><span class="k">${a.k}</span><span class="d">${a.d}</span></span><span class="b">${bar(0, 16, "█", "·")}</span></div>`).join("")}
            <div class="status lbl" id="status"></div></div></section>
      </section>`);
    afterRender();
    stretch($("#anfig"), FIG.analysing, { sure: () => 0.02 + 0.93 * prog, box: [0.06, 0.06, 0.88, 0.6] });
    const alive = () => !!$("#cnt");
    const items = $$(".agent"), cnt = $("#cnt"), status = $("#status"), total = 126, n = AGENTS.length;
    for (let i = 0; i < n; i++) {
      items[i].className = "agent on"; status.textContent = AGENTS[i].msg + "…";
      const c0 = Math.round((total * i) / n), c1 = Math.round((total * (i + 1)) / n);
      const ok = await CY.over(state.form.llm && i === 3 ? 2200 : 900, (p) => {
        prog = (i + p) / n;
        cnt.textContent = String(Math.round(c0 + (c1 - c0) * p)).padStart(3, "0");
        $("#pct").textContent = `${Math.round(prog * 100)}%`;
        $(".b", items[i]).textContent = bar(p, 16, "█", "·") + " " + CY.spin();
      }, alive);
      if (!ok) return;
      items[i].className = "agent done"; $(".b", items[i]).textContent = bar(1, 16, "█", "·") + " ✓";
    }
    state.pending = false; state.hasReport = true; state.band = "strong"; state.showAll = false; save();
    $("#pill").textContent = "done"; status.textContent = "Opening your courses…";
    if (await CY.wait(650, alive)) location.hash = "#/results";
  };

  // ---------- courses ----------
  function marginBar(r) {
    const m = r.expected_margin; if (m == null) return `<span class="c-dm">no past cut-offs to compare</span>`;
    const w = 9, n = Math.round(clamp(Math.abs(m) / 0.5, 0.06, 1) * w);
    const left = m < 0 ? "·".repeat(w - n) + `<span class="c-bd">${"█".repeat(n)}</span>` : "·".repeat(w);
    const right = m >= 0 ? `<span class="c-ok">${"█".repeat(n)}</span>` + "·".repeat(w - n) : "·".repeat(w);
    return `cut-off ${r.predicted_cutoff?.toFixed(4) ?? "—"} ${left}<span class="c-fg">│</span>${right} <span class="${m >= 0 ? "c-ok" : "c-bd"}">${m >= 0 ? "+" : ""}${m.toFixed(3)}</span>`;
  }
  // strong chances get the mustard lens card; the rest are night halftones whose split shows how unsure the estimate is
  function courseCard(r, i) {
    const a = area(r.course_name), strong = r.band === "strong";
    const tags = [r.group === "with_conditions" ? "extra conditions" : "can apply", r.aptitude_test ? "aptitude test" : null, r.proposed_intake ? `${r.proposed_intake} places` : null].filter(Boolean);
    return `<article class="pc ${strong ? "mus" : "night"} course" tabindex="0" role="link" data-uni="${esc(r.uni_code)}" aria-label="${esc(r.course_name)}, ${esc(r.university)}, ${BANDS[r.band][0]}">
      <div class="art"><canvas data-area="${a}" data-sure="${sureOf(r).toFixed(2)}" data-kind="${strong ? "lens" : "stretch"}" aria-hidden="true"></canvas>
        <span class="o tl">${pad2(i + 1)} · ${a}</span><span class="o tr">${BANDS[r.band][0]}</span></div>
      <div class="body"><span class="lbl">${esc(r.uni_code)} · ${fmtMin(r.car_min)} by car</span>
        <div class="name">${esc(r.course_name)}</div><div class="uni">${esc(r.university)}</div>
        <div class="mbar">${marginBar(r)}</div>
        <div class="ctags">${tags.map((tg) => `<span>${esc(tg)}</span>`).join("")}</div></div></article>`;
  }
  views.results = () => {
    const c = R.counts, eligible = (c.can_apply || 0) + (c.with_conditions || 0);
    const banded = BAND_IDS.reduce((n, id) => n + (R.bands[id]?.length || 0), 0) || 1;
    const near = allRows().filter((r) => r.car_min != null && r.car_min <= 45).length;
    const town = R.origin?.town || R.origin?.ds_division || P.home;
    const nUni = new Set(allRows().map((r) => r.university)).size;
    if (!R.bands[state.band]?.length) state.band = BAND_IDS.find((id) => R.bands[id]?.length);
    const dist = BAND_IDS.map((id) => { const n = R.bands[id]?.length || 0; return n ? `<span class="c-${BANDS[id][2]}" style="width:${((n / banded) * 100).toFixed(2)}%">${BANDS[id][3].repeat(160)}</span>` : ""; }).join("");
    const stat = (cls, label, n, of) => `<div class="pc ${cls} stat"><span class="o tl">${label}</span><span class="o tr">of ${of}</span>
      <div class="o bl"><span class="disp num" data-count="${n}">0</span><pre class="ascii">${bar(n / of, 22, "█", "·")}</pre></div></div>`;
    app.innerHTML = shell("results", `
      <section class="pc night hero"><canvas id="herofig" role="img" aria-label="A graduating student in stretched lines"></canvas>
        <span class="o tl">cy/02 — intake 2025/2026</span><span class="o tr">${esc(P.admission_district)} cut-offs<br />six years compared</span>
        <div class="o bl"><span class="disp"><span class="num" data-count="${eligible}">0</span> courses<br />for you.</span>
          <div class="prof"><span>${esc(P.stream)}</span><span>${P.al_results.map(([sub, gr]) => `${esc(abbrev(sub))} ${gr}`).join(" · ")}</span><b>Z ${Number(P.z_score).toFixed(4)}</b><span>${esc(town)}, ${esc(P.admission_district)}</span></div></div>
        <div class="o br"><a class="btn" href="#/form">edit results</a><a class="btn fill" href="#/rankings">the order →</a></div>
      </section>
      <section class="stats">
        ${stat("mus", "strong chance", c.band_strong || 0, banded)}
        ${stat("night", "competitive or reach", (c.band_competitive || 0) + (c.band_reach || 0), banded)}
        ${stat("mus", "within 45 min by car", near, banded)}
        ${stat("night", "extra conditions", c.with_conditions || 0, eligible)}
      </section>
      <section class="pc night strip"><div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap"><span class="lbl">your chances, course by course</span><span class="lbl">${esc(P.admission_district)} · last six years</span></div>
        <pre class="ascii dbar" aria-hidden="true">${dist}</pre>
        <div class="legend">${BAND_IDS.map((id) => `<span><i class="c-${BANDS[id][2]}">${BANDS[id][3]}</i> ${BANDS[id][0]} <b class="num">${R.bands[id]?.length || 0}</b></span>`).join("")}</div></section>
      <section class="sec">
        <div class="sec-h"><h2 class="disp md split">explore.</h2><span class="lbl">tap a campus · move the lens</span></div>
        <div class="explore">
          <div class="pc night pmap"><canvas id="cmap" role="img" aria-label="Sri Lanka in stretched bars with a mustard square for each campus that has courses for you, sized by how many, and rings showing distance from home. Click a campus to show only its courses."></canvas>
            <span class="o tl">cy/02 — your campuses</span><span class="o tr" id="mapSel">tap a campus</span>
            <span class="o bl"><span class="disp md">${nUni}</span><span class="cap">campuses with courses for you</span></span><span class="o br">rings: km<br />from home</span></div>
          <div class="pc mus pfield"><canvas id="cfield" role="img" aria-label="Every course you can apply for as a character, left to right by your margin over the cut-off and top to bottom by travel time. A lens magnifies and names the courses under it; click one to open it."></canvas>
            <span class="o tl">cy/03 — look closer</span><span class="o tr">@ strong · # competitive<br />+ reach · · unlikely</span>
            <span class="o bl"><span class="disp md">look<br />closer.</span><span class="cap">move the lens · click a course</span></span></div>
        </div>
      </section>
      <section class="sec" id="list">
        <div class="sec-h"><h2 class="disp md split">all courses.</h2>
          <label class="search"><span>⌕</span><input id="q" placeholder="search course or university" value="${esc(state.query)}" aria-label="Search courses" /></label></div>
        <div class="btabs" id="bands">${BAND_IDS.map((id) => `<button type="button" class="${state.band === id ? "on" : ""}" data-band="${id}">${BANDS[id][0]}<span class="n">${R.bands[id]?.length || 0}</span></button>`).join("")}</div>
        <div class="bdesc" id="bdesc"></div>
        <div class="cards" id="cards"></div><div class="more" id="more"></div>
      </section>
      <footer class="notes">${(R.notes || []).map((n) => `<div>· ${esc(n)}</div>`).join("")}</footer>`);
    afterRender();
    stretch($("#herofig"), FIG.graduate, { sure: 0.7, box: [0.5, 0.05, 0.46, 0.74] });
    const render = () => {
      const q = state.query.trim().toLowerCase();
      let rows = (R.bands[state.band] || []).slice().sort((a, b) => (a.car_min ?? 999) - (b.car_min ?? 999));
      if (state.uni) rows = allRows().filter((r) => r.university === state.uni).sort((a, b) => BAND_IDS.indexOf(a.band) - BAND_IDS.indexOf(b.band) || (a.car_min ?? 999) - (b.car_min ?? 999));
      if (q) rows = allRows().filter((r) => `${r.course_name} ${r.university} ${r.uni_code}`.toLowerCase().includes(q));
      $("#bdesc").innerHTML = q ? `Every band, matching “${esc(state.query.trim())}”.` : state.uni ? `Courses at <span class="c-hd">${esc(state.uni)}</span>, every band. <button class="tagbtn" id="clearUni">show all ✕</button>` : `${BANDS[state.band][1]}. Nearest first.${state.band === "strong" ? " Mustard cards: look through the lens." : " The colour split shows how unsure the estimate is."}`;
      $("#clearUni")?.addEventListener("click", () => setUni(null));
      $$("#bands button").forEach((x) => x.classList.toggle("on", !state.uni && !q && x.dataset.band === state.band));
      const limit = state.showAll || q ? rows.length : 12;
      $("#cards").innerHTML = rows.length ? rows.slice(0, limit).map(courseCard).join("") : `<div class="pc mus empty" style="grid-column:1/-1"><span class="disp sm">nothing here.</span><p>No courses match.</p></div>`;
      $("#more").innerHTML = rows.length > limit ? `<button class="btn" id="all">show all ${rows.length} ↓</button>` : "";
      $("#all")?.addEventListener("click", () => { state.showAll = true; render(); });
      $$("#cards canvas[data-area]").forEach((cv, i) => {
        const src = FIG[cv.dataset.area];
        if (cv.dataset.kind === "lens") lens(cv, src, { fs: 5.5, pad: 0.92, anchor: 0.62, R: 0.3, fps: 15, phase: i * 1.7 });
        else stretch(cv, src, { sure: +cv.dataset.sure, box: [0.08, 0.16, 0.84, 0.8], colPx: 4.5, fps: 15 });
      });
      $$(".course").forEach((el) => { const open = () => (location.hash = `#/course/${el.dataset.uni}`); el.addEventListener("click", open); el.addEventListener("keydown", (e) => e.key === "Enter" && open()); });
    };
    const setUni = (u) => { state.uni = u; state.showAll = false; state.query = ""; $("#q").value = ""; render(); if (u) $("#list").scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" }); };
    render();
    campusMap($("#cmap"), { onPick: setUni, selected: () => state.uni, status: (txt) => { const el = $("#mapSel"); if (el && el.textContent !== txt) el.textContent = txt; } });
    courseField($("#cfield"), (uni) => (location.hash = `#/course/${uni}`));
    $$("#bands button").forEach((b) => b.addEventListener("click", () => {
      state.band = b.dataset.band; state.uni = null; state.showAll = false; state.query = ""; $("#q").value = "";
      render();
    }));
    $("#q").addEventListener("input", (e) => { state.query = e.target.value; render(); });
  };

  // ---------- order: big numbers, your first choice on mustard ----------
  const RANKS = { distance: "Balanced", zscore: "By chance", preference: "By interest" };
  views.rankings = () => {
    const fb = R.rankings.distance?.feedback || {}, notes = fb.course_notes || {};
    app.innerHTML = shell("rankings", `
      <div class="sec-h" style="margin:8px 0 20px"><div><span class="lbl">cy/03 — your top ten, three ways</span><h1 class="disp split" style="margin-top:14px">the order.</h1></div>
        <div class="btabs" id="rtabs" style="margin:0">${Object.entries(RANKS).map(([id, l]) => `<button type="button" data-r="${id}" class="${state.ranking === id ? "on" : ""}">${l}</button>`).join("")}</div></div>
      <div class="rank-grid">
        <div class="rlist" id="rlist"></div>
        <aside class="pc mus advice"><div class="lensbox"><canvas class="cv" id="advlens" role="img" aria-label="A graduate in navy characters, with a lens on the original drawing"></canvas></div>
          <span class="o tl">✳ advice</span><span class="o tr">for the balanced order</span>
          <div class="body"><span class="disp xs">How to list them.</span><p>${esc(fb.summary || "")}</p>
            ${(fb.priorities || []).map((pr) => `<div class="prio"><b>${esc(pr.label[0].toUpperCase() + pr.label.slice(1))}</b>${esc(pr.advice)}</div>`).join("")}</div></aside>
      </div>`);
    afterRender();
    lens($("#advlens"), FIG.graduate, { pad: 0.9, anchor: 0.55, R: 0.3 });
    const list = $("#rlist");
    const render = (animate) => {
      const rk = R.rankings[state.ranking];
      const before = new Map($$(".rank", list).map((el) => [el.dataset.uni, el.getBoundingClientRect().top]));
      list.innerHTML = rk.suggestions.slice(0, 10).map((sug, i) => {
        const p = sug.parts, tot = p ? Math.abs(p.interest) + Math.abs(p.cutoff) + Math.abs(p.distance) || 1 : 0, Wd = 22, cls = i === 0 ? "mus" : "night";
        const seg = (v, ch, k) => `<span class="${k}">${ch.repeat(Math.max(0, Math.round((Math.abs(v) / tot) * Wd)))}</span>`;
        return `<article class="pc ${cls} rank" data-uni="${esc(sug.uni_code)}" tabindex="0" role="link">
          <div class="pos num ${cls === "night" ? "split" : ""}">${pad2(sug.position)}</div>
          <div style="min-width:0"><div class="nm">${esc(sug.course_name)}</div>
            <div class="meta"><span>${esc(sug.university)}</span><span>${fmtMin(sug.car_min)}</span>${bandChip(sug.band)}</div>
            ${state.ranking === "distance" && notes[sug.uni_code] ? `<div class="note">${esc(notes[sug.uni_code].note)}</div>` : ""}</div>
          <div class="parts">${p ? `<div class="pb">${seg(p.interest, "█", "c1")}${seg(p.cutoff, "▓", "c2")}${seg(p.distance, "▒", "c3")}</div>
            <div class="pl"><span class="c1">█ interest</span><span class="c2">▓ demand</span><span class="c3">▒ distance</span></div>`
            : `<div class="lbl">last cut-off</div><div class="disp xs num">${sug.latest_cutoff?.toFixed(4) ?? "—"}</div>`}</div></article>`;
      }).join("");
      $$(".rank", list).forEach((el, i) => {
        const open = () => (location.hash = `#/course/${el.dataset.uni}`);
        el.addEventListener("click", open); el.addEventListener("keydown", (e) => e.key === "Enter" && open());
        if (reduce) return;
        const b = before.get(el.dataset.uni), a = el.getBoundingClientRect().top;
        if (animate && b != null) el.animate([{ transform: `translateY(${b - a}px)` }, { transform: "none" }], { duration: 650, easing: "cubic-bezier(.34,1.2,.64,1)" });
        else el.animate([{ opacity: 0, transform: "translateY(16px)" }, { opacity: 1, transform: "none" }], { duration: 460, delay: i * 45, easing: "ease-out", fill: "backwards" });
      });
    };
    render(false);
    $$("#rtabs button").forEach((b) => b.addEventListener("click", () => {
      state.ranking = b.dataset.r; $$("#rtabs button").forEach((x) => x.classList.toggle("on", x === b)); render(true);
    }));
  };

  // ---------- course + chat ----------
  function chartText(r, z, p) {      // an ASCII number line: estimate ± band, last year, and you
    if (r.predicted_cutoff == null || z == null) return `<span class="k-dim">No past cut-offs for this course in your district, so there's nothing to compare.</span>`;
    const vals = [r.predicted_cutoff - r.uncertainty, r.predicted_cutoff + r.uncertainty, r.latest_cutoff, z].filter((v) => v != null);
    const lo = Math.floor((Math.min(...vals) - 0.15) * 4) / 4, hi = Math.ceil((Math.max(...vals) + 0.15) * 4) / 4, N = 64;
    const X = (v) => clamp(Math.round(((v - lo) / (hi - lo)) * (N - 1)), 0, N - 1);
    const line = Array(N).fill(null).map(() => ({ c: "─", cls: "k-faint" }));
    for (let v = lo; v <= hi + 1e-9; v += 0.25) line[X(v)] = { c: "┼", cls: "k-dim" };
    const bl = X(r.predicted_cutoff - r.uncertainty), br = X(r.predicted_cutoff + r.uncertainty), grow = ease(p);
    const mid = (bl + br) / 2, gl = Math.round(lerp(mid, bl, grow)), gr = Math.round(lerp(mid, br, grow));
    for (let i = gl; i <= gr; i++) line[i] = { c: "░", cls: "k-est" };
    if (r.latest_cutoff != null) line[X(r.latest_cutoff)] = { c: "○", cls: "k-ink" };
    line[X(r.predicted_cutoff)] = { c: "◆", cls: "k-est" };
    const you = Math.round(lerp(0, X(z), ease(clamp(p * 1.2 - 0.2, 0, 1))));
    const top = " ".repeat(Math.max(0, you - 1)) + `<span class="k-you">▼ you ${z.toFixed(2)}</span>`;
    const ticks = Array(N + 8).fill(" ");
    for (let v = lo; v <= hi + 1e-9; v += 0.25) { const s = v.toFixed(2), x = X(v) - 2; for (let k = 0; k < s.length; k++) if (x + k + 3 >= 0) ticks[x + k + 3] = s[k]; }
    const lab = " ".repeat(Math.max(0, X(r.predicted_cutoff) - 6)) + `<span class="k-est">estimate ${r.predicted_cutoff.toFixed(3)} ± ${r.uncertainty.toFixed(3)}</span>`;
    const yr = r.latest_cutoff != null ? " ".repeat(Math.max(0, X(r.latest_cutoff) - 4)) + `<span class="k-dim">○ last year ${r.latest_cutoff.toFixed(3)}</span>` : "";
    const youCol = Array(N).fill(" "); youCol[you] = "│";
    const M = "   ";   // left margin, so the first tick label fits
    return [M + top, M + `<span class="k-you">${youCol.join("")}</span>`, M + line.map((x) => `<span class="${x.cls}">${x.c}</span>`).join(""), `<span class="k-faint">${ticks.join("")}</span>`, M + lab, M + yr].join("\n");
  }
  const md = (text) => {
    const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    const out = []; let list = null;
    for (const raw of String(text || "").split("\n")) {
      const line = raw.trim();
      const m = line.match(/^#{1,6}\s+(.*)/), li = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)/);
      if (li) { if (!list) { list = []; } list.push(`<li>${inline(li[1])}</li>`); continue; }
      if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; }
      if (!line) continue;
      out.push(m ? `<h5>${inline(m[1])}</h5>` : `<p>${inline(line)}</p>`);
    }
    if (list) out.push(`<ul>${list.join("")}</ul>`);
    return out.join("");
  };
  const fmtAnswer = (s) => esc(s).replace(/\[(S\d+)\]/g, '<span class="cite">[$1]</span>');
  const srcHtml = (sources) => (sources?.length ? `<div class="srcs">${sources.map((x) => `<span class="chip"><b>${esc(x.id)}</b> ${esc(x.citation)}</span>`).join("")}</div>` : "");
  function careerFor(course) {
    const started = state.jobs[course]; if (!started) return null;
    const step = Math.floor((Date.now() - started) / 3000);
    if (step >= RESEARCH.length) return { state: "done", label: "positive", summary: `Graduates in ${course} are in steady demand across Sri Lanka's private sector, with the strongest openings in Colombo and growing remote work for overseas firms. Starting pay is modest, but rises quickly with experience and professional certification.` };
    return { state: "running", step, msg: RESEARCH[step] };
  }
  function answer(q, r) {
    q = q.toLowerCase();
    const s1 = { id: "S1", citation: R.course_details[r.course_code]?.blocks?.[r.details_block || 0]?.citation || "Handbook" }, s2 = { id: "S2", citation: "Your saved search" };
    if (/weather|movie|cricket|song|joke/.test(q)) return { text: "I can only help with this course and the university selection process. Try asking about entry requirements, your chances, or careers.", out: true, sources: [] };
    if (/research|career|job|salary|future/.test(q)) {
      if (!state.jobs[r.course_name]) { state.jobs[r.course_name] = Date.now(); state.usage.research.used = Math.min(state.usage.research.limit, state.usage.research.used + 1); }
      return { text: `I've started web research on careers for ${r.course_name} at ${r.university}. It reads job boards, student discussions and the university's own pages, so it takes a little while. Keep asking questions while it runs.`, sources: [s1] };
    }
    if (/chance|cut|z-?score|get in/.test(q)) {
      const m = r.expected_margin, ahead = m != null && m >= 0;
      return { text: r.predicted_cutoff ? `This year's cut-off for ${P.admission_district} is estimated at ${r.predicted_cutoff.toFixed(4)} (± ${r.uncertainty?.toFixed(4)}). Your Z-score of ${P.z_score} is ${Math.abs(m).toFixed(4)} ${ahead ? "above" : "below"} that estimate [S2]. In past years your score would have cleared the cut-off in ${r.years_met} of ${r.years_compared} years.\n\n${ahead ? "That puts you in a comfortable position, but cut-offs move every year, so keep a few safer choices too." : "That is ambitious. It is worth listing, but place safer options after it."}` : "There is no cut-off history for this course in your district, so I can't estimate your chances from past years [S2].", sources: [s2] };
    }
    if (/aptitude|test|exam/.test(q)) return { text: r.aptitude_test ? `Yes: ${r.course_name} at ${r.university} needs an aptitude test before selection [S1]. The university runs it; watch for their notice after results.` : `No aptitude test is listed for ${r.course_name} at ${r.university} [S1].`, sources: [s1] };
    return { text: `${r.course_name} at ${r.university} is taught at ${r.site || "the main campus"}${r.proposed_intake ? `, with ${r.proposed_intake} places this year` : ""} [S1]. By car it is about ${Math.round(r.car_min)} minutes from your home in ${R.origin?.ds_division || P.home} (${Math.round(r.bus_min_est)} by bus) [S2].`, sources: [s1, s2] };
  }
  views.course = (uni) => {
    const r = findRow(uni); if (!r) { location.hash = "#/results"; return; }
    const block = R.course_details?.[r.course_code]?.blocks?.[r.details_block || 0], a = area(r.course_name), u = state.usage.chat;
    const dots = r.years_compared ? `${"●".repeat(r.years_met || 0)}<span style="opacity:.35">${"○".repeat((r.years_compared || 0) - (r.years_met || 0))}</span>` : "—";
    app.innerHTML = shell("results", `
      <button class="backlink" id="back">← back</button>
      <section class="d-hero">
        <div class="pc mus d-title">
          <div class="tags">${bandChip(r.band)}<span class="chip">${esc(r.uni_code)}</span>${r.aptitude_test ? `<span class="chip hi">aptitude test</span>` : ""}${r.same_district ? `<span class="chip">your district</span>` : ""}<span class="chip">${a}</span></div>
          <h1 class="disp md">${esc(r.course_name)}</h1>
          <div class="lbl">${esc(r.university)}${r.site ? ` · ${esc(r.site)}` : ""}</div>
          <div class="facts"><div><span class="lbl">by car</span><b class="num">${fmtMin(r.car_min)}</b></div><div><span class="lbl">by bus</span><b class="num">${fmtMin(r.bus_min_est)}</b></div>
            <div><span class="lbl">places</span><b class="num">${r.proposed_intake ?? "—"}</b></div><div><span class="lbl">years met · ${r.years_met ?? "—"}/${r.years_compared ?? "—"}</span><b class="num" style="font:15px var(--mono);letter-spacing:1px">${dots}</b></div></div>
        </div>
        <figure class="pc night certainty" style="margin:0"><canvas id="dfig" role="img" aria-label="A student in ${a}, drawn in stretched lines. The colour split shows how sure the estimate is: sharper is surer."></canvas>
          <span class="o tl">cy/01 — your chance</span><span class="o tr">${r.uncertainty != null ? `± ${r.uncertainty.toFixed(3)}<br />uncertainty` : "no history"}</span>
          <span class="o bl"><span class="disp" style="--sp:${(1 + (1 - sureOf(r)) * 6).toFixed(1)}px">${BANDS[r.band][0].toLowerCase()}.</span><span class="cap">the sharper the picture, the surer the estimate</span></span></figure>
      </section>
      <div class="d-grid">
        <div class="gap">
          <section class="pc night chart"><div class="panel-h"><span class="disp xs">Your Z-score and the cut-off.</span><span class="lbl">${esc(P.admission_district)} · ${esc((r.forecast_year || "").replace("_", "/"))}</span></div>
            <pre class="ascii" id="chart"></pre>${r.reason ? `<p class="why">${esc(r.reason)}</p>` : ""}</section>
          ${block ? `<section class="pc mus"><div class="panel-h"><span class="disp xs">From the handbook.</span><span class="chip">${esc(block.citation)}</span></div>
            ${block.degree_programmes?.length ? `<div class="tags" style="padding:16px 24px 0">${block.degree_programmes.map((d) => `<span class="chip">${esc(d)}</span>`).join("")}</div>` : ""}
            <div class="md">${md(block.text)}</div></section>` : ""}
        </div>
        <aside class="pc night chatbox">
          <div class="chat-h"><div style="min-width:0;flex:1"><span class="disp xs">Ask about it.</span><div class="hint" style="margin-top:6px">Answers cite the handbook and your results</div></div>
            <button class="btn sm" id="clear" aria-label="Clear this chat">clear</button></div>
          <div class="chat-body" id="body"></div>
          <div id="research"></div>
          <div class="suggest" id="suggest">${["What are my chances?", "Is there an aptitude test?", "How far is it from home?", "Research careers for this course"].map((q) => `<button type="button" class="tagbtn">${q}</button>`).join("")}</div>
          <form class="composer" id="composer"><textarea id="msg" maxlength="1000" placeholder="ask about this course…" aria-label="Your question"></textarea><button class="btn fill" aria-label="Send">↵</button></form>
          <div class="cmeta"><span class="hint">[S1] handbook · [S2] your results</span><span class="hint num" id="cu">${u.used} / ${u.limit} today</span></div>
        </aside>
      </div>`);
    afterRender();
    $("#back").addEventListener("click", () => history.length > 1 ? history.back() : (location.hash = "#/results"));
    stretch($("#dfig"), FIG[a], { sure: sureOf(r), box: [0.04, 0.05, 0.92, 0.6] });
    const chart = $("#chart");
    CY.over(1300, (p) => (chart.innerHTML = chartText(r, P.z_score, p)), () => chart.isConnected);

    const body = $("#body"), scroll = () => (body.scrollTop = body.scrollHeight);
    const greet = `<div class="msg ai"><span class="who">campusyamu</span><span class="t">Ask me anything about <b>${esc(r.course_name)}</b> at ${esc(r.university)}: entry rules, your chances, the journey, or careers.</span></div>`;
    const log = state.chats[uni] || [];
    body.innerHTML = greet + log.map((m) => (m.role === "user" ? `<div class="msg me">${esc(m.content)}</div>` : `<div class="msg ai"><span class="who">campusyamu</span><span class="t">${fmtAnswer(m.content)}</span>${srcHtml(m.sources)}</div>`)).join("");
    if (log.length) $("#suggest").hidden = true;
    scroll();

    const showResearch = () => {
      const slot = $("#research"); if (!slot) return false;
      const job = careerFor(r.course_name);
      if (!job) { slot.innerHTML = ""; return false; }
      if (job.state === "running") {
        slot.innerHTML = `<div class="research"><span><span class="c-mu">${CY.spin()}</span> <b>Researching careers</b> <span class="c-dm">${job.step + 1} / ${RESEARCH.length}</span></span><span class="c-lv" style="letter-spacing:-0.5px">${bar((job.step + 1) / RESEARCH.length, 30, "█", "·")}</span><span class="c-dm">${esc(job.msg)}…</span></div>`;
        return true;
      }
      slot.innerHTML = `<div class="research"><span><span class="c-ok">✓</span> <b>Career outlook ready</b> <span class="chip ok" style="margin-left:6px">${esc(job.label)}</span></span><span class="c-dm">${esc(job.summary)}</span></div>`;
      return false;
    };
    (async () => { while (showResearch() && (await CY.wait(400, () => !!$("#research")))); })();

    const ta = $("#msg");
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } });
    let busy = false;
    const ask = async (q) => {
      if (busy || !q.trim()) return;
      if (state.usage.chat.used >= state.usage.chat.limit) { CY.toast("You've used today's chat questions. Come back tomorrow."); return; }
      busy = true; ta.value = ""; $("#suggest").hidden = true;
      body.insertAdjacentHTML("beforeend", `<div class="msg me">${esc(q)}</div><div class="msg ai" id="typing"><span class="who">campusyamu</span><span class="t"></span></div>`);
      scroll();
      const tEl = $("#typing .t"), alive = () => tEl.isConnected;
      await CY.over(1100 + Math.random() * 600, () => (tEl.innerHTML = `<span class="c-mu">${CY.spin()}</span> <span class="c-dm">reading the handbook…</span>`), alive);
      const res = answer(q, r), msgEl = $("#typing"); msgEl.removeAttribute("id"); if (res.out) msgEl.classList.add("refused");
      await CY.over(res.text.length * 6, (p) => { const n = Math.round(res.text.length * p); tEl.innerHTML = fmtAnswer(res.text.slice(0, n)) + (p < 1 ? '<span class="c-mu">▌</span>' : ""); scroll(); }, alive);
      msgEl.insertAdjacentHTML("beforeend", srcHtml(res.sources)); scroll();
      state.usage.chat.used++;
      if (!res.out) { (state.chats[uni] = state.chats[uni] || []).push({ role: "user", content: q }, { role: "assistant", content: res.text, sources: res.sources }); }
      save(); $("#cu").textContent = `${state.usage.chat.used} / ${state.usage.chat.limit} today`;
      if (showResearch()) (async () => { while (showResearch() && (await CY.wait(400, () => !!$("#research")))); })();
      busy = false;
    };
    $("#composer").addEventListener("submit", (e) => { e.preventDefault(); ask(ta.value); });
    $$("#suggest button").forEach((b) => b.addEventListener("click", () => ask(b.textContent)));
    $("#clear").addEventListener("click", () => { delete state.chats[uni]; save(); body.innerHTML = greet; $("#suggest").hidden = false; CY.toast("Chat cleared."); });
  };

  // ---------- account ----------
  function sphereScene(cv) {       // a lit sphere, to preview the drawing style
    const s = { fps: 24 }; let ctx, W, H, g;
    s.resize = () => { ({ ctx, W, H } = CY.fit(cv)); g = CY.grid(ctx, W, H, 10, 1.1); };
    s.draw = (t) => {
      ctx.clearRect(0, 0, W, H);
      const T = t / 1000, lx = Math.cos(T * 0.8) * 0.7, ly = 0.55, lz = Math.sin(T * 0.8) * 0.7 - 0.4, R0 = Math.min(g.cols * g.cw, g.rows * g.lh) * 0.4;
      const B = { k: [], l: [], b: [], m: [] };
      for (let j = 0; j < g.rows; j++) for (let i = 0; i < g.cols; i++) {
        const x = (g.ox + i * g.cw + g.cw / 2 - W / 2) / R0, y = -(g.oy + j * g.lh + g.lh / 2 - H / 2) / R0, d2 = x * x + y * y;
        if (d2 > 1) continue;
        const zz = -Math.sqrt(1 - d2), diff = Math.max(0, x * lx + y * ly + zz * lz) / Math.hypot(lx, ly, lz);
        const v = clamp(0.08 + 0.85 * diff, 0, 1), ch = CY.glyph(v, i, j);
        if (ch === " " || ch === "⠀") continue;
        const band = Math.abs(y - Math.sin(T + x * 3) * 0.08) < 0.06;
        (band ? B.m : v > 0.7 ? B.k : v > 0.38 ? B.l : B.b).push(i, j, ch);
      }
      CY.flush(ctx, g, B, CY.light() ? { k: C.navy, l: C.blue, b: "#8C78D8", m: C.musT } : { k: C.ink, l: C.lav, b: C.blue2, m: C.mus });
    };
    return CY.scene(cv, s);
  }
  views.me = () => {
    const u = state.usage, list = Object.entries(state.chats).filter(([, m]) => m.length);
    const meter = (cls, label, x) => `<div class="pc ${cls} meter"><span class="o tl">${label}</span><span class="o tr">today</span>
      <div class="o bl"><span class="disp num">${x.used}<span class="dimw">/${x.limit}</span></span><pre class="ascii">${bar(x.used / x.limit, 28, "█", "·")}</pre></div></div>`;
    app.innerHTML = shell("me", `
      <section class="pc night me-hero"><canvas id="mefig" role="img" aria-label="A student sitting, drawn in stretched lines"></canvas>
        <span class="o tl">cy/04 — account</span><span class="o tr">offline mockup<br />nothing leaves this tab</span>
        <div class="o bl"><span class="disp">you.</span><span class="cap">student@example.com</span></div>
        <div class="o br"><button class="btn" id="signout">sign out</button></div></section>
      <section class="sec"><div class="sec-h"><h2 class="disp sm split">today.</h2><span class="lbl">resets at midnight, colombo time</span></div>
        <div class="meters">${meter("mus", "chat questions", u.chat)}${meter("night", "AI reading your interests", u.llm)}${meter("mus", "career research", u.research)}</div></section>
      <section class="sec"><div class="sec-h"><h2 class="disp sm split">how it's drawn.</h2></div>
        <div class="style-grid"><div class="pc night preview"><canvas id="sphere" aria-hidden="true"></canvas><span class="o tl">preview</span><span class="o bl">${CY.mode}</span></div>
          <div class="pc mus style-opts">
            <div class="field"><span class="flabel">characters</span><div class="seg" id="styles" style="margin-top:6px">${CY.STYLES.map((m) => `<button type="button" data-m="${m}" aria-pressed="${CY.mode === m}">${m}</button>`).join("")}</div>
              <span class="hint">Used for the drawings that respond to light, like this sphere.</span></div>
            <div class="field"><span class="flabel">theme</span><div class="seg" id="theme" style="margin-top:6px"><button type="button" data-t="dark" aria-pressed="${!CY.light()}">dark</button><button type="button" data-t="light" aria-pressed="${CY.light()}">light</button></div>
              <span class="hint">Light prints the posters on paper. The button in the top bar switches it too.</span></div>
            <div class="field"><span class="flabel">motion</span><div class="seg" id="motion" style="margin-top:6px"><button type="button" data-v="full" aria-pressed="${!reduce}">full</button><button type="button" data-v="calm" aria-pressed="${reduce}">calm</button></div>
              <span class="hint">Calm holds every drawing still. It also follows your device's reduce-motion setting.</span></div>
            <div class="field"><span class="flabel">language</span><div class="seg" style="margin-top:6px"><button type="button" aria-pressed="false" data-lang>සිංහල</button><button type="button" aria-pressed="false" data-lang>தமிழ்</button><button type="button" aria-pressed="true">English</button></div></div></div></div></section>
      <section class="sec"><div class="sec-h"><h2 class="disp sm split">your chats.</h2></div>
        ${list.length ? `<div class="chatlist">${list.map(([uni, msgs], i) => { const r = findRow(uni); return `<a class="pc ${i === 0 ? "mus" : "night"} chatitem" href="#/course/${esc(uni)}"><span class="i ${i === 0 ? "" : "split"}">${pad2(i + 1)}</span>
          <div style="min-width:0"><div class="ttl">${esc(r?.course_name || uni)}</div><div class="last">${esc(r?.university || "")} · ${esc(msgs.at(-1)?.content.slice(0, 110) || "")}</div></div>
          <span class="chip">${msgs.length} messages</span></a>`; }).join("")}</div>`
        : `<div class="pc mus empty-chats"><div class="lensbox"><canvas class="cv" id="emptyLens" aria-hidden="true"></canvas></div><div class="body"><span class="disp sm">no chats yet.</span><p style="margin:0">Open a course and ask a question. Your chats are saved here.</p><a class="btn fill" href="#/results" style="justify-self:start">browse courses →</a></div></div>`}</section>`);
    afterRender();
    stretch($("#mefig"), FIG.buddy, { sure: 0.75, box: [0.52, 0.05, 0.44, 0.8] });
    sphereScene($("#sphere"));
    if ($("#emptyLens")) lens($("#emptyLens"), FIG.empty, { pad: 0.9, anchor: 0.5, R: 0.3 });
    $$("#styles button").forEach((b) => b.addEventListener("click", () => { CY.setMode(b.dataset.m); $$("#styles button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); $(".preview .bl").textContent = b.dataset.m; }));
    $$("#motion button").forEach((b) => b.addEventListener("click", () => { localStorage.setItem("cy.a.motion", b.dataset.v); location.reload(); }));
    $$("#theme button").forEach((b) => b.addEventListener("click", () => { CY.setTheme(b.dataset.t); $$("#theme button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); }));
    $$("[data-lang]").forEach((b) => b.addEventListener("click", () => CY.toast("This mockup is in English only. The real app has Sinhala and Tamil too.")));
    $("#signout").addEventListener("click", () => { state.signed = false; save(); location.hash = "#/signin"; });
  };

  // ================= router =================
  function route() {
    const [, name = "", arg] = location.hash.split("/");
    if (!state.signed && name !== "signin") { location.hash = "#/signin"; return; }
    if (state.signed && (name === "signin" || name === "")) { location.hash = state.hasReport ? "#/results" : "#/form"; return; }
    if (["results", "rankings", "course"].includes(name) && !state.hasReport) { location.hash = "#/form"; return; }
    scrollTo({ top: 0 });
    (views[name] || views.results)(arg && decodeURIComponent(arg));
  }
  addEventListener("hashchange", route);
  route();
})();
