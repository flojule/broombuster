// ── Bar at the screen's foot: the car, "Park here" and the menu; placing: the sides ──
const bar = document.getElementById('bar'), carMenu = document.getElementById('car-menu');
const _URG_RANK = ['today', 'tomorrow', 'nodata', 'safe'];
let _barKey = '';

function mostUrgentCar() {
  const rank = c => (_URG_RANK.indexOf(sweepUrgency(c)) + 5) % 5;  // still loading: last
  return cars.reduce((a, c) => (!a || rank(c) < rank(a) ? c : a), null);
}

function _restBarHTML() {
  const car = mostUrgentCar(), open = _shown() !== 'hidden';
  const u = car && (sweepUrgency(car) || (loadFailed.has(car.id) ? 'nodata' : null));
  const words = u ? carWords(car) || { short: loadFailed.has(car.id) ? 'Couldn’t check' : URGENCY[u].short } : { short: 'Loading…' };
  const far = !car && (!map || map.getZoom() < STREET_READ_ZOOM || !_region);  // no covered street in view, nothing saved
  return (car ? `<button class="bar-car" data-act="car" style="--car-color:${esc(carColor(car))}"><span class="ce-dot">${icon('car')}</span>`
      + `<span class="bar-words"><small>${esc(car.name)}</small><b${u ? ` style="color:${URGENCY[u].color}"` : ''}>${esc(words.short)}</b></span></button>` : '')
    + (far ? `<button class="btn bar-main" data-act="near">${icon('locate')} Near me</button>`
           : `<button class="btn bar-main" data-act="park">${car ? 'Park' : `${icon('car')} Park here`}</button>`)
    + `<button class="bar-round" data-act="menu" aria-expanded="${open}" aria-controls="sheet" aria-label="${open ? 'Close' : 'Calendar, saved, settings'}">${icon(open ? 'close' : 'menu')}</button>`;
}

// Placing: a car where the sides differ saves with its side; else one button.
function _placeBarHTML() {
  const f = _signsFeature, car = placing.kind === 'car';
  const secs = f && _tilesRegion ? streetSections(f) : [];
  let main;
  if (!map || map.getZoom() < PLACE_ZOOM) main = '<button class="btn bar-main" data-act="zoom">Zoom in</button>';
  else if (car && secs.length === 2) {
    main = secs.map(s => `<button class="bar-side" data-act="set" data-side="${s.key}" style="--c:${curbColor(s.verdict.u, s.hue)}">`
      + `<b>${esc(s.tag)}</b><small>${esc(s.verdict.text)}</small></button>`).join('');
  } else main = `<button class="btn bar-main" data-act="set">${icon(placing.kind)} Set here</button>`;
  return `<span class="sr-only" role="status">${placing.editId ? 'Move' : 'Place'} ${placing.kind}</span>${main}`
       + `<button class="bar-round" data-act="cancel" aria-label="Cancel">${icon('close')}</button>`;
}

function renderBar() {
  if (_drag) return;  // a replaced button would end the touch
  const html = placing ? _placeBarHTML() : _restBarHTML();
  if (html === _barKey) return;
  _barKey = html;
  const had = bar.contains(document.activeElement) && document.activeElement.dataset;
  bar.innerHTML = html;
  if (had) (bar.querySelector(`[data-act="${had.act}"]${had.side ? `[data-side="${had.side}"]` : ''}`) || bar.querySelector('button')).focus();
}

const _toCar = car => map?.easeTo({ center: [car.lon, car.lat], zoom: Math.max(map.getZoom(), 17), padding: mapPadding() });
const BAR_ACTS = {
  car: () => _toCar(mostUrgentCar()),
  near: () => btnLocate.click(),
  park: b => {
    const shown = _shown() !== 'hidden' && cars.find(c => c.id === _selectedId);  // its page is open
    if (shown || cars.length < 2) { startPlacing((shown || cars[0])?.id ?? null, 'car', null, true); return; }
    carMenu.innerHTML = cars.map(c => `<button class="ctx-item" role="menuitem" data-id="${esc(c.id)}"><span class="ce-dot" style="--car-color:${esc(carColor(c))}">${icon('car')}</span> ${esc(c.name)}</button>`).join('');
    openMenu(carMenu, b);
  },
  menu: () => setDetent(_shown() === 'hidden' ? 'open' : 'hidden'),
  zoom: () => map?.easeTo({ zoom: PLACE_ZOOM + 2 }),
  set: b => confirmPlacementAtCenter(b.dataset.side),
  cancel: () => stopPlacing(),
};
bar.addEventListener('click', e => {
  const b = e.target.closest('[data-act]');
  if (tookDrag() || !b) return;
  e.stopPropagation();  // an opened menu stays
  BAR_ACTS[b.dataset.act](b);
});
carMenu.addEventListener('click', e => {
  const id = e.target.closest('[data-id]')?.dataset.id;
  if (!id) return;
  closeMenu();
  startPlacing(id, 'car', null, true);
});
