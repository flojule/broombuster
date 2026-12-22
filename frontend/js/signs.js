// ── Street card: the street at the target, its sweeping per side, then its rules ──
const signsEl = document.getElementById('signs');
let _signsKey = '';

// One side's entries as lines [{days, time}]: one per set of days, its times in order.
function sourceLines(entries, now) {
  const byDays = new Map();  // days (+ '|' when untimed: kept apart) -> times
  for (const l of BroomUrgency.formatScheduleSide(entries, now)) {
    const i = l.lastIndexOf(' · '), key = i < 0 ? `${l}|` : l.slice(0, i);
    if (!byDays.has(key)) byDays.set(key, []);
    if (i >= 0) byDays.get(key).push(l.slice(i + 3));
  }
  const start = t => BroomUrgency.timeWindow(t)?.[0] ?? 1440;
  return [...byDays].map(([key, ts]) => ({ days: key.replace(/\|$/, ''),
    time: tidyTimes(ts.sort((a, b) => start(a) - start(b)).join(', ')),
  }));
}

// A compass side name ("Southwest") -> [east, south]; null if none.
function _compassVector(label) {
  const l = String(label).toLowerCase();
  const v = [(l.includes('east') ? 1 : 0) - (l.includes('west') ? 1 : 0),
             (l.includes('south') ? 1 : 0) - (l.includes('north') ? 1 : 0)];
  return v[0] || v[1] ? v : null;
}

// [east, south] -> "North", "Southwest", ...
const _COMPASS = ['East', 'Southeast', 'South', 'Southwest', 'West', 'Northwest', 'North', 'Northeast'];
function _compassName([dx, dy]) {
  return _COMPASS[(Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) + 8) % 8];
}

// [even, odd] side names: the data's, else by compass where each side lies, else Even / Odd.
function sideNames(f) {
  const p = f.properties;
  if (p.side_even) return [p.side_even, p.side_odd || 'Odd'];
  const ev = _evenSideDirection(f);
  return ev ? [_compassName(ev), _compassName([-ev[0], -ev[1]])] : ['Even', 'Odd'];
}

// Where the even side lies, as [east, south]; null if unknown.
function _evenSideDirection(f) {
  const p = f.properties, d = 'even_left' in p && nearestSegment(f, map.project(map.getCenter()))?.geo;
  if (d) {
    const left = [d[1], -d[0]];  // left of travel, y pointing down (south)
    return p.even_left ? left : [-left[0], -left[1]];
  }
  return p.side_even ? _compassVector(p.side_even) : null;
}
// The first side (north or west) is listed first and has color a, the other color b, everywhere.
const _isFirst = name => !/^(South|East)/.test(name);
// [index in [even, odd], color] per side, first side first.
const _sides = evenFirst => evenFirst ? [[0, 'a'], [1, 'b']] : [[1, 'a'], [0, 'b']];
const sideOrder = ([even]) => _sides(_isFirst(even));
// Whether a tile line's even side is the first, by its end-to-end bearing; kept per feature, as painted.
const _evenFirst = new Map();
function evenFirst(f) {
  if (_evenFirst.has(f.id)) return _evenFirst.get(f.id);
  const p = f.properties, c = f.geometry.type === 'LineString' ? f.geometry.coordinates : f.geometry.coordinates[0];
  const [x0, y0] = c[0], [x1, y1] = c[c.length - 1], left = [y0 - y1, (x0 - x1) * Math.cos(y0 * Math.PI / 180)];
  const first = _isFirst(p.side_even || _compassName(p.even_left ? left : [-left[0], -left[1]]));
  _evenFirst.set(f.id, first);
  return first;
}

// A rule's row: its glyph, the rule in a few words.
function _ruleHTML({ color, mark, text, detail, said }) {
  return `<div class="sc-row">${markHTML({ color, mark })}<span class="sr-only">${esc(said)}</span>`
       + `<span class="sc-text" aria-hidden="true">${esc(text)}${detail ? ` <span class="sc-detail">${_keepTimes(esc(detail))}</span>` : ''}</span></div>`;
}
// Escaped text with each time range kept on one line.
const _keepTimes = html => html.replace(_RANGE, t => `<span class="sc-time">${t}</span>`);

// A side's color as its curb on the map: red today, amber tomorrow, else light, by side.
const curbColor = (u, hue) => isSoon(u) || u === 'none' || !hue ? `var(--line-${u})` : `var(--side-${hue}-light)`;

// How long one can park on a side: {u, text}. "Clear until" only when every sweep's day is known.
function sideVerdict({ entries, lines, rows }, now, skip) {
  const U = BroomUrgency, u = entries.length ? U.checkDaySweeping(entries, now, skip) : 'none';
  if (u === 'check') return { u, text: 'Check sign' };
  if (u === 'none' || !lines.length) return { u: 'none', text: u !== 'none' && U.seasonOver(entries, now) ? 'Season over' : 'No sweeping' };
  if (u === 'today') {
    const { state, at } = U.sweepDeadline(entries, now, skip);
    return { u, text: state === 'running' ? 'Sweeping now' : !at ? 'Today'
      : `${at !== 'midnight' && U.sweptLaterToday(entries, now, skip) ? 'Today' : 'Tonight'} ${at}` };
  }
  const w = clearUntilWords(...rows, now, skip, entries);
  if (u === 'tomorrow') return { u, text: `Tomorrow${w?.at || ''}` };
  return { u, text: w ? entries.some(e => U.unknownReason(e.code, now)) ? w.long.replace('Clear until', 'Sweeps') : w.long : 'Clear' };
}

// A side's row: its curb's color, its name, the verdict; opened, its posted schedule under it.
function _sideHTML({ lines, entries, side, tag, hue, verdict: { u, text } }, now) {
  const detail = lines.length ? lines.map(l => `${l.days} ${l.time}`.trim()) : u === 'check' ? [noDatesText(entries, now)] : [];
  return `<div class="sc-row sc-side-row"><i class="sc-bar" style="background:${curbColor(u, hue)}" aria-hidden="true"></i>`
       + (tag ? `<span class="sc-side" aria-hidden="true">${esc(tag)}</span>` : '')
       + `<span class="sr-only">${esc([side, text, ...detail].join(', '))}</span>`
       + `<span class="sc-text" aria-hidden="true"><b class="sc-verdict"${isSoon(u) ? ` style="color:var(--urg-${u})"` : ''}>${esc(text)}</b>`
       + (_signsOpen ? detail.map(d => `<span class="sc-detail sc-x">${_keepTimes(esc(d))}</span>`).join('') : '') + '</span></div>';
}

// Opened: the next seven days, as in the calendar.
function _weekHTML(secs, now, skip) {
  const U = BroomUrgency, end = U.addDays(now, 6);
  const swept = secs.map(s => ({ hue: s.hue, days: sweepDayMap(s.rows, now, end, skip) }));
  const days = Array.from({ length: 7 }, (_, i) => {
    const d = U.addDays(now, i);
    return `<span${i ? '' : ' class="wk-now"'}><small>${U.WEEKDAYS[U.weekday(d)][0]}</small><b>${d.d}</b>${barsHTML(swept, U.dayKey(d))}</span>`;
  });
  return `<div class="sc-week sc-x" aria-hidden="true">${days.join('')}</div>`;
}

// {short, long} "Clear until Thu 9AM" from the next sweep within 60 days, "Season over", or null.
function clearUntilWords(even, odd, now, skip, entries) {
  const todayK = BroomUrgency.dayKey(now);
  let day = BroomUrgency.sweepDays(even, odd, now, BroomUrgency.addDays(now, 60), skip)
    .find(d => BroomUrgency.dayKey(d) > todayK);
  if (!day) return BroomUrgency.seasonOver(entries, now) ? { short: 'Season over', long: 'Season over' } : null;
  const starts = day.items.map(it => BroomUrgency.timeWindow(it.time)?.[0]).filter(m => m != null);
  const at = starts.length ? ` ${BroomUrgency.clockText(Math.min(...starts))}` : '';
  if (at === ' midnight') day = BroomUrgency.addDays(day, -1);
  const far = BroomUrgency.diffDays(now, day) >= 7;
  const wd = far ? BroomUrgency.dayLabel(day) : BroomUrgency.WEEKDAYS[BroomUrgency.weekday(day)];
  const short = far ? monthDay(day) : wd;
  return { short: `Clear until ${short}`, long: `Clear until ${wd}${at}`, at };
}

// A rule's glyph (i-<kind>).
function markHTML({ color, mark }) {
  return `<i class="sc-mark sc-glyph sc-${mark}" style="--k:${esc(color)}" aria-hidden="true">${icon(mark)}</i>`;
}

// Rule glyph colors, as street signs (styles.css --rule-*).
const _MARK = {
  permit: 'var(--rule-allow)',  // when the area has no color of its own
  limit:  'var(--rule-allow)',
  meter:  'var(--rule-meter)',
  winter: 'var(--rule-snow)',
  ban:    'var(--rule-ban)',
};

// A rule as a row: the mark of its kind, the rule in a few words.
function _ruleRow(r) {
  const { text, detail } = ruleText(r);
  const kind = r.theme === 'meters' ? 'meter' : r.theme === 'winter' ? 'winter' : r.theme === 'closures' ? 'ban'
    : r.theme === 'ev' ? 'ev' : r.theme === 'markets' ? 'market'
    : /^Permit (area|zone) /.test(text) ? 'permit' : /\b(h|min) limit$/.test(text) ? 'limit' : 'ban';
  return { mark: kind, color: (kind === 'permit' || kind === 'ev' || kind === 'market') && r.color || _MARK[kind], text, detail, said: detail ? `${text}: ${detail}` : text };
}

// Rules at the target per ~10 m spot: fetched once the map stops, kept RULES_TTL_MS.
const RULES_ZOOM = 14;
const RULES_STREET_M = 25;  // rules show within this distance of a street
const _rulesCache = new Map();  // "lat,lon" -> [rules ([] while loading), fetched at]
let _rulesTimer = 0;
function _spotKey() {
  const c = map.getCenter();
  return `${c.lat.toFixed(4)},${c.lng.toFixed(4)}`;
}
function targetRules(live) {
  if (!map || map.getZoom() < RULES_ZOOM) return [];
  const key = _spotKey(), hit = _rulesCache.get(key);
  if (hit && Date.now() - hit[1] < RULES_TTL_MS) return hit[0];
  clearTimeout(_rulesTimer);
  if (live) return [];
  _rulesTimer = setTimeout(async () => {
    _rulesCache.delete(key);  // re-inserted last (LRU)
    _rulesCache.set(key, [[], Date.now()]);
    if (_rulesCache.size > 200) _rulesCache.delete(_rulesCache.keys().next().value);
    const [lat, lon] = key.split(',');
    const q = new URLSearchParams({ lat, lon, kind: 'car', geocode: 'false' });
    if (_tilesRegion) q.set('region', _tilesRegion);
    try {
      const res = await fetch('/api/rules?' + q);
      if (!res.ok) throw new Error(res.statusText);
      _rulesCache.set(key, [(await res.json()).rules || [], Date.now()]);
    } catch (_) { _rulesCache.delete(key); return; }
    if (_spotKey() === key) renderSigns(_signsFeature, false);
  }, 250);
  return hit ? hit[0] : [];
}

// A tile feature's {sides: [{entries, rows, lines}] (even, odd), same}, memoized per schedule and minute.
const _sidesMemo = new Map();
function _tileSides(p, now) {
  const key = `${_tilesRegion}|${p.city}|${p.sched}|${BroomUrgency.dayKey(now)}|${now.min}`;
  let hit = _sidesMemo.get(key);
  if (!hit) {
    const raw = tileEntries(p);
    const sides = ['even', 'odd'].map(s => {
      const entries = raw.filter(e => e.side === s);
      return { entries, rows: entries.map(e => [e.code, e.desc || '', e.time || '']), lines: sourceLines(entries, now) };
    });
    hit = { sides, same: JSON.stringify(sides[0].lines) === JSON.stringify(sides[1].lines) };
    if (_sidesMemo.size >= 64) _sidesMemo.delete(_sidesMemo.keys().next().value);
    _sidesMemo.set(key, hit);
  }
  return hit;
}

// The street's sections: one, or one per side, first side first, each with its color and verdict.
function streetSections(f, now = regionNow(_tilesRegion)) {
  const p = f.properties, { sides, same } = _tileSides(p, now), skip = sweepSkip(_tilesRegion, p.city);
  const zone = p.render_type === 'polygon', names = sideNames(f);
  const secs = zone || same
    ? [{ ...sides[0], entries: [...sides[0].entries, ...sides[1].entries], rows: [sides[0].rows, sides[1].rows],
         side: zone ? 'Zone' : 'Both sides', tag: zone ? '' : 'Both', hue: zone ? '' : 'ab' }]
    : _sides(evenFirst(f)).map(([i, hue]) => ({ ...sides[i], hue, rows: i ? [[], sides[i].rows] : [sides[i].rows, []], key: ['even', 'odd'][i],
                                   side: `${names[i]} side`, tag: names[i] }));
  return secs.map(s => ({ ...s, verdict: sideVerdict(s, now, skip) }));
}

// The server's rules at the target, near a street only; while moving, only those already fetched.
function _serverRules(p, live) {
  if (live) {
    clearTimeout(_rulesTimer);
    const hit = map && map.getZoom() >= RULES_ZOOM && _rulesCache.get(_spotKey());
    if (!hit || !hit[0].length) return [];
  }
  return p || streetNear(RULES_STREET_M) !== false ? targetRules(live) : [];
}

// The card: how long each side stays clear; opened by a tap: schedules, seven days, rules.
// f: the feature at the target (null: none); live: the map is moving (no new lookups).
let _signsFeature = null, _signsOpen = false;
function renderSigns(f, live = false) {
  _signsFeature = f;
  const p = f?.properties, now = p && _tilesRegion ? regionNow(_tilesRegion) : null;
  const skip = now && sweepSkip(_tilesRegion, p.city), secs = now ? streetSections(f, now) : [];
  // A marker first, then the server's rules, then the map's areas of the themes those lack.
  const seen = new Set(), server = _serverRules(p, live), themes = new Set(server.map(r => r.theme));
  const rules = [...overlayMarkersAtTarget(), ...server, ...overlayAreasAtTarget().filter(r => !themes.has(r.theme))]
    .filter(r => r.label && !seen.has(r.label) && seen.add(r.label)).slice(0, 4).map(_ruleRow);
  // Closed, a ban keeps its row; the other rules show as glyphs beside the name.
  const always = r => !secs.length || r.mark === 'ban', folded = rules.filter(r => !always(r));
  const street = p && p.street !== 'N/A' ? p.street : '';
  const head = secs.length
    ? `<div class="sc-head"><span class="sc-street">${esc(street || 'Zone')}</span>${_signsOpen ? '' : folded.map(markHTML).join('')}`
      + `<button class="sc-more" aria-expanded="${_signsOpen}" aria-label="Street details">${icon('chevron-right')}</button></div>` : '';
  const html = secs.length || rules.length
    ? `<div class="sc">${head}${secs.map(s => _sideHTML(s, now)).join('')}${_signsOpen && secs.length ? _weekHTML(secs, now, skip) : ''}`
      + `${rules.filter(always).map(_ruleHTML).join('')}${_signsOpen && folded.length ? `<div class="sc-x">${folded.map(_ruleHTML).join('')}</div>` : ''}</div>`
    : '';
  if (html !== _signsKey) {
    _signsKey = html;
    _showSigns(html);
    signsEl.setAttribute('aria-label', street ? `${street}, at the target` : 'Street at the target');
  }
  // Screen readers hear the street, its sides and first rules once the map stops.
  const said = [street, ...secs.map(s => `${s.side}: ${s.verdict.text}`), ...rules.map(r => r.said)].filter(Boolean).slice(0, 5).join('. ');
  if (!live && signsLive.textContent !== said) signsLive.textContent = said;
}
signsEl.addEventListener('click', e => {
  if (!e.target.closest('.sc') || !signsEl.querySelector('.sc-more')) return;
  _signsOpen = !_signsOpen;
  renderSigns(_signsFeature);
  applyMapInsets();
});
const signsLive = document.getElementById('signs-live');

// A new card fades in; none fades the last out, then hides it.
let _signsOutTimer = 0;
function _showSigns(html) {
  clearTimeout(_signsOutTimer);
  if (html) {
    const appearing = signsEl.hidden || signsEl.classList.contains('sc-out');
    const had = signsEl.contains(document.activeElement);
    signsEl.innerHTML = html;
    signsEl.hidden = false;
    if (had) signsEl.querySelector('.sc-more')?.focus();
    signsEl.classList.remove('sc-out');
    if (appearing) restartAnim(signsEl, 'sc-in');
    fitSigns();
    return;
  }
  if (signsEl.hidden) return;
  signsEl.classList.remove('sc-in');
  signsEl.classList.add('sc-out');
  _signsOutTimer = setTimeout(() => {
    signsEl.hidden = true;
    signsEl.innerHTML = '';
    signsEl.classList.remove('sc-out');
    fitSigns();
  }, 150);
}

// Opened, it folds where it would reach the target; --signs-h places the connection chip under it.
let _fitRaf = 0;
function fitSigns() {
  if (!_fitRaf) _fitRaf = requestAnimationFrame(() => { _fitRaf = 0; _fitSigns(); });
}
function _fitSigns() {
  signsEl.classList.remove('compact');
  if (!signsEl.hidden && !isDesktop()) {
    const pad = mapPadding(), h = document.getElementById('map-container').clientHeight;
    const targetTop = pad.top + (h - pad.top - pad.bottom) / 2 - 14;
    signsEl.classList.toggle('compact', signsEl.offsetTop + signsEl.offsetHeight > targetTop);
  }
  document.documentElement.style.setProperty('--signs-h', (signsEl.hidden ? 0 : signsEl.offsetHeight + 6) + 'px');
}
window.addEventListener('resize', fitSigns);
