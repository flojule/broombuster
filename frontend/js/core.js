// Urgency table: card colors (styles.css vars), labels, map fills and zone bands.
const URGENCY = {
  today:    { color: 'var(--urg-today)',    short: 'Today', icon: 'alert',
              fill: 'rgba(220,60,60,0.55)',  band: '#d33a3a' },
  tomorrow: { color: 'var(--urg-tomorrow)', short: 'Tomorrow', icon: 'alert',
              fill: 'rgba(245,159,0,0.40)',  band: '#e69500' },
  safe:     { color: 'var(--urg-safe)',     short: 'Clear', icon: 'check',
              fill: 'rgba(63,140,92,0.12)',  band: '#3f8c5c' },
  check:    { color: 'var(--urg-check)',    short: 'Check sign', icon: 'help',
              fill: 'rgba(100,116,139,0.18)', band: '#64748b' },
  none:     { color: 'var(--muted)',       short: 'No sweeping',
              fill: 'rgba(120,130,150,0.10)', band: '#64748b' },
};
// A theme color token (on body), and a street line's color (--line-<urgency>).
const bodyVar = name => getComputedStyle(document.body).getPropertyValue(name).trim();
const lineColor = u => bodyVar(`--line-${u}`);
// A color token's light-mode value (:root).
const cssVar = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

const isSoon = u => u === 'today' || u === 'tomorrow';
const tagHTML = u => isSoon(u) ? `<span class="tag urg-${u}">${URGENCY[u].short}</span>` : '';

const DEFAULT_CENTER = { lat: 38, lon: -96, zoom: 4 };  // US overview
const CAR_COLORS = ['#3b82f6','#10b981','#a855f7','#06b6d4','#ec4899','#84cc16','#6366f1','#22d3ee'];
const HOME_COLOR = '#15803d';  // = styles.css --home (light)
const CAR_NAME_MAX = 32;
// A car keeps the color it was saved with.
function carColor(car) { return car.color || CAR_COLORS[0]; }
function nextCarColor() {
  const used = new Set(cars.map(c => c.color));
  return CAR_COLORS.find(c => !used.has(c)) || CAR_COLORS[cars.length % CAR_COLORS.length];
}

// ── Shared utilities ──────────────────────────────────────────────────────────
// Device storage; blocked storage remembers nothing. _store(key, null) forgets one.
const _read = key => { try { return localStorage.getItem(key); } catch (_) { return null; } };
const _readJSON = key => { try { return JSON.parse(_read(key)); } catch (_) { return null; } };
const _stored = (key, allowed, fallback) => { const v = _read(key); return allowed.includes(v) ? v : fallback; };
const _store = (key, v) => {
  try { if (v === null) localStorage.removeItem(key); else localStorage.setItem(key, v); } catch (_) {}
};
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
function icon(name) { return `<svg class="ic"><use href="#i-${name}"/></svg>`; }

// Restarts CSS animation class `cls` on el; removed once it ends.
function restartAnim(el, cls) {
  el.classList.remove(cls);
  void el.offsetWidth;
  el.classList.add(cls);
  const end = e => {
    if (!el.contains(e.target)) return;
    el.classList.remove(cls);
    el.removeEventListener('animationend', end);
    el.removeEventListener('animationcancel', end);
  };
  el.addEventListener('animationend', end);
  el.addEventListener('animationcancel', end);
}

function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

// A JSON request (no body when `body` is undefined); returns the Response.
function sendJSON(path, body, method = 'POST', extra = {}) {
  return fetch(path, { method, headers: { 'Content-Type': 'application/json' },
                       body: body === undefined ? undefined : JSON.stringify(body), ...extra });
}
function postCheck(lat, lon) {
  return sendJSON('/api/check', { lat, lon, region: regionAt(lat, lon) || undefined });
}
// A failed response's message (its string `detail`), else `fallback`.
async function errorText(res, fallback) {
  const detail = (await res.json().catch(() => null))?.detail;
  return typeof detail === 'string' ? detail : fallback;
}

const newId = () => crypto.randomUUID();

// Address -> {lat, lon} within `region` (null: anywhere); null when not found; throws when unavailable.
async function geocode(q, region) {
  const res = await fetch('/api/geocode?' + new URLSearchParams({ q, ...(region ? { region } : {}) }));
  if (!res.ok) throw new Error(res.statusText);
  const hit = await res.json();
  return hit.lat == null ? null : hit;
}

// A rule in a few words: its label, and its first clause only when that holds a number.
function ruleText(r) {
  const text = r.theme === 'meters' ? 'Metered' : r.label;
  let detail = String(r.rule || '').split(/;|\. /)[0].replace(/\.$/, '').replace(/\s*\([^)]*\)/g, '')
    .replace(/^Metered:\s*(most meters\s*)?/i, '').trim();
  if (detail.toLowerCase().startsWith(text.toLowerCase())) detail = detail.slice(text.length).replace(/^[\s,:–-]+/, '');
  return { text, detail: /\d/.test(detail) ? tidyTimes(detail) : '' };
}

// Time ranges in one style: "8am - 6pm" -> "8AM-6PM", "9AM-11AM" -> "9-11AM".
const _RANGE = /(\d{1,2}(?::\d\d)?)\s*(?:([ap])\.?m\.?)?\s*[-–]\s*(\d{1,2}(?::\d\d)?)\s*([ap])\.?m\.?/gi;
function tidyTimes(s) {
  return String(s).replace(_RANGE, (_, a, am, b, bm) => {
    const y = bm.toUpperCase() + 'M', x = am ? am.toUpperCase() + 'M' : y;
    return x === y ? `${a}–${b}${y}` : `${a}${x}–${b}${y}`;
  });
}

// A horizontal swipe on el: begin(touch) gates it, move(dx), end(dx, v px/ms).
function swipeX(el, begin, move, end) {
  let s = null;
  el.addEventListener('touchstart', e => {
    const p = e.touches[0];
    s = e.touches.length === 1 && begin(p) ? { x: p.clientX, y: p.clientY, dx: 0, v: 0, on: false } : null;
  }, { passive: true });
  el.addEventListener('touchmove', e => {
    if (!s) return;
    const p = e.touches[0], dx = p.clientX - s.x, dy = p.clientY - s.y;
    if (!s.on) {
      if (Math.hypot(dx, dy) < 8) return;
      if (Math.abs(dx) <= 1.5 * Math.abs(dy)) { s = null; return; }
      s.on = true;
    }
    if (s.t !== undefined && e.timeStamp > s.t) s.v = (dx - s.dx) / (e.timeStamp - s.t);
    s.dx = dx; s.t = e.timeStamp;
    move(dx);
  }, { passive: true });
  const fin = () => { const t = s; s = null; if (t?.on) end(t.dx, t.v); };
  el.addEventListener('touchend', fin, { passive: true });
  el.addEventListener('touchcancel', fin, { passive: true });
}

// Loads a car's or home's schedule into store[id]: the latest request wins; returns the data or null.
const _loadSeq = new Map();
const loadFailed = new Set();  // ids whose last load failed
async function loadSchedule(id, store, request, onError) {
  const n = (_loadSeq.get(id) || 0) + 1;
  _loadSeq.set(id, n);
  let data = null, err = null;
  try {
    const res = await request();
    if (res.ok) data = await res.json();
    else err = await errorText(res, res.statusText);
  } catch (_) { err = 'Couldn’t reach the server'; }
  if (_loadSeq.get(id) !== n) return null;
  if (err) { loadFailed.add(id); onError?.(err); return null; }
  loadFailed.delete(id);
  noteDataFresh();
  store[id] = { ...data, _at: Date.now() };
  _saveSchedCache();
  return store[id];
}

// el.startEdit() edits el in place while canEdit(); Enter commits, Escape or no change restores.
function makeEditable(el, original, onCommit, canEdit = () => true, label = 'Address') {
  const restore = () => { if (el.textContent !== original()) el.textContent = original(); };
  el.startEdit = () => {
    if (!canEdit()) return;
    el.contentEditable = 'true';
    el.setAttribute('role', 'textbox'); el.setAttribute('aria-label', label);
    el.focus();
    const r = document.createRange(); r.selectNodeContents(el);
    const sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(r);
  };
  el.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); el.blur(); }
    if (e.key === 'Escape') { e.stopPropagation(); restore(); el.blur(); }
  });
  el.addEventListener('blur', () => {
    el.contentEditable = 'false';
    el.removeAttribute('role'); el.removeAttribute('aria-label');
    const v = el.textContent.trim();
    if (!v || v === original()) { restore(); return; }
    onCommit(v);
  });
}

// Whether a text field or editable inside `el` has focus.
function isEditingIn(el) {
  const ae = document.activeElement;
  return el.contains(ae) && (ae.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(ae.tagName));
}

// Whether the click that follows ended a drag of the sheet (js/sheet.js), and so is no tap.
let _dragged = false;
function tookDrag() { const d = _dragged; _dragged = false; return d; }

// ── State ─────────────────────────────────────────────────────────────────────
let cars           = [];
let homes          = [];         // [{id, lat, lon, address, collection_day?}]
let carSchedules   = {};         // car id -> /check response
let homeSchedules  = {};         // home id -> /check-home response
let regions        = {};         // region key -> /api/cities entry
let placing        = null;       // {kind: 'car' | 'home', editId (null: a new one)}
let _selectedId    = null;       // the open car or home
let _region        = null;       // region under the map center
let map            = null;
const START_WAIT_MS  = 8000;     // the longest startup waits on /api/cities or /api/me
const REGION_RADIUS  = 1;        // degrees from a region's nearest city
const STREET_READ_ZOOM = 13;     // the target reads one street from here
const PLACE_ZOOM     = 15;       // placing: zoomed in to a curb
const AREA_ZOOM      = 10;       // below: city names instead of streets (the tiles' minzoom)
const isShort = () => window.matchMedia('(max-height: 500px)').matches;  // a phone on its side
const isDesktop = () => window.matchMedia('(min-width: 768px), (orientation: landscape) and (max-height: 500px)').matches;  // = styles.css

// Key of the region of the city whose box is nearest (lat, lon) within `radius` degrees; else null.
function nearestRegion(lat, lon, radius = Infinity) {
  const out = (lo, v, hi) => Math.max(lo - v, 0, v - hi);
  let best = null, bestD = radius ** 2;
  for (const [key, r] of Object.entries(regions)) {
    const { lat: y, lon: x } = r.center;
    for (const [s, w, n, e] of r.boxes || [[y, x, y, x]]) {  // none in a copy stored by an older version
      const d = out(s, lat, n) ** 2 + out(w, lon, e) ** 2;
      if (d < bestD) { bestD = d; best = key; }
    }
  }
  return best;
}
function regionAt(lat, lon) { return nearestRegion(lat, lon, REGION_RADIUS); }

// The region's clock {y, m, d, min} now or at `when` (`tz` when the region has none).
function regionNow(regionKey, when, tz) { return BroomUrgency.nowForTimeZone(regions[regionKey]?.tz || tz, when); }

// A city's no-sweep holidays from /cities, else `own` (a /check answer's).
function sweepSkip(regionKey, city, own) {
  return BroomUrgency.holidaySkip(regions[regionKey]?.holidays?.[city] || own, 'sweeping');
}
function schedSkip(sched) { return sched ? sweepSkip(sched.region || _region, sched.city, sched.holidays) : null; }
// "Nov 22".
const monthDay = p => BroomUrgency.dayLabel(p).replace(/^\S+ /, '');
// An expired date list: "No dates after Dec 23", else "No 2027 dates yet".
function noDatesText(entries, now) {
  const last = BroomUrgency.lastDate(BroomUrgency.entries(entries));
  return last && last.y >= now.y ? `No dates after ${monthDay(last)}` : `No ${now.y} dates yet`;
}
function cityName(city) {
  for (const r of Object.values(regions)) if (r.cities?.[city]) return r.cities[city];
  return '';
}

// ── DOM ───────────────────────────────────────────────────────────────────────
const mapDiv          = document.getElementById('map');
const carsPanel       = document.getElementById('cars-panel');
const itemList        = document.getElementById('item-list');  // cars, then homes
const sheet           = document.getElementById('sheet');
const savedSummary    = document.getElementById('saved-summary');

// iPhone home-screen app: the exact screen height (viewport units can come up short) and corner radius.
if (navigator.standalone && /iPhone/.test(navigator.userAgent)) {
  const _landscape = window.matchMedia('(orientation: landscape)');
  const setAppH = () => document.documentElement.style.setProperty('--app-h',
    (_landscape.matches ? Math.min(screen.width, screen.height) : Math.max(screen.width, screen.height)) + 'px');
  setAppH();
  _landscape.addEventListener('change', setAppH);
  // Screen corner radius (pt) by screen size, community-measured.
  const SCREEN_CORNER = { '375x812': 41.5, '414x896': 41.5, '420x912': 62, '402x874': 62, '440x956': 62, '393x852': 55, '430x932': 55,
                          '428x926': 53.33, '390x844': 47.33 };
  const r = SCREEN_CORNER[[screen.width, screen.height].sort((a, b) => a - b).join('x')];
  if (r) document.documentElement.style.setProperty('--screen-r', r + 'px');
}
