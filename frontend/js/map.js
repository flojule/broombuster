// ── Street tiles: one vector source; each feature's urgency is feature-state ──
const TILES_SOURCE     = 'zones-tiles';
const TILES_SRC_LAYER  = 'zones';
const ZONE_LAYERS  = ['zones-fill', 'zones-active', 'zones-band', 'zones-ward', 'zones-casing', 'zones-line', 'zones-side-even', 'zones-side-odd', 'zones-check', 'zones-check-even',
                      'zones-check-odd', 'zones-permit-l', 'zones-permit-r', 'zones-sched', 'zones-edge',
                      'zones-here-halo', 'zones-here', 'zones-label'];
const HOVER_LAYERS = ['zones-fill', 'zones-line'];  // what the target reads
const STREET_LINE_LAYERS = ['zones-line', 'zones-side-even', 'zones-side-odd'];

// A color by feature-state `key` (color(u), default URGENCY[u][prop]); transparent until computed.
function _urgCase(prop, key = 'urgency', color = u => URGENCY[u][prop]) {
  return [
    'match', ['coalesce', ['feature-state', key], ''],
    ...['today', 'tomorrow', 'safe', 'check', 'none'].flatMap(u => [u, color(u)]),
    'rgba(0,0,0,0)',
  ];
}
// Line width by zoom, thicker the more urgent (not color alone); `scale` for a curb, `add` for a casing.
const LINE_W = { 11: 0.8, 14: 1.5, 16: 2.5, 18: 4 };
const LINE_MULT = { today: 2, tomorrow: 1.5, none: 0.35 };
function _lineWidth(key = 'urgency', scale = 1, add = 0) {
  const stops = Object.entries(LINE_W).flatMap(([z, w]) => [Number(z), [
    'case',
    ...Object.entries(LINE_MULT).flatMap(([u, k]) => [['==', ['feature-state', key], u], w * scale * k + add]),
    w * scale + add,
  ]]);
  return ['interpolate', ['linear'], ['zoom'], ...stops];
}

// ── Map init ──────────────────────────────────────────────────────────────────
function initMap(c) {
  _view3d = _stored('bb_view', ['2d', '3d'], '3d') === '3d';
  map = new maplibregl.Map({
    container: 'map',
    style: _mapStyle,
    center: [c.lon, c.lat],
    zoom: c.zoom,
    attributionControl: false,
    pitch: _view3d ? VIEW_PITCH : 0,
    maxPitch: MAX_PITCH,
    transformStyle: (prev, next) => tuneBasemap(next),
  });
  // Our layer icons on demand; any other missing icon a transparent pixel (no warning).
  map.setMissingStyleImageResolver(id => {
    if (!ensureLayerIcon(id) && !map.hasImage(id)) map.addImage(id, { width: 1, height: 1, data: new Uint8Array(4) });
  });
  maplibregl.addProtocol('pmtiles', cachedTileLoader(new pmtiles.Protocol().tile));
  applyMapInsets(false);
  _crosshair.classList.add('visible');
  map.on('load', () => {
    map.resize();
    syncView();
    syncCompass();
    attachMapListeners();
    fillCityJump().catch(e => console.error('[cities]', e));
  });
  map.on('error', (e) => console.error('[MapLibre]', e.error));
}

let _tapTimer = null;  // a single tap, canceled by a double-tap zoom

function attachMapListeners() {
  // A tap brings a marker or street under the target and closes the open item, or zooms to the
  // city whose name it hits; ignored while placing.
  map.on('click', (e) => {
    if (placing) return;
    const marker = markerTapped(e.point);
    const city = !marker && queryNear(e.point, 14, [CITY_NAMES])[0];
    if (city) { map.flyTo({ center: city.geometry.coordinates, zoom: STREET_READ_ZOOM }); return; }
    if (marker || _streetAt(e.point)) map.easeTo({ center: marker || e.lngLat });
    if (_tapTimer) clearTimeout(_tapTimer);
    _tapTimer = setTimeout(() => { _tapTimer = null; clearSelection(); }, 280);
  });
  map.on('dblclick', () => { if (_tapTimer) { clearTimeout(_tapTimer); _tapTimer = null; } });

  // The target's street: live while panning (zooming: the glow only), in full once the map
  // stops, and again when idle if data arrived since.
  let targetStale = true;
  map.on('move', () => {
    if (map.isZooming()) setActiveFeature(_centerFeature()?.id ?? null);
    else renderTargetInfo(undefined, true);
  });
  map.on('move', syncCrosshair);
  map.on('dragstart', () => { _panned = true; });
  map.on('rotate', syncCompass);
  btnView.addEventListener('click', () => map.easeTo({ pitch: _view3d ? 0 : VIEW_PITCH }));
  btnNorth.addEventListener('click', () => map.easeTo({ bearing: 0 }));
  map.on('pitchend', syncView);
  map.on('moveend', () => { targetStale = false; renderTargetInfo(); });
  map.on('sourcedata', () => { targetStale = true; });
  map.on('styledata', () => { targetStale = true; });
  map.on('idle', () => { if (targetStale) { targetStale = false; renderTargetInfo(); } });
  map.on('render', () => { _frame++; });
  map.on('movestart', () => document.body.classList.add('map-moving'));
  map.on('moveend', () => document.body.classList.remove('map-moving'));

  map.on('moveend', syncRegion);
  map.on('moveend', syncTargetKeepout);
  for (const [on, cursor] of [['mouseenter', 'pointer'], ['mouseleave', '']]) {
    map.on(on, CITY_NAMES, () => { if (!placing) map.getCanvas().style.cursor = cursor; });
  }
  map.on('zoomend', syncOverlaysForZoom);
  map.on('zoom', () => { if (_here) updateHereMarker(); });  // the accuracy halo is in meters
  map.on('idle', scheduleUrgencyUpdate);
  // Color tiles as they arrive.
  map.on('sourcedata', (e) => { if (e.sourceId === TILES_SOURCE && e.tile) { _tilesDirty = true; scheduleUrgencyUpdate(); } });
  map.on('moveend', updateMapHint);
  map.on('idle', updateMapHint);
  syncRegion();
}

// Ground meters per px at zoom z and latitude lat (512 px tiles).
const _mPerPx = (z, lat) => 40075016.686 * Math.cos(lat * Math.PI / 180) / (512 * 2 ** z);
function metersPerPx(lat) { return _mPerPx(map.getZoom(), lat); }

// The features of `layers` (those on the map) within `pad` px of screen point p.
function queryNear(p, pad, layers) {
  const ids = layers.filter(l => map.getLayer(l));
  if (!ids.length) return [];
  return map.queryRenderedFeatures(pad ? [[p.x - pad, p.y - pad], [p.x + pad, p.y + pad]] : p, { layers: ids });
}

function _streetAt(p) { return queryNear(p, 8, STREET_LINE_LAYERS).length > 0; }

// What is at the target, queried once per frame: `box` (streets, markers) within TARGET_PAD px, or zoomed in
// as far as a curb (TARGET_REACH_M from the center line), `point` (layer areas).
const TARGET_PAD = 10;
const TARGET_REACH_M = 8;
let _frame = 0;  // frames drawn
let _hitsKey = '', _hits = null;
function targetHits() {
  const c = map.getCenter(), key = `${_frame}|${c.lng}|${c.lat}|${map.getZoom()}`;
  if (key === _hitsKey) return _hits;
  const p = map.project(c);
  const streets = map.getZoom() >= STREET_READ_ZOOM ? HOVER_LAYERS : [];
  const pad = Math.max(TARGET_PAD, TARGET_REACH_M / metersPerPx(c.lat));
  _hits = { p, box: queryNear(p, pad, [...streets, ..._markerLayerIds()]), point: queryNear(p, 0, _overlayFillIds()) };
  _hitsKey = key;
  return _hits;
}

// Runs `cb` once the style accepts sources and layers (styledata or idle).
function whenStyleReady(cb) {
  if (!map) return;
  if (map.isStyleLoaded()) { cb(); return; }
  const check = () => {
    if (!map.isStyleLoaded()) return;
    map.off('styledata', check); map.off('idle', check);
    cb();
  };
  map.on('styledata', check);
  map.on('idle', check);
}

// ── Street colors ─────────────────────────────────────────────────────────────
let _tilesRegion      = null;   // region mounted as the tile source
let _tilesUrl         = null;   // its archive URL (a new tiles_version remounts)
let _verdicts         = new Map();  // verdict key (city|split|sched) -> {u, props, ids: Set}
let _verdictStamp     = '';         // region-local y-m-d-minute the verdicts are for
let _featKey          = new Map();  // feature id -> verdict key in its feature-state
let _tilesDirty       = true;       // tiles loaded since the last pass
let _statePass        = 0;          // bumped when feature-state is written
let _urgencyTimer     = null;
function _resetUrgency() { _evenFirst.clear(); _verdicts = new Map(); _verdictStamp = ''; _featKey = new Map(); _tilesDirty = true; }

// The region's street archive, versioned by content hash.
function _archiveUrl(region) {
  const v = regions[region]?.tiles_version;
  return 'pmtiles://' + window.location.origin + '/tiles/' + region + '.pmtiles' + (v ? '?v=' + encodeURIComponent(v) : '');
}

// The pmtiles tile loader: one fetch per tile for concurrent callers, recent tiles kept (LRU).
const TILE_CACHE_BYTES = 8 * 1024 * 1024;
function cachedTileLoader(load) {
  const done = new Map(), pending = new Map();
  let bytes = 0;
  const keep = (url, data) => {
    done.set(url, data); bytes += data.byteLength;
    for (const [k, d] of done) { if (bytes <= TILE_CACHE_BYTES) break; done.delete(k); bytes -= d.byteLength; }
  };
  return (params, abort) => {
    const url = params.url;
    const hit = done.get(url);
    if (hit) { done.delete(url); done.set(url, hit); return Promise.resolve({ data: hit.slice() }); }
    let p = pending.get(url);
    if (!p) {
      const ac = new AbortController();
      p = { ac, users: 0, res: load(params, ac).then(r => {
        if (r.data && params.type !== 'json') keep(url, r.data);
        return r;
      }).finally(() => { if (pending.get(url) === p) pending.delete(url); }) };
      pending.set(url, p);
    }
    p.users++;
    // A caller's abort ends its wait; the fetch stops when no caller is left.
    return new Promise((resolve, reject) => {
      const onAbort = () => {
        if (--p.users === 0) { p.ac.abort(); pending.delete(url); }
        reject(new DOMException('Aborted', 'AbortError'));
      };
      abort.signal.addEventListener('abort', onAbort, { once: true });
      p.res.then(r => {
        abort.signal.removeEventListener('abort', onAbort);
        if (!abort.signal.aborted) resolve(params.type === 'json' ? r : { ...r, data: r.data && r.data.slice() });
      }, e => { abort.signal.removeEventListener('abort', onAbort); reject(e); });
    });
  };
}

function removeTileLayers() {
  for (const id of ZONE_LAYERS) if (map.getLayer(id)) map.removeLayer(id);
  for (const id of [TILES_SOURCE, LABELS_SOURCE]) if (map.getSource(id)) map.removeSource(id);
}

// Paint that follows the theme, by layer metadata.bbTheme ('line', 'side:<urgency key>', ...).
function themePaint(kind) {
  const dark = document.body.classList.contains('dark');
  const halo = dark ? 'rgba(0,0,0,0.85)' : 'rgba(255,255,255,0.95)';
  const [k, key] = kind.split(':');
  if (k.startsWith('side')) {  // red today, amber tomorrow, else the side's light color
    const by = h => _urgCase('line', key, u => (u === 'check') !== (k === 'side-check') ? 'rgba(0,0,0,0)'
      : isSoon(u) || u === 'none' ? lineColor(u) : bodyVar(`--side-${h}-light`));
    return { 'line-color': _byHue(key, by) };
  }
  return {
    line:   { 'line-color': _urgCase('line', key, u => u === 'check' ? 'rgba(0,0,0,0)' : lineColor(u)) },
    check:  { 'line-color': lineColor('check') },
    casing: { 'line-color': ['match', ['coalesce', ['feature-state', 'urgency'], ''],  // dark under today and tomorrow, light under Clear
      'safe', dark ? 'rgba(0,0,0,0)' : 'rgba(255,255,255,0.95)', dark ? 'rgba(0,0,0,0.75)' : 'rgba(15,23,42,0.55)'] },
    ward:  { 'line-color': dark ? 'rgba(245,248,252,0.75)' : 'rgba(20,28,46,0.7)' },
    rim:   { 'line-color': dark ? 'rgba(255,255,255,0.6)' : 'rgba(30,41,59,0.7)' },
    halo:  { 'line-color': halo },
    focus: { 'line-color': dark ? '#e2e8f0' : '#0f172a' },
    label: { 'text-color': dark ? '#e2e8f0' : '#334155', 'text-halo-color': dark ? '#111827' : '#ffffff' },
    sched: { 'text-color': dark ? '#aab4c0' : '#4b5563', 'text-halo-color': halo },
  }[kind];
}
// `by('a')` or `by('b')`: whether the side painted by `key` is the street's first (js/signs.js evenFirst).
const _byHue = (key, by) => ['case', ['==', ['boolean', ['feature-state', 'even_first'], true], key === 'urgency_even'], by('a'), by('b')];
const themed = (kind, paint = {}) => ({ metadata: { bbTheme: kind }, paint: { ...paint, ...themePaint(kind) } });

// A zone's (Chicago's) edge: a band in its color just inside (positive offset), a thin rim on it.
const BAND_W = { 11: 3, 14: 6, 16: 10, 18: 14 };
const _byZoom = f => ['interpolate', ['linear'], ['zoom'], ...Object.entries(BAND_W).flatMap(([z, w]) => [Number(z), f(w)])];
const RIM_W = ['interpolate', ['linear'], ['zoom'], 11, 0.6, 16, 1.2];
const EDGE_W = ['interpolate', ['linear'], ['zoom'], 11, 1, 16, 1.5];  // a layer area's edge
const HERE_W = ['interpolate', ['linear'], ['zoom'], 11, 2, 16, 3];    // the layer area at the target
const focusOn = key => ['case', ['boolean', ['feature-state', key], false], 1, 0];
const FOCUS_W = ['interpolate', ['linear'], ['zoom'], 11, 2, 16, 4, 18, 5.5];
const HALO_W  = ['interpolate', ['linear'], ['zoom'], 11, 4, 16, 8, 18, 11];

// From PAIR_ZOOM each side has its own line, a few px apart; from CURB_ZOOM they sit on the curbs, CURB_M from the center line.
const PAIR_ZOOM = 14, PAIR_PX = 1.4;
const CURB_ZOOM = 16;
const CURB_M = 4.5;
const STREET_ZOOM = 12;  // tile lines are single streets from here (scripts/build_pmtiles.py)
// Line offset (px) of `m` meters (plus `px`) to the left of the drawing direction when `left`, else right.
function curbOffset(left, m = CURB_M, px = 0) {
  const lat = map.getCenter().lat;
  return ['interpolate', ['linear'], ['zoom'], ...[PAIR_ZOOM, 15, 16, 17, 18, 19, 20, 22].flatMap(z => {
    const o = z < 15 ? PAIR_PX : m / _mPerPx(z, lat) + px;
    return [z, ['case', left, -o, o]];
  })];
}
// A side's curb is left of the drawing direction: the even side when even_left.
const _evenLeft = ['!=', ['get', 'even_left'], false];
const curbLeft = side => side === 'even' ? _evenLeft : ['!', _evenLeft];

// Where the basemap's labels start (after its last non-symbol layer, ours skipped).
function firstLabelLayer(layers = map.getStyle().layers) {
  const base = layers.filter(l => !ZONE_LAYERS.includes(l.id) && !l.id.startsWith(LAYER_PREFIX));
  return base[base.findLastIndex(l => l.type !== 'symbol') + 1]?.id;
}

// The basemap tuned: place names end at street zoom, brighter dark labels, quiet filters, 3D buildings.
const PLACE_MAXZOOM = 14;
const DARK_LABEL = { 'text-color': '#b8c0cc', 'text-halo-color': 'rgba(0,0,0,0.9)', 'text-halo-width': 1.5 };
function _darkLabel(l) { return l.type === 'symbol' && /^(highway_name|place_)/.test(l.id); }
function tuneBasemap(style) {
  const dark = document.body.classList.contains('dark');
  let layers = style.layers.flatMap(l => {
    if (l.filter) l = { ...l, filter: _quietFilter(l.filter) };
    if (l.type === 'symbol' && /^(place|label)_/.test(l.id)) l = { ...l, maxzoom: Math.min(l.maxzoom ?? 24, PLACE_MAXZOOM) };
    if (dark && _darkLabel(l)) l = { ...l, paint: { ...l.paint, ...DARK_LABEL } };
    return l['source-layer'] === 'building' && l.type === 'fill' ? [l, _buildingsLayer(l.source, dark)] : [l];
  });
  const src = layers.find(l => l.id === BUILDINGS_LAYER)?.source;
  if (src) layers.push(_houseNumbersLayer(src, dark));
  layers = _withCityNames(layers, dark);
  return { ...style, light: { anchor: 'viewport', position: [1.15, 210, 30], intensity: dark ? 0.3 : 0.25 },
           sources: { ...style.sources, ..._citySources() }, layers };
}

// ── Zoomed out: the covered cities' names over their shaded streets (frontend/coverage.geojson) ──
const CITY_NAMES = 'bb-city-names', CITY_SHADE = 'bb-city-shade', TARGET_KEEPOUT = 'bb-target-keepout';
const _targetPoint = () => { const c = map?.getCenter(); return { type: 'Point', coordinates: c ? [c.lng, c.lat] : [0, 0] }; };
const _citySources = () => ({
  [CITY_NAMES]: { type: 'geojson', data: document.getElementById('coverage').href },
  [TARGET_KEEPOUT]: { type: 'geojson', data: _targetPoint() },
});
// The basemap's own names of the covered cities out, its other places gray and without dots.
const _isPlace = l => l.type === 'symbol' && /^(place|label)_(city|town|village|suburb|other)/.test(l.id);
function _notCovered() {
  const covered = Object.values(regions).flatMap(r => Object.values(r.cities));
  const name = ['coalesce', ['get', 'name:en'], ['get', 'name:latin'], ['get', 'name'], ''];
  return ['any', ['>=', ['zoom'], AREA_ZOOM], ['!', ['in', name, ['literal', covered]]]];
}
// The city list arrived after the basemap.
function syncPlaceNames() {
  for (const l of map.getStyle()?.layers || []) if (_isPlace(l)) map.setFilter(l.id, ['all', _notCovered(), ...l.filter.slice(2)]);
}
function _quietPlace(l, dark) {
  if (!_isPlace(l)) return l;
  const color = l.paint?.['text-color'];
  return { ...l, filter: ['all', _notCovered(), ...(l.filter ? [l.filter] : [])], paint: { ...l.paint, 'icon-opacity': ['step', ['zoom'], 0, AREA_ZOOM, 1],
    ...(typeof color === 'string' && { 'text-color': ['step', ['zoom'], dark ? '#7b8592' : '#7a828c', AREA_ZOOM, color] }) } };
}
function _withCityNames(layers, dark) {
  const at = layers.findIndex(l => l.type === 'symbol');
  const shade = { id: CITY_SHADE, type: 'fill', source: CITY_NAMES, maxzoom: AREA_ZOOM, filter: ['==', ['geometry-type'], 'Polygon'],
                  paint: { 'fill-color': '#2563eb', 'fill-opacity': dark ? 0.34 : 0.2, 'fill-antialias': false } };
  const names = {
    id: CITY_NAMES, type: 'symbol', source: CITY_NAMES, maxzoom: AREA_ZOOM, filter: ['==', ['geometry-type'], 'Point'],
    layout: {
      'text-field': ['get', 'name'], 'text-font': ['Noto Sans Bold'], 'text-padding': 3,
      'text-size': ['interpolate', ['linear'], ['zoom'], 5, ['match', ['get', 'size'], 3, 13, 12], AREA_ZOOM, ['match', ['get', 'size'], 3, 18, 2, 16, 14]],
      'symbol-sort-key': ['-', 0, ['get', 'km']],  // the most covered streets first
      'text-variable-anchor': ['center', 'bottom', 'top', 'right', 'left'], 'text-radial-offset': 0.35,
    },
    paint: { 'text-color': dark ? '#f1f5f9' : '#0f172a', 'text-halo-color': dark ? '#0b0d10' : '#ffffff', 'text-halo-width': 1.6 },
  };
  // An empty icon at the target, placed first: the names keep off it.
  const keepout = { id: TARGET_KEEPOUT, type: 'symbol', source: TARGET_KEEPOUT, maxzoom: AREA_ZOOM,
                    layout: { 'icon-image': 'bb-empty', 'icon-padding': 22 } };
  const quiet = layers.map(l => _quietPlace(l, dark));
  return [...quiet.slice(0, at), shade, ...quiet.slice(at), names, keepout];
}
function syncTargetKeepout() {
  if (map.getZoom() < AREA_ZOOM) map.getSource(TARGET_KEEPOUT)?.setData(_targetPoint());
}

// ── 3D view: tilted, buildings raised, house numbers close in; 2D: flat ──────
const VIEW_PITCH = 50, MAX_PITCH = 60;
const BUILDINGS_LAYER = 'bb-buildings', HOUSE_NUMBERS_LAYER = 'bb-housenumbers';
let _view3d = true;  // read from storage in initMap
function _buildingsLayer(source, dark) {
  return {
    id: BUILDINGS_LAYER, type: 'fill-extrusion', source, 'source-layer': 'building', minzoom: 15,
    layout: { visibility: _view3d ? 'visible' : 'none' },
    paint: { 'fill-extrusion-color': dark ? '#2a2e35' : '#f4f2ee',
             'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 4],
             'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
             'fill-extrusion-opacity': ['interpolate', ['linear'], ['zoom'], 15, 0, 16, 0.9] },
  };
}
function _houseNumbersLayer(source, dark) {
  return {
    id: HOUSE_NUMBERS_LAYER, type: 'symbol', source, 'source-layer': 'housenumber', minzoom: 17,
    layout: { 'text-field': ['get', 'housenumber'], 'text-font': ['Noto Sans Regular'], 'text-size': 10, 'text-padding': 2 },
    paint: dark ? { 'text-color': '#9aa3ad', 'text-halo-color': 'rgba(0,0,0,0.8)', 'text-halo-width': 1 }
                : { 'text-color': '#5f6670', 'text-halo-color': 'rgba(255,255,255,0.85)', 'text-halo-width': 1 },
  };
}
// Tilted is 3D, flat is 2D; remembered.
function syncView() {
  const on = map.getPitch() > 1;
  if (on !== _view3d) { _view3d = on; _store('bb_view', on ? '3d' : '2d'); }
  if (map.getLayer(BUILDINGS_LAYER)) map.setLayoutProperty(BUILDINGS_LAYER, 'visibility', on ? 'visible' : 'none');
  btnView.setAttribute('aria-pressed', String(on));
}
// The compass shows only while the map is turned; its needle points north.
function syncCompass() {
  const b = map.getBearing();
  btnNorth.hidden = Math.abs(b) < 0.5;
  btnNorth.firstElementChild.style.transform = `rotate(${-b}deg)`;
}

// A number comparison on a property some features lack: false, without MapLibre's null warning.
const _MISSING = { '<': 1e9, '<=': 1e9, '>': -1e9, '>=': -1e9 };
function _quietFilter(f) {
  if (!Array.isArray(f)) return f;
  if (_MISSING[f[0]] && Array.isArray(f[1]) && f[1][0] === 'get' && f[1].length === 2 && typeof f[2] === 'number') {
    return [f[0], ['coalesce', f[1], _MISSING[f[0]]], f[2]];
  }
  return f.map(_quietFilter);
}

function addTilePaintLayers() {
  const below = firstLabelLayer();
  const addLayer = def => map.addLayer({ source: TILES_SOURCE, 'source-layer': TILES_SRC_LAYER, ...def }, below);
  const zone = ['==', ['get', 'render_type'], 'polygon'];
  addLayer({ id: 'zones-fill', type: 'fill', filter: zone,
             paint: { 'fill-color': _urgCase('fill'), 'fill-opacity': ['interpolate', ['linear'], ['zoom'], AREA_ZOOM, 0.35, 13, 1] } });
  // The street at the target: a blue glow (feature-state `active`).
  addLayer({
    id: 'zones-active', type: 'line', filter: ['!', zone], minzoom: STREET_ZOOM,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': 'rgba(59,130,246,0.35)', 'line-blur': 2, 'line-opacity': focusOn('active'),
             'line-width': ['interpolate', ['linear'], ['zoom'], 11, 6, 16, 14, 18, 20] },
  });
  addLayer({
    id: 'zones-band', type: 'line', filter: zone, layout: { 'line-join': 'round' },
    paint: { 'line-color': _urgCase('band'), 'line-width': _byZoom(w => w), 'line-offset': _byZoom(w => w / 2),
             'line-opacity': ['match', ['coalesce', ['feature-state', 'urgency'], ''], 'none', 0.3, 0.6] },
  });
  addLayer({
    id: 'zones-ward', type: 'line', filter: ['==', ['get', 'render_type'], 'ward_boundary'],
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    ...themed('ward', { 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1.0, 13, 2.0, 16, 3.2, 18, 4.5] }),
  });
  const cased = ['match', ['coalesce', ['feature-state', 'urgency'], ''], 'today', 1, 'tomorrow', 1, 'safe', 1, 0];
  // Faint zoomed out; 0 from PAIR_ZOOM (still queried, not drawn). `on`: 1 or a per-feature expression.
  const lineOpacity = (on = 1) => ['interpolate', ['linear'], ['zoom'],
    AREA_ZOOM, ['*', 0.45, on], 13, on, PAIR_ZOOM - 0.01, on, PAIR_ZOOM, 0];
  const isLine = ['==', ['get', 'render_type'], 'line'];
  const CURB_SCALE = 0.8;  // a curb's width, of a line's
  addLayer({
    id: 'zones-casing', type: 'line', filter: isLine, maxzoom: PAIR_ZOOM,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    ...themed('casing', { 'line-width': _lineWidth('urgency', 1, 2),
      'line-opacity': lineOpacity(cased) }),
  });
  addLayer({
    id: 'zones-line', type: 'line', filter: isLine,
    layout: { 'line-cap': 'round', 'line-join': 'round' },
    ...themed('line', { 'line-width': _lineWidth(), 'line-opacity': lineOpacity() }),
  });
  // Check sign: dashed.
  const isCheck = ['case', ['==', ['feature-state', 'urgency'], 'check'], 1, 0];
  addLayer({
    id: 'zones-check', type: 'line', filter: isLine, maxzoom: PAIR_ZOOM,
    ...themed('check', { 'line-width': _lineWidth(), 'line-dasharray': [2, 1.5],
      'line-opacity': lineOpacity(isCheck) }),
  });
  // Each side on its own from PAIR_ZOOM: its line, its Check sign dashes.
  for (const key of ['urgency_even', 'urgency_odd']) {
    const side = key.slice(8), paint = { 'line-width': _lineWidth(key, CURB_SCALE), 'line-offset': curbOffset(curbLeft(side)) };
    const add = (id, kind, more) => addLayer({ id: `zones-${id}-${side}`, type: 'line', minzoom: PAIR_ZOOM, filter: isLine,
      layout: { 'line-join': 'round' }, ...themed(`${kind}:${key}`, { ...paint, ...more }) });
    add('side', 'side');
    add('check', 'side-check', { 'line-dasharray': [2, 1.5] });
  }
  // Each curb's permit area (pl / pr: left / right): a dotted line outside it, while Permit areas is on.
  for (const [side, left] of [['l', true], ['r', false]]) {
    addLayer({
      id: `zones-permit-${side}`, type: 'line', minzoom: CURB_ZOOM, filter: ['all', isLine, ['has', 'p' + side]],
      layout: { 'line-cap': 'round', 'line-join': 'round', visibility: permitEdgesOn() ? 'visible' : 'none' },
      paint: { 'line-color': ['get', 'p' + side], 'line-width': 2, 'line-dasharray': [0.1, 2],
               'line-offset': curbOffset(left, CURB_M, 5) },
    });
  }
  // Each curb's sign (days and time) as plain text along it, past its permit edge (updateCurbLabels).
  if (!map.getSource(LABELS_SOURCE)) map.addSource(LABELS_SOURCE, { type: 'geojson', data: _noFeatures });
  map.addLayer({
    id: 'zones-sched', type: 'symbol', source: LABELS_SOURCE, minzoom: LABEL_ZOOM,
    layout: { 'symbol-placement': 'line-center', 'text-field': ['get', 't'], 'text-size': 11, 'text-font': ['Noto Sans Regular'],
              'text-padding': 6, 'text-max-angle': 30, 'text-pitch-alignment': 'viewport' },
    ...themed('sched', { 'text-halo-width': 1.4 }),
  });  // on top: placed before street names and house numbers (F28)
  _labelsKey = '';
  // Over the streets: zone rims, the zone at the target outlined, zone names along their edges.
  addLayer({ id: 'zones-edge', type: 'line', filter: zone, ...themed('rim', { 'line-width': RIM_W }) });
  addLayer({ id: 'zones-here-halo', type: 'line', filter: zone, layout: { 'line-join': 'round' },
             ...themed('halo', { 'line-width': HALO_W, 'line-opacity': focusOn('active') }) });
  addLayer({ id: 'zones-here', type: 'line', filter: zone, layout: { 'line-join': 'round' },
             ...themed('focus', { 'line-width': FOCUS_W, 'line-opacity': focusOn('active') }) });
  addLayer({
    id: 'zones-label', type: 'symbol', filter: zone, minzoom: 14,
    layout: { 'symbol-placement': 'line', 'symbol-spacing': 260, 'text-field': ['upcase', ['coalesce', ['get', 'street'], '']],
              'text-font': ['Noto Sans Bold'], 'text-size': 11, 'text-offset': [0, 1.3], 'text-letter-spacing': 0.04 },
    ...themed('label', { 'text-halo-width': 1.8 }),
  });
  _activeId = null;
}

// The feature at the target is marked by feature-state (a filter change lags a pan).
let _activeId = null;
// Moves the true feature-state `key` from feature `from` to `to` (null: none).
function swapState(at, key, from, to) {
  if (from != null) map.setFeatureState(at(from), { [key]: false });
  if (to != null) map.setFeatureState(at(to), { [key]: true });
}
const _tileAt = id => ({ source: TILES_SOURCE, sourceLayer: TILES_SRC_LAYER, id });
function setActiveFeature(id) {
  markOverlayAtTarget();
  if (id === _activeId || !map?.getSource(TILES_SOURCE)) return;
  swapState(_tileAt, 'active', _activeId, id);
  _activeId = id;
}
// After a basemap switch: mark the target and write the street colors afresh.
function remarkTarget() {
  if (map.getSource(TILES_SOURCE)) swapState(_tileAt, 'active', _activeId, null);
  _activeId = null;
  _featKey = new Map(); _tilesDirty = true;
  resetOverlayMarks();
  renderTargetInfo();
}

// ── The region under the map center ──────────────────────────────────────────
function syncRegion() {
  if (!map) return;
  const c = map.getCenter();
  const key = map.getZoom() < AREA_ZOOM ? null : regionAt(c.lat, c.lng);
  if (key) _region = key;
  ensureTiles();
}

// Mounts the region's streets once /api/cities settled (the URL carries its tiles_version).
function ensureTiles() {
  if (!map || !_region || !_citiesSettled) return;
  whenStyleReady(() => {
    const region = _region;  // now, not when queued
    if (_tilesUrl !== _archiveUrl(region)) {
      removeTileLayers();
      _resetUrgency();
      _tilesUrl = _archiveUrl(region);
      map.addSource(TILES_SOURCE, { type: 'vector', url: _tilesUrl });
      addTilePaintLayers();
      _tilesRegion = region;
    }
    syncOverlays();
    scheduleUrgencyUpdate();
  });
}

// Throttled, not debounced: a stream of tile loads must not postpone the pass.
function scheduleUrgencyUpdate() {
  if (_urgencyTimer) return;
  _urgencyTimer = setTimeout(() => { _urgencyTimer = null; applyUrgencyStates(); }, 50);
}

const _verdictKey = props => props.city + '|' + ('even_left' in props) + '|' + (props.sched || '');
const _sameVerdict = (a, b) => a.urgency === b.urgency && a.urgency_even === b.urgency_even && a.urgency_odd === b.urgency_odd;

// A schedule's colors at `now` ({urgency, urgency_even?, urgency_odd?}); v.none is cached per day.
function _verdictFor(v, now) {
  const props = v.props, split = 'even_left' in props;
  const entries = tileEntries(props);
  const day = BroomUrgency.dayKey(now);
  if (v.noneDay !== day) { v.none = !tileHasSched(props); v.noneDay = day; }
  const none = v.none;
  const skip = sweepSkip(_tilesRegion, props.city);
  // No line to show is no sweeping, unless the data can't tell.
  const verdict = es => !es.length || (none && !es.some(e => BroomUrgency.unknownReason(e.code, now))) ? 'none'
    : BroomUrgency.checkDaySweeping(es, now, skip);
  const u = { urgency: verdict(entries) };
  if (split) {
    u.urgency_even = verdict(tileSideEntries(props, 'even'));
    u.urgency_odd = verdict(tileSideEntries(props, 'odd'));
  } else if (props.render_type === 'line') {
    u.urgency_even = u.urgency_odd = u.urgency;
  }
  return u;
}

// Writes the street colors to feature-state: each feature once as its tile loads, and each
// minute only the features whose schedule's verdict changed.
function applyUrgencyStates() {
  if (!map || !_tilesRegion || !map.getSource(TILES_SOURCE)) return;
  const now = regionNow(_tilesRegion);
  const stamp = now.y + '-' + now.m + '-' + now.d + '-' + now.min;
  let wrote = false;
  if (stamp !== _verdictStamp) {
    _verdictStamp = stamp;
    for (const v of _verdicts.values()) {
      const u = _verdictFor(v, now);
      if (_sameVerdict(u, v.u)) continue;
      v.u = u;
      for (const id of v.ids) map.setFeatureState(_tileAt(id), u);
      wrote ||= v.ids.size > 0;
    }
  }
  if (_tilesDirty) {
    _tilesDirty = false;
    for (const f of map.querySourceFeatures(TILES_SOURCE, { sourceLayer: TILES_SRC_LAYER })) {
      const id = f.id;
      if (id == null) continue;
      const key = _verdictKey(f.properties), had = _featKey.get(id);
      if (had === key) continue;
      let v = _verdicts.get(key);
      if (!v) {
        _verdicts.set(key, v = { props: f.properties, ids: new Set() });
        v.u = _verdictFor(v, now);
      }
      if (had !== undefined) _verdicts.get(had)?.ids.delete(id);
      v.ids.add(id);
      _featKey.set(id, key);
      map.setFeatureState(_tileAt(id), 'even_left' in f.properties ? { ...v.u, even_first: evenFirst(f) } : v.u);
      wrote = true;
    }
  }
  if (wrote) _statePass++;
  updateCurbLabels();
}
const _featVerdict = id => _verdicts.get(_featKey.get(id))?.u;

// ── Curb signs ("Tu Th 9-11AM") beside each curb, zoomed in: a GeoJSON source ──
const LABEL_ZOOM = 17;
const LABELS_SOURCE = 'zones-sched-src';
const _noFeatures = { type: 'FeatureCollection', features: [] };
let _labelsKey = '';  // view, minute and state pass the labels are for
const _M_PER_DEG = 111320;
const _shortDays = s => s.replace(/\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b/g, d => d.slice(0, 2)).replace(/, /g, ' ');

// A [lon, lat] polyline moved `m` meters to its left (negative: right).
function _shiftLine(c, m) {
  return c.map((pt, i) => {
    const a = c[Math.max(0, i - 1)], b = c[Math.min(c.length - 1, i + 1)];
    const kx = _M_PER_DEG * Math.cos(pt[1] * Math.PI / 180);
    const dx = (b[0] - a[0]) * kx, dy = (b[1] - a[1]) * _M_PER_DEG, n = Math.hypot(dx, dy) || 1;
    return [pt[0] - dy / n * m / kx, pt[1] + dx / n * m / _M_PER_DEG];
  });
}

function updateCurbLabels() {
  const src = map?.getSource(LABELS_SOURCE);
  if (!src || !_tilesRegion || map.getZoom() < LABEL_ZOOM - 0.5) return;
  const now = regionNow(_tilesRegion), b = map.getBounds();
  const key = [b.toArray().flat().map(v => v.toFixed(4)), map.getZoom().toFixed(1), _verdictStamp, _statePass].join('|');
  if (key === _labelsKey) return;
  _labelsKey = key;
  // Beside the curb's line, past its permit edge.
  const off = CURB_M + 12 * _mPerPx(map.getZoom(), map.getCenter().lat);
  const inView = c => {  // the line's box overlaps the view
    const xs = c.map(q => q[0]), ys = c.map(q => q[1]);
    return Math.max(...xs) >= b.getWest() && Math.min(...xs) <= b.getEast()
        && Math.max(...ys) >= b.getSouth() && Math.min(...ys) <= b.getNorth();
  };
  const feats = [], seen = new Set(), texts = new Map();
  for (const f of map.querySourceFeatures(TILES_SOURCE, { sourceLayer: TILES_SRC_LAYER, filter: ['==', ['get', 'render_type'], 'line'] })) {
    const st = _featVerdict(f.id);
    if (!st) continue;
    const parts = f.geometry.type === 'LineString' ? [f.geometry.coordinates] : f.geometry.coordinates;
    for (const c of parts) {
      if (c.length < 2 || !inView(c)) continue;
      for (const side of ['even', 'odd']) {
        const k = `${f.id}|${side}|${c[0][0].toFixed(5)},${c[0][1].toFixed(5)}`;
        if (seen.has(k)) continue;
        seen.add(k);
        const tk = f.properties.sched + '|' + side;
        if (!texts.has(tk)) {
          const es = tileSideEntries(f.properties, side);
          const ls = sourceLines(es, now);
          texts.set(tk, ls.map(l => `${_shortDays(l.days)} ${l.time}`.trim()).join(' / '));
        }
        const t = texts.get(tk);
        if (!t) continue;
        const left = (f.properties.even_left !== false) === (side === 'even');
        feats.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: _shiftLine(c, left ? off : -off) },
                     properties: { t } });
      }
    }
  }
  src.setData({ type: 'FeatureCollection', features: feats });
}

// A tile feature's schedule entries [{code, time, desc, side}], all and per side; parsed once, shared read-only.
const _entriesMemo = new Map();  // sched string -> {all, even, odd}
function _tileSched(props) {
  const s = props.sched || '[]';
  let m = _entriesMemo.get(s);
  if (!m) {
    const all = JSON.parse(s);
    m = { all, even: all.filter(e => e.side === 'even'), odd: all.filter(e => e.side === 'odd') };
    if (_entriesMemo.size >= 5000) _entriesMemo.clear();
    _entriesMemo.set(s, m);
  }
  return m;
}
function tileEntries(props) { return _tileSched(props).all; }
function tileSideEntries(props, side) { return _tileSched(props)[side]; }

// Whether a side of a tile feature has a schedule to show.
function tileHasSched(props) {
  const now = regionNow(_tilesRegion);
  return ['even', 'odd'].some(side => BroomUrgency.formatScheduleSide(tileSideEntries(props, side), now).length);
}
