// ── Bootstrap (runs after every other script has defined its functions) ─────
const OPEN_WAIT_MS = 1500;  // how long a first open waits for the IP's region
const ALERTS_EVERY_MS = 10 * 60 * 1000;
// Opens the map on this device's copies at once, while /api/cities and /api/me load.
async function initApp() {
  const reminded = location.hash.match(/^#item=([\w-]+)$/)?.[1];
  if (reminded) history.replaceState(null, '', '/');
  loadStoredCities();
  const firstVisit = !Object.keys(regions).length;
  const citiesLoaded = loadCities();
  const me = loadAccount();
  me.then(renderAccountSection);
  renderAccountSection();
  loadPrefs();
  loadSchedCache();
  let ipAt = null;
  const ip = cars.length ? Promise.resolve(null) : getIPLocation().then(v => (ipAt = v));
  if (!cars.length) {
    await Promise.race([Promise.all([firstVisit ? citiesLoaded : null, ip]), new Promise(r => setTimeout(r, OPEN_WAIT_MS))]);
  }
  const ipRegion = () => ipAt && (ipAt.region in regions ? ipAt.region : nearestRegion(ipAt.lat, ipAt.lon));
  const rk = !cars.length && ipRegion();
  const start = cars.length ? { lat: cars[0].lat, lon: cars[0].lon, zoom: 15 }
    : rk ? { lat: regions[rk].center.lat, lon: regions[rk].center.lon, zoom: regions[rk].zoom || 11 } : DEFAULT_CENTER;
  // The region's clock from the start: the calendar is hidden until then (.cal-wait).
  _region = regionAt(start.lat, start.lon) || _region;
  initMap(start);
  renderTargetInfo();
  document.getElementById('ic-cal').classList.remove('cal-wait');
  setInterval(() => { if (!document.hidden) loadAlerts(); }, ALERTS_EVERY_MS);
  if (!Object.keys(regions).length) await citiesLoaded;  // first visit: regions, clocks and holidays
  showSaved();
  if (reminded) {  // its page, and the map stays on it
    if (openReminded(reminded)) return;
    await me;
    if (openReminded(reminded)) { loadAlerts(); return; }
  }
  if (cars.length) return;
  // No cars on this device: the account's, else the permitted position, else the IP's
  // region, else every region in view.
  await Promise.race([me, new Promise(r => setTimeout(r, START_WAIT_MS))]);
  if (cars.length) { map.jumpTo({ center: [cars[0].lon, cars[0].lat], zoom: 15 }); loadAlerts(); return; }
  const gps = await getPermittedGPS();
  if (gps) { map.jumpTo({ center: [gps.lon, gps.lat], zoom: 15 }); return; }
  await ip;
  const late = ipRegion();
  if (late) {
    if (late !== rk) map.jumpTo({ center: [regions[late].center.lon, regions[late].center.lat], zoom: regions[late].zoom || 11 });
    return;
  }
  const cs = Object.values(regions).map(r => [r.center.lon, r.center.lat]);
  if (cs.length) {
    const lo = [0, 1].map(i => Math.min(...cs.map(c => c[i]))), hi = [0, 1].map(i => Math.max(...cs.map(c => c[i])));
    map.fitBounds([lo, hi], { padding: { top: 70, bottom: 70, left: 70, right: 100 }, maxZoom: AREA_ZOOM - 1, animate: false });
  }
}
// The saved cars and homes on the map and in the sheet, each checked.
function showSaved() {
  renderHomePanel();
  updateHomeMarkers();
  checkAllHomes();
  loadAlerts();
  updateCarMarkers();
  cars.forEach((car, i) => checkCar(car, i === 0));
}
// A tapped reminder's car or home (sw.js); false if it is not on this device (yet).
function openReminded(id) {
  const known = [...cars, ...homes].some(x => x.id === id);
  if (known) openItem(id);
  return known;
}
showTab(_tab);
initApp();

// Clock tick: map colors, calendar and rules follow the clock; cards re-render on a change.
let _liveUrgencySig = '';
function tick() {
  if (document.hidden) return;  // caught up when the page shows again (visibilitychange)
  scheduleUrgencyUpdate();
  renderTargetInfo();  // no-op unless today changed
  for (const c of cars) if (carSchedules[c.id]) loadRules(c).then(n => n && renderCarsPanel());
  const day = s => BroomUrgency.isoDay(schedNow(s));
  const sig = [...cars.map(c => `${c.id}:${sweepUrgency(c)}:${carWords(c)?.long}:${day(carSchedules[c.id])}`),
               ...Object.entries(homeSchedules).map(([id, s]) => `${id}:${day(s)}`)].join('|');
  if (sig === _liveUrgencySig) return;
  _liveUrgencySig = sig;
  renderCarsPanel();
  renderHomePanel();
}
setInterval(tick, 60 * 1000);

// Hidden: save edits, stop following. Shown: catch up, and after an hour reload a stale release.
let _hiddenAt = 0;
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { _hiddenAt = Date.now(); sendPrefsNow(); pauseHere(); return; }
  _panned = false;
  tick();
  refreshFromAccount();
  resumeHere();
  const away = _hiddenAt ? Date.now() - _hiddenAt : 0;
  if (away > ALERTS_EVERY_MS) loadAlerts();
  if (away > 3600e3) checkForUpdate();
});
async function newerRelease() {
  const mine = document.querySelector('meta[name="app-version"]')?.content;
  try {
    const { version } = await (await fetch('/health', { cache: 'no-store' })).json();
    return !!(mine && version && version !== mine);
  } catch (_) { return false; }
}
async function checkForUpdate() {
  if (await newerRelease() && !isEditingIn(document.body) && !confirmDialog.open) location.reload();
}

// ── Locate button: center on the device and show the "you are here" dot ─────
const btnLocate = document.getElementById('btn-locate');
btnLocate.addEventListener('click', () => locateWith(btnLocate, (lat, lon, acc) => {
  if (map) map.jumpTo({ center: [lon, lat], zoom: Math.max(map.getZoom(), 17) });
  _panned = false;
  _setHere(lat, lon, acc);
  followHere();
}));

// ── Service worker: offer Reload when a new worker brings a newer release ─────
if ('serviceWorker' in navigator) {
  const hadWorker = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.register('/sw.js').catch(() => {});
  navigator.serviceWorker.addEventListener('message', e => {
    const id = e.data?.item;
    if (id && !openReminded(id)) refreshFromAccount().then(() => openReminded(id));
  });
  navigator.serviceWorker.addEventListener('controllerchange', async () => {
    if (hadWorker && await newerRelease()) {
      showToast('A new version is ready', false, { sticky: true, action: { label: 'Reload', run: () => location.reload() } });
    }
  });
}
