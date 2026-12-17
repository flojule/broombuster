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

// The drawing direction [dx, dy] of the street at the target: on screen, or [east, south] when `geo`.
function _streetDirection(f, geo = false) {
  const n = nearestSegment(f, map.project(map.getCenter()));
  return n ? (geo ? n.geo : n.dir) : null;
}

// A compass side name ("Southwest") -> [east, south]; null if none.
function _compassVector(label) {
  const l = String(label).toLowerCase();
  const v = [(l.includes('east') ? 1 : 0) - (l.includes('west') ? 1 : 0),
             (l.includes('south') ? 1 : 0) - (l.includes('north') ? 1 : 0)];
  return v[0] || v[1] ? v : null;
}

// [dx, dy] (y down) turned `deg` clockwise on screen.
function _turn([x, y], deg) {
  const a = deg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
  return [x * c - y * s, x * s + y * c];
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
  const ev = _evenSideDirection(f, true);
  return ev ? [_compassName(ev), _compassName([-ev[0], -ev[1]])] : ['Even', 'Odd'];
}

// Where the even side lies, on screen or by compass (`geo`); null if unknown.
function _evenSideDirection(f, geo = false) {
  const p = f.properties;
  if ('even_left' in p) {
    const d = _streetDirection(f, geo);
    if (d) {
      const left = [d[1], -d[0]];  // left of travel, y pointing down (south)
      return p.even_left ? left : [-left[0], -left[1]];
    }
  }
  const v = p.side_even ? _compassVector(p.side_even) : null;
  return v && !geo ? _turn(v, -map.getBearing()) : v;  // north turns with the map
}

// A card row: mark, side, text, detail, badge; `said` for screen readers; `cont` rows continue a side.
function _rowHTML({ divider, cont, side, ghost, when, color, mark, text, detail = '', said }) {
  if (divider) return '<hr class="sc-rule">';
  return `<div class="sc-row${cont ? ' sc-cont' : ''}">${markHTML({ color, mark })}`
       + (side === undefined ? '' : `<span class="sc-side${ghost ? ' ghost' : ''}" aria-hidden="true">${esc(side)}</span>`)
       + `<span class="sr-only">${esc(said || `${text} ${detail}`.trim())}</span>`
       + `<span class="sc-text" aria-hidden="true">${esc(text)}${detail ? ` <span class="sc-detail">${_keepTimes(esc(detail))}</span>` : ''}</span>`
       + `${when ? _whenBadge(when, true) : ''}</div>`;
}
// Escaped text with each time range kept on one line.
const _keepTimes = html => html.replace(_RANGE, t => `<span class="sc-time">${t}</span>`);

function _sideUrgency({ entries }, now, skip) {
  return entries.length ? BroomUrgency.checkDaySweeping(entries, now, skip) : 'none';
}

// A side's sweeping rows in its line color; when the sides differ the first names the side and its badge.
function _sweepRows(sec, now, skip) {
  const { lines, side, tag, entries } = sec, u = _sideUrgency(sec, now, skip), soon = isSoon(u);
  const color = `var(--line-${lines.length ? u : u === 'check' ? 'check' : 'none'})`;
  const first = { mark: 'bar', color, ...(tag ? { side: tag, when: soon && whenOf(entries, now, skip) } : {}) };
  const more = { mark: 'bar', color, cont: true, ...(tag ? { side: tag, ghost: true } : {}) };
  if (!lines.length) {  // none, or none left
    const text = !entries.length ? 'No sweeping' : u === 'check' ? noDatesText(entries, now)
      : BroomUrgency.seasonOver(entries, now) ? 'Season over' : 'No sweeping';
    return [{ ...first, text, said: `${side}: ${text.toLowerCase()}` }];
  }
  return lines.map((l, i) => ({
    ...(i ? more : first),
    text: l.days, detail: l.time, said: `${side}: ${!i && soon ? `swept ${(first.when?.text || u).toLowerCase()}; ` : ''}sweeping ${l.days} ${l.time}`.trim(),
  }));
}

// The badge beside the street's name when its sides are alike.
function _whenHTML(secs, now, skip) {
  if (secs.length !== 1) return '';
  return isSoon(_sideUrgency(secs[0], now, skip)) ? _whenBadge(whenOf(secs[0].entries, now, skip)) : '';
}
// The badge {u, text}; `said`: the row already says it.
function _whenBadge({ u, text }, said = false) {
  return `<b class="sc-when" style="background:var(--urg-${u}-bg)"${said ? ' aria-hidden="true"' : ''}>${esc(text)}</b>`;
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
  return { short: `Clear until ${short}`, long: `Clear until ${wd}${at}` };
}

// A mark: a bar (sweeping) in its color, or a rule's glyph (i-<kind>).
function markHTML({ color, mark }) {
  if (mark === 'bar') return `<i class="sc-mark sc-bar" style="background:${esc(color)}" aria-hidden="true"></i>`;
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
    hit = { sides, same: JSON.stringify(sides[0].lines) === JSON.stringify(sides[1].lines), rows: new Map() };
    if (_sidesMemo.size >= 64) _sidesMemo.delete(_sidesMemo.keys().next().value);
    _sidesMemo.set(key, hit);
  }
  return hit;
}

// The street's sections (one, or one per side, higher on screen first) and their card rows.
function _streetRows(f, now, skip) {
  const p = f.properties, memo = _tileSides(p, now), { sides, same } = memo;
  let secs, order = '';
  if (p.render_type === 'polygon' || same) {
    secs = [{ ...sides[0], entries: [...sides[0].entries, ...sides[1].entries], rows: [sides[0].rows, sides[1].rows],
              side: p.render_type === 'polygon' ? 'Zone' : 'Both sides', tag: '' }];
  } else {
    const ev = _evenSideDirection(f), names = sideNames(f);
    secs = sides.map((s, i) => ({ ...s, rows: i ? [[], s.rows] : [s.rows, []], side: `${names[i]} side`, tag: names[i] }));
    if (ev && (Math.abs(ev[1]) >= Math.abs(ev[0]) ? ev[1] > 0 : ev[0] > 0)) secs.reverse();
    order = secs.map(s => s.tag).join('|');
  }
  if (!memo.rows.has(order)) memo.rows.set(order, secs.flatMap(s => _sweepRows(s, now, skip)));
  return { secs, rows: memo.rows.get(order) };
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

// f: the feature at the target (null: none); live: the map is moving (no new lookups).
let _signsFeature = null;
function renderSigns(f, live = false) {
  _signsFeature = f;
  const p = f?.properties;
  const now = p && _tilesRegion ? regionNow(_tilesRegion) : null;
  const skip = p && _tilesRegion ? sweepSkip(_tilesRegion, p.city) : null;
  const { secs, rows: sweep } = now ? _streetRows(f, now, skip) : { secs: [], rows: [] };
  // A marker first, then the server's rules, then the map's areas of the themes those lack.
  const seen = new Set(), server = _serverRules(p, live), themes = new Set(server.map(r => r.theme));
  const rules = [...overlayMarkersAtTarget(), ...server, ...overlayAreasAtTarget().filter(r => !themes.has(r.theme))]
    .filter(r => r.label && !seen.has(r.label) && seen.add(r.label)).slice(0, 4);
  const rows = [...sweep, ...(rules.length ? [...(secs.length ? [{ divider: true }] : []), ...rules.map(_ruleRow)] : [])];
  const street = p && p.street !== 'N/A' ? p.street : '';
  const broom = secs.length ? markHTML({ mark: 'broom', color: 'var(--muted)' }) : '';
  const html = rows.length
    ? `<div class="sc">${street || secs.length ? `<div class="sc-head">${broom}<span class="sc-street">${esc(street)}</span>${_whenHTML(secs, now, skip)}</div>` : ''}`
      + `${rows.map(_rowHTML).join('')}</div>`
    : '';
  if (html !== _signsKey) {
    _signsKey = html;
    _showSigns(html);
    signsEl.setAttribute('aria-label', street ? `${street}, at the target` : 'Street at the target');
  }
  if (placing && !live) _placeBannerStreet(f);
  // Screen readers hear the street and its first rows once the map stops.
  const said = rows.length ? [street, ...rows.filter(r => r.said).slice(0, 3).map(r => r.said)].filter(Boolean).join('. ') : '';
  if (!live && signsLive.textContent !== said) signsLive.textContent = said;
}
const signsLive = document.getElementById('signs-live');

// A new card fades in; none fades the last out, then hides it.
let _signsOutTimer = 0;
function _showSigns(html) {
  clearTimeout(_signsOutTimer);
  if (html) {
    const appearing = signsEl.hidden || signsEl.classList.contains('sc-out');
    signsEl.innerHTML = html;
    signsEl.hidden = false;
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

// {u, text}: "Today", "Tonight 12AM" (only tomorrow's early sweep is left) or "Tomorrow".
function whenOf(entries, now, skip) {
  const u = BroomUrgency.checkDaySweeping(entries, now, skip);
  if (u !== 'today' || BroomUrgency.sweptLaterToday(entries, now, skip)) return { u, text: URGENCY[u].short };
  const d = BroomUrgency.sweepDeadline(entries, now, skip);
  return { u, text: d?.at ? `Tonight ${d.at === 'midnight' ? '12AM' : d.at}` : 'Tonight' };
}

// The card keeps its first rows when it would reach the target; --signs-h places Save car and toasts above it.
let _fitRaf = 0;
function fitSigns() {
  if (!_fitRaf) _fitRaf = requestAnimationFrame(() => { _fitRaf = 0; _fitSigns(); });
}
function _fitSigns() {
  signsEl.classList.remove('compact');
  const box = signsEl.hidden ? null : signsEl.getBoundingClientRect();
  if (box && !isDesktop()) {
    const area = document.getElementById('map-container').getBoundingClientRect();
    const targetBottom = area.top + (area.height - mapPadding().bottom) / 2 + 14;
    if (box.top < targetBottom) signsEl.classList.add('compact');
  }
  const h = signsEl.hidden ? 0 : signsEl.offsetHeight + 6;
  document.documentElement.style.setProperty('--signs-h', h + 'px');
}
window.addEventListener('resize', fitSigns);

// Placing: the banner names the street at the target ("On Valencia St"), or says there is none.
function _placeBannerStreet(f) {
  const el = placeBannerText.querySelector('.pb-street');
  if (!el) return;
  const street = f?.properties?.street;
  const text = map && map.getZoom() < PLACE_ZOOM ? 'Zoom in'
    : f ? (street && street !== 'N/A' ? `On ${street}` : 'On a zone') : 'No street here';
  if (el.textContent !== text) el.textContent = text;
}
