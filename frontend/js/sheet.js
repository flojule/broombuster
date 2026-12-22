// ── Sheet: Calendar | Saved | Settings, over the bar (js/bar.js) ─────────────
// Phone: closed to the bar (hidden) or open. Desktop: a left panel (styles.css), always open.
const grabber = document.getElementById('sheet-grabber'), tabsEl = document.getElementById('tabs');
const TABS = ['calendar', 'saved', 'settings'];
let _tab = 'calendar';
let _detent = 'hidden';  // or 'open'
let _compact = false;  // placing: lowered to the bar

const OPEN_MAX = 0.6;         // open: at most this much of the screen...
const OPEN_FOUR_WEEKS = 0.72; // ...or four weeks when they fit in this much
const BAR_H = 56;             // px: the closed sheet (styles.css)
// Each detent's height (px); open fits whole calendar weeks.
function detentHeights() {
  const H = document.getElementById('app-screen').clientHeight, fit = calFit(), four = fit.weeks(4);
  return { hidden: BAR_H, open: four <= H * OPEN_FOUR_WEEKS ? Math.max(four, fit.round(H * OPEN_MAX)) : fit.round(H * OPEN_MAX) };
}
const _shown = () => _compact ? 'hidden' : _detent;

// A detent the user picks also lifts the lowered placing sheet.
function setDetent(d) {
  _detent = d;
  _compact = false;
  applySheet();
}
const lowerSheet = () => setDetent('hidden');
function setCompact(on) {
  _compact = on;
  applySheet();
}

// The sheet's gap to the screen's edges, open or hidden (styles.css #sheet-probe).
const sheetProbe = document.getElementById('sheet-probe');
const sheetGap = (hidden = _shown() === 'hidden') => {
  const r = sheetProbe.getBoundingClientRect();
  return hidden ? r.height : r.width;
};
// --m: 0 open, 1 hidden, in between while dragged (styles.css draws from it).
function _setMorph(m) {
  sheet.style.setProperty('--m', m);
  sheet.classList.toggle('retracted', m > 0.99);
}

function applySheet(animate = true) {
  const desk = isDesktop();
  if (desk) {
    _stopSettle();
    _setMorph(0);
    sheet.style.height = '';
  } else {
    const to = detentHeights()[_shown()];
    if (animate && sheet.style.height) _settle(to);
    else { _stopSettle(); _setMorph(_shown() === 'hidden' ? 1 : 0); sheet.style.height = to + 'px'; }
  }
  renderBar();
  applyMapInsets();
}

// The map's padding for the sheet, so the target is the middle of the map left free.
const SIGNS_ROOM = 76;  // px under the controls' top kept clear for the street card (phone)
function mapPadding() {
  const desk = isDesktop(), h = !desk && detentHeights();
  // A phone on its side: the target moves under the opened street card.
  const under = isShort() && _signsOpen && !signsEl.hidden
    ? Math.min(signsEl.offsetTop + signsEl.offsetHeight, document.getElementById('app-screen').clientHeight - 60) : 0;
  return { top: desk ? under : document.getElementById('map-ctrl').offsetTop + SIGNS_ROOM, right: 0, left: desk ? sheet.offsetLeft + sheet.offsetWidth : 0,
           bottom: desk ? 0 : h[_shown()] + sheetGap() };
}
function applyMapInsets(animate = true) {
  const pad = mapPadding();
  const box = document.getElementById('map-container').style;
  box.setProperty('--pad-l', pad.left + 'px');
  box.setProperty('--pad-y', pad.bottom - pad.top + 'px');
  if (!map) return;
  const cur = map.getPadding();
  if (cur.left !== pad.left || cur.top !== pad.top || cur.bottom !== pad.bottom) map.easeTo({ padding: pad, duration: animate ? 400 : 0 });
  fitSigns();
}

// ── Dragging (phone): follows the finger, then settles on a detent ───────────
// While moving it is laid out once at its tallest; transforms and clip paths draw the rest.
const FLICK_V = 0.4;     // px/ms: a release at least this fast is a flick
const VEL_WINDOW = 100;  // ms of samples for the release speed
const RB_C = 0.55, RB_L = 120;  // rubber band: give per px pulled, and the most (px)
const _rubber = d => RB_C * d / (1 + RB_C * d / RB_L);
let _drag = null;
function _dragBegin(y, t) { _drag = { y0: y, samples: [{ y, t }], moved: false }; _dragged = false; }
// --m for a shown height: 1 at hidden, 0 from MORPH_PX above it.
const MORPH_PX = 160;
const _morphAt = (h, height) => Math.min(1, Math.max(0, 1 - (height - h.hidden) / MORPH_PX));
let _geo = null;  // px gaps, bar inset and screen corner radius, read as a move starts
function _readGeo() {
  const open = sheetGap(false), hid = sheetGap(true);
  return { open, hid, tbIn: parseFloat(getComputedStyle(sheet).getPropertyValue('--tb-in')), screenR: hid + 28 };
}
// --sheet-h places toasts over the sheet at rest; they ride on it while it moves.
const toastsEl = document.getElementById('toast-container');
let _sheetH = 0;
function _setSheetH(px) {
  _sheetH = px;
  document.documentElement.style.setProperty('--sheet-h', px + 'px');
}
// Draws the sheet at `height` while laid out at `max`.
function _show(height, max, h) {
  const g = _geo, m = _morphAt(h, height);
  const r = (g.hid - g.open) * m;                                  // the sheet's gap, past the open one
  const gb = g.open + g.tbIn + (g.hid - g.open - g.tbIn) * m;      // the bar's gap to the screen
  const c = gb - g.open - g.tbIn;                                  // the bar, inside its open box
  const shown = Math.max(height, h.hidden), sink = h.hidden - Math.min(height, h.hidden), dy = max - shown;
  const rs = g.screenR - g.open - r, rt = Math.min(32, rs);
  sheet.style.transform = `translateY(${dy - r + sink}px)`;
  sheet.style.clipPath = `inset(0 ${r}px ${dy}px ${r}px round ${rt}px ${rt}px ${rs}px ${rs}px)`;
  bar.style.transform = `translateY(${r - dy}px)`;
  bar.style.clipPath = c > 0.01 ? `inset(${c}px round ${g.screenR - gb}px)` : '';
  _setMorph(m);
  toastsEl.style.transform = `translateY(${_sheetH - (g.open + r + shown - sink)}px)`;
}
function _moveBegin(max) {
  _geo = _readGeo();
  sheet.classList.add('dragging');
  sheet.style.height = max + 'px';
}
function _moveEnd(height) {
  sheet.style.height = height + 'px';
  sheet.style.transform = sheet.style.clipPath = bar.style.transform = bar.style.clipPath = toastsEl.style.transform = '';
  void sheet.offsetHeight;
  sheet.classList.remove('dragging');
}
// Follows the finger once it has moved 5 px; returns whether this is a drag.
function _dragTo(y, t) {
  if (!_drag) return false;
  if (!_drag.moved && Math.abs(y - _drag.y0) < 5) return false;
  if (!_drag.moved) {
    _drag.moved = true;
    _stopSettle();  // caught mid-settle: the drag starts where the sheet is
    _drag.h0 = sheet.offsetHeight;
    _drag.h = detentHeights();
    _drag.top = Math.max(_drag.h0, _drag.h.open);
    _drag.max = Math.ceil(_drag.top + RB_L);
    _moveBegin(_drag.max);
  }
  const h = _drag.h, raw = _drag.h0 + _drag.y0 - y;
  const height = _drag.height = raw > _drag.top ? _drag.top + _rubber(raw - _drag.top)
    : raw < h.hidden ? h.hidden - _rubber(h.hidden - raw) : raw;
  _show(height, _drag.max, h);
  const s = _drag.samples;
  s.push({ y, t });
  while (s.length > 2 && t - s[1].t > VEL_WINDOW) s.shift();
  return true;
}
// Release speed (px/ms, up positive) over the last VEL_WINDOW ms.
function _releaseV(now) {
  const s = _drag.samples.filter(p => now - p.t <= VEL_WINDOW);
  if (s.length < 2) return 0;
  const a = s[0], b = s[s.length - 1];
  return b.t > a.t ? (a.y - b.y) / (b.t - a.t) : 0;
}
function _dragEnd() {
  if (!_drag) return;
  _dragged = _drag.moved;
  if (_drag.moved) {
    const h = _drag.h, v = _releaseV(performance.now()), at = _drag.height;
    const up = Math.abs(v) >= FLICK_V ? v > 0 : at + v * 200 > (h.open + h.hidden) / 2;
    _settleV = v;  // the settle starts at the finger's speed
    _settleFrom = { height: at, max: _drag.max };
    _drag = null;
    setDetent(up ? 'open' : 'hidden');
    _settleFrom = null;
    return;
  }
  _drag = null;
}

// ── Settling: a critically damped spring from the finger's speed, never overshooting ──
const SETTLE_W = 0.018;  // 1/ms: the spring's rate at rest
let _settling = null;    // {raf, height} while settling
let _settleV = 0, _settleFrom = null;  // set by _dragEnd for the settle it starts
function _settle(to) {
  const h = detentHeights(), m1 = _shown() === 'hidden' ? 1 : 0;
  const from = _settleFrom ? _settleFrom.height : _settling ? _settling.height : sheet.offsetHeight;
  const max0 = _settleFrom ? _settleFrom.max : _settling ? parseFloat(sheet.style.height) : from;
  if (_settling) { cancelAnimationFrame(_settling.raf); _settling = null; }
  if (Math.abs(to - from) < 1 || reduceMotion.matches) {
    _moveEnd(to);
    _setMorph(m1);
    return;
  }
  const max = Math.max(max0, from, to), A = to - from;
  const v0 = _settleFrom ? _settleV : SETTLE_W * A, w = A * v0 > 0 ? Math.max(SETTLE_W, v0 / A) : SETTLE_W, B = w * A - v0;
  _moveBegin(max);
  // Toasts go straight to where the sheet is heading.
  _setSheetH(to + sheetGap(m1 === 1));
  const st = _settling = { raf: 0, height: from };
  let t0 = null;
  const step = now => {
    if (t0 === null) t0 = now - 1000 / 60;  // the first frame shows one frame's motion
    const t = now - t0, e = Math.exp(-w * t);
    let x = to - (A + B * t) * e;
    const v = (w * (A + B * t) - B) * e;
    if ((Math.abs(to - x) < 0.5 && Math.abs(v) < 0.02) || t > 1000) {
      _settling = null;
      _moveEnd(to);
      _setMorph(m1);
      return;
    }
    st.height = x = Math.min(max, x);
    _show(x, max, h);
    st.raf = requestAnimationFrame(step);
  };
  _show(from, max, h);
  st.raf = requestAnimationFrame(step);
}
function _stopSettle() {
  if (!_settling) return;
  cancelAnimationFrame(_settling.raf);
  const at = Math.max(BAR_H, Math.round(_settling.height));
  _settling = null;
  _moveEnd(at);
}

// Grabber, bar, tabs and headers; the pointer is captured once it moves, so a tap stays a click.
let _dragEl = null;  // the one pressed; its moves are heard on the window, as a fast mouse leaves it at once
for (const el of [grabber, bar, tabsEl, ...document.querySelectorAll('.tab-head')]) {
  el.addEventListener('pointerdown', e => {
    _dragged = false;
    if (isDesktop() || e.button > 0) return;
    if (placing || e.target.closest('.tab-head :is(button, [contenteditable="true"])')) return;
    _dragEl = el;
    _dragBegin(e.clientY, e.timeStamp);
  });
}
window.addEventListener('pointermove', e => {
  const was = _drag?.moved;
  if (_dragEl && _dragTo(e.clientY, e.timeStamp) && !was) _dragEl.setPointerCapture(e.pointerId);
});
for (const type of ['pointerup', 'pointercancel']) {
  window.addEventListener(type, () => {
    if (!_dragEl) return;
    _dragEl = null;
    _dragEnd();
  });
}
grabber.addEventListener('click', () => {
  if (tookDrag()) return;
  setDetent('hidden');
  bar.querySelector('[data-act="menu"]')?.focus();
});

// Content pulls the sheet down once scrolled to its top (decided on the first move); the calendar's weeks scroll.
function _contentMovesSheet(c, dy) {
  return dy > 0 && c.body.scrollTop <= 0 && (c.body.id !== 'ic-cal' || c.wds);
}
let _content = null;  // { body, x0, y0, wds: began on the weekday row, sheet: null (undecided) | bool }
for (const body of document.querySelectorAll('.tab-body')) {
  body.addEventListener('touchstart', e => {
    _content = null;
    if (isDesktop() || e.touches.length !== 1 || _drag || e.target.closest('[contenteditable="true"], input')) return;
    _content = { body, x0: e.touches[0].clientX, y0: e.touches[0].clientY, wds: !!e.target.closest('.cal-wds'), sheet: null };
  }, { passive: true });
  body.addEventListener('touchmove', e => {
    const c = _content;
    if (!c || c.body !== body) return;
    const p = e.touches[0], dx = p.clientX - c.x0, dy = p.clientY - c.y0;
    if (c.sheet === false) {
      if (!c.scrolls || !e.cancelable || body.scrollTop > 0 || p.clientY <= c.yPrev) { c.yPrev = p.clientY; return; }
      c.sheet = true;  // scrolled back to the top and still pulling down
      _dragBegin(p.clientY, e.timeStamp);
    }
    if (c.sheet === null) {
      if (Math.hypot(dx, dy) < 6) return;
      const vertical = Math.abs(dy) > Math.abs(dx);
      c.sheet = vertical && _contentMovesSheet(c, dy);
      c.scrolls = vertical && !c.sheet && body.id !== 'ic-cal';
      c.yPrev = p.clientY;
      if (!c.sheet) return;
      _dragBegin(c.y0, e.timeStamp);
    }
    e.preventDefault();
    _dragTo(p.clientY, e.timeStamp);
  }, { passive: false });
  const end = () => { if (_content?.sheet) _dragEnd(); _content = null; };
  body.addEventListener('touchend', end);
  body.addEventListener('touchcancel', end);
}

// ── Tabs ──────────────────────────────────────────────────────────────────────
// Leaving Saved closes an open item.
function showTab(name) {
  if (name !== 'saved') clearSelection();
  if (name !== _tab && !sheet.classList.contains('retracted')) restartAnim(document.getElementById('tab-' + name), 'tab-in');
  _tab = name;
  for (const b of tabsEl.querySelectorAll('[role="tab"]')) {
    const on = b.dataset.tab === name;
    b.setAttribute('aria-selected', String(on));
    b.tabIndex = on ? 0 : -1;
  }
  for (const t of TABS) document.getElementById('tab-' + t).hidden = t !== name;
  if (name === 'calendar') calShown();
  applySheet();
  if (name === 'settings') renderAccountSection();
}
// Tapping the open tab goes to its start: Saved's list, the calendar's today, the top.
function _tabHome(name) {
  if (name === 'saved' && _selectedId) { clearSelection(); return; }
  if (name === 'calendar') { calToday(); return; }
  document.querySelector(`#tab-${name} .tab-body`).scrollTo({ top: 0, behavior: reduceMotion.matches ? 'auto' : 'smooth' });
}
tabsEl.addEventListener('click', e => {
  const b = e.target.closest('[data-tab]');
  if (tookDrag() || !b) return;
  if (b.dataset.tab === _tab) _tabHome(_tab);
  else showTab(b.dataset.tab);
});
tabsEl.addEventListener('keydown', e => {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const next = TABS[(TABS.indexOf(_tab) + step + TABS.length) % TABS.length];
  showTab(next);
  document.getElementById('tb-' + next).focus();
});

// A tab body's scroll edge fades once it is scrolled.
sheet.addEventListener('scroll', e => {
  if (e.target.classList?.contains('tab-body')) e.target.classList.toggle('scrolled', e.target.scrollTop > 0);
}, { capture: true, passive: true });

// A drag that starts on the sheet stays with it (the map listens on the whole window).
sheet.addEventListener('touchmove', e => e.stopPropagation(), { passive: true });

// The sheet's top lifts toasts (not while it moves: _settle sets it).
new ResizeObserver(() => requestAnimationFrame(() => {
  if (_drag?.moved || _settling) return;
  _setSheetH(isDesktop() ? 0 : sheet.offsetHeight + sheetGap());
})).observe(sheet);
window.addEventListener('resize', () => applySheet(false));
