/* Shared parts: menu bar, saved list, whales, small helpers. Nothing here talks to a server. */
const $ = (id) => document.getElementById(id);
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const store = { get(k, d) { try { return JSON.parse(localStorage.getItem('podi-mockup-' + k)) ?? d; } catch (e) { return d; } }, set(k, v) { try { localStorage.setItem('podi-mockup-' + k, JSON.stringify(v)); } catch (e) {} } };
const BANDS = [['strong', 'Strong', 'Your Z-score has cleared the cut-off in past years'], ['competitive', 'Competitive', 'Close to the cut-off: could go either way'], ['reach', 'Reach', 'Somewhat below recent cut-offs'], ['unlikely', 'Unlikely', 'Well below recent cut-offs'], ['no_history', 'No history', 'No past cut-offs to compare']];
const bandName = (b) => BANDS.find((x) => x[0] === b)[1];
const ROW = new Map(REPORT.rows.map((r) => [r.id, r]));
const mins = (m) => m == null ? '—' : m < 60 ? Math.round(m) + ' min' : Math.floor(m / 60) + ' h ' + String(Math.round(m % 60)).padStart(2, '0');
const plus = (m) => (m >= 0 ? '+' : '\u2212') + Math.abs(m).toFixed(3);
const CREST = { 'University of Colombo': 'cmb', 'Eastern University': 'esn', 'University of Jaffna': 'jfn', 'University of Peradeniya': 'pdn', 'Rajarata University': 'rjt', 'Sabaragamuwa University': 'sab', 'South Eastern University': 'seu', 'University of Sri Jayewardenepura': 'sjp', 'University of Moratuwa': 'uom', 'University of Vavuniya': 'vau', 'Wayamba University': 'wyb', 'University of Kelaniya': 'kln', 'University of Ruhuna': 'ruh', 'Uva Wellassa University': 'uwu', 'Gampaha Wickramarachchi Univ. of Indigenous Medicine': 'gwu' };
const crest = (u) => `<span class="crest" aria-hidden="true">${CREST[u] ? `<img src="crests/${CREST[u]}.png" alt="">` : u.replace(/University|Univ\.|of/g, '').trim().slice(0, 2).toUpperCase()}</span>`;
const avatar = (id, s = 40) => { const a = AVATARS[id] || AVATARS.curly; return `<svg width="${s}" height="${s}" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="32" fill="${a[1]}"/>${a[2]}</svg>`; };

/* the big whale from logo-whales.svg */
const WP = 'M41.0 560.0C129.0 541.0 191.0 568.3 242.0 639.0C238.0 547.0 280.3 494.3 369.0 469.0C380.3 548.3 358.2 626.0 301.0 678.0C520.0 764.0 470.0 389.0 719.9 343.3C851.5 320.0 1000.0 390.5 968.3 559.7C927.5 799.0 688.5 970.0 440.2 912.3C335.0 889.5 254.0 821.0 210.0 728.0C120.3 726.7 64.0 668.7 41.0 560.0Z';
const N = '#14185C', PA = '#ECEAFF', MU = '#F2B84B', BL = '#4F6FE8', L1 = '#C9B8F5', BI = '#A4B5FF';
const whale = (x, y, w, fill = N, cls = '', rot = 0) => `<g transform="translate(${x} ${y}) rotate(${rot} ${w / 2} ${w * .31})"><g class="${cls}"><path fill="${fill}" transform="scale(${w / 932}) translate(-41 -339)" d="${WP}"/></g></g>`;
/* saved list: kept in this browser only */
const list = {
  all: () => store.get('list', REPORT.rank.distance.slice(0, 5).map((r) => r.id)).filter((id) => ROW.has(id)),
  save(ids) { store.set('list', ids); document.querySelectorAll('.pill-n').forEach((e) => { e.textContent = ids.length; e.hidden = !ids.length; }); },
  toggle(id) { const a = list.all(), i = a.indexOf(id); if (i < 0) a.push(id); else a.splice(i, 1); list.save(a); toast(i < 0 ? 'Added to your list' : 'Removed from your list'); }
};
const saveBtn = (id) => { const i = list.all().indexOf(id); return `<button type="button" class="save ${i < 0 ? '' : 'on'}" data-save="${id}" aria-pressed="${i >= 0}">${i < 0 ? '+ My list' : '✓\u00a0 No. ' + (i + 1)}</button>`; };

let toastT;
function toast(msg) { let t = $('toast'); if (!t) { t = document.createElement('div'); t.id = 'toast'; t.className = 'toast'; t.setAttribute('role', 'status'); document.body.append(t); t.offsetWidth; } t.textContent = msg; t.classList.add('on'); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove('on'), 2200); }

/* menu bar */
const ICON = {
  results: '<path d="M4 20h4L19 9l-4-4L4 16z"/>', courses: '<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><rect x="13" y="13" width="7" height="7" rx="2"/>',
  order: '<path d="M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1"/>', list: '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>' };
const NAV = [['results', 'results.html', 'My results', 'Results'], ['courses', 'courses.html', 'Courses', 'Courses'], ['order', 'order.html#order', 'Ranked order', 'Order'], ['list', 'order.html#list', 'My list', 'My list']];
const MODE = '<button type="button" class="ib" id="mode"><svg class="sun" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg><svg class="moon" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/></svg></button>';
const here = document.body.dataset.page, isPublic = document.body.hasAttribute('data-public');
const links = (short) => NAV.map(([id, href, long, s]) => `<a href="${href}" data-nav="${id}">${short ? `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[id]}</svg>` : ''}${short ? s : long}${id === 'list' && !short ? '<span class="pill-n"></span>' : ''}</a>`).join('');
document.body.insertAdjacentHTML('afterbegin', `<header class="top wrap"><div class="bar">
  <a class="brand" aria-label="PodiGuide ${isPublic ? 'home' : 'courses'}" href="${isPublic ? 'index.html' : 'courses.html'}"><img src="logo-whales.svg" alt=""><span class="word">podi<b>guide</b></span></a>
  ${isPublic ? '' : `<nav class="nav" aria-label="Main">${links(false)}</nav>`}
  <div class="right">${MODE}${isPublic ? '<a class="btn line small" href="index.html">Back to home</a>' : `
    <div class="bell"><button type="button" class="ib" id="bell" aria-label="Notifications, 1 new" aria-expanded="false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9a6 6 0 0 1 12 0c0 6 2 7 2 7H4s2-1 2-7M10 20a2 2 0 0 0 4 0"/></svg><span class="new"></span></button>
      <div class="panel" id="panel" hidden><div class="tabs"><button type="button" aria-pressed="true">Notifications</button><button type="button" aria-pressed="false">Announcements</button></div><div id="notes"></div></div></div>
    <a class="ib me" id="me" href="account.html" aria-label="Your account"></a>`}</div></div></header>`);
if (!isPublic) document.body.insertAdjacentHTML('beforeend', `<nav class="tabbar" aria-label="Sections">${links(true)}</nav>`);
const setNav = (id) => document.querySelectorAll('[data-nav]').forEach((a) => a.dataset.nav === id ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
setNav(here);
const drawMe = () => { if ($('me')) $('me').innerHTML = avatar(store.get('avatar', 'curly')); };
drawMe(); list.save(list.all());

const root = document.documentElement;
const label = () => $('mode').setAttribute('aria-label', root.dataset.theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
/* the theme is stored as plain text, shared with the home and sign-in pages; 'system' means follow the device */
function setTheme(t) {
  try { if (t === 'system') localStorage.removeItem('podi-mockup-theme'); else localStorage.setItem('podi-mockup-theme', t); } catch (e) {}
  root.dataset.theme = t === 'system' ? (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') : t; label();
  document.dispatchEvent(new Event('themechange'));
}
label(); $('mode').addEventListener('click', () => setTheme(root.dataset.theme === 'dark' ? 'light' : 'dark'));

if ($('bell')) {
  const N1 = [['Example: your list is saved', 'Your courses are saved to your account.', 'Today']], N2 = [['Example: announcement', 'News from PodiGuide appears here.', 'This week']];
  const show = (i) => { [...$('panel').querySelectorAll('.tabs button')].forEach((b, k) => b.setAttribute('aria-pressed', k === i)); $('notes').innerHTML = [N1, N2][i].map((n) => `<div class="note"><b>${n[0]}<small>${n[2]}</small></b><span class="muted">${n[1]}</span></div>`).join(''); };
  show(0); [...$('panel').querySelectorAll('.tabs button')].forEach((b, i) => b.addEventListener('click', () => show(i)));
  const open = (on) => { $('panel').hidden = !on; $('bell').setAttribute('aria-expanded', on); if (on) { $('bell').querySelector('.new')?.remove(); $('bell').setAttribute('aria-label', 'Notifications'); } };
  $('bell').addEventListener('click', () => open($('panel').hidden));
  document.addEventListener('click', (e) => { if (!e.target.closest('.bell')) open(false); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('panel').hidden) { open(false); $('bell').focus(); } });
}
