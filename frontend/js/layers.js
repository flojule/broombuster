// ── Map layers (the Layers button): drawn under the street colors, points over them ──
// Per layer: color (a feature's own `color`, edged in `edge` when pale, wins); key: the menu
// swatch; icon/line: a point marker's glyph (fill: filled); minzoom; tint: a light fill and
// band (permit areas); focus: the area at the target outlined. No layer takes red, amber or green.
const LAYER_STYLE = {
  parking: { color: '#7c3aed', focus: true, tint: ['interpolate', ['linear'], ['zoom'], 12, 0.12, 17, 0.08], key: 'conic-gradient(#7c3aed 0 25%, #0d9488 0 50%, #c026d3 0 75%, #2563eb 0)' },
  meters:  { get color() { return bodyVar('--rule-meter'); }, minzoom: 16 },
  winter:  { color: cssVar('--rule-snow') },
  ev:      { color: '#0369a1', minzoom: 12, fill: true, icon: 'M13.5 3 6 13.5h5L10 21l8-11h-5.2l.7-7z' },
  markets: { color: '#7e22ce', fill: true, icon: 'M3.5 20.5 12 9.6a3.3 3.3 0 0 1 4.9 4.1z', line: 'M15.4 8.6l.9-4.6M16.4 9.6l4.4-1.2M15.9 9.1l3.6-3.6' },
  closures: { get color() { return bodyVar('--muted'); }, key: 'repeating-linear-gradient(90deg, var(--muted) 0 6px, transparent 6px 10px)' },  // dashed, as drawn
};
const LAYER_PREFIX = 'lyr-';
const LAYER_GRAY = '#475569';  // a layer with no color of its own
const layersMenu = document.getElementById('layers-menu');
// Only closures start on; the choice is remembered.
let _layersOff = new Set(_readJSON('bb_layers_off') || Object.keys(LAYER_STYLE).filter(id => id !== 'closures'));
const _isOn = id => !_layersOff.has(id);
const permitEdgesOn = () => _isOn('parking');
let _layersRegion = null;  // region whose overlays are on the map

function _regionLayers() { return regions[_tilesRegion || _region]?.layers || []; }

// A point layer's marker: a disc in its color with a white rim and glyph (2x pixels).
const _ICON_PX = 44;
const _iconCanvases = {};
function _iconCanvas(id) {
  if (_iconCanvases[id]) return _iconCanvases[id];
  const st = LAYER_STYLE[id], c = document.createElement('canvas');
  c.width = c.height = _ICON_PX;
  const g = c.getContext('2d'), r = _ICON_PX / 2;
  g.beginPath(); g.arc(r, r, r - 1, 0, 2 * Math.PI);
  g.fillStyle = '#fff'; g.fill();
  g.beginPath(); g.arc(r, r, r - 4, 0, 2 * Math.PI);
  g.fillStyle = st.color; g.fill();
  g.translate(r - 13, r - 13); g.scale(26 / 24, 26 / 24);
  const glyph = new Path2D(st.icon);
  g.fillStyle = g.strokeStyle = '#fff';
  g.lineWidth = 2.2; g.lineCap = g.lineJoin = 'round';
  if (st.fill) g.fill(glyph); else g.stroke(glyph);
  if (st.line) g.stroke(new Path2D(st.line));
  return (_iconCanvases[id] = c);
}
const _ICON = `${LAYER_PREFIX}ic-`;
// Adds the map image `name` when it is a layer's marker; returns whether it is one.
function ensureLayerIcon(name) {
  const id = name.startsWith(_ICON) && name.slice(_ICON.length);
  if (!LAYER_STYLE[id]?.icon) return false;
  if (!map.hasImage(name)) {
    const c = _iconCanvas(id);
    map.addImage(name, c.getContext('2d').getImageData(0, 0, c.width, c.height), { pixelRatio: 2 });
  }
  return true;
}

// An overlay's style layer ids: [area fill, line, point, area edge, the area at the target].
const _ids = id => ['fill', 'line', 'pt', 'rim', 'here'].map(k => `${LAYER_PREFIX}${id}-${k}`);
// A tinted area's band inside its edge (px).
const TINT_BAND_W = ['interpolate', ['linear'], ['zoom'], 11, 2, 14, 5, 16, 7];
const TINT_BAND_OFFSET = ['interpolate', ['linear'], ['zoom'], 11, 1, 14, 2.5, 16, 3.5];
const _fadeIn = (a, b) => ['interpolate', ['linear'], ['zoom'], CURB_ZOOM - 0.5, a, CURB_ZOOM + 0.5, b];
function _markerLayerIds() {
  return _regionLayers().filter(l => LAYER_STYLE[l.id]?.icon).map(l => _ids(l.id)[2]).filter(id => map?.getLayer(id));
}
function _overlayFillIds() {
  return _regionLayers().map(l => _ids(l.id)[0]).filter(id => map?.getLayer(id));
}
// Of features `fs`, the marker nearest screen point p, else null.
function _nearestMarker(fs, p) {
  const ids = new Set(_markerLayerIds());
  const d = f => { const q = map.project(f.geometry.coordinates); return Math.hypot(q.x - p.x, q.y - p.y); };
  return fs.filter(f => ids.has(f.layer.id) && f.geometry.type === 'Point').sort((a, b) => d(a) - d(b))[0] || null;
}
// The marker within 14 px of a tap, as [lon, lat], else null.
function markerTapped(p) { return _nearestMarker(queryNear(p, 14, _markerLayerIds()), p)?.geometry.coordinates || null; }
// The marker at the target as a card rule ({theme, label, rule, city, color}), or none.
function overlayMarkersAtTarget() {
  if (!map) return [];
  const hits = targetHits(), f = _nearestMarker(hits.box, hits.p);
  if (!f) return [];
  const theme = f.layer.id.slice(LAYER_PREFIX.length, -'-pt'.length), p = f.properties;
  return [{ theme, label: p.label || p.title || '', rule: p.rule || '', city: p.city,
            color: p.color || LAYER_STYLE[theme]?.color || LAYER_GRAY }];
}

function _removeOverlay(id) {
  for (const lid of _ids(id)) if (map.getLayer(lid)) map.removeLayer(lid);
  if (map.getSource(LAYER_PREFIX + id)) map.removeSource(LAYER_PREFIX + id);
  delete _hereId[id];
}

// A layer's feature for feature-state (a tiled layer's is in its source layer).
function _overlayAt(id) {
  const source = LAYER_PREFIX + id, sourceLayer = map.getSource(source)?.type === 'vector' ? id : undefined;
  return fid => ({ source, sourceLayer, id: fid });
}

// A GeoJSON layer waits until the zoom shows it (meters: one file per region).
function _waitsForZoom(layer) {
  const min = LAYER_STYLE[layer.id]?.minzoom || 0;
  return !layer.tiles && !map.getSource(LAYER_PREFIX + layer.id) && map.getZoom() < min;
}
function syncOverlaysForZoom() {
  if (_regionLayers().some(l => _isOn(l.id) && !map.getSource(LAYER_PREFIX + l.id))) whenStyleReady(syncOverlays);
}

function _addOverlay(layer) {
  if (_waitsForZoom(layer)) return;
  const src = LAYER_PREFIX + layer.id, st = LAYER_STYLE[layer.id] || {};
  const color = ['coalesce', ['get', 'color'], st.color || LAYER_GRAY];
  if (!map.getSource(src)) {
    map.addSource(src, layer.tiles
      ? { type: 'vector', url: 'pmtiles://' + window.location.origin + layer.tiles }
      : { type: 'geojson', data: layer.url, generateId: true });
  }
  const [fill, line, pt, rim, here] = _ids(layer.id);
  const below = map.getLayer('zones-fill') ? 'zones-fill' : undefined;  // under the street colors
  const over = firstLabelLayer();  // over them, under the basemap's names
  const base = { source: src, ...(layer.tiles ? { 'source-layer': layer.id } : {}), ...(st.minzoom ? { minzoom: st.minzoom } : {}) };
  const is = (...types) => ['in', ['geometry-type'], ['literal', types]];
  const lines = is('LineString', 'MultiLineString');
  const curb = ['==', ['get', 'kind'], 'curb'];
  const poly = ['all', is('Polygon', 'MultiPolygon'), ['!', curb]];
  const meters = layer.id === 'meters', permits = layer.id === 'parking';
  // Permit areas hand over to the curbs' dotted edges at CURB_ZOOM.
  const edgeOpacity = a => permits ? _fadeIn(a, 0) : a;
  const add = (def, before) => { if (!map.getLayer(def.id)) map.addLayer({ ...base, ...def }, before); };
  const edge = ['coalesce', ['get', 'edge'], color];
  // Areas: a fill (clear or tinted) the target finds; a soft band under the streets, else a thin edge over them.
  add({ id: fill, type: 'fill', filter: poly, paint: { 'fill-color': color, 'fill-opacity': st.tint || 0 } }, below);
  if (st.tint) {
    add({ id: rim, type: 'line', filter: poly, layout: { 'line-join': 'round' },
          paint: { 'line-color': color, 'line-width': TINT_BAND_W, 'line-offset': TINT_BAND_OFFSET,
                   'line-opacity': edgeOpacity(0.35) } }, below);
  } else if (!meters) {
    add({ id: rim, type: 'line', filter: poly, layout: { 'line-join': 'round' },
          paint: { 'line-color': edge, 'line-width': EDGE_W, 'line-opacity': edgeOpacity(0.9) } }, over);
  }
  if (st.focus) {
    add({ id: here, type: 'line', filter: poly, layout: { 'line-join': 'round' },
          paint: { 'line-color': edge, 'line-width': HERE_W, 'line-opacity': edgeOpacity(focusOn('here')) } }, over);
  }
  // Lines: dashed (closures); meters' blocks thin, solid and gray.
  add({ id: line, type: 'line', filter: ['all', lines, ['!', curb]], layout: meters ? { 'line-cap': 'round' } : {},
        paint: meters
          ? { 'line-color': color, 'line-opacity': 0.6, 'line-width': ['interpolate', ['linear'], ['zoom'], 16, 1.5, 18, 3] }
          : { 'line-color': color, 'line-opacity': 0.8, 'line-dasharray': [2, 1.5],
              'line-width': ['interpolate', ['linear'], ['zoom'], 11, 1, 16, 2.5] } }, below);
  const points = is('Point', 'MultiPoint');
  if (st.icon) {
    ensureLayerIcon(_ICON + layer.id);
    add({ id: pt, type: 'symbol', filter: points,
          layout: { 'icon-image': _ICON + layer.id, 'icon-allow-overlap': layer.id === 'markets',
                    'icon-size': ['interpolate', ['linear'], ['zoom'], 11, 0.6, 15, 1] } });
  } else {
    add({ id: pt, type: 'circle', filter: points,
          paint: { 'circle-color': color, 'circle-opacity': meters ? 0.85 : 1,
                   'circle-stroke-color': '#fff', 'circle-stroke-width': meters ? 0.6 : 1.5,
                   'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 3, 15, meters ? 1.6 : 5, 18, meters ? 3.5 : 6] } });
  }
}

// Puts the region's turned-on layers on the map (once the style is ready).
function syncOverlays() {
  if (!map) return;
  const region = _tilesRegion || _region;
  if (_layersRegion && _layersRegion !== region) {
    for (const l of regions[_layersRegion]?.layers || []) _removeOverlay(l.id);
  }
  _layersRegion = region;
  for (const l of _regionLayers()) {
    if (_isOn(l.id)) _addOverlay(l); else _removeOverlay(l.id);
  }
  for (const id of ['zones-permit-l', 'zones-permit-r']) {
    if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', permitEdgesOn() ? 'visible' : 'none');
  }
}

// The legend folds under its own row (remembered).
let _legendOpen = _read('bb_legend') !== '0';
// The street colors as the map draws them: swatch thickness as the map's, Check sign dashed.
function _legendHTML() {
  const items = [['today', 'Today', 3], ['tomorrow', 'Tomorrow', 2], ['safe', 'Clear', 1], ['check', 'Check sign', 1], ['none', 'No sweeping', 0]]
    .map(([u, name, w]) => `<li><i class="lg lg-${w} lg-${u}"></i>${name}</li>`).join('');
  return `<button class="ctx-item lyr-legend-btn" aria-expanded="${_legendOpen}" aria-controls="lyr-legend">`
       + `Legend<svg class="ic lyr-chev" aria-hidden="true"><use href="#i-chevron-right"/></svg></button>`
       + `<div class="lyr-legend" id="lyr-legend"${_legendOpen ? '' : ' hidden'}><b>Streets</b><ul class="legend">${items}</ul>`
       + `<b>Clear, zoomed in</b><ul class="legend"><li><i class="lg lg-1 lg-a"></i>North, west</li><li><i class="lg lg-1 lg-b"></i>South, east</li></ul></div>`;
}

// A turned-on layer the map's zoom hides.
const _hiddenHere = id => _isOn(id) && map && map.getZoom() < (LAYER_STYLE[id]?.minzoom || 0);

function _renderLayersMenu() {
  const list = _regionLayers();
  layersMenu.innerHTML = (list.length
    ? list.map(l => `<button class="ctx-item lyr-item" role="switch" data-layer="${esc(l.id)}"`
        + ` aria-checked="${_isOn(l.id)}">` + (LAYER_STYLE[l.id]?.icon
          ? `<img class="lyr-key" alt="" src="${esc(_iconCanvas(l.id).toDataURL())}">`
          : `<i class="lyr-key" style="--k:${esc(LAYER_STYLE[l.id]?.key || LAYER_STYLE[l.id]?.color || LAYER_GRAY)}"></i>`)
        + `<span class="lyr-label">${esc(l.name)}${_hiddenHere(l.id) ? '<small>Zoom in to see</small>' : ''}</span>`
        + `<svg class="ic lyr-check" aria-hidden="true"><use href="#i-check"/></svg></button>`).join('')
    : '<p class="lyr-note">No extra layers here.</p><button class="ctx-item" data-layer="">Close</button>')
    + _legendHTML();
}

menuButton(document.getElementById('btn-layers'), layersMenu, _renderLayersMenu);

layersMenu.addEventListener('click', e => {
  const lg = e.target.closest('.lyr-legend-btn');
  if (lg) {
    e.stopPropagation();
    _legendOpen = !_legendOpen;
    _store('bb_legend', _legendOpen ? null : '0');
    lg.setAttribute('aria-expanded', String(_legendOpen));
    document.getElementById('lyr-legend').hidden = !_legendOpen;
    return;
  }
  const b = e.target.closest('[data-layer]');
  if (!b) return;
  e.stopPropagation();  // the menu stays open: several layers can be switched in a row
  const id = b.dataset.layer;
  if (!id) { closeMenu(true); return; }
  if (_layersOff.has(id)) _layersOff.delete(id); else _layersOff.add(id);
  _store('bb_layers_off', JSON.stringify([..._layersOff]));
  _renderLayersMenu();
  layersMenu.querySelector(`[data-layer="${CSS.escape(id)}"]`)?.focus();
  whenStyleReady(syncOverlays);
});

// The layer areas the target is in: outlined by feature-state `here`.
const _hereId = {};  // layer id -> feature id of the area at the target
function markOverlayAtTarget() {
  if (!map) return;
  let hits = null;
  for (const l of _regionLayers()) {
    const [fill, , , , here] = _ids(l.id);
    if (!map.getLayer(here)) continue;
    hits ||= targetHits().point;
    const id = hits.find(h => h.layer.id === fill)?.id ?? null;
    if (id === (_hereId[l.id] ?? null)) continue;
    swapState(_overlayAt(l.id), 'here', _hereId[l.id], id);
    _hereId[l.id] = id;
  }
}
// After a basemap switch: the marks are set afresh.
function resetOverlayMarks() {
  for (const [lid, id] of Object.entries(_hereId)) {
    if (map.getSource(LAYER_PREFIX + lid)) swapState(_overlayAt(lid), 'here', id, null);
    delete _hereId[lid];
  }
}

// The turned-on layers' areas at the target as card rules (no rule text; a pale area's edge color).
function overlayAreasAtTarget() {
  if (!map || !_overlayFillIds().length) return [];
  return targetHits().point.map(f => ({ theme: f.layer.id.slice(LAYER_PREFIX.length, -'-fill'.length), label: f.properties.label,
                                        city: f.properties.city, color: f.properties.edge || f.properties.color, rule: '' }));
}
