// CampusYamu ASCII app: the shared drawing engine.
// Classic script (not a module) so the app also runs when opened straight from disk.
// Everything hangs off window.CY.
(() => {
  "use strict";
  const CY = (window.CY = window.CY || {});

  // ---------- small helpers ----------
  const $ = (CY.$ = (s, el = document) => el.querySelector(s));
  CY.$$ = (s, el = document) => [...el.querySelectorAll(s)];
  const clamp = (CY.clamp = (x, a, b) => Math.max(a, Math.min(b, x)));
  const lerp = (CY.lerp = (a, b, t) => a + (b - a) * t);
  CY.ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  CY.smooth = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
  CY.mod = (a, n) => ((a % n) + n) % n;
  CY.NOISE = "!<>-_\\/[]{}=+*^?#%&$01";
  CY.NOISE_HTML = "!-_\\/[]{}=+*^?#%$01";          // no < > & : safe inside innerHTML
  const rnd = (CY.rnd = (s) => s[(Math.random() * s.length) | 0]);
  CY.esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  CY.pad = (s, n) => { s = String(s); return s.length > n ? s.slice(0, n - 1) + "…" : s.padEnd(n); };
  CY.pad2 = (n) => String(n).padStart(2, "0");
  CY.bar = (p, w, on = "█", off = "░") => { const f = clamp(p, 0, 1) * w, full = Math.floor(f), half = f - full > 0.5 ? "▌" : ""; return on.repeat(full) + half + off.repeat(Math.max(0, w - full - (half ? 1 : 0))); };
  CY.SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏";
  CY.spin = () => CY.SPIN[Math.floor(performance.now() / 80) % 10];
  const reduce = (CY.reduce = matchMedia("(prefers-reduced-motion: reduce)").matches || localStorage.getItem("cy.a.motion") === "calm");
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  CY.MONO = css("--mono"); CY.SANS = css("--sans");
  CY.C = { bg: "#0B0E2B", navy: "#14185C", blue: "#4F6FE8", blue2: "#7891FF", lav: "#C9B8F5", mus: "#F2B84B", ink: "#F1EDFF", fig: "#EADFFD", ok: "#8FE3B0", bad: "#FF8F9E", dim: "#7E7AB8", faint: "#3A3F86", night: "#07091F", cream: "#FFF4DA", paper: "#FFFDF8", musT: "#A8740C" };
  // ---------- light / dark: the choice is kept; the page sets data-theme before it paints (see each page's <head>) ----------
  CY.light = () => document.documentElement.dataset.theme === "light";
  CY.setTheme = (t) => {
    document.documentElement.dataset.theme = t; try { localStorage.setItem("cy.theme", t); } catch {}
    const m = document.querySelector('meta[name="theme-color"]'); if (m) m.content = t === "light" ? "#F3EEE3" : "#0B0D2A";
    document.querySelectorAll(".themebtn").forEach((b) => { b.textContent = t === "light" ? "☾" : "☀"; b.setAttribute("aria-label", t === "light" ? "Switch to dark mode" : "Switch to light mode"); });
    CY.scenes?.forEach((s) => s.paint());
  };
  CY.themeBtn = () => `<button type="button" class="themebtn" aria-label="${CY.light() ? "Switch to dark mode" : "Switch to light mode"}">${CY.light() ? "☾" : "☀"}</button>`;
  document.addEventListener("click", (e) => { if (e.target.closest?.(".themebtn")) CY.setTheme(CY.light() ? "dark" : "light"); });

  // ---------- character styles ----------
  const RAMPS = { glyph: " .,-~:;=!*#$@", block: " ░░▒▒▓▓██", braille: "⠀⠁⠂⠢⠣⠫⠻⠿⡿⣿" };
  const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5].map((v) => (v + 0.5) / 16);
  CY.STYLES = ["glyph", "block", "braille", "dither", "led", "type"];
  CY.mode = localStorage.getItem("cy.ascii.mode");
  if (!CY.STYLES.includes(CY.mode)) CY.mode = "glyph";
  CY.glyph = (i, x, y) => {
    const m = CY.mode;
    if (m === "dither") return i > BAYER[(x & 3) + (y & 3) * 4] ? "█" : " ";
    if (m === "led") return i > 0.62 ? "●" : i > 0.3 ? "•" : i > 0.08 ? "·" : " ";
    if (m === "type") { if (i < 0.08) return " "; if (i < 0.22) return "."; const w = "YAMU→CAMPUS "; return w[(x + y * 3) % w.length]; }
    const r = RAMPS[m];
    return r[clamp(Math.round(i * (r.length - 1)), 0, r.length - 1)];
  };
  CY.setMode = (m) => { CY.mode = m; localStorage.setItem("cy.ascii.mode", m); CY.scenes.forEach((s) => s.paint()); };

  // ---------- scenes: one clock; a scene draws only while its element is on screen and in the page ----------
  CY.scenes = [];
  const io = new IntersectionObserver((es) => es.forEach((e) => { const s = e.target.__scene; if (!s) return; s.vis = e.isIntersecting; if (s.vis) s.paint(); }), { rootMargin: "120px" });
  CY.scene = (el, s) => {
    Object.assign(s, { el, vis: false, ready: false, last: 0, fps: s.fps || 30 });
    s.paint = () => { if (s.ready && el.isConnected) s.draw(reduce ? 0 : performance.now()); };
    el.__scene = s; CY.scenes.push(s); io.observe(el);
    s.ro = new ResizeObserver(() => { if (!el.isConnected) return; s.resize(); s.ready = true; s.paint(); });
    s.ro.observe(el);
    return s;
  };
  function loop(now) {
    if (CY.scenes.some((s) => !s.el.isConnected)) {
      CY.scenes = CY.scenes.filter((s) => { if (s.el.isConnected) return true; io.unobserve(s.el); s.ro.disconnect(); s.dispose?.(); return false; });
    }
    if (!document.hidden) for (const s of CY.scenes) if (s.vis && s.ready && now - s.last >= 1000 / s.fps - 3) { s.last = now; s.draw(now); }
    requestAnimationFrame(loop);
  }
  if (!reduce) requestAnimationFrame(loop);

  CY.fit = (cv) => {
    const r = cv.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    cv.width = Math.max(1, Math.round(r.width * dpr)); cv.height = Math.max(1, Math.round(r.height * dpr));
    const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, W: r.width, H: r.height };
  };
  CY.grid = (ctx, W, H, fs, k = 1.12) => {
    ctx.font = `${fs}px ${CY.MONO}`;
    const cw = ctx.measureText("M").width, lh = Math.round(fs * k);
    const cols = Math.max(1, Math.floor(W / cw)), rows = Math.max(1, Math.floor(H / lh));
    return { fs, cw, lh, cols, rows, ox: (W - cols * cw) / 2, oy: (H - rows * lh) / 2 };
  };
  CY.flush = (ctx, g, B, colors, alpha = {}) => {        // B: {bucket: [i, j, ch, …]}
    ctx.font = `${g.fs}px ${CY.MONO}`; ctx.textBaseline = "top";
    for (const k in B) {
      const a = B[k]; if (!a.length) continue;
      ctx.fillStyle = colors[k]; ctx.globalAlpha = alpha[k] ?? 1;
      for (let n = 0; n < a.length; n += 3) ctx.fillText(a[n + 2], g.ox + a[n] * g.cw, g.oy + a[n + 1] * g.lh);
    }
    ctx.globalAlpha = 1;
  };
  CY.pointer = (el, s) => {
    s.ptr = null;
    el.addEventListener("pointermove", (e) => { const r = el.getBoundingClientRect(); s.ptr = [e.clientX - r.left, e.clientY - r.top]; if (reduce) s.paint(); });
    el.addEventListener("pointerleave", () => { s.ptr = null; if (reduce) s.paint(); });
  };

  // ---------- images → characters ----------
  const imgCache = new Map();
  CY.img = (src) => {
    if (!imgCache.has(src)) imgCache.set(src, new Promise((r) => { const im = new Image(); im.onload = () => r(im); im.onerror = () => r(null); im.src = src; }));
    return imgCache.get(src);
  };
  // darkness × alpha per cell, a rough colour class (1 blue/purple, 2 mustard, 3 white), and where it sits in px.
  // A flat background (the lilac figure panels) is taken from the corner pixel and keyed out.
  CY.sample = (im, g, W, H, pad = 0.9, anchor = 0.5) => {
    const s = Math.min(W * pad / im.width, H * pad / im.height), dw = im.width * s, dh = im.height * s, dx = (W - dw) / 2, dy = (H - dh) * anchor;
    const oc = document.createElement("canvas"); oc.width = g.cols; oc.height = g.rows;
    const o = oc.getContext("2d", { willReadFrequently: true });
    o.drawImage(im, (dx - g.ox) / g.cw, (dy - g.oy) / g.lh, dw / g.cw, dh / g.lh);
    const d = o.getImageData(0, 0, g.cols, g.rows).data, n = g.cols * g.rows;
    // background key from the source image's corner
    const kc = document.createElement("canvas"); kc.width = kc.height = 1; const k = kc.getContext("2d", { willReadFrequently: true });
    k.drawImage(im, 0, 0, 1, 1, 0, 0, 1, 1); const kp = k.getImageData(0, 0, 1, 1).data; const keyed = kp[3] > 200;
    const v = new Float32Array(n), hue = new Uint8Array(n);
    for (let i = 0; i < n; i++) {
      const R = d[i * 4], G = d[i * 4 + 1], B = d[i * 4 + 2]; let A = d[i * 4 + 3] / 255;
      if (keyed && Math.abs(R - kp[0]) + Math.abs(G - kp[1]) + Math.abs(B - kp[2]) < 40) A = 0;
      const L = (0.299 * R + 0.587 * G + 0.114 * B) / 255;
      v[i] = A * (0.22 + 0.78 * (1 - L));
      hue[i] = A < 0.2 ? 0 : (B > R + 25 && B > G + 15) ? 1 : (R > 170 && G > 120 && B < 120) ? 2 : (L > 0.82) ? 3 : 0;
    }
    return { v, hue, rect: [dx, dy, dw, dh] };
  };
  // a figure as coloured characters on a canvas, with a light shimmer
  CY.figure = (cv, src, opts = {}) => {
    const s = { fps: opts.fps || 8 };
    let ctx, W, H, g, im = null, smp = null;
    const ramp = " .:-=+*#%@";
    s.resize = () => { ({ ctx, W, H } = CY.fit(cv)); g = CY.grid(ctx, W, H, opts.fs || 6, 1.05); if (im) smp = CY.sample(im, g, W, H, opts.pad ?? 0.94, opts.anchor ?? 0.5); };
    CY.img(src).then((x) => { im = x; if (s.ready) { s.resize(); s.paint(); } });
    const cols = opts.colors || { n: CY.C.lav, b: CY.C.blue2, m: CY.C.mus, w: CY.C.ink };
    s.draw = () => {
      ctx.clearRect(0, 0, W, H); if (!smp) return;
      const B = { n: [], b: [], m: [], w: [] };
      for (let j = 0; j < g.rows; j++) for (let i = 0; i < g.cols; i++) {
        const k = j * g.cols + i, v = smp.v[k]; if (v < 0.05) continue;
        let ch = ramp[clamp(Math.round(v * 9), 1, 9)]; if (!reduce && Math.random() < 0.02) ch = rnd("01");
        const h = smp.hue[k]; (h === 1 ? B.b : h === 2 ? B.m : h === 3 ? B.w : B.n).push(i, j, ch);
      }
      CY.flush(ctx, g, B, cols);
    };
    return CY.scene(cv, s);
  };

  // ---------- text that settles out of noise (keeps inner markup) ----------
  CY.decode = (el, ms = 700) => {
    const nodes = []; const walk = (n) => n.childNodes.forEach((c) => (c.nodeType === 3 ? nodes.push(c) : walk(c)));
    walk(el);
    nodes.forEach((n) => { if (n.__t == null) n.__t = n.textContent; });
    if (reduce) { nodes.forEach((n) => (n.textContent = n.__t)); return; }
    const s = performance.now();
    const step = (now) => {
      const p = clamp((now - s) / ms, 0, 1);
      for (const n of nodes) { const t = n.__t; n.textContent = p >= 1 ? t : [...t].map((c, i) => (c === " " || i / t.length < p * 1.15 - 0.15 * Math.random() ? c : rnd(CY.NOISE))).join(""); }
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  CY.countUp = (root) => CY.$$("[data-count]", root).forEach((el) => {
    const n = +el.dataset.count;
    if (reduce) { el.textContent = n; return; }
    const s = performance.now() + 150;
    const step = (now) => { const p = clamp((now - s) / 1100, 0, 1); el.textContent = p > 0 && p < 1 && Math.random() < 0.3 ? rnd("0123456789") : Math.round(n * CY.ease(p)); if (p < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  });

  // p goes 0→1 by the clock (frame-rate independent); stops early when alive() turns false
  CY.frame = () => new Promise((r) => requestAnimationFrame(r));
  CY.over = async (ms, draw, alive = () => true) => {
    const s0 = performance.now();
    for (;;) { if (!alive()) return false; const p = reduce ? 1 : clamp((performance.now() - s0) / ms, 0, 1); draw(p); if (p >= 1) return true; await CY.frame(); }
  };
  CY.wait = (ms, alive) => CY.over(ms, () => {}, alive);

  // ---------- block numerals: digits in a 3×5 pixel font, each pixel w×h characters ----------
  const FONT = { 0: ["111", "101", "101", "101", "111"], 1: ["010", "110", "010", "010", "111"], 2: ["111", "001", "111", "100", "111"], 3: ["111", "001", "111", "001", "111"],
    4: ["101", "101", "111", "001", "001"], 5: ["111", "100", "111", "001", "111"], 6: ["111", "100", "111", "101", "111"], 7: ["111", "001", "010", "010", "010"],
    8: ["111", "101", "111", "101", "111"], 9: ["111", "101", "111", "001", "111"], "/": ["001", "001", "010", "100", "100"], " ": ["000", "000", "000", "000", "000"] };
  CY.blockNum = (str, p = 2, w = 3, h = 1, on = "█", gap = 1) => {
    const lines = [];
    for (let r = 0; r < 5; r++) for (let sub = 0; sub < h; sub++) {
      lines.push([...String(str)].map((dg, di) => (FONT[dg] || FONT[" "])[r].split("").map((bit, c) => {
        if (bit !== "1") return " ".repeat(w);
        const seed = ((r * 7 + c * 3 + di * 11 + sub * 5) % 10) / 10;
        return seed < p ? on.repeat(w) : seed < p + 0.25 ? rnd(CY.NOISE_HTML).repeat(w) : " ".repeat(w);
      }).join("")).join(" ".repeat(gap)));
    }
    return lines.join("\n");
  };

  // ---------- the two poster languages (used by the poster-edition app and home page) ----------
  // night · stretched halftone: a drawing in vertical lines, split into blue, mustard and lavender.
  // The split and the wobble grow as `sure` (0..1, or a function) falls, so a sharp picture means a sure estimate.
  CY.stretch = (cv, src, o = {}) => {
    const s = { fps: o.fps || 30 }, box = o.box || [0.04, 0.05, 0.92, 0.62];
    let ctx, W, H, img = null, data = null, cols = 0, rows = 0, colW = 0, rowH = 0;
    CY.pointer(cv, s);
    s.resize = () => {
      ({ ctx, W, H } = CY.fit(cv));
      if (!img || W < 2 || H < 2) { data = null; return; }   // hidden (display: none): nothing to sample yet
      cols = Math.max(36, Math.round(W / (o.colPx || 6))); colW = W / cols; rowH = Math.max(2, colW * 0.62); rows = Math.ceil(H / rowH);
      const ax = W * box[0], ay = H * box[1], aw = W * box[2], ah = H * box[3];
      const sc = Math.min(aw / img.width, ah / img.height), dw = img.width * sc, dh = img.height * sc, dx = ax + (aw - dw) / 2, dy = ay + (ah - dh) / 2;
      const oc = document.createElement("canvas"); oc.width = cols; oc.height = rows;
      const ox = oc.getContext("2d", { willReadFrequently: true }); ox.drawImage(img, dx / colW, dy / rowH, dw / colW, dh / rowH);
      const kc = document.createElement("canvas"); kc.width = kc.height = 1; const k = kc.getContext("2d", { willReadFrequently: true });
      k.drawImage(img, 0, 0, 1, 1, 0, 0, 1, 1); const kp = k.getImageData(0, 0, 1, 1).data, keyed = kp[3] > 200;
      const d = ox.getImageData(0, 0, cols, rows).data; data = new Float32Array(cols * rows);
      for (let i = 0; i < cols * rows; i++) {
        const r = d[i * 4], g = d[i * 4 + 1], b = d[i * 4 + 2]; let a = d[i * 4 + 3] / 255;
        if (keyed && Math.abs(r - kp[0]) + Math.abs(g - kp[1]) + Math.abs(b - kp[2]) < 40) a = 0;
        data[i] = a * Math.pow(0.12 + 0.88 * (1 - (0.299 * r + 0.587 * g + 0.114 * b) / 255), 1.35);
      }
    };
    s.setSrc = (u) => CY.img(u).then((im) => { img = im; if (s.ready) { s.resize(); s.paint(); } });
    s.setSrc(src);
    s.draw = (t) => {
      ctx.globalCompositeOperation = "source-over";
      const lt = CY.light();   // light: printed on paper (multiply, navy core); dark: light added together (lighter, white core)
      if (o.bg === false) ctx.clearRect(0, 0, W, H); else { ctx.fillStyle = o.bg || (lt ? CY.C.paper : CY.C.night); ctx.fillRect(0, 0, W, H); }   // bg: false draws straight on the page
      if (!data) return;
      const T = t / 1000, px = s.ptr ? s.ptr[0] / W : -9, unsure = 1 - (typeof o.sure === "function" ? o.sure() : o.sure ?? 0.6);
      ctx.globalCompositeOperation = lt ? "multiply" : "lighter";
      for (const [col, dir] of lt ? [[CY.C.blue, -1], [CY.C.mus, 1], [CY.C.navy, 0]] : [[CY.C.blue, -1], [CY.C.mus, 1], [CY.C.lav, 0]]) {
        ctx.fillStyle = col; ctx.globalAlpha = 0.8;
        for (let c = 0; c < cols; c++) {
          const near = Math.max(0, 1 - Math.abs(c / cols - px) * 3.2);
          const amp = 0.2 + unsure * (1 + 3 * Math.max(0, Math.sin(T * 0.8))) + near * 4;
          const shift = Math.round(amp * Math.sin(c * 0.3 + T * 1.8));
          const off = dir * (0.6 + unsure * (3 + 4 * (0.5 + 0.5 * Math.sin(T * 1.3 + c * 0.05))) + near * 3);
          const xc = c * colW + colW / 2 + off;
          for (let r = 0; r < rows; r++) {
            const v = data[clamp(r + shift, 0, rows - 1) * cols + c]; if (v < 0.05) continue;
            const w = v * colW * 0.85; ctx.fillRect(xc - w / 2, r * rowH, w, rowH + 0.6);
          }
        }
      }
      ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
    };
    return CY.scene(cv, s);
  };

  // mustard · the lens: the drawing in navy characters; a lens follows the pointer (or drifts) and shows the original
  CY.lens = (cv, src, o = {}) => {
    const s = { fps: o.fps || 24 };
    let ctx, W, H, g, img = null, smp = null;
    const ramp = " .:-=+*#%@", z = o.z || 1.35, ph = o.phase || 0;
    CY.pointer(cv, s);
    s.resize = () => { ({ ctx, W, H } = CY.fit(cv)); g = CY.grid(ctx, W, H, o.fs || (W < 320 ? 6 : 7), 1.05); if (img) smp = CY.sample(img, g, W, H, o.pad ?? 0.84, o.anchor ?? 0.45); };
    s.setSrc = (u) => CY.img(u).then((im) => { img = im; if (s.ready) { s.resize(); s.paint(); } });
    s.setSrc(src);
    s.draw = (t) => {
      ctx.fillStyle = CY.C.mus; ctx.fillRect(0, 0, W, H);
      if (!smp) return;
      const T = t / 1000, Rl = Math.min(W, H) * (o.R || 0.2), [dx, dy, dw, dh] = smp.rect;
      const L0 = s.ptr || [dx + dw * (0.5 + 0.3 * Math.sin(T * 0.6 + ph)), dy + dh * (0.42 + 0.22 * Math.sin(T * 1.05 + 1 + ph))];
      const L = s.ptr ? L0 : [clamp(L0[0], Rl + 12, W - Rl - 12), clamp(L0[1], Rl + 12, H - Rl - 12)];   // the drifting lens stays inside the card
      const B = { n: [], b: [] };
      for (let j = 0; j < g.rows; j++) for (let i = 0; i < g.cols; i++) {
        const k = j * g.cols + i, v = smp.v[k]; if (v < 0.04) continue;
        if (Math.hypot(g.ox + i * g.cw + g.cw / 2 - L[0], g.oy + j * g.lh + g.lh / 2 - L[1]) < Rl + 2) continue;
        let ch = ramp[clamp(Math.round(v * 9), 1, 9)];
        if (!reduce && Math.random() < 0.012) ch = rnd(CY.NOISE);
        (smp.hue[k] === 1 ? B.b : B.n).push(i, j, ch);
      }
      CY.flush(ctx, g, B, { n: CY.C.navy, b: "#3442B8" });
      ctx.save(); ctx.beginPath(); ctx.arc(L[0], L[1], Rl, 0, Math.PI * 2); ctx.clip();
      ctx.fillStyle = CY.C.fig; ctx.fill();
      ctx.drawImage(img, L[0] - (L[0] - dx) * z, L[1] - (L[1] - dy) * z, dw * z, dh * z);
      ctx.restore();
      ctx.strokeStyle = CY.C.navy; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(L[0], L[1], Rl, 0, Math.PI * 2); ctx.stroke();
      ctx.beginPath(); for (let a = 0; a < 4; a++) { const an = (a * Math.PI) / 2; ctx.moveTo(L[0] + Math.cos(an) * (Rl + 3), L[1] + Math.sin(an) * (Rl + 3)); ctx.lineTo(L[0] + Math.cos(an) * (Rl + 10), L[1] + Math.sin(an) * (Rl + 10)); } ctx.stroke();
      if (Rl > 70) { ctx.font = `10px ${CY.MONO}`; ctx.fillStyle = CY.C.navy; ctx.textBaseline = "top"; ctx.fillText(`×${z.toFixed(2)}  ${String(Math.round(L[0])).padStart(3, "0")},${String(Math.round(L[1])).padStart(3, "0")}`, L[0] + Rl * 0.72, L[1] + Rl * 0.78); }
    };
    return CY.scene(cv, s);
  };

  // ---------- toast ----------
  CY.toast = (msg) => {
    let t = $("#toast"); if (!t) { t = document.createElement("div"); t.id = "toast"; t.setAttribute("role", "status"); document.body.append(t); }
    t.textContent = msg; t.classList.add("on"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("on"), 2600);
  };
})();
