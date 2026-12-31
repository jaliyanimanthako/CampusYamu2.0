/* Admin panel mockup. Everything is example data kept in memory: a reload starts again. */
const $ = (id) => document.getElementById(id), root = document.documentElement, M = $('main');
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const usd = (n) => '$' + n.toFixed(2);
const TICK = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>', MAN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4.5 21a7.5 7.5 0 0 1 15 0"/></svg>';
const face = (id, s) => `<svg width="${s}" height="${s}" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="32" fill="${AVATARS[id][1]}"/>${AVATARS[id][2]}</svg>`;
const st = (cls, t) => `<span class="st ${cls}">${t}</span>`;
const opt = (list, v) => list.map(([a, b]) => `<option value="${esc(a)}" ${String(a) === String(v) ? 'selected' : ''}>${esc(b)}</option>`).join('');
const table = (heads, rows) => `<div class="tw"><table><thead><tr>${heads.map((h) => `<th class="${h[1] || ''}">${h[0]}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
const tabs = (name, list, cur) => `<div class="tabs" role="group">${list.map(([id, t]) => `<button type="button" data-do="tab" data-v="${name}:${id}" aria-pressed="${id === cur}">${t}</button>`).join('')}</div>`;

const NAV = [
  ['handbook', 'Handbook', 'Book', '<path d="M4 5a2 2 0 0 1 2-2h14v15H6a2 2 0 0 0-2 2zM4 20a2 2 0 0 0 2 2h14v-4"/>'],
  ['users', 'Users', 'Users', '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M16 4.3a4 4 0 0 1 0 7.4M18.5 14.5A7 7 0 0 1 22 21"/>'],
  ['plans', 'Plans', 'Plans', '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M2 10h20"/>'],
  ['site', 'Site & notices', 'Site', '<rect x="2" y="7" width="20" height="10" rx="5"/><circle cx="17" cy="12" r="2"/>'],
  ['costs', 'Costs & activity', 'Costs', '<path d="M6 20v-5M12 20V4M18 20V10"/>'],
  ['deploy', 'Deploy', 'Deploy', '<path d="M12 16V4M6 10l6-6 6 6M4 20h16"/>']];

/* ---------- example data ---------- */
const FEAT = { chat: 'Course chat', recs: 'AI recommendations', research: 'Career research' };
const STAGES = ['First check', 'Convert', 'AI reader', 'Rules', 'AI rules', 'Your review', 'Build', 'Tests', 'Go live?', 'Swap', 'Course map', 'Done'];
const H = { year: '2025/26', stage: 5, run: false, spent: 3.4, at: 0, log: ['✓ First check passed', '✓ Handbook converted', '✓ AI reader finished', '✓ Rules read', '✓ AI rules written', '⏸ Waiting for your review'] };
const ITEMS = [
  { kind: 'AI rule', t: 'Engineering: subjects needed', a: ['The handbook says', 'At least “S” grades in Combined Mathematics, Physics and Chemistry at the G.C.E. (A/L) Examination.'], b: ['The rule the app will use', ['Combined Mathematics: S or better', 'Physics: S or better', 'Chemistry: S or better']], yes: ['Combined Maths, Physics, Chemistry'], no: ['Biology, Physics, Chemistry'], ok: 'Approve', bad: 'Reject' },
  { kind: 'AI rule', t: 'Management: subjects needed', a: ['The handbook says', 'At least “S” grades in three subjects, with one or more from Accounting, Business Studies and Economics.'], b: ['The rule the app will use', ['Any three subjects: S or better', 'At least one of Accounting, Business Studies, Economics']], yes: ['Accounting, Economics, ICT', 'Economics, Geography, Sinhala'], no: ['Physics, Chemistry, Biology'], ok: 'Approve', bad: 'Reject' },
  { kind: 'AI reader', t: 'Page 84: a number looks different', a: ['Our data', 'Proposed intake: 110'], b: ['The PDF, as the AI read it', ['Proposed intake: 116']], ok: 'Real problem, fixed', bad: 'Not a problem' },
  { kind: 'New course', t: 'Interest marks for a new course', a: ['Copied from', 'The most similar course already in PodiGuide.'], b: ['Marks out of 10', ['Technology: 9', 'Mathematics: 7', 'Business: 3']], ok: 'Confirm marks' }];
const EDITIONS = [{ y: '2024/25', d: '28 Nov 2026', w: 'Saved after a rule was corrected' }, { y: '2023/24', d: '14 Oct 2026', w: 'Saved before 2024/25 went live' }];
let live = '2024/25';
const faces = Object.keys(AVATARS);
const U = [['Today', 'Free'], ['Today', 'Plus'], ['Yesterday', 'Free'], ['Yesterday', 'Free'], ['28 Dec', 'Plus'], ['28 Dec', 'Free'], ['26 Dec', 'Free'], ['22 Dec', 'Free']].map(([last, plan], i) => ({ id: 'u' + (i + 1), name: 'Student ' + String(i + 1).padStart(2, '0'), mail: `student${i + 1}@example.com`, last, plan, face: faces[i % faces.length], role: 'student', off: i === 6 ? 'Example reason' : '', use: { chat: [4 - i % 4, 10], recs: [i % 3, 3], research: [i % 2, 2] }, ends: plan === 'Plus' ? (i === 1 ? '4 Jan 2027' : '20 Jan 2027') : '', extra: [], hist: [] }));
U.push({ ...U[0], id: 'a1', name: 'Admin', mail: 'admin@example.com', role: 'admin', plan: 'Free', extra: [], hist: [], use: { chat: [0, 10], recs: [0, 3], research: [0, 2] } });
const SHARED = [['u5', 3, 6, 18, '3 Dec', '28 Dec'], ['u2', 1, 4, 11, '12 Dec', '30 Dec'], ['u4', 1, 2, 5, '20 Dec', '29 Dec']];
const P = [{ id: 'free', n: 'Free', d: 'Everyone starts here.', price: 'Free', l: { chat: 10, recs: 3, research: 2 }, def: true, on: true }, { id: 'plus', n: 'Plus', d: 'An example of a paid plan.', price: 'Price not set', l: { chat: 50, recs: 15, research: 10 }, on: true }];
const S = { maint: false, msg: 'We’re updating PodiGuide. Back at 3 pm.', signups: true, si: true, ta: true, chat: true, recs: true, research: true };
let NOTES = [{ id: 1, en: 'Example: the new cut-offs are in PodiGuide.', si: '', ta: '', lv: 'Info', close: true }], noteId = 1;
const B = { day: 5, month: 60, pause: ['research'] };
const DAYS = Array.from({ length: 90 }, (_, i) => +(0.55 + 0.35 * Math.sin(i / 3.1) + 0.25 * Math.sin(i * 1.7) + i * 0.006).toFixed(2)).map((v) => Math.max(v, .12));
const LOG = [['30 Dec, 18:20', 'Plan given', 'Student 05', 'Example reason'], ['29 Dec, 10:05', 'Notice changed', 'Site', 'Example reason'], ['28 Dec, 23:00', 'Put live', 'Deploy', 'Nightly']];
const D = { state: 'new', ran: false, live: ['a1b2c3d', 'Example: clearer results page'], commits: [['Example: faster course search', '30 Dec, 16:40', 'd4e5f6a'], ['Example: new saved-list button', '30 Dec, 11:15', 'b7c8d9e'], ['Example: fix a spelling mistake', '29 Dec, 20:02', 'c1d2e3f']], hist: [['28 Dec, 23:00', 'ok', 'Live', 'a1b2c3d', 'Nightly'], ['27 Dec, 23:00', 'bad', 'Went back to the old one', '9f8e7d6', 'Nightly'], ['26 Dec, 15:30', 'ok', 'Live', '9f8e7d6', 'admin@example.com']] };
const V = { users: 'all', costs: 'spend', q: '', role: '', stat: '', plan: '', days: 30, log: '' };

/* ---------- small helpers ---------- */
let toastT; function toast(m) { let t = $('toast'); if (!t) { t = document.createElement('div'); t.id = 'toast'; t.className = 'toast'; t.setAttribute('role', 'status'); document.body.append(t); t.offsetWidth; } t.textContent = m; t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('on'), 2400); }
const note = (what, who, why) => LOG.unshift(['Just now', what, who, why]);
/* one dialog for every action; each asks for a reason, like the real panel */
function ask({ title, text, fields = [], ok = 'Confirm', reason = true }, done) {
  if (reason) fields = [...fields, { id: 'why', label: 'Reason (kept in the activity log)', min: 3, ph: 'At least 3 letters' }];
  const d = $('dlg');
  d.innerHTML = `<h2 id="dt">${esc(title)}</h2>${text ? `<p class="muted">${text}</p>` : ''}<form novalidate>${fields.map((f) => f.type === 'check' ? `<label class="chk field ${f.w || ''}"><input type="checkbox" name="${f.id}" ${f.v ? 'checked' : ''}>${esc(f.label)}</label>` : `<div class="field ${f.w || ''}"><label for="f-${f.id}">${esc(f.label)}</label>${f.type === 'select' ? `<select class="input" id="f-${f.id}" name="${f.id}">${opt(f.o, f.v)}</select>` : f.type === 'area' ? `<textarea class="input" id="f-${f.id}" name="${f.id}" maxlength="1000">${esc(f.v)}</textarea>` : `<input class="input" id="f-${f.id}" name="${f.id}" type="${f.type || 'text'}" ${f.type === 'number' ? 'min="0" step="any"' : ''} value="${esc(f.v)}" placeholder="${esc(f.ph)}" autocomplete="off">`}</div>`).join('')}<p class="er" role="alert" hidden></p><div class="ft"><button type="button" class="btn line small" data-x>Cancel</button><button class="btn small">${esc(ok)}</button></div></form>`;
  d.querySelector('[data-x]').onclick = () => d.close();
  d.querySelector('form').onsubmit = (e) => {
    e.preventDefault(); const F = e.target, v = {};
    for (const f of fields) { const el = F.elements[f.id]; v[f.id] = f.type === 'check' ? el.checked : el.value.trim();
      const bad = (f.min && v[f.id].length < f.min) || (f.type === 'number' && (!el.validity.valid || (f.need && !(+v[f.id] > 0))));
      if (bad) { const er = F.querySelector('.er'); er.textContent = f.type === 'number' ? `${f.label}: enter a number above 0.` : `${f.label.split(' (')[0]}: at least ${f.min} letters.`; er.hidden = false; el.focus(); return; } }
    d.close(); done(v); draw();
  };
  d.showModal(); (d.querySelector('.input') || d.querySelector('.btn:not(.line)')).focus();
}

/* ---------- sections ---------- */
const left = () => ITEMS.filter((x) => !x.done).length;
const PAGE = {
  handbook() {
    const H0 = H.stage, done = H0 === 11, rev = H0 === 5 && !H.run, x = ITEMS[H.at], n = left();
    const msg = H.run ? `Working on “${STAGES[H0]}”…` : done ? `${H.year} is live.` : H0 === 8 ? 'Everything is built and tested. Put it live?' : n ? `${n} thing${n > 1 ? 's' : ''} need${n > 1 ? '' : 's'} your decision.` : 'Your review is complete. Press Continue.';
    return `<div class="head"><h1>Handbook update</h1></div>
    <section class="box"><div class="now"><span class="big num">${H.year}</span><div>${st(H.run ? '' : done ? '' : 'warn', H.run ? 'Running' : done ? 'Live' : 'Waiting for you')}<p role="status">${msg}</p></div>
      <div class="pay"><span class="muted">Paid steps</span> <b class="num">${usd(H.spent)} of $10.00</b><div class="meter"><i style="width:${H.spent * 10}%"></i></div></div></div>
      <ol class="steps">${STAGES.map((s, i) => { const ok = i < H0 || done, cur = i === H0 && !done; return `<li class="${ok ? 'ok' : ''} ${cur ? 'cur' : ''} ${cur && H.run ? 'run' : ''}" ${cur ? 'aria-current="step"' : ''}><i>${ok ? TICK : i === 5 || i === 8 ? MAN : i + 1}</i>${s}</li>`; }).join('')}</ol><p class="stepn">Step ${H0 + 1} of 12: ${STAGES[H0]}</p>
      ${done ? `<button type="button" class="drop" style="width:100%;background:none" data-do="upload"><b>Start another handbook</b><span class="muted sm">Choose the new UGC handbook PDF</span></button>` : `<div class="act">${H0 === 8 && !H.run ? '<button type="button" class="btn" data-do="golive">Go live now</button>' : `<button type="button" class="btn" data-do="go" ${H.run || (rev && n) ? 'disabled' : ''}>Continue</button>`}
        <label class="chk"><input type="checkbox" data-keep="paid" ${H.paid ? 'checked' : ''}>Approve the next paid step</label><label class="chk"><input type="checkbox" data-keep="skip" ${H.skip ? 'checked' : ''}>Load the course map later</label><details ${H.open ? 'open' : ''}><summary>Show the output</summary><p class="out" style="border:0;padding:0">${H.log.join('\n')}</p></details></div>`}</section>
    ${H0 === 5 ? `<section class="box"><div class="bh"><h2>Your review</h2><span class="muted sm">${ITEMS.length - n} of ${ITEMS.length} decided</span><div class="pips">${ITEMS.map((q, i) => `<button type="button" class="${q.done ? 'd' : ''}" data-do="pip" data-v="${i}" ${i === H.at ? 'aria-current="true"' : ''} aria-label="Item ${i + 1}${q.done ? ', decided' : ''}">${i + 1}</button>`).join('')}</div></div>
      <div class="row"><h3>${x.t}</h3><span class="tag">${x.kind}</span>${x.done ? st(x.done === x.bad && x.kind === 'AI rule' ? 'bad' : '', x.done) : ''}</div>
      <div class="cmp"><div><span class="lbl">${x.a[0]}</span>${x.a[1]}</div><div><span class="lbl">${x.b[0]}</span><ul>${x.b[1].map((l) => `<li>${l}</li>`).join('')}</ul></div></div>
      ${x.yes ? `<span class="sub">Example students</span><div class="ex">${x.yes.map((e) => `<span><b>Can apply</b> ${e}</span>`).join('')}${x.no.map((e) => `<span class="n"><b>Can’t apply</b> ${e}</span>`).join('')}</div>` : ''}
      <div class="act"><input class="input" id="nt" aria-label="Note" placeholder="Note (optional)" value="${esc(x.note)}">${x.bad ? `<button type="button" class="btn line" data-do="decide" data-v="bad">${x.bad}</button>` : ''}<button type="button" class="btn" data-do="decide" data-v="ok">${x.ok}</button></div></section>` : ''}
    <div class="g2" style="margin-top:16px"><section class="box"><div class="bh"><h2>What changes for students</h2></div>${H0 > 7 ? `<ul class="plain"><li>${st('', 'All tests passed')}</li><li>Example: 2 new courses</li><li>Example: 1 changed subject rule</li></ul>` : '<p class="muted">You’ll see this after the tests, before anything goes live.</p>'}</section>
    <section class="box"><div class="bh"><h2>Saved editions</h2><span class="tag push">Live: ${live}</span></div><ul class="plain">${EDITIONS.map((e, i) => `<li><span><b>${e.y}</b> <span class="muted sm">${e.d}</span><br><span class="muted sm">${e.w}</span></span><button type="button" class="btn line small push" data-do="switch" data-v="${i}" ${H.run ? 'disabled' : ''}>Switch to this</button></li>`).join('')}</ul></section></div>`;
  },

  users(id) {
    if (id) return userPage(U.find((u) => u.id === id));
    const t = tabs('users', [['all', 'All users'], ['shared', 'Shared accounts']], V.users);
    if (V.users === 'shared') return `<div class="head"><h1>Users</h1></div>${t}<section class="box"><div class="bh"><div><h2>One account, several students</h2><p class="muted sm" style="margin-top:6px;max-width:64ch">Nobody is blocked. More than one student means the stream, subjects or district changed.</p></div></div>
      ${table([['Account'], ['Students', 'r'], ['Results', 'r hp'], ['Searches', 'r hp'], ['First seen', 'hp'], ['Last seen']], SHARED.map(([i, s, r, n, a, b]) => { const u = U.find((x) => x.id === i); return `<tr data-go="#users/${i}"><td>${who(u)}</td><td class="r">${s > 1 ? st('warn', s) : s}</td><td class="r hp">${r}</td><td class="r hp">${n}</td><td class="hp">${a}</td><td>${b}</td></tr>`; }))}</section>`;
    return `<div class="head"><h1>Users</h1></div>${t}<section class="box"><div class="fil"><input class="input" type="search" id="q" data-f="q" aria-label="Search users" placeholder="Search by email or name" value="${esc(V.q)}">
      <select class="input" data-f="role" aria-label="Role">${opt([['', 'All roles'], ['student', 'Students'], ['admin', 'Admins']], V.role)}</select><select class="input" data-f="stat" aria-label="Status">${opt([['', 'Any status'], ['on', 'Active'], ['off', 'Suspended']], V.stat)}</select><select class="input" data-f="plan" aria-label="Plan">${opt([['', 'All plans'], ...P.map((p) => [p.n, p.n])], V.plan)}</select></div><div id="ulist">${userList()}</div></section>`;
  },

  plans() {
    const paid = U.filter((u) => u.plan !== 'Free'), soon = paid.filter((u) => u.ends.includes('4 Jan'));
    return `<div class="head"><h1>Plans</h1><button type="button" class="btn push" data-do="plan">New plan</button></div>
    <section class="box figs"><div><span>On a paid plan</span><b class="num">${paid.length}</b><span>Given by an admin</span></div><div><span>Default plan</span><b>${esc(P.find((p) => p.def).n)}</b><span>For everyone else</span></div><div><span>Ending in 7 days</span><b class="num">${soon.length}</b><span>See below</span></div><div><span>Online payments</span><b>Not yet</b><span>No payment service</span></div></section>
    <div class="g2" style="margin-top:16px">${P.map((p, i) => `<section class="box plan"><div class="bh" style="margin:0"><h2>${esc(p.n)}</h2>${p.def ? '<span class="tag">Default</span>' : ''}${p.on ? '' : '<span class="tag out">Archived</span>'}</div><p class="muted sm">${esc(p.d)}</p><p class="price">${esc(p.price)}</p><dl>${Object.entries(FEAT).map(([k, n]) => `<dt>${n}</dt><dd>${p.l[k] === '' ? 'No limit' : p.l[k] + ' a day'}</dd>`).join('')}</dl><div class="act"><button type="button" class="btn line" data-do="plan" data-v="${i}">Edit</button>${p.def ? '' : `${p.on ? `<button type="button" class="btn line" data-do="pdef" data-v="${i}">Make default</button>` : ''}<button type="button" class="btn line" data-do="parch" data-v="${i}">${p.on ? 'Archive' : 'Restore'}</button>`}</div></section>`).join('')}</div>
    <section class="box"><div class="bh"><h2>Ending soon</h2></div>${soon.length ? table([['Student'], ['Plan'], ['Ends']], soon.map((u) => `<tr data-go="#users/${u.id}"><td>${who(u)}</td><td>${esc(u.plan)}</td><td>${u.ends}</td></tr>`)) : '<p class="muted">No plan ends in the next 7 days.</p>'}</section>`;
  },

  site() {
    const sw = (k, t, d, on, w) => `<div class="sw"><div><b>${t}</b><p>${d}</p></div><button type="button" role="switch" class="tog ${w ? 'w' : ''}" aria-checked="${on}" aria-label="${t}" data-do="sw" data-v="${k}"></button></div>`;
    return `<div class="head"><h1>Site and notices</h1></div><div class="g2"><section class="box"><div class="bh"><h2>The site</h2></div>
      ${sw('maint', 'Maintenance mode', S.maint ? `Students see: “${esc(S.msg)}” <a href="maintenance.html">See the page</a>` : 'Off. The site is open.', S.maint, 1)}
      ${sw('signups', 'New sign-ups', S.signups ? 'New students can join.' : 'Paused. Nobody new can join.', S.signups)}
      ${sw('si', 'Sinhala', 'Students can choose Sinhala.', S.si)}${sw('ta', 'Tamil', 'Students can choose Tamil.', S.ta)}</section>
    <section class="box"><div class="bh"><h2>AI features</h2></div>${Object.entries(FEAT).map(([k, n]) => sw(k, n, S[k] ? 'Running.' : 'Paused by an admin.', S[k])).join('')}
      <div class="sw"><div><b>Set-up check</b><p>Database and settings</p></div>${st('', 'Ready')}</div></section></div>
    <section class="box"><div class="bh"><h2>Announcements</h2><button type="button" class="btn small push" data-do="ann">New announcement</button></div>
      ${NOTES.length ? `<ul class="plain">${NOTES.map((a) => `<li><span style="flex:1 1 260px"><b>${esc(a.en)}</b>${a.si ? `<br><span class="muted">${esc(a.si)}</span>` : ''}${a.ta ? `<br><span class="muted">${esc(a.ta)}</span>` : ''}<br>${st(a.lv === 'Info' ? '' : 'warn', a.lv)} <span class="muted sm">${a.close ? 'Students can close it' : 'Always shown'}</span></span><button type="button" class="btn line small" data-do="ann" data-v="${a.id}">Edit</button><button type="button" class="btn line small" data-do="annend" data-v="${a.id}">End now</button></li>`).join('')}</ul>` : '<p class="muted">Nothing is being shown to students.</p>'}</section>`;
  },

  costs() {
    const d = DAYS.slice(-V.days), sum = d.reduce((a, b) => a + b, 0), today = d[d.length - 1], mon = DAYS.slice(-31).reduce((a, b) => a + b, 0);
    const lim = (v, m) => m ? `<span>of ${usd(m)}</span><div class="meter"><i style="width:${Math.min(100, v / m * 100)}%"></i></div>` : '<span>No limit set</span>';
    const t = tabs('costs', [['spend', 'Spending'], ['students', 'Students'], ['book', 'Handbook update'], ['health', 'Health'], ['log', 'Activity log']], V.costs);
    const head = `<div class="head"><h1>Costs and activity</h1>${V.costs === 'spend' ? `<select class="input pick push" data-f="days" aria-label="Period">${opt([[7, 'Last 7 days'], [30, 'Last 30 days'], [90, 'Last 90 days']], V.days)}</select><button type="button" class="btn" data-do="budget">Set budget</button>` : ''}</div>${t}`;
    if (V.costs === 'students') return head + `<section class="box"><div class="bh"><h2>Who uses AI the most</h2></div>${table([['Student'], ['Chat', 'r hp'], ['Recommendations', 'r hp'], ['Career', 'r hp'], ['Cost', 'r'], ['Last active', 'hp']], U.slice(0, 5).map((u, i) => `<tr data-go="#users/${u.id}"><td>${who(u)}</td><td class="r hp">${24 - i * 4}</td><td class="r hp">${9 - i}</td><td class="r hp">${5 - i}</td><td class="r">${usd(1.9 - i * .3)}</td><td class="hp">${u.last}</td></tr>`))}</section>`;
    if (V.costs === 'book') return head + `<section class="box"><div class="bh"><h2>${H.year}: guess and real cost</h2></div>${table([['Paid step'], ['Guess', 'r'], ['Real cost', 'r']], [['AI reader', 2, 1.85], ['AI rules', 2, 1.55], ['Build', 1.5, H.stage > 6 ? 1.3 : null]].map((r) => `<tr><td><b>${r[0]}</b></td><td class="r">${usd(r[1])}</td><td class="r">${r[2] == null ? 'Not run yet' : usd(r[2])}</td></tr>`))}</section>`;
    if (V.costs === 'health') return head + `<section class="box"><div class="bh"><h2>Problems in the last 30 days</h2></div>${table([['Feature'], ['Level'], ['Calls', 'r']], [['Career research', 'warn', 'Slow', 3], ['Course chat', 'bad', 'Failed', 1]].map((r) => `<tr><td><b>${r[0]}</b></td><td>${st(r[1], r[2])}</td><td class="r">${r[3]}</td></tr>`))}</section><section class="box"><div class="bh"><h2>How long answers take</h2></div>${hbar([['Course chat', 4.2, '4.2 s'], ['AI recommendations', 6.8, '6.8 s'], ['Career research', 21, '21 s']])}</section>`;
    if (V.costs === 'log') { const rows = LOG.filter((r) => !V.log || (V.log === 'Site' ? r[2] === 'Site' : V.log === 'Deploy' ? r[2] === 'Deploy' : /^(Student|Admin)/.test(r[2]))); return head + `<section class="box"><div class="bh"><h2>What admins did</h2><select class="input pick push" data-f="log" aria-label="Show">${opt([['', 'Everything'], ['Users', 'Users'], ['Site', 'Site'], ['Deploy', 'Deploy']], V.log)}</select></div>${rows.length ? table([['When'], ['What'], ['Where'], ['Reason', 'hp']], rows.map((r) => `<tr><td>${r[0]}</td><td><b>${esc(r[1])}</b></td><td>${esc(r[2])}</td><td class="hp muted">${esc(r[3])}</td></tr>`)) : '<p class="muted">Nothing here yet.</p>'}</section>`; }
    const top = Math.ceil(Math.max(...d)), dn = (i) => new Date(2026, 11, 31 - (d.length - 1 - i)).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
    return head + `<section class="box figs"><div><span>Today</span><b class="num">${usd(today)}</b>${lim(today, B.day)}</div><div><span>This month</span><b class="num">${usd(mon)}</b>${lim(mon, B.month)}</div><div><span>Last ${V.days} days</span><b class="num">${usd(sum)}</b><span>${usd(sum / V.days)} a day</span></div><div><span>Students helped</span><b class="num">${V.days * 2 + 4}</b><span>In this period</span></div></section>
    <section class="box"><div class="bh"><h2>AI cost per day</h2></div><div class="chart"><div class="plot">${[1, .5].map((f) => `<div class="gl" style="bottom:${f * 100}%"><span>${usd(top * f)}</span></div>`).join('')}${d.map((v, i) => `<div class="c" tabindex="${V.days > 30 ? -1 : 0}" data-tip="${dn(i)}: ${usd(v)}" aria-label="${dn(i)}: ${usd(v)}" role="img"><i style="height:${v / top * 100}%"></i></div>`).join('')}</div><div class="xl"><span>${dn(0)}</span><span>${dn(d.length - 1)}</span></div></div>
      <details style="margin-top:14px"><summary>Show as a table</summary>${table([['Day'], ['Cost', 'r']], d.map((v, i) => `<tr><td>${dn(i)}</td><td class="r">${usd(v)}</td></tr>`).reverse())}</details></section>
    <div class="g2" style="margin-top:16px"><section class="box"><div class="bh"><h2>By feature</h2></div>${hbar([['Course chat', .52], ['Career research', .3], ['AI recommendations', .18]].map((r) => [r[0], r[1], usd(sum * r[1])]))}</section><section class="box"><div class="bh"><h2>By AI model</h2></div>${hbar([['Main model', .74], ['Small model', .21], ['Search model', .05]].map((r) => [r[0], r[1], usd(sum * r[1])]))}</section></div>`;
  },

  deploy() {
    const n = D.commits.length, isNew = D.state === 'new', run = D.state === 'run';
    return `<div class="head"><h1>Deploy</h1><button type="button" class="btn line push" data-do="check" ${run ? 'disabled' : ''}>Check for changes</button></div>
    <section class="box"><div role="status">${st(isNew ? 'warn' : '', run ? 'Putting it live' : isNew ? 'Not live yet' : 'Live')}<h2 style="font-size:27px;margin-top:8px">${run ? 'This takes a few minutes' : isNew ? `${n} new changes are ready` : 'The live site is up to date'}</h2><p class="muted" style="margin-top:6px">${run ? 'You can close this page. It keeps going.' : 'The nightly update runs at 11 pm.'}</p></div>
      ${isNew || run ? `<div class="path"><span><small>Live now</small><code>${D.live[0]}</code></span><i></i><span class="new"><small>New</small><code>${D.commits[0][2]}</code></span></div>` : ''}
      ${isNew ? `<ul class="plain">${D.commits.map((c) => `<li><b>${c[0]}</b><span class="muted sm push">${c[1]} · <code>${c[2]}</code></span></li>`).join('')}</ul>
      <div class="by"><span><b>Do this first in Supabase.</b> <span class="muted">The update can’t do it for you.</span></span><code>20261230_example_change.sql</code><label class="chk"><input type="checkbox" data-keep="ran" ${D.ran ? 'checked' : ''}>I ran this in Supabase</label></div>
      <div class="act"><button type="button" class="btn" data-do="deploy" ${D.ran ? '' : 'disabled'}>Deploy now</button>${D.ran ? '' : '<span class="muted sm">Tick the box above first.</span>'}</div>` : ''}</section>
    <section class="box"><div class="bh"><h2>Last updates</h2></div>${table([['When'], ['Result'], ['Version', 'hp'], ['Started by', 'hp']], D.hist.map((h) => `<tr><td>${h[0]}</td><td>${st(h[1] === 'ok' ? '' : 'bad', h[2])}</td><td class="hp"><code>${h[3]}</code></td><td class="hp">${h[4]}</td></tr>`))}</section>`;
  },

  signin: () => `<div class="gate"><form id="gate"><img src="logo-whales.svg" alt=""><h1>Admin <em>sign in</em></h1><p class="muted">For PodiGuide admins only.</p><div class="field"><label for="ge">Email</label><input class="input" id="ge" type="email" autocomplete="off" placeholder="you@example.com"></div><div class="field"><label for="gp">Password</label><input class="input" id="gp" type="password" autocomplete="off" placeholder="••••••••"></div><button class="btn">Sign in</button><p class="muted sm">Mockup: press Sign in, no details needed.</p></form></div>`
};
const who = (u) => `<div class="pp">${face(u.face, 38)}<span><a href="#users/${u.id}">${u.name}</a><small>${u.mail}</small></span></div>`;
const hbar = (rows) => { const m = Math.max(...rows.map((r) => r[1])); return `<div class="hb">${rows.map((r) => `<div><span>${r[0]}</span><span class="bar1"><i style="width:${r[1] / m * 100}%"></i></span><b>${r[2]}</b></div>`).join('')}</div>`; };
function userList() {
  const q = V.q.trim().toLowerCase(), r = U.filter((u) => (!q || (u.name + ' ' + u.mail).toLowerCase().includes(q)) && (!V.role || u.role === V.role) && (!V.stat || (V.stat === 'off') === !!u.off) && (!V.plan || u.plan === V.plan));
  return r.length ? table([['User'], ['Plan', 'hp'], ['Status'], ['Last active', 'hp']], r.map((u) => `<tr data-go="#users/${u.id}"><td>${who(u)}</td><td class="hp">${u.role === 'admin' ? 'Admin' : esc(u.plan)}</td><td>${u.off ? st('bad', 'Suspended') : st('', 'Active')}</td><td class="hp">${u.last}</td></tr>`)) : '<div class="empty"><img src="moods/wait.webp" alt="">Nobody matches. Try another word or filter.</div>';
}
function userPage(u) {
  if (!u) return '<div class="head"><h1>User not found</h1></div><a class="btn line" href="#users">All users</a>';
  const b = (k, t, line = 1) => `<button type="button" class="btn ${line ? 'line' : ''}" data-do="${k}" data-v="${u.id}">${t}</button>`;
  return `<p style="margin-bottom:16px"><a href="#users" class="sm" style="font-weight:600">← All users</a></p><div class="head">${face(u.face, 68)}<div><h1>${u.name}</h1><span class="muted">${u.mail}</span></div><span class="push">${u.off ? st('bad', 'Suspended') : st('', 'Active')}</span></div>
  ${u.off ? `<div class="alert">Suspended: ${esc(u.off)}</div>` : ''}
  <div class="act" style="margin-bottom:20px">${b('give', 'Give plan', 0)}${b('msg', 'Send notification')}${b('quota', 'Give extra use')}${b('outall', 'Sign out everywhere')}${b('role', u.role === 'admin' ? 'Remove admin' : 'Make admin')}${b('susp', u.off ? 'Reactivate' : 'Suspend')}</div>
  <div class="g2"><section class="box"><div class="bh"><h2>Used today</h2></div>${Object.entries(FEAT).map(([k, n]) => { const x = u.use[k]; return `<div class="sw"><div><div class="row"><b>${n}</b><span class="muted sm push num">${x[0]} of ${x[1]}</span></div><div class="meter"><i style="width:${x[0] / x[1] * 100}%"></i></div></div><button type="button" class="btn line small" data-do="reset" data-v="${u.id}:${k}" aria-label="Reset ${n}" ${x[0] ? '' : 'disabled'}>Reset</button></div>`; }).join('')}</section>
  <section class="box"><div class="bh"><h2>About</h2></div><dl class="kv"><dt>Joined</dt><dd>1 Dec 2026</dd><dt>Last active</dt><dd>${u.last}</dd><dt>Course chats</dt><dd>3</dd><dt>Saved search</dt><dd>Example: Z-score 1.4500</dd></dl></section>
  <section class="box"><div class="bh"><h2>Plan</h2></div>${u.ends ? `<ul class="plain"><li><span><b>${esc(u.plan)}</b><br><span class="muted sm">Ends ${esc(u.ends)}</span></span><span class="row push"><button type="button" class="btn line small" data-do="ext" data-v="${u.id}">Extend</button><button type="button" class="btn line small" data-do="cancel" data-v="${u.id}">Cancel plan</button></span></li></ul>` : `<p class="muted">On the ${esc(u.plan)} plan.</p>`}</section>
  <section class="box"><div class="bh"><h2>Extra use given</h2></div>${u.extra.length ? `<ul class="plain">${u.extra.map((e, i) => `<li><b>+${e.n} a day, ${FEAT[e.k]}</b><span class="muted sm">for ${e.d} days</span><button type="button" class="btn line small push" data-do="revoke" data-v="${u.id}:${i}">Take back</button></li>`).join('')}</ul>` : '<p class="muted">None.</p>'}</section></div>
  <section class="box"><div class="bh"><h2>What admins did here</h2></div>${u.hist.length ? table([['When'], ['What'], ['Reason']], u.hist.map((h) => `<tr><td>Just now</td><td><b>${esc(h[0])}</b></td><td class="muted">${esc(h[1])}</td></tr>`)) : '<p class="muted">Nothing yet.</p>'}</section>`;
}

/* ---------- drawing ---------- */
const where = () => { const [p, id] = (location.hash.slice(1) || 'handbook').split('/'); return [Object.hasOwn(PAGE, p) ? p : 'handbook', id]; };
function draw() {
  const [p, id] = where(), out = p === 'signin';
  document.body.classList.toggle('out-now', out); $('toApp').textContent = out ? 'Back to site' : 'Student site';
  const link = (s) => NAV.map(([k, l, sh, ic]) => `<a href="#${k}" ${k === p ? 'aria-current="page"' : ''}><svg viewBox="0 0 24 24" aria-hidden="true">${ic}</svg>${s ? sh : l}${k === 'handbook' && H.stage === 5 && left() ? `<span class="n" title="Waiting for you">${left()}</span>` : ''}</a>`).join('');
  $('side').innerHTML = link(false); $('tabbar').innerHTML = link(true); $('live').textContent = live;
  const al = [S.maint && 'Maintenance mode is on', !S.signups && 'New sign-ups are paused'].filter(Boolean);
  M.innerHTML = (al.length && !out ? `<div class="alert" role="status">${st('warn', al.join(' · '))}${p === 'site' ? '' : '<a href="#site">Change</a>'}</div>` : '') + PAGE[p](id);
}
addEventListener('hashchange', () => { $('tip').hidden = true; draw(); scrollTo(0, 0); M.focus({ preventScroll: true }); });

/* handbook: move through the steps, stop where a person is needed */
function go(to) {
  H.run = true; draw();
  const step = () => { H.log.push(`✓ ${STAGES[H.stage]} finished`); H.stage++; if (H.stage === 7) H.spent = 4.7; if (H.stage >= to) { H.run = false; if (to === 11) { if (live !== H.year) EDITIONS.unshift({ y: live, d: '31 Dec 2026', w: `Saved before ${H.year} went live` }); live = H.year; note('Handbook put live', H.year, 'Go live'); toast(H.year + ' is live (mockup only)'); } } else setTimeout(step, 1100); if (where()[0] === 'handbook' && !$('dlg').open) draw(); };
  setTimeout(step, 1100);
}
const user = (id, title, o, done) => { const u = U.find((x) => x.id === id); ask({ title, ...o }, (v) => { const t = done(u, v) || title; u.hist.unshift([t, v.why]); note(t, u.name, v.why); toast(`${t}: ${u.name}`); }); };
const DO = {
  tab(v) { const [k, t] = v.split(':'); V[k] = t; draw(); M.querySelector('.tabs [aria-pressed="true"]').focus(); },
  pip(v) { ITEMS[H.at].note = $('nt').value; H.at = +v; draw(); },
  decide(v) { const x = ITEMS[H.at]; x.note = $('nt').value; x.done = x[v]; const nx = ITEMS.findIndex((q) => !q.done); if (nx >= 0) H.at = nx; draw(); toast(nx < 0 ? 'Review complete. Press Continue' : 'Saved. Next one'); M.querySelector(nx < 0 ? '[data-do="go"]' : '#nt').focus({ preventScroll: true }); },
  go() { go(8); },
  golive() { ask({ title: `Put ${H.year} live?`, text: `The ${live} edition is saved first, so you can go back.`, ok: 'Go live now', reason: false }, () => go(11)); },
  upload() { toast('Mockup only: choosing a file is not connected'); },
  switch(v) { const e = EDITIONS[v]; ask({ title: `Switch to ${e.y}?`, text: `${live} is saved first, so you can come back.`, fields: [{ id: 'map', type: 'check', label: 'Load the course map too', v: true }], ok: 'Switch', reason: false }, () => { EDITIONS[v] = { y: live, d: '31 Dec 2026', w: `Saved before switching to ${e.y}` }; live = e.y; note('Edition switched', e.y, 'Switch'); toast(e.y + ' is live (mockup only)'); }); },
  give: (v) => user(v, 'Give a plan', { fields: [{ id: 'p', label: 'Plan', type: 'select', o: P.filter((p) => p.on && !p.def).map((p) => [p.n, p.n]) }, { id: 'd', label: 'For how many days', type: 'number', v: 30, need: 1, w: 'h' }, { id: 't', label: 'Mark as a trial', type: 'check', w: 'h' }] }, (u, x) => { if (!x.p) return 'No plan to give'; u.plan = x.p; u.ends = `in ${x.d} days`; return `${x.p} plan given`; }),
  ext: (v) => user(v, 'Extend the plan', { fields: [{ id: 'd', label: 'Extra days', type: 'number', v: 30, need: 1 }] }, (u, x) => { u.ends = `${u.ends.split(' +')[0]} + ${x.d} days`; return 'Plan extended'; }),
  cancel: (v) => user(v, 'Cancel the plan?', { ok: 'Cancel plan' }, (u) => { u.plan = P.find((p) => p.def).n; u.ends = ''; return 'Plan cancelled'; }),
  msg: (v) => user(v, 'Send a notification', { fields: [{ id: 'l', label: 'Type', type: 'select', o: [['i', 'Info'], ['w', 'Warning']] }, { id: 'a', label: 'Title in English', min: 3 }, { id: 'b', label: 'Message in English', type: 'area', min: 3 }, { id: 'c', label: 'Title in Sinhala (optional)', w: 'h' }, { id: 'e', label: 'Title in Tamil (optional)', w: 'h' }, { id: 'f', label: 'Message in Sinhala (optional)', type: 'area', w: 'h' }, { id: 'g', label: 'Message in Tamil (optional)', type: 'area', w: 'h' }], ok: 'Send' }, () => 'Notification sent'),
  quota: (v) => user(v, 'Give extra use', { fields: [{ id: 'k', label: 'Feature', type: 'select', o: Object.entries(FEAT) }, { id: 'n', label: 'Extra each day', type: 'number', v: 20, need: 1, w: 'h' }, { id: 'd', label: 'For how many days', type: 'number', v: 7, need: 1, w: 'h' }] }, (u, x) => { u.extra.push(x); u.use[x.k][1] += +x.n; return 'Extra use given'; }),
  revoke(v) { const [id, i] = v.split(':'); user(id, 'Take back extra use?', { ok: 'Take back' }, (u) => { const [e] = u.extra.splice(i, 1); u.use[e.k][1] -= +e.n; u.use[e.k][0] = Math.min(...u.use[e.k]); return 'Extra use taken back'; }); },
  reset(v) { const [id, k] = v.split(':'); user(id, `Reset ${FEAT[k]} for today?`, { ok: 'Reset' }, (u) => { u.use[k][0] = 0; return `${FEAT[k]} reset`; }); },
  outall: (v) => user(v, 'Sign out everywhere?', { text: 'They must sign in again on every device.', ok: 'Sign out' }, () => 'Signed out everywhere'),
  role: (v) => { const a = U.find((x) => x.id === v).role === 'admin'; user(v, a ? 'Remove admin?' : 'Make this user an admin?', { text: a ? '' : 'They will be able to open this panel.' }, (u) => { u.role = a ? 'student' : 'admin'; return a ? 'Admin removed' : 'Made admin'; }); },
  susp: (v) => { const o = U.find((x) => x.id === v).off; user(v, o ? 'Reactivate this user?' : 'Suspend this user?', o ? {} : { fields: [{ id: 'd', label: 'Days (empty means until you reactivate)', type: 'number', ph: 'e.g. 7' }], ok: 'Suspend' }, (u, x) => { u.off = o ? '' : x.why + (x.d ? ` (${x.d} days)` : ''); return o ? 'Reactivated' : 'Suspended'; }); },
  plan(v) { const p = P[v], l = p ? p.l : { chat: '', recs: '', research: '' };
    ask({ title: p ? `Edit ${p.n}` : 'New plan', fields: [{ id: 'n', label: 'Name', v: p?.n, min: 2, w: 'h' }, { id: 'pr', label: 'Price', v: p?.price ?? 'Price not set', w: 'h' }, { id: 'd', label: 'Short description', v: p?.d }, ...Object.entries(FEAT).map(([k, n]) => ({ id: k, label: n + ' a day', type: 'number', v: l[k], ph: 'No limit', w: 't' }))], ok: 'Save plan' }, (x) => { const q = { n: x.n, price: x.pr || 'Price not set', d: x.d, l: { chat: x.chat, recs: x.recs, research: x.research } }; if (p) { U.forEach((u) => { if (u.plan === p.n) u.plan = q.n; }); Object.assign(p, q); } else P.push({ ...q, id: 'p' + P.length, on: true }); note(p ? 'Plan changed' : 'Plan made', x.n, x.why); toast('Plan saved'); }); },
  pdef(v) { ask({ title: `Make ${P[v].n} the default plan?`, text: 'Everyone without a plan moves to it.' }, (x) => { const o = P.find((p) => p.def); U.forEach((u) => { if (u.plan === o.n && !u.ends) u.plan = P[v].n; }); P.forEach((p, i) => p.def = i === +v); note('Default plan changed', P[v].n, x.why); toast('Default plan changed'); }); },
  parch(v) { const p = P[v]; ask({ title: `${p.on ? 'Archive' : 'Restore'} ${p.n}?` }, (x) => { p.on = !p.on; note(p.on ? 'Plan restored' : 'Plan archived', p.n, x.why); toast(p.on ? 'Plan restored' : 'Plan archived'); }); },
  sw(k) { const on = !S[k], nm = { maint: 'maintenance mode', signups: 'new sign-ups', si: 'Sinhala', ta: 'Tamil' }[k] || FEAT[k], m = k === 'maint' && on || FEAT[k] && !on;
    ask({ title: `Turn ${on ? 'on' : 'off'} ${nm}?`, text: k === 'maint' && on ? 'Students can’t use the site until you turn this off.' : '', fields: m ? [{ id: 'm', label: 'Message for students (optional)', v: k === 'maint' ? S.msg : '' }] : [], ok: on ? 'Turn on' : 'Turn off' }, (x) => { S[k] = on; if (k === 'maint' && on) S.msg = x.m || 'We’ll be right back.'; const t = `${nm[0].toUpperCase() + nm.slice(1)} turned ${on ? 'on' : 'off'}`; note(t, 'Site', x.why); toast(t); }); },
  ann(v) { const a = NOTES.find((n) => n.id === +v); ask({ title: a ? 'Edit announcement' : 'New announcement', fields: [{ id: 'en', label: 'English', type: 'area', v: a?.en, min: 3 }, { id: 'si', label: 'Sinhala (optional)', v: a?.si, w: 'h' }, { id: 'ta', label: 'Tamil (optional)', v: a?.ta, w: 'h' }, { id: 'lv', label: 'Type', type: 'select', o: [['Info', 'Info'], ['Warning', 'Warning']], v: a?.lv, w: 'h' }, { id: 'close', label: 'Students can close it', type: 'check', v: a ? a.close : true, w: 'h' }], ok: a ? 'Save' : 'Show to students' }, (x) => { if (a) Object.assign(a, x); else NOTES.unshift({ ...x, id: ++noteId }); note(a ? 'Announcement changed' : 'Announcement shown', 'Site', x.why); toast('Announcement saved'); }); },
  annend(v) { ask({ title: 'End this announcement?', text: 'Students stop seeing it at once.', ok: 'End now' }, (x) => { NOTES = NOTES.filter((n) => n.id !== +v); note('Announcement ended', 'Site', x.why); toast('Announcement ended'); }); },
  budget() { ask({ title: 'Set the AI budget', fields: [{ id: 'd', label: 'Each day (USD)', type: 'number', v: B.day, ph: 'No limit', w: 'h' }, { id: 'm', label: 'Each month (USD)', type: 'number', v: B.month, ph: 'No limit', w: 'h' }, ...Object.entries(FEAT).map(([k, n]) => ({ id: k, label: `Pause ${n} when the budget is used up`, type: 'check', v: B.pause.includes(k) }))], ok: 'Save budget' }, (x) => { B.day = +x.d; B.month = +x.m; B.pause = Object.keys(FEAT).filter((k) => x[k]); note('Budget changed', 'Site', x.why); toast('Budget saved'); }); },
  check() { toast(D.state === 'new' ? 'Checked: 3 new changes' : 'Checked: nothing new'); },
  deploy() { ask({ title: `Put ${D.commits.length} changes live?`, text: 'The site keeps running, then restarts for a moment. If the new version doesn’t start, the old one comes back.', ok: 'Deploy now', reason: false }, () => { D.state = 'run'; setTimeout(() => { D.state = 'live'; D.live = [D.commits[0][2]]; D.hist.unshift(['Just now', 'ok', 'Live', D.live[0], 'admin@example.com']); note('Put live', 'Deploy', 'Deploy now'); if (where()[0] === 'deploy') draw(); toast('Live (mockup only)'); }, 4000); }); }
};
M.addEventListener('click', (e) => { const b = e.target.closest('[data-do]'); if (b) return DO[b.dataset.do](b.dataset.v); const r = e.target.closest('tr[data-go]'); if (r && !e.target.closest('a')) location.hash = r.dataset.go; });
M.addEventListener('input', (e) => { const f = e.target.dataset.f; if (f === 'q') { V.q = e.target.value; $('ulist').innerHTML = userList(); } });
M.addEventListener('change', (e) => { const { f, keep } = e.target.dataset; if (f && f !== 'q') { V[f] = f === 'days' ? +e.target.value : e.target.value; if (['role', 'stat', 'plan'].includes(f)) $('ulist').innerHTML = userList(); else { draw(); M.querySelector(`[data-f="${f}"]`).focus(); } } if (keep === 'ran') { D.ran = e.target.checked; draw(); M.querySelector('[data-keep="ran"]').focus(); } else if (keep) H[keep] = e.target.checked; });
M.addEventListener('toggle', (e) => { if (e.target.closest('.box')?.querySelector('.steps')) H.open = e.target.open; }, true);
M.addEventListener('submit', (e) => { e.preventDefault(); location.hash = 'handbook'; });
const tip = (e) => { const c = e.target.closest?.('[data-tip]'); $('tip').hidden = !c; if (c) { const r = c.getBoundingClientRect(), i = c.firstElementChild.getBoundingClientRect(); $('tip').textContent = c.dataset.tip; $('tip').style.left = Math.min(innerWidth - 70, Math.max(70, r.left + r.width / 2)) + 'px'; $('tip').style.top = i.top + 'px'; } };
M.addEventListener('mouseover', tip); M.addEventListener('focusin', tip); M.addEventListener('mouseleave', () => $('tip').hidden = true); addEventListener('scroll', () => $('tip').hidden = true, { passive: true });
const lab = () => $('mode').setAttribute('aria-label', root.dataset.theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
$('mode').addEventListener('click', () => { root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark'; try { localStorage.setItem('podi-mockup-theme', root.dataset.theme); } catch (e) {} lab(); });
lab(); draw();
