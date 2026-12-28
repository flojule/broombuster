// ── "Add here" menu: right-click, or a long press on touch ────────────────────
// While placing, a mouse right-click sets the spot there; a resting finger does nothing.
let _touchAt = -Infinity;  // time of the last touch on the map
const _fromTouch = e => (e.pointerType ? e.pointerType !== 'mouse' : !!e.sourceCapabilities?.firesTouchEvents)
  || e.timeStamp - _touchAt < 1000;
mapDiv.addEventListener('contextmenu', e => {
  e.preventDefault();
  if (!map) return;
  const rect = mapDiv.getBoundingClientRect();
  const at = map.unproject([e.clientX - rect.left, e.clientY - rect.top]);
  if (placing) {
    if (!_fromTouch(e)) { map.jumpTo({ center: at }); confirmPlacementAtCenter(); }
    return;
  }
  openCtxMenu(at, e.clientX, e.clientY);
});
// A long press: one finger held still 500 ms, a ring filling meanwhile (styles.css #press-ring).
let _press = null;  // AbortController of the pending press
const pressRing = document.getElementById('press-ring');
mapDiv.addEventListener('touchstart', e => {
  _touchAt = e.timeStamp;
  _press?.abort();
  if (e.touches.length !== 1 || !map || placing || e.target.closest('.pin')) return;
  const { clientX: x0, clientY: y0 } = e.touches[0];
  const ac = _press = new AbortController(), opts = { passive: true, signal: ac.signal };
  pressRing.style.left = x0 + 'px';
  pressRing.style.top = y0 + 'px';
  pressRing.hidden = false;
  const timer = setTimeout(() => {
    ac.abort();
    const rect = mapDiv.getBoundingClientRect(), at = map.unproject([x0 - rect.left, y0 - rect.top]);
    openCtxMenu(at, x0, y0);
    navigator.vibrate?.(10);
    // Lifting the finger must not also tap the map.
    mapDiv.addEventListener('touchend', ev => ev.preventDefault(), { once: true, passive: false });
  }, 500);
  ac.signal.addEventListener('abort', () => { clearTimeout(timer); pressRing.hidden = true; });
  mapDiv.addEventListener('touchmove', ev => {
    const p = ev.touches[0];
    if (Math.hypot(p.clientX - x0, p.clientY - y0) > 10) ac.abort();
  }, opts);
  mapDiv.addEventListener('touchend', () => ac.abort(), opts);
  mapDiv.addEventListener('touchcancel', () => ac.abort(), opts);
}, { passive: true });

// Escape (and Back): closes a menu or placing, else the open item, else (Escape) lowers the sheet.
function dismissLayer(lower = true) {
  if (confirmDialog.open) return;  // the dialog cancels itself
  const closed = closeMenu(true);
  if (placing) stopPlacing();
  else if (closed) return;
  else if (_selectedId) { clearSelection(); btnAdd.focus(); }
  else if (lower && !isDesktop()) lowerSheet();
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !isEditingIn(document.body)) dismissLayer();
});

// ── Regions (/api/cities), kept on this device; a failed load retries every 5 s ──
const CITIES_KEY = 'bb_cities';
let _citiesRetry = 0;
let _citiesSettled = false;  // answered or failed once (or a stored copy): the streets can mount
function loadStoredCities() {
  regions = _readJSON(CITIES_KEY) || {};
  if (Object.keys(regions).length) _citiesSettled = true;
}
// Returns whether it answered.
async function loadCities() {
  let ok = false;
  try {
    const res = await fetch('/api/cities', { signal: AbortSignal.timeout(START_WAIT_MS) });
    if (!res.ok) throw new Error(res.statusText);
    regions = await res.json();
    _store(CITIES_KEY, JSON.stringify(regions));
    noteDataFresh();
    _citiesFailed = false;
    ok = true;
  } catch (_) {
    _citiesFailed = true;
    clearTimeout(_citiesRetry);
    _citiesRetry = setTimeout(loadCities, 5000);
  }
  const first = !_citiesSettled;
  _citiesSettled = true;
  updateNetChip();
  if (map && (ok || first)) { syncPlaceNames(); syncRegion(); renderTargetInfo(); updateMapHint(); }
  return ok;
}

// ── Saved cars and homes on this device ───────────────────────────────────────
const PREFS_KEY = 'bb_prefs';
function loadPrefs() {
  const p = _readJSON(PREFS_KEY) || {};
  cars = Array.isArray(p.cars) ? p.cars : [];
  homes = Array.isArray(p.homes) ? p.homes : [];
  cars.forEach((c, i) => { c.color ||= CAR_COLORS[i % CAR_COLORS.length]; });
}
// A car's position version (the server keeps the higher; auth._merge_cars): the clock in seconds.
function touchCarLocation(car) {
  car.loc_rev = Math.max((car.loc_rev || 0) + 1, Math.floor(Date.now() / 1000));
}
function savePrefs() {
  _store(PREFS_KEY, JSON.stringify({ cars, homes }));
  syncPrefs();
}

// Coarse position from the IP address: picks the region only.
async function getIPLocation() {
  try {
    const d = await (await fetch('/api/locate')).json();
    if (d.lat != null && d.lon != null) return { lat: d.lat, lon: d.lon, region: d.region };
  } catch (_) {}
  return null;
}

// The device position only when already allowed (no prompt).
async function getPermittedGPS() {
  try {
    if ((await navigator.permissions.query({ name: 'geolocation' })).state !== 'granted') return null;
  } catch (_) { return null; }
  return new Promise(resolve => getGPS((lat, lon) => resolve({ lat, lon }), () => resolve(null)));
}

// A button that reads the device position: busy while waiting, an error as a toast.
function locateWith(btn, onFix) {
  const done = () => { btn.disabled = false; btn.classList.remove('busy'); };
  btn.disabled = true; btn.classList.add('busy');
  getGPS(async (lat, lon, acc) => { done(); await onFix(lat, lon, acc); },
         msg => { done(); showToast(msg, true); });
}

function getGPS(onSuccess, onError) {
  if (!navigator.geolocation) { onError('Location isn’t available here.'); return; }
  navigator.geolocation.getCurrentPosition(
    pos => onSuccess(pos.coords.latitude, pos.coords.longitude, pos.coords.accuracy),
    err => onError(err.code === err.PERMISSION_DENIED ? 'Location off' : 'No location'),
    { enableHighAccuracy: true, timeout: 10000 }
  );
}
