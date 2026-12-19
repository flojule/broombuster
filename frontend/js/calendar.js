// ── Calendar tab: the target's street days, cars' sweeps, homes' pickups, holidays ──
const { addDays: _ymdAdd, dayKey: _ymdKey, dayLabel: _dayLabel, WEEKDAYS } = BroomUrgency;
// Whether week rows start on Sunday (the region's custom).
function _sunday() {
  const c = map?.getCenter(), key = _tilesRegion || _region || (c && nearestRegion(c.lat, c.lng));
  return BroomUrgency.sundayFirst(regions[key]?.tz);
}
const _col = p => BroomUrgency.weekColumn(p, _sunday());
const _MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
                 'August', 'September', 'October', 'November', 'December'];

function calNow() { return regionNow(_tilesRegion || _region); }

// day key -> text for sweep days in [start, end]; `side`: one side only (a car's).
function sweepDayMap(sched, start, end, side = null) {
  const out = new Map();
  if (!sched) return out;
  for (const day of BroomUrgency.sweepDays(sched.schedule_even, sched.schedule_odd, start, end, schedSkip(sched))) {
    const items = side ? day.items.filter(it => it.side === side) : day.items;
    if (items.length) out.set(_ymdKey(day), tidyTimes(BroomUrgency.dayText(items, sched.side_labels, !!side)));
  }
  return out;
}
function _keyDay(k) { return { y: Math.floor(k / 10000), m: Math.floor(k / 100) % 100, d: k % 100 }; }

// A /check-shaped schedule for the street at the target.
function pointerSched(f) {
  const props = f?.properties;
  if (!props || !_tilesRegion) return null;
  const { sides } = _tileSides(props, regionNow(_tilesRegion));
  return { schedule_even: sides[0].rows, schedule_odd: sides[1].rows, region: _tilesRegion, city: props.city,
           side_labels: sideNames(f) };
}

// day key -> "Trash, Compost" for a home's pickup days in [start, end].
function pickupDayMap(sched, start, end) {
  const out = new Map(), lo = _ymdKey(start), hi = _ymdKey(end);
  for (const [stream, dates] of Object.entries(sched?.pickups || {})) {
    for (const iso of dates) {
      const k = _ymdKey(BroomUrgency.parseIso(iso));
      if (k >= lo && k <= hi) out.set(k, out.has(k) ? `${out.get(k)}, ${stream}` : stream);
    }
  }
  return out;
}

// day key -> "Veterans Day (Oakland)" for the schedules' cities; `daytime`: daytime-only holidays.
function holidayDayMap(scheds, daytime = false) {
  const out = new Map();
  for (const s of scheds) {
    const skip = schedSkip(s);
    const name = s.city ? cityName(s.city) : '';
    for (const [k, h] of Object.entries((daytime ? skip?.daytime : skip) || {})) {
      const text = name ? `${h} (${name})` : h;
      if (!out.has(Number(k))) out.set(Number(k), text);
      else if (!out.get(Number(k)).includes(text)) out.set(Number(k), `${out.get(Number(k))}; ${text}`);
    }
  }
  return out;
}

// The calendar's day maps for [start, end]: the street, each car, each home, holidays.
function calLayers(ptrSched, start, end) {
  const carScheds = cars.map(c => carSchedules[c.id]).filter(Boolean);
  return {
    ptr: sweepDayMap(ptrSched, start, end),
    cars: cars.flatMap(car => carSchedules[car.id]
      ? [{ car, color: carColor(car),
           days: sweepDayMap(carSchedules[car.id], start, end, carSide(car)) }]
      : []),
    homes: homes.flatMap(home => homeSchedules[home.id]
      ? [{ home, days: pickupDayMap(homeSchedules[home.id], start, end) }] : []),
    hol: holidayDayMap([ptrSched, ...carScheds].filter(Boolean)),
    savedHol: holidayDayMap(carScheds),
    savedHolDay: holidayDayMap(carScheds, true),
  };
}

function _dotsHTML(layers, k) {
  const dots = layers.cars.filter(l => l.days.has(k))
    .map(l => `<span class="cal-dot cal-round" style="background:${esc(l.color)}"></span>`)
    .concat(layers.homes.filter(l => l.days.has(k))
      .map(() => `<span class="cal-dot cal-square" style="background:var(--home)"></span>`)).join('');
  return `<span class="cal-dots">${dots}</span>`;
}

// That day's cars' sweeps and homes' pickups: [{mark, name, what, text, ended}].
function _dayLines(layers, k) {
  const line = (mark, name, what, ended = false) => ({ mark, name, what, text: `${name} · ${what}`, ended });
  return [
    ...layers.cars.filter(l => l.days.has(k)).map(l => line(
      `<i class="cal-key cal-round" style="background:${esc(l.color)}"></i>`,
      l.car.name, l.days.get(k) || 'Sweeping',
      // Ended: today's sweep is over.
      k === _ymdKey(schedNow(carSchedules[l.car.id]))
        && !BroomUrgency.sweptLaterToday(_sweepEntries(l.car), schedNow(carSchedules[l.car.id]), schedSkip(carSchedules[l.car.id])))),
    ...layers.homes.filter(l => l.days.has(k)).map(l => line(
      `<i class="cal-key cal-square" style="background:var(--home)"></i>`,
      itemName(l.home), `Trash day: ${l.days.get(k).toLowerCase()}`))];
}

// A day's screen reader label.
function _dayAria(layers, k, p, today) {
  return [_dayLabel(p) + (k === _ymdKey(today) ? ', today' : ''),
          layers.ptr.has(k) ? `street sweeping ${layers.ptr.get(k)}` : '',
          layers.hol.has(k) ? `no sweeping: ${layers.hol.get(k)}` : '',
          layers.savedHolDay.has(k) ? `no daytime sweeping: ${layers.savedHolDay.get(k)}` : '',
          ..._dayLines(layers, k).map(l => l.text + (l.ended ? ', ended' : ''))].filter(Boolean).join('; ');
}

// A street day's class: red today (or tonight), amber tomorrow, else a bar.
function _streetCls(layers, k, today) {
  if (!layers.ptr.has(k)) return '';
  if (k === _ymdKey(today)) return 'sw-day' + (_ptrUrg === 'today' && !_ptrTonight ? ' sw-now' : '');
  return 'sw-day' + (k === _ymdKey(_ymdAdd(today, 1)) ? (_ptrTonight ? ' sw-now' : ' sw-next') : '');
}

// One window of days, 8 weeks back to over a year ahead; week rows are built CAL_MORE past those in view.
const CAL_WEEKS = 70;
const CAL_MORE = 8;
function _calRange(today) {
  const back = _ymdAdd(today, -56);
  const start = _ymdAdd(back, -_col(back));  // the first day of a week row
  return { start, end: _ymdAdd(start, CAL_WEEKS * 7 - 1) };
}
function _dayIdx(range, p) {
  return BroomUrgency.diffDays(range.start, p);
}

// The selected day's details: its cars, homes and holidays.
function _detailHTML(layers, sel) {
  const row = (mark, label, right, muted = false) =>
    `<div class="cal-row">${mark}<span class="cal-rl">${label}</span><span class="cal-rr${muted ? ' muted' : ''}">${right}</span></div>`;
  const ended = '<span class="tag muted">Ended</span>';
  const lines = _dayLines(layers, sel);
  const rows = [
    ...lines.map(l => row(l.mark, esc(l.name), esc(l.what) + (l.ended ? ` ${ended}` : ''), l.ended)),
    ...[[layers.hol, 'No sweeping', '<s class="cal-key cal-key-hol" aria-hidden="true">1</s>'], [layers.savedHolDay, 'No daytime sweeping', '']]
      .filter(([m]) => m.has(sel)).map(([m, what, mark]) => row(mark, what, esc(m.get(sel)), true)),
  ];
  return `<span class="sr-only">${esc(_dayLabel(_keyDay(sel)))}</span>`
       + (rows.length ? `<div class="cal-rows">${rows.join('')}</div>` : '');
}

// Week rows [w0, w1) as day buttons; `sel`: the selected day key.
function _cellsHTML(layers, range, sel, today, w0, w1) {
  const todayK = _ymdKey(today);
  let cells = '';
  for (let i = w0 * 7; i < w1 * 7; i++) {
    const p = _ymdAdd(range.start, i), k = _ymdKey(p);
    const cls = ['cal-day', `cal-m${p.m}`, String(p.m) === icCal.dataset.m ? '' : 'cal-out', _streetCls(layers, k, today), layers.hol.has(k) ? 'cal-hol' : '',
                 k === todayK ? 'sw-today' : k < todayK ? 'cal-past' : '', k === sel ? 'cal-sel' : ''].filter(Boolean).join(' ');
    cells += `<button class="${cls}" data-cal-day="${k}" aria-label="${esc(_dayAria(layers, k, p, today))}"`
           + ` aria-pressed="${k === sel}" tabindex="${k === sel ? 0 : -1}">`
           + (p.d === 1 ? `<i class="cal-mo">${_MONTHS[p.m - 1].slice(0, 3)}</i>` : '')
           + `<span class="cal-n">${p.d}</span>${_dotsHTML(layers, k)}<i class="cal-bar"></i></button>`;
  }
  return cells;
}
function calendarHTML(layers, range, sel, today, weeks) {
  const wds = BroomUrgency.weekdayOrder(_sunday()).map(i => WEEKDAYS[i][0]);
  return `<div class="cal-wds" aria-hidden="true">${wds.map(w => `<span>${w}</span>`).join('')}</div>`
       + `<div class="cal-scroll"><div class="cal-grid">${_cellsHTML(layers, range, sel, today, 0, weeks)}</div></div>`
       + `<div class="cal-detail" tabindex="0" role="region" aria-label="Day details" aria-live="polite">${_detailHTML(layers, sel)}</div>`;
}

// One grid of weeks: the small sheet shows the selected week, a taller one unfolds the month.
// Small: < >, a swipe or the wheel step a week; month: the grid scrolls, < > step a month.
const tabCal = document.getElementById('tab-calendar');
const icCal  = document.getElementById('ic-cal');
// anchor: the week row at the top (fractional mid-scroll); today: the day key last rendered for.
let _cal = { expanded: null, sel: null, anchor: null, pending: false, today: null };
let _calKey = '';       // last rendered state, to skip no-op re-renders
let _ptrSched = null;   // street schedule under the target (null: none)
let _ptrUrg = null;     // its verdict now (urgency.js checkDaySweeping)
let _ptrTonight = false; // 'today' only for tomorrow's sweep after midnight
let _calRange0 = null;  // the window rendered last
let _calWeeks = 0;      // its week rows built so far
let _calLayers0 = null; // and their layers
const _schedIds = new WeakMap();
let _schedSeq = 0;

function _schedId(s) {
  if (!_schedIds.has(s)) _schedIds.set(s, ++_schedSeq);
  return _schedIds.get(s);
}

const _scroller = () => icCal.querySelector('.cal-scroll');
const CAL_ROW = 43;  // px: a 40 px row + the 3 px gap (styles.css .cal-grid)
function _scrollTo(el, row, smooth) {
  _calGrow(Math.ceil(row) + 6 + CAL_MORE);
  el.scrollTo({ top: row * CAL_ROW, behavior: smooth && !reduceMotion.matches ? 'smooth' : 'auto' });
}
// Builds the week rows up to `upto`, appended (the scroll stays put).
function _calGrow(upto) {
  const n = Math.min(CAL_WEEKS, upto), grid = icCal.querySelector('.cal-grid');
  if (!_calRange0 || !grid || n <= _calWeeks) return;
  _calLayers0 = calLayers(_ptrSched, _calRange0.start, _ymdAdd(_calRange0.start, n * 7 - 1));
  grid.insertAdjacentHTML('beforeend', _cellsHTML(_calLayers0, _calRange0, _cal.sel, calNow(), _calWeeks, n));
  _calWeeks = n;
}
const _weekOf = (range, k) => Math.floor(_dayIdx(range, _keyDay(k)) / 7);
// Desktop: the week row holding the 1st of day k's month.
const _monthRow = (range, k) => _weekOf(range, Math.floor(k / 100) * 100 + 1);

// Phone sheet heights showing whole weeks and the day details: {small, weeks(n), round(h)}; null until measured.
let _calChrome = null;  // {base: the sheet besides the grid and details, detail}
function calFit() {
  if (!_calChrome) return null;
  const { base, detail } = _calChrome, weeks = n => base + detail + n * CAL_ROW - 3;
  return { small: weeks(1), weeks,
           round: h => weeks(Math.max(1, Math.floor((h - base - detail + 3) / CAL_ROW))) };
}
// While the sheet moves: the grid as tall as the shown sheet, at most the medium detent's (no weeks it then drops).
function calShowHeight(shown, medium) {
  const s = _scroller();
  if (!s || !_calChrome) return;
  const on = shown != null;
  s.style.flex = on ? 'none' : '';
  s.style.height = on ? Math.max(40, Math.min(shown, medium) - _calChrome.base - _calChrome.detail) + 'px' : '';
}
// Measured once the sheet has settled.
function measureCalChrome() {
  const el = _scroller(), det = icCal.querySelector('.cal-detail');
  if (isDesktop() || !el || !det || sheet.classList.contains('dragging') || sheet.classList.contains('retracted')) return;
  if (sheet.style.height && Math.abs(sheet.offsetHeight - parseFloat(sheet.style.height)) > 1) return;
  const detail = det.offsetHeight + parseFloat(getComputedStyle(det).marginTop);
  const base = sheet.offsetHeight - icCal.clientHeight + (icCal.scrollHeight - el.offsetHeight - detail);
  if (_calChrome && Math.abs(_calChrome.base - base) < 2 && Math.abs(_calChrome.detail - detail) < 2) return;
  _calChrome = { base, detail };
  applySheet();
}

// The small sheet's week is .cal-on (the others hide once folded); those a drag up reveals are .cal-near.
let _weekOn = [], _weekNear = [];
function _markWeek(el, pitch, top) {
  const kids = el.firstElementChild.children, a = Math.floor(top / pitch + .02), b = Math.ceil(top / pitch - .02);
  const fit = calFit();
  const below = _cal.expanded ? 0 : fit ? Math.ceil((detentHeights().medium - fit.small) / CAL_ROW) + 1 : 5;
  const row = (r0, r1) => { const out = []; for (let i = r0 * 7; i < (r1 + 1) * 7 && i < kids.length; i++) out.push(kids[i]); return out; };
  const mark = (cls, was, now) => {
    for (const k of was) if (!now.includes(k)) k.classList.remove(cls);
    for (const k of now) k.classList.add(cls);
    return now;
  };
  _weekOn = mark('cal-on', _weekOn, row(a, b));
  _weekNear = mark('cal-near', _weekNear, below ? row(b + 1, b + below) : []);
}

// Header title: the selected day's month (small), else the top week's (desktop: the third week's).
function updateCalTitle() {
  const el = _scroller(), t = document.getElementById('ic-month');
  if (!el || !_calRange0) return;
  const top = el.scrollTop, pos = Math.round(top / CAL_ROW);
  _cal.anchor = top / CAL_ROW;
  if (pos + 6 + CAL_MORE / 2 > _calWeeks) _calGrow(pos + 6 + CAL_MORE);
  _markWeek(el, CAL_ROW, top);
  const mid = !_cal.expanded && _cal.sel != null ? _keyDay(_cal.sel)
    : _ymdAdd(_calRange0.start, (pos + (isDesktop() ? 2 : 0)) * 7 + 3);
  const key = `${mid.y}-${mid.m}-${t.clientWidth}`;
  if (t.dataset.key === key) return;
  t.dataset.key = key; t.dataset.y = mid.y; t.dataset.m = mid.m;
  icCal.dataset.m = mid.m;  // other months' days are muted (.cal-out)
  for (const d of icCal.querySelectorAll('.cal-day')) d.classList.toggle('cal-out', !d.classList.contains(`cal-m${mid.m}`));
  // The longest form that fits ("September 2026", "Sep 2026", then without this year).
  const M = _MONTHS[mid.m - 1], forms = [`${M} ${mid.y}`, `${M.slice(0, 3)} ${mid.y}`];
  if (mid.y === calNow().y) forms.push(M, M.slice(0, 3));
  for (const f of forms) { t.textContent = f; if (t.scrollWidth <= t.clientWidth) break; }
}

// Renders what reads the street at the target (f; undefined: look it up): the card, the glow and,
// unless `live` (the map moving), the calendar.
function renderTargetInfo(f, live = false) {
  if (f === undefined) f = _centerFeature();
  const props = f?.properties || null;
  renderSigns(f, live);
  setActiveFeature(f ? f.id : null);
  if (live) return;
  const lines = props ? tileSchedLines(props) : [];
  const today = calNow(), todayK = _ymdKey(today);
  if (_cal.sel == null) _cal.sel = todayK;
  _ptrSched = lines.length ? pointerSched(f) : null;
  const ptrEntries = _ptrSched ? BroomUrgency.entries([..._ptrSched.schedule_even, ..._ptrSched.schedule_odd]) : [];
  _ptrUrg = _ptrSched ? BroomUrgency.checkDaySweeping(ptrEntries, today, schedSkip(_ptrSched)) : null;
  _ptrTonight = _ptrUrg === 'today' && !BroomUrgency.sweptLaterToday(ptrEntries, today, schedSkip(_ptrSched));
  const carSig = cars.map((c, i) => `${c.id}:${c.name}:${i}:${carSide(c) || ''}:${sweepUrgency(c)}:${carSchedules[c.id] ? _schedId(carSchedules[c.id]) : 0}`).join(',');
  const homeSig = homes.map(h => `${h.id}:${itemName(h)}:${homeSchedules[h.id] ? _schedId(homeSchedules[h.id]) : 0}`).join(',');
  const key = [_ptrSched ? `${props.city}:${props.sched}:${_ptrSched.side_labels}:${_ptrUrg}:${_ptrTonight}` : '',
               carSig, homeSig, todayK, _sunday()].join('|');
  if (key === _calKey) return;
  _calKey = key;

  const range = _calRange(today);
  // A new day: the selection follows today, the rows on screen keep their dates.
  if (_calRange0 && _cal.today != null && _cal.today !== todayK) {
    if (_cal.sel === _cal.today) _cal.sel = todayK;
    if (_cal.anchor != null) _cal.anchor = Math.max(0, Math.round(_cal.anchor + _dayIdx(range, _calRange0.start) / 7));
  }
  _cal.today = todayK;
  _calRange0 = range;
  if (_cal.anchor == null) _cal.anchor = _anchorFor(range, today);
  _calWeeks = Math.min(CAL_WEEKS, Math.max(Math.ceil(_cal.anchor) + 6, _weekOf(range, _cal.sel) + 1) + CAL_MORE);
  const layers = _calLayers0 = calLayers(_ptrSched, range.start, _ymdAdd(range.start, _calWeeks * 7 - 1));
  const hadFocus = icCal.contains(document.activeElement);
  icCal.innerHTML = calendarHTML(layers, range, _cal.sel, today, _calWeeks);
  _restoreScroll();
  updateCalTitle();
  if (hadFocus) icCal.querySelector('.cal-sel')?.focus({ preventScroll: true });
  measureCalChrome();
}
// Back to the remembered week row; a hidden tab waits until it shows (calShown).
function _restoreScroll() {
  const el = _scroller();
  _cal.pending = !el.clientHeight;
  if (!_cal.pending) _scrollTo(el, _cal.anchor, false);
}

// The default top row: the selected week (phone) or its month (desktop).
function _anchorFor(range, today) {
  const k = _ymdKey(_cal.sel ? _keyDay(_cal.sel) : today);
  return isDesktop() ? _monthRow(range, k) : _weekOf(range, k);
}

// The month view on (the sheet past small) or off: folding scrolls the selected week to the top.
let _foldTimer = 0;
function calSetExpanded(on) {
  if (_cal.expanded === on) return;
  const first = _cal.expanded === null;
  _cal.expanded = on;
  icCal.classList.toggle('cal-small', !on);
  clearTimeout(_foldTimer);
  if (on) icCal.classList.remove('cal-folded');
  else _foldTimer = setTimeout(() => icCal.classList.toggle('cal-folded', !_cal.expanded), first ? 0 : 450);
  for (const b of tabCal.querySelectorAll('[data-cal-nav]')) {
    b.setAttribute('aria-label', `${b.dataset.calNav < 0 ? 'Previous' : 'Next'} ${on ? 'month' : 'week'}`);
  }
  const el = _scroller();
  if (!on && !first && el && _calRange0 && _cal.sel) _scrollTo(el, _weekOf(_calRange0, _cal.sel), true);
}

// Selects a day in place: its ring, the grid's Tab stop, the details and the title.
function selectCalDay(k) {
  _cal.sel = k;
  if (_calRange0) _calGrow(_weekOf(_calRange0, k) + 1 + CAL_MORE);
  for (const b of icCal.querySelectorAll('.cal-sel')) { b.classList.remove('cal-sel'); b.setAttribute('aria-pressed', 'false'); b.tabIndex = -1; }
  const b = icCal.querySelector(`[data-cal-day="${k}"]`);
  b?.classList.add('cal-sel');
  b?.setAttribute('aria-pressed', 'true');
  if (b) b.tabIndex = 0;
  const det = icCal.querySelector('.cal-detail');
  if (det && _calLayers0) det.innerHTML = _detailHTML(_calLayers0, k);
  if (!_cal.expanded) updateCalTitle();
}

// < >: a week (the selection with it) on the small sheet, else a month; false past the window's ends.
function calStep(dir, smooth = true) {
  const el = _scroller(), t = document.getElementById('ic-month');
  if (!el || !_calRange0) return false;
  if (!_cal.expanded) {
    const i = _weekStepDay(dir);
    if (i === null) return false;
    const k = _ymdKey(_ymdAdd(_calRange0.start, i));
    selectCalDay(k);
    _scrollTo(el, _weekOf(_calRange0, k), smooth);
    return true;
  }
  const d = new Date(Date.UTC(Number(t.dataset.y), Number(t.dataset.m) - 1 + dir, 1));
  _scrollTo(el, _monthTop({ y: d.getUTCFullYear(), m: d.getUTCMonth() + 1, d: 1 }), smooth);
  return true;
}
// The day index a week step lands on from the selected day; null past the window.
function _weekStepDay(dir) {
  const i = _dayIdx(_calRange0, _keyDay(_cal.sel)) + 7 * dir;
  return i >= 0 && i < CAL_WEEKS * 7 ? i : null;
}
// The month view's top row for the month of `first` (phone: the next when the 1st is late in its week).
function _monthTop(first) {
  return Math.max(0, Math.floor(_dayIdx(_calRange0, first) / 7) + (!isDesktop() && _col(first) > 3 ? 1 : 0));
}

function calToday() {
  const today = calNow();
  selectCalDay(_ymdKey(today));
  _scrollTo(_scroller(), _anchorFor(_calRange0, today), true);
}

tabCal.addEventListener('click', e => {
  const nav = e.target.closest('[data-cal-nav]');
  if (nav) { calStep(Number(nav.dataset.calNav)); return; }
  if (e.target.closest('[data-cal-today]')) { calToday(); return; }
  const day = e.target.closest('[data-cal-day]');
  if (!day) return;
  const k = Number(day.dataset.calDay);
  selectCalDay(k);
  // A muted day of another month brings that month into view.
  if (_cal.expanded && day.classList.contains('cal-out')) _scrollTo(_scroller(), _monthTop({ ..._keyDay(k), d: 1 }), true);
});

// Arrow keys move a day or a week, Home / End to the week's ends.
icCal.addEventListener('keydown', e => {
  const day = e.target.closest?.('[data-cal-day]');
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
  if (!day || !_calRange0 || (step === undefined && e.key !== 'Home' && e.key !== 'End')) return;
  e.preventDefault();
  const i = _dayIdx(_calRange0, _keyDay(Number(day.dataset.calDay)));
  const j = step !== undefined ? i + step : e.key === 'Home' ? i - i % 7 : i - i % 7 + 6;
  if (j < 0 || j >= CAL_WEEKS * 7) return;
  const k = _ymdKey(_ymdAdd(_calRange0.start, j));
  selectCalDay(k);
  const b = icCal.querySelector(`[data-cal-day="${k}"]`);
  b?.focus({ preventScroll: true });
  const el = _scroller(), row = _weekOf(_calRange0, k), top = el.scrollTop / CAL_ROW;
  if (row < Math.floor(top) || row > Math.floor(top) + Math.max(0, Math.round(el.clientHeight / CAL_ROW) - 1)) {
    _scrollTo(el, isDesktop() ? _monthRow(_calRange0, k) : row, true);
  }
});

// Scroll events do not bubble: caught on the way down.
let _scrollRaf = 0;
tabCal.addEventListener('scroll', () => {
  if (_scrollRaf) return;
  _scrollRaf = requestAnimationFrame(() => { _scrollRaf = 0; updateCalTitle(); });
}, true);

// Small sheet: a sideways swipe steps a week (past 30% of its width or a flick); the wheel steps too.
const WEEK_SLIDE_MS = 160;
let _swipeGrid = null, _wheelAt = 0;
swipeX(icCal, () => !_cal.expanded && !isDesktop() && (_swipeGrid = icCal.querySelector('.cal-grid')),
  dx => { _swipeGrid.style.transition = 'none'; _swipeGrid.style.transform = `translateX(${dx}px)`; },
  (dx, v) => {
    const dir = dx < 0 ? 1 : -1, w = _swipeGrid.offsetWidth;
    const go = Math.abs(dx) > 0.3 * w || (Math.abs(v) >= 0.4 && Math.sign(v) === Math.sign(dx));
    _weekSlide(_swipeGrid, go && _weekStepDay(dir) !== null ? dir : 0, w);
  });
// Slides the week out toward `dir` (1: the next) and the new one in; dir 0: back in place.
function _weekSlide(grid, dir, w) {
  const ms = reduceMotion.matches ? 0 : WEEK_SLIDE_MS;
  const to = (x, t) => {
    grid.style.transition = t ? `transform ${t}ms var(--sheet-ease)` : 'none';
    grid.style.transform = `translateX(${x}px)`;
  };
  const done = () => { grid.style.transition = grid.style.transform = ''; };
  if (!dir) { to(0, ms); setTimeout(done, ms); return; }
  to(-dir * w, ms);
  setTimeout(() => {
    calStep(dir, false);
    to(dir * w, 0);
    void grid.offsetWidth;
    to(0, ms);
    setTimeout(done, ms);
  }, ms);
}
icCal.addEventListener('wheel', e => {
  if (_cal.expanded && !isDesktop()) return;
  e.preventDefault();
  const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
  if (Math.abs(d) < 4 || e.timeStamp - _wheelAt < 350) return;
  _wheelAt = e.timeStamp;
  calStep(d > 0 ? 1 : -1);
}, { passive: false });

new ResizeObserver(() => requestAnimationFrame(() => { updateCalTitle(); measureCalChrome(); })).observe(icCal);
// The tab shows again: a re-render while hidden left the grid at its top.
function calShown() {
  if (_cal.pending) _restoreScroll();
  updateCalTitle();
  measureCalChrome();
}

renderTargetInfo();
