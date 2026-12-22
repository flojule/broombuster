// ── Per-car schedule checks ───────────────────────────────────────────────────
// `loud`: a slow server or an error shows a toast (online); else only the card shows it.
async function checkCar(car, loud = false) {
  const warmupTimer = loud && setTimeout(() => showToast('Server warming up'), 5000);
  const data = await loadSchedule(car.id, carSchedules, () => postCheck(car.lat, car.lon),
                                  loud ? msg => navigator.onLine && showToast(msg, true, { retry: () => checkCar(car, true) }) : null);
  clearTimeout(warmupTimer);
  if (data) { data._at = Date.now(); _saveSchedCache(); upgradeAddress(car, data); _confirmSide(car, data); }
  updateCarMarkers();  // re-renders the cards (data, or the Retry state)
  if (await loadRules(car)) renderCarsPanel();
}

// The side picked on the bar stands only if the server found the same street there (a corner may be another's).
const _pickedRows = {};  // car id -> the picked side's schedule rows on the map
function _confirmSide(car, sched) {
  const want = _pickedRows[car.id], key = rows => rows.map(([code, , time]) => `${code}|${time || ''}`).sort().join();
  delete _pickedRows[car.id];
  if (!want || !car.side || key(want) === key(sched[`schedule_${car.side}`])) return;
  delete car.side;
  savePrefs();
  showToast('Which side?', false, { ms: 8000, action: { label: 'Pick', run: () => cars.includes(car) && openItem(car.id) } });
}

// Rules at a car (permit area, meter, ...): id -> [{theme, label, rule, asof, city}],
// refetched when it moves and after RULES_TTL_MS. Returns whether new rules arrived.
const placeRules = {};
const _rulesAt = {};  // id -> "lat,lon@fetch time slot" the rules are for
const RULES_TTL_MS = 30 * 60 * 1000;
function forgetRules(id) { delete placeRules[id]; delete _rulesAt[id]; }
async function loadRules(car) {
  const at = `${car.lat},${car.lon}@${Math.floor(Date.now() / RULES_TTL_MS)}`;
  if (_rulesAt[car.id] === at) return false;
  _rulesAt[car.id] = at;
  const q = new URLSearchParams({ lat: car.lat, lon: car.lon });
  const region = regionAt(car.lat, car.lon);
  if (region) q.set('region', region);
  // A failure forgets only its own request (a newer one may be in flight).
  const fail = () => { if (_rulesAt[car.id] === at) delete _rulesAt[car.id]; return false; };
  try {
    const res = await fetch('/api/rules?' + q);
    if (!res.ok) return fail();
    const rules = (await res.json()).rules || [];
    if (_rulesAt[car.id] !== at) return false;  // moved meanwhile
    placeRules[car.id] = rules;
    return true;
  } catch (_) { return fail(); }
}
function rulesBlockHTML(rules) {
  if (!rules?.length) return '';
  return '<div class="sec-label">Other rules</div><div class="sec">' + rules.map(r => {
    const { text, detail } = ruleText(r);
    return `<div class="ce-rule${r.warn ? ' warn' : ''}"><b>${esc(text)}</b>${detail ? ` <span>${esc(detail)}</span>` : ''}</div>`;
  }).join('') + '</div>';
}

// /check leaves out the house number when slow to find; fetch it when flagged.
async function upgradeAddress(car, sched) {
  if (!sched?.address_pending) return;
  const q = new URLSearchParams({ lat: car.lat, lon: car.lon });
  if (sched.region) q.set('region', sched.region);
  try {
    const res = await fetch(`/api/address?${q}`);
    if (!res.ok) return;
    const { address } = await res.json();
    if (!address || carSchedules[car.id] !== sched) return;
    sched.address = address;
    sched.address_pending = false;
    renderCarsPanel();
  } catch (_) {}
}

function urgentCars() {
  const out = { today: [], tomorrow: [] };
  for (const car of cars) out[sweepUrgency(car)]?.push(car);
  return out;
}

// Each car's last /check answer with its time and position, kept for offline use.
const SCHED_KEY = 'bb_sched';
function _saveSchedCache() {
  const out = {};
  for (const c of cars) {
    const s = carSchedules[c.id];
    if (s?._at) out[c.id] = { lat: c.lat, lon: c.lon, s };
  }
  _store(SCHED_KEY, JSON.stringify(out));
}
function loadSchedCache() {
  const saved = _readJSON(SCHED_KEY) || {};
  for (const c of cars) {
    const e = saved[c.id];
    if (e && e.lat === c.lat && e.lon === c.lon && !carSchedules[c.id]) carSchedules[c.id] = e.s;
  }
}

// The user moved a car: save, show, and re-check it (the old spot's side and rules go; `side`: the new one).
function moveCar(car, lat, lon, side) {
  car.lat = lat; car.lon = lon; touchCarLocation(car);
  if (side) car.side = side; else delete car.side;
  delete carSchedules[car.id];
  forgetRules(car.id);
  savePrefs();
  updateCarMarkers();
  return checkCar(car, true);
}

// ── Placement (cars and homes): pan the target onto the spot, then the bar's button (js/bar.js) ──
let _panned = false;  // the user chose the spot in view: "Park here" stays there, not at the GPS position
// Places (or, with editId, moves) a car or home, starting at `at`, else (`here`, or a new one) where you are.
function startPlacing(editId = null, kind = 'car', at = null, here = !editId) {
  const p = placing = { kind, editId };
  if (!isDesktop()) setCompact(true);
  _crosshair.classList.add('placing');
  syncHistory();
  renderTargetInfo();
  bar.querySelector('button').focus({ preventScroll: true });
  if (!map) return;
  map.getCanvas().style.cursor = 'crosshair';
  const goHere = (lat, lon) => map.jumpTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), 17), padding: mapPadding() });
  if (at) { goHere(at.lat, at.lon); return; }
  if (!here || (_panned && map.getZoom() >= PLACE_ZOOM)) return;
  if (_here) { goHere(_here.lat, _here.lon); return; }
  // No dot yet: a fix, unless placing ended or the map moved meanwhile; without one, the spot in view.
  const c0 = map.getCenter();
  getGPS((lat, lon) => { if (placing === p && map.getCenter().distanceTo(c0) < 1) goHere(lat, lon); }, () => {});
}

function stopPlacing() {
  if (!placing) return;
  placing = null;
  _panned = false;
  _crosshair.classList.remove('placing');
  if (map) map.getCanvas().style.cursor = '';
  setCompact(false);
  syncHistory();
}

// Saves at the target; a car with the `side` picked on the bar.
function confirmPlacementAtCenter(side) {
  if (!map || !placing) return;
  if (map.getZoom() < PLACE_ZOOM) { map.easeTo({ zoom: PLACE_ZOOM + 1 }); return; }
  // A second click of a double-click lands on the map once the buttons are gone: no zoom.
  map.doubleClickZoom.disable();
  setTimeout(() => map.doubleClickZoom.enable(), 500);
  const { lat, lng } = map.getCenter();
  const { kind, editId } = placing;
  const rows = side && streetSections(_signsFeature).find(s => s.key === side)?.rows.flat();
  stopPlacing();
  if (kind === 'home') { if (editId) moveHome(editId, lat, lng); else addHome(lat, lng); return; }
  let car = cars.find(c => c.id === editId), undo;
  if (car) {
    const old = { ...car };
    _pickedRows[car.id] = rows;
    moveCar(car, lat, lng, side);
    undo = () => cars.includes(car) && moveCar(car, old.lat, old.lon, old.side);
  } else {
    car = addCar(lat, lng, side, rows);
    undo = () => cars.includes(car) && removeItem(car);
  }
  showToast(`${car.name} parked`, false, { ms: 6000, action: { label: 'Undo', run: undo } });
}

// ── "+": add a car or a home ──────────────────────────────────────────────────
const addMenu = document.getElementById('add-menu');
menuButton(btnAdd, addMenu);
addMenu.addEventListener('click', e => {
  const b = e.target.closest('[data-add]');
  if (!b) return;
  closeMenu();
  startPlacing(null, b.dataset.add);
});

// ── "...": the open item's settings, rebuilt each time it opens ───────────────
const itemMenu = document.getElementById('item-menu');
const _menuRow = (act, label, ic, danger) =>
  `<button role="menuitem" class="ctx-item${danger ? ' danger' : ''}" data-act="${act}">${icon(ic)} ${esc(label)}</button>`;
menuButton(btnItemMore, itemMenu, () => {
  const item = selectedItem(), car = cars.includes(item);
  itemMenu.innerHTML = [
    _menuRow('place', 'Set location', 'pin'),
    _menuRow('address', 'Enter address', 'search'),
    car && _menuRow('rename', 'Rename', 'pencil'),
    '<hr>',
    _menuRow('remove', 'Remove', 'trash', true),
  ].filter(Boolean).join('');
});
itemMenu.addEventListener('click', async e => {
  const act = e.target.closest('[data-act]')?.dataset.act;
  const item = selectedItem();
  if (!act || !item) return;
  closeMenu();
  const car = cars.includes(item) ? item : null, name = itemName(item);
  const entry = carsPanel.querySelector(`.car-entry[data-id="${CSS.escape(item.id)}"]`);
  if (act === 'place') startPlacing(item.id, car ? 'car' : 'home');
  else if (act === 'address') entry?.querySelector('.ce-addr').startEdit();
  else if (act === 'rename') savedTitle.startEdit();
  else if (act === 'remove') {
    if (!await askConfirm(`Remove ${name}?`, car ? 'Its location is forgotten.' : 'Its trash days are no longer shown.', 'Remove')) {
      btnItemMore.focus();
      return;
    }
    const undo = removeItem(item);
    (btnAdd.hidden ? savedSummary.querySelector('[data-add]') : btnAdd)?.focus();
    showToast(`${name} removed`, false, { ms: 6000, action: { label: 'Undo', run: () => {
      undo();
      carsPanel.querySelector(`.car-entry[data-id="${CSS.escape(item.id)}"] .ce-header`)?.focus();
    } } });
  }
});

// Removes a car or home; returns the undo (back in its place, with its schedule).
function removeItem(item) {
  const isCar = cars.includes(item), list = () => isCar ? cars : homes;
  const scheds = isCar ? carSchedules : homeSchedules, i = list().indexOf(item), sched = scheds[item.id];
  const show = () => { savePrefs(); if (isCar) updateCarMarkers(); else { updateHomeMarkers(); renderHomePanel(); } };
  list().splice(i, 1);
  delete scheds[item.id];
  show();
  return () => {
    if (list().some(x => x.id === item.id)) return;
    list().splice(Math.min(i, list().length), 0, item);
    if (sched) scheds[item.id] = sched;
    show();
    if (!sched) isCar ? checkCar(item) : checkHome(item.id);
  };
}

// ── "Add car / home here" (right-click, or a long press on touch) ─────────────
const ctxMenu = document.getElementById('ctx-menu');
let _ctxAt = null;  // {lat, lon} pressed
function openCtxMenu(lngLat, x, y) {
  _ctxAt = { lat: lngLat.lat, lon: lngLat.lng };
  openMenu(ctxMenu, null, { x, y });
}
for (const kind of ['car', 'home']) {
  document.getElementById(`ctx-add-${kind}`).addEventListener('click', () => { closeMenu(); startPlacing(null, kind, _ctxAt); });
}

// Geocodes a typed address near an item; null (with a toast) when not found.
async function findAddress(item, q) {
  try {
    const hit = await geocode(q, regionAt(item.lat, item.lon) || _region);
    if (!hit) showToast('Address not found', true);
    return hit;
  } catch (_) { showToast('Couldn’t find the address', true); return null; }
}

// A new car at (lat, lon), named "Car", "Car 1", ...
function addCar(lat, lon, side, rows) {
  const car = { id: newId(), name: defaultCarName(), lat, lon, color: nextCarColor(), ...(side ? { side } : {}) };
  _pickedRows[car.id] = rows;
  touchCarLocation(car);
  cars.push(car);
  savePrefs();
  updateCarMarkers();
  checkCar(car);
  offerInstall();
  return car;
}

function defaultCarName() {
  const used = new Set(cars.map(c => c.name));
  if (!used.has('Car')) return 'Car';
  let i = 1;
  while (used.has(`Car ${i}`)) i++;
  return `Car ${i}`;
}

// ── Cards (cars and homes share the shell) ────────────────────────────────────
// Region-local clock for a /check response.
function schedNow(sched) { return regionNow(sched?.region || _region, undefined, sched?.tz); }

// The side its owner picked, else null (both sides count).
function carSide(car) {
  return carSchedules[car.id] && (car.side === 'even' || car.side === 'odd') ? car.side : null;
}
// The car's side's schedule entries (both sides' while it is not picked).
function _sweepEntries(car) {
  const sched = carSchedules[car.id], side = carSide(car);
  return BroomUrgency.entries(side === 'even' ? sched.schedule_even : side === 'odd' ? sched.schedule_odd
    : [...sched.schedule_even, ...sched.schedule_odd]);
}
// The car's verdict on the live clock: 'today', 'tomorrow', 'check', 'safe'; null while loading.
function sweepUrgency(car) {
  const sched = carSchedules[car.id];
  if (!sched) return null;
  if (sched.covered === false) return 'check';
  return BroomUrgency.checkDaySweeping(_sweepEntries(car), schedNow(sched), schedSkip(sched));
}

// Why the car's verdict is 'check', in words: {short, long}.
function _checkWords(car) {
  const sched = carSchedules[car.id], now = schedNow(sched);
  if (sched.covered === false) {
    const n = sched.nearby_street;
    return { short: 'No data', long: n ? `No sweeping data here (nearest street: ${n.name}, ${n.m} m). Check the signs.`
                                     : 'No sweeping data here. Check the signs.' };
  }
  const expired = _sweepEntries(car).some(e => BroomUrgency.unknownReason(e.code, now) === 'expired');
  return { short: 'Check sign', long: expired ? `${noDatesText(_sweepEntries(car), now)}. Check the signs.` : 'Sweeping day: check the sign' };
}

// When to move, in words: {short (a row), long (after "Move")}; null when nothing is due.
function deadlineText(car) {
  const sched = carSchedules[car.id];
  const d = sched && sched.covered !== false && BroomUrgency.sweepDeadline(_sweepEntries(car), schedNow(sched), schedSkip(sched));
  if (!d) return null;
  if (d.state === 'running') return { short: 'Sweeping now', long: `now, sweeping until ${d.at}` };
  if (d.state === 'by') return { short: `Move by ${d.at}`, long: `by ${d.at}` };
  if (d.state === 'today') return { short: 'Today', long: 'today' };
  if (d.at === 'midnight') return { short: 'Tonight', long: 'by midnight tonight' };
  return { short: d.at ? `Tomorrow ${d.at}` : 'Tomorrow', long: d.at ? `tomorrow by ${d.at}` : 'tomorrow' };
}

// Nothing due: until when the car's side stays clear; null when none.
function clearUntilText(car) {
  const sched = carSchedules[car.id];
  if (!sched || sched.covered === false) return null;
  const side = carSide(car);
  return clearUntilWords(side === 'odd' ? [] : sched.schedule_even, side === 'even' ? [] : sched.schedule_odd,
                         schedNow(sched), schedSkip(sched), _sweepEntries(car));
}

// The verdict's words for the car's row (short) and page (long).
function carWords(car) {
  const u = sweepUrgency(car);
  if (u === 'check') return _checkWords(car);
  const dl = deadlineText(car), w = dl ? { short: dl.short, long: `Move ${dl.long}` } : clearUntilText(car);
  return w && _otherSideUnknown(car) ? { short: w.short, long: `${w.long} · other side: check the sign` } : w;
}
// Side not picked, and one side's day is only on the sign: the verdict is the other side's.
function _otherSideUnknown(car) {
  const sched = carSchedules[car.id], now = schedNow(sched);
  if (carSide(car) || !sched || sched.covered === false) return false;
  return [sched.schedule_even, sched.schedule_odd].some(r => BroomUrgency.entries(r).some(e => BroomUrgency.unknownReason(e.code, now)));
}

// Verdict: icon + short words shown, long words for screen readers (U1).
function _statusHTML(u, words) {
  const ic = URGENCY[u].icon, short = words?.short || URGENCY[u].short, long = words?.long || short;
  return `<span class="ce-status" style="color:${URGENCY[u].color}">${ic ? icon(ic) + ' ' : ''}`
       + `<span aria-hidden="true">${esc(short)}</span><span class="sr-only">${esc(long)}</span></span>`;
}

// When a cached schedule was fetched, on the region clock: "2:10PM", "Nov 14 2:10PM".
function _asOf(sched) {
  const at = regionNow(sched.region, new Date(sched._at), sched.tz), now = schedNow(sched);
  const day = BroomUrgency.dayKey(at) === BroomUrgency.dayKey(now) ? '' : monthDay(at) + ' ';
  return day + BroomUrgency.clockText(at.min);
}

// An item page's section: a label over up to six lines (text or {text, cls, tag}), else
// "Loading..." or the error with Retry; `top`: HTML above the lines.
function schedBlockHTML(id, header, lines, top = '', asOf = null) {
  const retry = '<button class="btn btn-tinted ce-btn-retry">Retry</button>';
  const body = lines ? lines.slice(0, 6).map(l => typeof l === 'string' ? { text: l } : l)
    .map(l => `<div class="ce-sched-item ${l.cls || ''}">${esc(l.text)}`
      + (l.tag ? ` ${tagHTML(l.tag)}` : '') + '</div>').join('')
      + (loadFailed.has(id) && asOf ? `<div class="ce-error">${navigator.onLine ? 'Couldn’t update' : 'Offline'} · as of ${esc(asOf)} ${retry}</div>` : '')
    : loadFailed.has(id) ? `<div class="ce-error">Couldn’t load the schedule ${retry}</div>`
    : '<div class="muted">Loading…</div>';
  return `${header ? `<div class="sec-label">${esc(header)}</div>` : ''}<div class="sec">${top}${body}</div>`;
}

// An address with its region's city in a span that a Saved row hides (.ce-city).
function _addrHTML(addr, id) {
  const item = cars.find(c => c.id === id) || homes.find(h => h.id === id);
  const region = item && regionAt(item.lat, item.lon);
  const city = Object.values(regions[region]?.cities || {}).find(n => addr.endsWith(`, ${n}`));
  if (!city) return esc(addr);
  const at = addr.length - city.length - 2;
  return `${esc(addr.slice(0, at))}<span class="ce-city">${esc(addr.slice(at))}</span>`;
}

// A Saved row that opens the item's page; `detail` shows on that page only.
function itemCard({ id, kind, color, name, urgency, words, addr, detail, retry = false }) {
  const entry = document.createElement('div');
  entry.className = 'car-entry' + (kind === 'home' ? ' home-entry' : '');
  entry.dataset.id = id;
  if (urgency) entry.dataset.urg = urgency;
  entry.style.setProperty('--car-color', color);
  entry.innerHTML = `
    <div class="ce-header" role="button" tabindex="0">
      <span class="ce-dot">${icon(kind)}</span>
      <span class="ce-text">
        <span class="ce-name">${esc(name)}</span>
        <span class="ce-addr" contenteditable="false">${_addrHTML(addr, id)}</span>
      </span>
      ${urgency ? _statusHTML(urgency, words) : ''}
    </div>
    ${retry ? '<button class="btn btn-sm btn-tinted ce-btn-retry ce-row-retry">Retry</button>' : ''}
    <div class="ce-detail">${detail}</div>`;
  entry.addEventListener('click', e => {
    if (_selectedId === id || e.target.closest('button') || e.target.closest('[contenteditable="true"]')) return;
    focusItem(id);
  });
  entry.querySelector('.ce-header').addEventListener('keydown', e => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.classList.contains('ce-header')) { e.preventDefault(); focusItem(id); }
  });
  return entry;
}

// ── Chicago: was the car towed or relocated? The plate is sent only when asked ──
const vehicleChecks = {};  // car id -> {busy} | {result} | {error}
function vehicleHTML(car) {
  if (regionAt(car.lat, car.lon) !== 'chicago') return '';
  const c = vehicleChecks[car.id] || {};
  let out = '';
  if (c.busy) out = '<div class="muted">Checking…</div>';
  else if (c.error) out = `<div class="ce-error">${esc(c.error)}</div>`;
  else if (c.result) {
    const rows = [...c.result.towed.map(t => `Towed ${_when(t.date)} to ${t.to}${t.phone ? ` (${t.phone})` : ''}`),
                  ...c.result.relocated.map(r => `Moved ${_when(r.date)} to ${r.to}${r.reason ? ` (${r.reason})` : ''}`)];
    out = rows.length ? rows.map(r => `<div class="ce-rule warn">${esc(r)}</div>`).join('')
      : '<div>No tow or relocation in the last 90 days.</div>';
  }
  return `<div class="sec-label">Towed or moved?</div><div class="sec">
    <label class="ce-field">License plate <input class="field ce-plate" maxlength="10" autocapitalize="characters"
      autocomplete="off" spellcheck="false" value="${esc(car.plate || '')}" aria-label="License plate"></label>
    <label class="ce-field">State <input class="field ce-plate-state" maxlength="2" autocapitalize="characters"
      value="${esc(car.plate_state || 'IL')}" aria-label="Plate state"></label>
    <button class="btn btn-tinted ce-btn-towed">Check the city’s records</button>${out}</div>`;
}
// "2026-11-10T14:23" (the city's local time) -> "Tue Nov 10, 2:23PM"; other text as is.
function _when(iso) {
  const p = BroomUrgency.parseIso(iso);
  if (!p) return iso || '';
  const day = BroomUrgency.dayLabel(p);
  return p.min != null ? `${day}, ${BroomUrgency.clockText(p.min)}` : day;
}
async function checkVehicle(car) {
  if (!car.plate) { showToast('Enter the license plate first', true); return; }
  vehicleChecks[car.id] = { busy: true };
  renderCarsPanel();
  const q = new URLSearchParams({ plate: car.plate, state: car.plate_state || 'IL' });
  try {
    const res = await fetch('/api/vehicle?' + q);
    vehicleChecks[car.id] = res.ok ? { result: await res.json() } : { error: await errorText(res, 'Couldn’t check.') };
  } catch (_) { vehicleChecks[car.id] = { error: 'Couldn’t check.' }; }
  renderCarsPanel();
}

// A side's sweeping as lines in the map card's words ("Tue, Thu 6–8AM").
function _sideLines(entries, now) {
  const ls = sourceLines(entries, now).map(l => `${l.days} ${l.time}`.trim());
  return ls.length ? ls : ['No sweeping'];
}

// A car's sweeping lines where both sides are alike; [] where they differ.
function carSchedLines(car) {
  const sched = carSchedules[car.id], now = schedNow(sched);
  const text = [sched.schedule_even, sched.schedule_odd].map(r => _sideLines(r, now));
  return text[0].join('\n') === text[1].join('\n') ? text[0] : [];
}

// Where the sides differ: a choice per side; a side not picked is muted, tagged when soon.
function sidePickHTML(car) {
  const sched = carSchedules[car.id];
  if (!sched || sched.covered === false || carSchedLines(car).length) return '';
  const now = schedNow(sched), skip = schedSkip(sched), side = carSide(car);
  const labels = sched.side_labels || ['Even', 'Odd'];
  return '<div class="ce-side" role="radiogroup" aria-label="Your side of the street">'
    + sideOrder(labels).map(([i, hue]) => {
      const s = ['even', 'odd'][i];
      const raw = i ? sched.schedule_odd : sched.schedule_even, mine = side === s;
      const u = BroomUrgency.checkDaySweeping(BroomUrgency.entries(raw), now, skip);
      const tag = !mine && isSoon(u) ? u : null;
      return `<button type="button" class="ce-pick${side && !mine && !tag ? ' muted' : ''}" role="radio" data-side="${s}" aria-checked="${mine}">`
        + `<i class="ce-radio" aria-hidden="true"></i><span><b><i class="side-key side-${hue}"></i>${esc(labels[i])} side</b>`
        + _sideLines(raw, now).map(l => `<span>${esc(l)}</span>`).join('') + '</span>'
        + (tag ? tagHTML(tag) : '') + '</button>';
    }).join('') + '</div>';
}

// The city's sweeping data is over a year old: say when it is from (the signs win).
function dataAgeHTML(sched) {
  const ym = sched && regions[sched.region]?.updated?.[sched.city];
  const m = /^(\d{4})-(\d{2})/.exec(ym || ''), now = schedNow(sched);
  if (!m || (now.y - +m[1]) * 12 + now.m - +m[2] < 12) return '';
  return `<p class="note">Data: ${BroomUrgency.dayLabel({ y: +m[1], m: +m[2], d: 1 }).split(' ')[1]} ${m[1]}</p>`;
}

// The car rows (before the homes); until a side is picked, the side choice comes first.
function renderCarsPanel() {
  if (isEditingIn(carsPanel) || savedTitle.isContentEditable) return;
  for (const el of [...itemList.querySelectorAll(':scope > .car-entry:not(.home-entry)')]) el.remove();
  const firstHome = itemList.querySelector('.home-entry');
  for (const car of cars) {
    const sched = carSchedules[car.id];
    const addrText = sched?.address || '';
    const asOf = sched?._at ? _asOf(sched) : null, sidePick = sidePickHTML(car), pickFirst = sidePick && !carSide(car);
    const sweeping = sched?.covered === false ? '' : schedBlockHTML(car.id, pickFirst ? 'Pick side' : 'Sweeping',
                                                                     sched && carSchedLines(car), sidePick, asOf);
    const entry = itemCard({
      id: car.id, kind: 'car', color: carColor(car), name: car.name,
      urgency: sweepUrgency(car) || (loadFailed.has(car.id) ? 'check' : null),
      words: sched ? carWords(car) : loadFailed.has(car.id) ? { short: 'Couldn’t check', long: 'Couldn’t check the street' } : null,
      addr: addrText, retry: !sched && loadFailed.has(car.id),
      detail: `
        ${remindHTML()}${sweeping}${dataAgeHTML(sched)}
        ${rulesBlockHTML(placeRules[car.id])}
        ${vehicleHTML(car)}`,
    });

    const addrEl = entry.querySelector('.ce-addr');
    makeEditable(addrEl, () => addrText, async q => {
      addrEl.textContent = '…';
      const hit = await findAddress(car, q);
      if (!hit) { addrEl.textContent = addrText; return; }
      if (map) map.jumpTo({ center: [hit.lon, hit.lat], zoom: 16 });
      moveCar(car, hit.lat, hit.lon);
    });

    for (const b of entry.querySelectorAll('.ce-btn-retry')) b.addEventListener('click', () => checkCar(car, true));
    entry.querySelector('.ce-remind')?.addEventListener('click', openReminders);
    const sideGroup = entry.querySelector('.ce-side');
    if (sideGroup) radioTabs(sideGroup);
    sideGroup?.addEventListener('click', e => {
      const b = e.target.closest('[data-side]');
      if (!b) return;
      car.side = b.dataset.side;
      savePrefs();
      renderCarsPanel();
      carsPanel.querySelector(`.car-entry[data-id="${CSS.escape(car.id)}"] [data-side="${car.side}"]`)?.focus();
    });
    const plateIn = entry.querySelector('.ce-plate'), stateIn = entry.querySelector('.ce-plate-state');
    plateIn?.addEventListener('change', () => {
      car.plate = plateIn.value.toUpperCase().replace(/[^A-Z0-9 -]/g, '').trim() || undefined;
      savePrefs();
    });
    stateIn?.addEventListener('change', () => {
      const v = stateIn.value.toUpperCase().replace(/[^A-Z]/g, '');
      car.plate_state = v.length === 2 ? v : undefined;
      savePrefs();
    });
    entry.querySelector('.ce-btn-towed')?.addEventListener('click', () => checkVehicle(car));

    itemList.insertBefore(entry, firstHome);
  }
  applySelection();
  renderTargetInfo();  // and the bar
  updateSavedSummary();
}

// Weather alerts that change where to park: one fetch per region with a saved item.
let placeAlerts = [];
async function loadAlerts() {
  const byRegion = new Map();
  for (const it of [...cars, ...homes]) {
    const r = regionAt(it.lat, it.lon);
    if (r && !byRegion.has(r)) byRegion.set(r, it);
  }
  const got = await Promise.all([...byRegion].map(async ([region, it]) => {
    try {
      const res = await fetch('/api/alerts?' + new URLSearchParams({ lat: it.lat, lon: it.lon, region }));
      return res.ok ? (await res.json()).alerts.map(a => ({ ...a, region })) : [];
    } catch (_) { return []; }
  }));
  const seen = new Set();
  placeAlerts = got.flat().filter(a => !seen.has(a.title) && seen.add(a.title));
  updateSavedSummary();
}
// " until 6PM" today, else " until Tue 6PM" (00:00 is the day before's midnight).
function _alertUntil(a) {
  const until = a.until ? new Date(a.until) : null;
  if (!until || isNaN(until)) return '';
  const end = regionNow(a.region, until), day = end.min === 0 ? BroomUrgency.addDays(end, -1) : end;
  const today = BroomUrgency.dayKey(day) === BroomUrgency.dayKey(regionNow(a.region));
  return ` until ${today ? '' : BroomUrgency.WEEKDAYS[BroomUrgency.weekday(day)] + ' '}${BroomUrgency.clockText(end.min)}`;
}
function _alertsHTML() {
  return placeAlerts.map(a => {
    const when = _alertUntil(a);
    return `<div class="alert-line"><span class="urg-tomorrow">${icon('alert')}</span> <span><b>${esc(a.title)}</b>${esc(when)}`
         + (a.detail ? `<br><small>${esc(a.detail)}</small>` : '') + '</span></div>';
  }).join('');
}

// Above the Saved list: adding a home (nothing saved; the bar parks a car), then the alerts; and the tab's dot.
function updateSavedSummary() {
  const { today, tomorrow } = urgentCars();
  const due = today.length ? ['today', today] : tomorrow.length ? ['tomorrow', tomorrow] : null;
  savedSummary.innerHTML = (cars.length || homes.length ? ''
    : `<div class="empty-saved"><button class="btn btn-plain" data-add="home">${icon('home')} Add home</button></div>`)
    + _alertsHTML();
  const badge = tabsEl.querySelector('.tab-badge');
  badge.hidden = !due;
  badge.classList.toggle('soon', !!due && due[0] === 'tomorrow');
  badge.innerHTML = due ? `<b aria-hidden="true">!</b><span class="sr-only">: ${esc(due[1].map(car => `move ${car.name} ${deadlineText(car)?.long || due[0]}`).join(', '))}</span>` : '';
}
savedSummary.addEventListener('click', e => {
  const b = e.target.closest('[data-add]');
  if (b) startPlacing(null, b.dataset.add);
});
