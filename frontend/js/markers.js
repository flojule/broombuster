// ── Map markers ───────────────────────────────────────────────────────────────
const _carMarkers  = new Map();  // car id -> maplibregl.Marker
const _homeMarkers = new Map();  // home id -> maplibregl.Marker
// Moves `marker` to {lat, lon}, creating it from makeEl() when absent; null `at` removes it.
function placeMarker(marker, at, makeEl, anchor = 'center') {
  if (!at) { marker?.remove(); return null; }
  if (marker) return marker.setLngLat([at.lon, at.lat]);
  return new maplibregl.Marker({ element: makeEl(), anchor })
    .setLngLat([at.lon, at.lat]).addTo(map);
}

// A pin's glyph: the icon over its own outline (.pin-halo).
const pinGlyph = kind => `<svg class="ic"><use class="pin-halo" href="#i-${kind}"/><use href="#i-${kind}"/></svg>`;

// Keeps `markers` in step with `items`: one pin each, in its color and named; a tap opens the item.
function _syncPins(markers, items, kind, color, name, offset = () => 0) {
  for (const [id, marker] of markers) {
    if (!items.some(i => i.id === id)) { marker.remove(); markers.delete(id); }
  }
  for (const item of items) {
    const marker = placeMarker(markers.get(item.id), item, () => {
      const el = document.createElement('button');
      el.className = 'pin stem';
      el.innerHTML = icon(kind);
      el.addEventListener('click', e => { e.stopPropagation(); openItem(item.id); });
      return el;
    }, 'bottom');
    marker.setOffset([offset(item), -14]);
    marker.getElement().style.setProperty('--pin', color(item));
    marker.getElement().setAttribute('aria-label', name(item));
    markers.set(item.id, marker);
  }
  applySelection();
}

function updateCarMarkers() {
  // Cars at one spot (~1 m) sit side by side, 40 px apart.
  const spot = c => `${c.lat.toFixed(5)},${c.lon.toFixed(5)}`, at = new Map();
  for (const c of cars) at.set(spot(c), [...(at.get(spot(c)) || []), c.id]);
  _syncPins(_carMarkers, cars, 'car', carColor, c => c.name, c => {
    const same = at.get(spot(c));
    return (same.indexOf(c.id) - (same.length - 1) / 2) * 40;
  });
  renderCarsPanel();
}

function updateHomeMarkers() {
  if (!map) return;
  _syncPins(_homeMarkers, homes, 'home', () => 'var(--home)', itemName);
}

// ── Selection: the open car or home has its own page in the Saved tab ────────
const savedTitle   = document.getElementById('saved-title');
const btnAdd       = document.getElementById('btn-add');
const btnItemBack  = document.getElementById('btn-item-back');
const btnItemMore  = document.getElementById('btn-item-more');

function selectedItem() {
  return cars.find(c => c.id === _selectedId) || homes.find(h => h.id === _selectedId) || null;
}
function itemName(item) {
  return cars.includes(item) ? item.name : homes.length > 1 ? `Home ${homes.indexOf(item) + 1}` : 'Home';
}

// Applied in place (no re-render), so focus and scroll stay.
function applySelection() {
  if (_selectedId && !selectedItem()) { _selectedId = null; syncHistory(); }  // it was removed
  for (const [id, m] of [..._carMarkers, ..._homeMarkers]) m.getElement().classList.toggle('selected', id === _selectedId);
  for (const el of sheet.querySelectorAll('.car-entry')) {
    const sel = el.dataset.id === _selectedId, head = el.querySelector('.ce-header');
    el.classList.toggle('selected', sel);
    // A list row is a button; on the item's page the header is its verdict.
    if (sel) { head.removeAttribute('role'); head.removeAttribute('tabindex'); }
    else { head.setAttribute('role', 'button'); head.tabIndex = 0; }
  }
  const item = selectedItem();
  if (carsPanel.classList.contains('item-open') !== !!item && _tab === 'saved' && !sheet.classList.contains('retracted')) {
    const tabSaved = document.getElementById('tab-saved');
    tabSaved.classList.remove('push-in', 'pop-in');
    restartAnim(tabSaved, item ? 'push-in' : 'pop-in');
  }
  carsPanel.classList.toggle('item-open', !!item);
  if (savedTitle.contentEditable !== 'true') savedTitle.textContent = item ? itemName(item) : 'Saved';
  btnAdd.hidden = !!item || !cars.length && !homes.length;  // nothing saved: the empty state adds
  btnItemMore.hidden = btnItemBack.hidden = !item;
  syncCrosshair();
}

// On the "you are here" dot the target widens into a ring around it.
function syncCrosshair() {
  if (!map || !_hereMarker) return;
  const c = map.project(map.getCenter()), p = map.project(_hereMarker.getLngLat());
  _crosshair.classList.toggle('on-here', Math.hypot(p.x - c.x, p.y - c.y) < 16);
}
btnItemBack.addEventListener('click', () => { clearSelection(); btnAdd.focus(); });

// Home-screen app only (a browser has its own edge swipe): a swipe right from the sheet's left edge goes back.
const _standalone = navigator.standalone === true || window.matchMedia('(display-mode: standalone)').matches;
const EDGE_PX = 24;
const _edgeEls = [carsPanel, savedTitle];
const _slide = (x, t) => { for (const el of _edgeEls) { el.style.transition = t; el.style.transform = x; } };
swipeX(carsPanel, p => _standalone && _selectedId && !isDesktop() && p.clientX - sheet.getBoundingClientRect().left <= EDGE_PX,
  dx => _slide(`translateX(${Math.max(0, dx)}px)`, 'none'),
  (dx, v) => {
    const go = dx > 0.3 * carsPanel.offsetWidth || v >= 0.4;
    _slide(go ? `translateX(${carsPanel.offsetWidth}px)` : '', 'transform .2s var(--sheet-ease)');
    setTimeout(() => { _slide('', ''); if (go) clearSelection(); }, 200);
  });

function selectItem(id) {
  _selectedId = id;
  applySelection();
  syncHistory();
}

function clearSelection() {
  if (_selectedId) selectItem(null);
}

// Selects an item and brings the target onto it (the padding rides along in one animation).
function focusItem(id) {
  selectItem(id);
  const item = selectedItem();
  if (item && map) map.easeTo({ center: [item.lon, item.lat], zoom: Math.max(map.getZoom(), 16), padding: mapPadding() });
}

// Shows an item's page: the Saved tab, the sheet open, the map on it.
function openItem(id) {
  showTab('saved');
  if (_detent !== 'open') setDetent('open');
  focusItem(id);
  carsPanel.scrollTop = 0;
}

// A car's page title is its name, renamed in place ("..." > Rename).
const _selectedCar = () => cars.find(c => c.id === _selectedId);
makeEditable(savedTitle, () => itemName(selectedItem()), v => {
  const car = _selectedCar();
  if (!car) return;  // removed while being renamed
  car.name = v.slice(0, CAR_NAME_MAX).trim();
  savePrefs();
  updateCarMarkers();
}, () => !!_selectedCar(), 'Car name');

// ── "You are here": a dot with an accuracy halo, followed while in the foreground ──
let _here = null;        // {lat, lon, acc (m)}
let _hereMarker = null;
let _hereWatch = null;   // watchPosition id

function updateHereMarker() {
  _hereMarker = placeMarker(_hereMarker, _here, () => {
    const el = document.createElement('div');
    el.className = 'here';
    el.innerHTML = '<i class="here-halo"></i><i class="here-dot"></i>';
    return el;
  });
  _hereMarker.getElement().style.setProperty('--halo', Math.min(600, 2 * _here.acc / metersPerPx(_here.lat)) + 'px');
}

function _setHere(lat, lon, acc) { _here = { lat, lon, acc: acc || 0 }; updateHereMarker(); syncCrosshair(); }

// GPS accuracy until a fix within GOOD_FIX_M or for HIGH_ACCURACY_MS, then the coarse position.
const GOOD_FIX_M = 20;
const HIGH_ACCURACY_MS = 2 * 60 * 1000;
let _coarseTimer = 0;
function followHere() {
  if (_hereWatch === null) _watchHere(true);
}
function _watchHere(high) {
  const coarse = () => { pauseHere(); _watchHere(false); };
  _hereWatch = navigator.geolocation.watchPosition(p => {
    _setHere(p.coords.latitude, p.coords.longitude, p.coords.accuracy);
    if (high && p.coords.accuracy <= GOOD_FIX_M) coarse();
  }, () => pauseHere(), { enableHighAccuracy: high, maximumAge: 10000 });
  if (high) _coarseTimer = setTimeout(coarse, HIGH_ACCURACY_MS);
}

function pauseHere() {
  clearTimeout(_coarseTimer);
  if (_hereWatch !== null) navigator.geolocation.clearWatch(_hereWatch);
  _hereWatch = null;
}

function resumeHere() { if (_here) followHere(); }
