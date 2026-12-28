// ── Toasts ────────────────────────────────────────────────────────────────────
const _toastContainer = document.getElementById('toast-container');
// opts: ms, or {ms, retry, action: {label, run}, sticky}; with Retry or sticky it stays until closed.
function showToast(msg, isError = false, opts = {}) {
  if (typeof opts === 'number') opts = { ms: opts };
  if ([..._toastContainer.children].some(t => t.dataset.msg === msg)) return;
  const el = document.createElement('div');
  el.className = 'toast' + (isError ? ' error' : '') + (opts.retry || opts.action || opts.sticky ? ' has-btn' : '')
    + (opts.retry || opts.sticky ? ' sticky' : '');
  el.dataset.msg = msg;
  el.append(Object.assign(document.createElement('span'), { textContent: msg }));
  const btn = (text, label, onClick) => {
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'toast-btn', textContent: text });
    if (label) b.setAttribute('aria-label', label);
    b.addEventListener('click', () => { el.remove(); onClick?.(); });
    el.append(b);
  };
  if (opts.retry) btn('Retry', '', opts.retry);
  if (opts.action) btn(opts.action.label, '', opts.action.run);
  if (opts.retry || opts.sticky) btn('\u00d7', 'Dismiss');
  else {
    const ms = opts.ms || (isError ? 5000 : 3100);
    el.style.animationDelay = `0s, ${(ms - 400) / 1000}s`;  // toast-in, then toast-out
    setTimeout(() => el.remove(), ms);
  }
  _toastContainer.appendChild(el);
}

// ── Connection chip: "Offline · <data age>" or "Can't reach the server" ───────
const netChip = document.getElementById('net-chip');
let _citiesFailed = false;
const DATA_AT_KEY = 'bb_data_at';  // when the server last answered with data
function noteDataFresh() { _store(DATA_AT_KEY, String(Date.now())); }
// "9:30PM" today, else "Nov 22", on the region clock; '' when never.
function dataAgeText() {
  const at = Number(_read(DATA_AT_KEY));
  if (!at) return '';
  const then = regionNow(_region, new Date(at)), now = regionNow(_region);
  return BroomUrgency.isoDay(then) === BroomUrgency.isoDay(now) ? BroomUrgency.clockText(then.min).replace('midnight', '12AM')
    : monthDay(then);
}
function updateNetChip() {
  const age = navigator.onLine ? '' : dataAgeText();
  const text = !navigator.onLine ? (age ? `Offline · ${age}` : 'Offline')
    : _citiesFailed && !Object.keys(regions).length ? 'Can’t reach the server' : '';
  if (netChip.textContent !== text) netChip.textContent = text;
  netChip.hidden = !text;
}
updateNetChip();
window.addEventListener('offline', updateNetChip);
window.addEventListener('online', () => {
  updateNetChip();
  if (_citiesFailed) loadCities();
  for (const c of cars) if (loadFailed.has(c.id)) checkCar(c);
  for (const h of homes) if (loadFailed.has(h.id)) checkHome(h.id);
  loadAlerts();
});

// Chrome's install prompt, offered once after the first save (Safari has none).
let _installPrompt = null;
window.addEventListener('beforeinstallprompt', e => { if (_read('bb_install_hint')) return; e.preventDefault(); _installPrompt = e; });
function offerInstall() {
  if (_read('bb_install_hint') || !_installPrompt) return;
  _store('bb_install_hint', '1');
  const p = _installPrompt;
  _installPrompt = null;
  showToast('Install app?', false, { ms: 10000, action: { label: 'Install', run: () => p.prompt() } });
}

// ── Menus: one open at a time, modal; closed by a pick, a tap elsewhere, Esc or Back ──
let _openMenu = null;  // {menu, anchor (null: opened at a point)}
const _clamp = (v, lo, hi) => Math.max(lo, Math.min(v, hi));
const _menuCloseT = new WeakMap();  // a closing menu's hide timer
// Opens `menu` under `anchor` (above it when there is no room) or at point `at`, inside the screen.
function openMenu(menu, anchor, at = null) {
  closeMenu();
  _openMenu = { menu, anchor };
  clearTimeout(_menuCloseT.get(menu));
  menu.classList.remove('closing');
  menu.hidden = false;
  anchor?.setAttribute('aria-expanded', 'true');
  sheet.inert = true;
  menu.style.maxHeight = anchor && !at ? Math.max(200, window.innerHeight - anchor.getBoundingClientRect().bottom - 14) + 'px' : '';
  const h = menu.offsetHeight, w = menu.offsetWidth, W = window.innerWidth, H = window.innerHeight;
  let left, top, ox, oy;
  if (at) {
    left = _clamp(at.x, 8, W - w - 8); top = _clamp(at.y, 8, H - h - 8);
    ox = at.x; oy = at.y;
  } else {
    const r = anchor.getBoundingClientRect();
    left = _clamp(r.right - w, 8, W - w - 8);
    top = r.bottom + 6 + h < H ? r.bottom + 6 : Math.max(8, r.top - h - 6);
    ox = r.left + r.width / 2; oy = r.top + r.height / 2;
  }
  menu.style.left = left + 'px';
  menu.style.top = top + 'px';
  menu.style.transformOrigin = `${ox - left}px ${oy - top}px`;
  menu.querySelector('input, button')?.focus();
  syncHistory();
}
// Returns whether a menu was open; it fades out (styles.css .pop-menu.closing), then hides.
function closeMenu(refocus = false) {
  if (!_openMenu) return false;
  const { menu, anchor } = _openMenu;
  _openMenu = null;
  menu.classList.add('closing');
  _menuCloseT.set(menu, setTimeout(() => { menu.hidden = true; menu.classList.remove('closing'); }, 120));
  anchor?.setAttribute('aria-expanded', 'false');
  sheet.inert = false;
  if (refocus) anchor?.focus();
  syncHistory();
  return true;
}
document.addEventListener('keydown', e => {
  if (!_openMenu) return;
  // Tab cycles within the menu.
  if (e.key === 'Tab') {
    const fs = [..._openMenu.menu.querySelectorAll('button, input')].filter(el => !el.disabled && el.offsetParent);
    if (!fs.length) return;
    const i = fs.indexOf(document.activeElement), j = e.shiftKey ? (i <= 0 ? fs.length - 1 : i - 1) : (i + 1) % fs.length;
    e.preventDefault();
    fs[j].focus();
    return;
  }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
  const items = [..._openMenu.menu.querySelectorAll('button')];
  if (!items.length) return;
  e.preventDefault();
  const i = items.indexOf(document.activeElement), n = items.length;
  items[{ ArrowDown: (i + 1) % n, ArrowUp: (i - 1 + n) % n, Home: 0, End: n - 1 }[e.key]].focus();
});
// `btn` toggles `menu`.
function menuButton(btn, menu, beforeOpen) {
  btn.addEventListener('click', e => {
    e.stopPropagation();
    if (_openMenu?.menu === menu) { closeMenu(); return; }
    beforeOpen?.();
    openMenu(menu, btn);
  });
}
document.addEventListener('click', e => { if (_openMenu && !_openMenu.menu.contains(e.target)) closeMenu(); });

// ── Back button: one history entry while a menu, placing or an item is open ───
let _historyQueued = false, _ownBack = false;
const _layerOpen = () => !!(_openMenu || placing || _selectedId);
function syncHistory() {
  if (_historyQueued) return;
  _historyQueued = true;
  queueMicrotask(() => {  // several changes in one step: one decision
    _historyQueued = false;
    const ours = history.state?.bb === 1;
    if (_layerOpen() && !ours) history.pushState({ bb: 1 }, '');
    else if (!_layerOpen() && ours && !_ownBack) { _ownBack = true; history.back(); }
  });
}
window.addEventListener('popstate', () => {
  if (_ownBack) { _ownBack = false; syncHistory(); return; }
  if (history.state?.bb === 1) { history.back(); return; }  // Forward onto our entry
  dismissLayer(false);
  syncHistory();
});

// ── Radio groups: one Tab stop; arrow keys check the next or previous radio ──
function radioTabs(group) {
  const rs = [...group.querySelectorAll('[role="radio"]')];
  const on = rs.find(r => r.getAttribute('aria-checked') === 'true') || rs[0];
  for (const r of rs) r.tabIndex = r === on ? 0 : -1;
}
document.addEventListener('keydown', e => {
  const r = e.target.closest?.('[role="radio"]'), g = r?.closest('[role="radiogroup"]');
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
  if (!g || !step) return;
  e.preventDefault();
  const rs = [...g.querySelectorAll('[role="radio"]')];
  const next = rs[(rs.indexOf(r) + step + rs.length) % rs.length];
  next.click();  // a group re-rendered by the click focuses its own new radio
  if (next.isConnected) next.focus();
});

// ── Confirmation dialog: resolves true on the action ─────────────────────────
const confirmDialog = document.getElementById('confirm-dialog');
function askConfirm(title, message, action) {
  confirmDialog.querySelector('#confirm-title').textContent = title;
  confirmDialog.querySelector('#confirm-msg').textContent = message;
  confirmDialog.querySelector('[value="ok"]').textContent = action;
  confirmDialog.returnValue = '';
  return new Promise(resolve => {
    // Resolved after the dialog has put focus back, so the caller can move it.
    confirmDialog.addEventListener('close', () => setTimeout(() => resolve(confirmDialog.returnValue === 'ok')), { once: true });
    confirmDialog.showModal();
    confirmDialog.querySelector('[value="cancel"]').focus();
  });
}

// ── Theme: UI and basemap together ────────────────────────────────────────────
const LIGHT_STYLE = 'https://tiles.openfreemap.org/styles/positron';
const DARK_STYLE  = 'https://tiles.openfreemap.org/styles/dark';
const _sysDark = window.matchMedia('(prefers-color-scheme: dark)');
const _themePref = () => _stored('bb_theme', ['light', 'dark'], 'auto');
const _wantDark = () => { const p = _themePref(); return p === 'auto' ? _sysDark.matches : p === 'dark'; };
let _mapStyle = _wantDark() ? DARK_STYLE : LIGHT_STYLE;
function _applyDark(on) {
  document.body.classList.toggle('dark', on);
  document.querySelector('meta[name="theme-color"]').content = getComputedStyle(document.documentElement).backgroundColor;
  const style = on ? DARK_STYLE : LIGHT_STYLE;
  if (!map || _mapStyle === style) { _mapStyle = style; return; }
  _mapStyle = style;
  // Our street and layer sources and layers carry over (themed paint re-applied): lines and
  // areas under the new basemap's labels, point markers over them.
  map.setStyle(_mapStyle, { transformStyle: (prev, next) => {
    const tuned = tuneBasemap(next), base = tuned.layers;
    if (!prev?.sources?.[TILES_SOURCE]) return tuned;
    const overlay = id => id.startsWith(LAYER_PREFIX);
    const ours = prev.layers.filter(l => ZONE_LAYERS.includes(l.id) || overlay(l.source || ''))
      .map(l => l.metadata?.bbTheme ? { ...l, paint: { ...l.paint, ...themePaint(l.metadata.bbTheme) } } : l);
    const under = ours.filter(l => l.type !== 'symbol' && l.type !== 'circle'), over = ours.filter(l => !under.includes(l));
    const at = base.findIndex(l => l.id === firstLabelLayer(base));
    const layers = at < 0 ? [...base, ...under, ...over] : [...base.slice(0, at), ...under, ...base.slice(at), ...over];
    const srcs = Object.fromEntries(Object.entries(prev.sources).filter(([k]) => k === TILES_SOURCE || k === LABELS_SOURCE || overlay(k)));
    return { ...tuned, sources: { ...tuned.sources, ...srcs }, layers };
  } });
  map.once('idle', () => { scheduleUrgencyUpdate(); remarkTarget(); });  // feature-state may be gone
}
// A Settings switch (#<name>-seg, buttons data-<name>): marks the chosen button; set() on a click.
const _seg = name => document.getElementById(name + '-seg');
function checkSeg(name, pref) {
  _seg(name).querySelectorAll('button').forEach(b => b.setAttribute('aria-checked', String(b.dataset[name] === pref)));
  radioTabs(_seg(name));
}
function onSeg(name, set) {
  _seg(name).addEventListener('click', e => {
    const b = e.target.closest('button');
    if (b) set(b.dataset[name]);
  });
}
function setThemePref(pref) {
  _store('bb_theme', pref === 'auto' ? null : pref);
  _applyDark(_wantDark());
  checkSeg('theme', pref);
}
setThemePref(_themePref());
_sysDark.addEventListener('change', () => { if (_themePref() === 'auto') _applyDark(_wantDark()); });
// Panels: glass, or solid (Safari has no prefers-reduced-transparency).
function setPanels(pref) {
  _store('bb_panels', pref === 'glass' ? null : pref);
  document.body.classList.toggle('solid', pref === 'solid');
  checkSeg('panel', pref);
}
setPanels(_stored('bb_panels', ['solid'], 'glass'));
onSeg('panel', setPanels);
onSeg('theme', setThemePref);

// ── Center target: the street the card and calendar read ─────────────────────
const _crosshair = document.getElementById('center-crosshair');

// The street line nearest the target (zoomed in to read one), else the zone there, else null.
function _centerFeature() {
  if (!map || map.getZoom() < STREET_READ_ZOOM) return null;
  const { p: c, box } = targetHits();
  const feats = box.filter(f => HOVER_LAYERS.includes(f.layer.id));
  let best = null, bestD = Infinity;
  for (const f of feats) {
    const d = nearestSegment(f, c)?.d ?? Infinity;
    if (d < bestD) { bestD = d; best = f; }
  }
  return best || feats[0] || null;
}

// Whether a street or zone is drawn within `m` meters of the target; null while unknown.
function streetNear(m) {
  if (!map || !HOVER_LAYERS.some(l => map.getLayer(l)) || !map.isSourceLoaded(TILES_SOURCE)) return null;
  const c = map.getCenter(), r = Math.min(m / metersPerPx(c.lat), 400);
  return queryNear(map.project(c), r, HOVER_LAYERS).length > 0;
}

// A line feature's segment nearest screen point c: {d (px), dir (screen), geo ([east, south]), at}; null for a zone.
function nearestSegment(f, c) {
  const g = f.geometry;
  const parts = g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : [];
  let best = null;
  for (const part of parts) {
    const pts = part.map(p => map.project(p));
    for (let i = 0; i + 1 < pts.length; i++) {
      const a = pts[i], b = pts[i + 1], dx = b.x - a.x, dy = b.y - a.y;
      const t = Math.max(0, Math.min(1, ((c.x - a.x) * dx + (c.y - a.y) * dy) / (dx * dx + dy * dy || 1)));
      const d = Math.hypot(a.x + t * dx - c.x, a.y + t * dy - c.y);
      const [p0, p1] = [part[i], part[i + 1]];
      const geo = [(p1[0] - p0[0]) * Math.cos(p0[1] * Math.PI / 180), p0[1] - p1[1]];
      if (!best || d < best.d) best = { d, dir: [dx, dy], geo, at: { x: a.x + t * dx, y: a.y + t * dy } };
    }
  }
  return best;
}

// ── Find an address: a pin there, the target on the nearest curb of its street ──
const btnSearch = document.getElementById('btn-search'), searchBox = document.getElementById('search-box');
const searchMsg = searchBox.querySelector('.search-msg');
const SNAP_M = 60;  // the address's street: within this distance of the geocoded point
let _searchPin = null;
// Open: a field over the street card. Closed by its X, Escape, a touch on the map, or leaving it empty.
function setSearch(open) {
  searchBox.classList.toggle('open', open);
  document.body.classList.toggle('searching', open);
  btnSearch.setAttribute('aria-expanded', String(open));
  if (open) { searchBox.q.focus(); searchBox.q.select(); }
  else { searchMsg.textContent = ''; searchBox.q.blur(); }
}
const closeSearch = () => { setSearch(false); btnSearch.focus(); };
btnSearch.addEventListener('click', () => setSearch(true));
document.getElementById('btn-search-close').addEventListener('click', () => { searchBox.q.value = ''; closeSearch(); });
searchBox.addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); closeSearch(); } });
mapDiv.addEventListener('pointerdown', () => { if (searchBox.classList.contains('open')) setSearch(false); });
searchBox.addEventListener('focusout', e => { if (!searchBox.contains(e.relatedTarget) && !searchBox.q.value.trim()) setSearch(false); });
searchBox.q.addEventListener('input', () => { searchMsg.textContent = ''; });
searchBox.addEventListener('submit', async e => {
  e.preventDefault();
  const q = searchBox.q.value.trim();
  if (!map) return;
  if (!q) { searchMsg.textContent = 'Type an address.'; return; }
  // In the region on the map, then anywhere.
  const c = map.getCenter(), region = map.getZoom() >= AREA_ZOOM ? _region || regionAt(c.lat, c.lng) : null;
  let hit;
  searchMsg.textContent = '';
  searchBox.classList.add('busy');
  try { hit = await geocode(q, region) || (region ? await geocode(q, null) : null); }
  catch (_) { searchMsg.textContent = 'Couldn’t look up the address. Try again.'; return; }
  finally { searchBox.classList.remove('busy'); }
  if (!searchBox.classList.contains('open')) return;  // closed while looking
  if (!hit) { searchMsg.textContent = 'Not found'; searchBox.q.select(); return; }
  searchBox.q.value = '';
  setSearch(false);
  goToAddress(hit, q);
});
function goToAddress(hit, label) {
  _searchPin = placeMarker(_searchPin, hit, () => {
    const el = document.createElement('div');
    el.className = 'pin search-pin';
    el.setAttribute('role', 'img');
    el.innerHTML = '<svg class="ic"><use class="pin-halo" href="#i-pin"/><use href="#i-pin"/></svg>';
    return el;
  });
  _searchPin.getElement().setAttribute('aria-label', label);
  _searchPin.getElement().title = label;
  map.jumpTo({ center: [hit.lon, hit.lat], zoom: 17 });
  let moved = false;  // panned by the user before the streets loaded: left there
  const onMove = e => { if (e.originalEvent) moved = true; };
  map.on('movestart', onMove);
  // Whether a street is the one the address names ("1500 Valencia St": VALENCIA).
  const words = label.toUpperCase().replace(/[^A-Z0-9 ]/g, ' ');
  const named = f => {
    const n = String(f.properties.street || '').toUpperCase().replace(/[^A-Z0-9 ]/g, ' ').split(/\s+/)
      .filter(w => w.length > 2 && !/^(ST|AVE|BLVD|STREET|AVENUE|ROAD|DRIVE|WAY|LANE|PLACE|COURT)$/.test(w));
    return n.length > 0 && n.every(w => new RegExp(`\\b${w}\\b`).test(words));
  };
  map.once('idle', () => {
    map.off('movestart', onMove);
    if (moved) return;
    const p = map.project([hit.lon, hit.lat]), r = SNAP_M / metersPerPx(hit.lat);
    let best = null;
    for (const f of queryNear(p, r, STREET_LINE_LAYERS)) {
      const n = nearestSegment(f, p);
      if (!n) continue;
      n.named = named(f);
      if (!best || n.named > best.named || (n.named === best.named && n.d < best.d)) best = n;
    }
    if (best && best.d <= r) map.easeTo({ center: map.unproject([best.at.x, best.at.y]), duration: 300 });
  });
}

document.getElementById('btn-zoom-in').addEventListener('click', () => map?.zoomIn());
document.getElementById('btn-zoom-out').addEventListener('click', () => map?.zoomOut());
const btnView = document.getElementById('btn-view'), btnNorth = document.getElementById('btn-north');

// ── The covered cities for keyboards and screen readers: a list shown when focused ──
const _cityJump = document.getElementById('city-jump');
async function fillCityJump() {
  const { features } = await (await fetch(document.getElementById('coverage').href)).json();
  const cities = features.filter(f => f.properties.name).sort((a, b) => a.properties.name.localeCompare(b.properties.name));
  _cityJump.append(...cities.map(f => new Option(f.properties.name, f.geometry.coordinates.join())));
}
_cityJump.addEventListener('change', () => {
  if (_cityJump.value) map?.flyTo({ center: _cityJump.value.split(',').map(Number), zoom: STREET_READ_ZOOM });
});

// ── "Not covered" under the target ────────────────────────────────────────────
const mapHint = document.getElementById('map-hint');
// No swept street in view once its tiles loaded (a region's circle takes in uncovered towns).
function _noStreetsInView() {
  const ids = STREET_LINE_LAYERS.filter(id => map.getLayer(id));
  return ids.length > 0 && map.areTilesLoaded() && !map.queryRenderedFeatures({ layers: ids }).length;
}
function updateMapHint() {
  let text = '';
  if (map && Object.keys(regions).length && !placing) {
    const c = map.getCenter();
    if (map.getZoom() >= AREA_ZOOM && (!regionAt(c.lat, c.lng) || _noStreetsInView())) text = 'Not covered';
  }
  if (mapHint.textContent !== text) mapHint.textContent = text;
  mapHint.hidden = !text;
}
