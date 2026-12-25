// ── Homes: trash pickup days (by address, or a weekly day the user picks) ─────
// [stream, next ISO date from the region's today] per pickup stream, soonest first.
function _nextPickups(sched) {
  const today = BroomUrgency.isoDay(schedNow(sched));
  return Object.entries(sched?.pickups || {})
    .map(([stream, dates]) => [stream, dates.find(d => d >= today)])
    .filter(([, next]) => next)
    .sort((a, b) => a[1].localeCompare(b[1]));
}

function homeUrgency(sched) {
  const next = _nextPickups(sched)[0]?.[1];
  if (!next) return 'safe';
  const today = schedNow(sched);
  if (next === BroomUrgency.isoDay(today)) return 'today';
  return next === BroomUrgency.isoDay(BroomUrgency.addDays(today, 1)) ? 'tomorrow' : 'safe';
}

// Pickup day picker (weekly cities).
function _collectionDayHTML(h) {
  const opts = ['<option value="">Pick</option>', ...BroomUrgency.WEEKDAYS.map((w, i) =>
    `<option value="${i}"${h.collection_day === i ? ' selected' : ''}>${esc(w)}</option>`)];
  return `<label class="ce-field">Pickup day <select class="field ce-collection-day">${opts.join('')}</select></label>`;
}

function homeScheduleHTML(h, sched) {
  const id = h.id;
  const fmt = iso => BroomUrgency.dayLabel(BroomUrgency.parseIso(iso));
  const asOf = sched?._at ? _asOf(sched) : null;
  const lines = sched && _nextPickups(sched).map(([stream, iso]) => `${stream}: ${fmt(iso)}`);
  if (sched?.trash_kind === 'weekly') {  // one row: the day picker, then the next pickups
    const note = h.collection_day != null && sched.city === 'berkeley' ? 'On sweeping days, carts go on the parking strip.' : '';
    return schedBlockHTML(id, '', lines?.length ? lines : [], _collectionDayHTML(h), asOf)
      + (note ? `<p class="note">${esc(note)}</p>` : '');
  }
  if (sched && !lines.length) return schedBlockHTML(id, 'Trash day', ['No collection info for this address.'], '', asOf);
  return schedBlockHTML(id, 'Trash day', lines, '', asOf);
}

function abbreviate(s) {
  return s
    .replace(/\bAvenue\b/gi, 'Ave').replace(/\bBoulevard\b/gi, 'Blvd')
    .replace(/\bStreet\b/gi, 'St').replace(/\bDrive\b/gi, 'Dr')
    .replace(/\bCourt\b/gi, 'Ct').replace(/\bPlace\b/gi, 'Pl')
    .replace(/\bLane\b/gi, 'Ln').replace(/\bRoad\b/gi, 'Rd')
    .replace(/\bNorth\b/gi, 'N').replace(/\bSouth\b/gi, 'S')
    .replace(/\bEast\b/gi, 'E').replace(/\bWest\b/gi, 'W');
}

// The home rows (after the cars).
function renderHomePanel() {
  if (isEditingIn(itemList)) return;
  for (const el of [...itemList.querySelectorAll(':scope > .home-entry')]) el.remove();
  homes.forEach(h => {
    const sched = homeSchedules[h.id];
    const addrText = h.address ? abbreviate(h.address) : '';
    const entry = itemCard({
      id: h.id, kind: 'home', color: HOME_COLOR, name: itemName(h),
      urgency: _nextPickups(sched).length ? homeUrgency(sched) : null, addr: addrText,
      words: { today: { short: 'Today', long: 'Trash day today' }, tomorrow: { short: 'Tomorrow', long: 'Trash day tomorrow' } }[homeUrgency(sched)],
      detail: homeScheduleHTML(h, sched),
    });
    entry.querySelector('.ce-collection-day')?.addEventListener('change', e => {
      const v = e.target.value;
      if (v === '') delete h.collection_day; else h.collection_day = Number(v);
      homeSchedules[h.id] = { ...sched, pickups: {} };  // the old day's dates
      savePrefs();
      checkHome(h.id);
    });

    makeEditable(entry.querySelector('.ce-addr'), () => addrText, q => setHomeAddress(h.id, q));
    entry.querySelector('.ce-btn-retry')?.addEventListener('click', () => checkHome(h.id));
    itemList.appendChild(entry);
  });
  applySelection();
  updateSavedSummary();
  renderTargetInfo();  // the calendar shows the homes' pickups
}

// A home at a coordinate; the server reverse-geocodes its address.
function addHome(lat, lon) {
  const h = { id: newId(), lat, lon, address: '' };
  homes.push(h);
  homeChanged(h);
  openItem(h.id);
  offerInstall();
}

// Moves a home to a typed address, kept as typed (ReCollect matches it best).
async function setHomeAddress(id, query) {
  const h = homes.find(x => x.id === id);
  if (!h) return;
  const hit = await findAddress(h, query);
  if (!hit) { renderHomePanel(); return; }
  Object.assign(h, { lat: hit.lat, lon: hit.lon, address: query });
  homeChanged(h);
}

// Moves a home to a map spot (its address is re-derived).
function moveHome(id, lat, lon) {
  const h = homes.find(x => x.id === id);
  if (!h) return;
  Object.assign(h, { lat, lon, address: '' });
  homeChanged(h);
  openItem(h.id);
}

// A home was added or moved: save, show, and look up its pickup days.
function homeChanged(h) {
  delete homeSchedules[h.id];
  savePrefs();
  updateHomeMarkers();
  renderHomePanel();
  checkHome(h.id);
}

function checkAllHomes() { for (const h of homes) checkHome(h.id); }

async function checkHome(id) {
  const h = homes.find(x => x.id === id);
  if (!h) return;
  const data = await loadSchedule(id, homeSchedules,
    () => sendJSON('/api/check-home', { lat: h.lat, lon: h.lon, address: h.address,
                                        collection_day: h.collection_day ?? undefined }));
  // A home dropped on the map adopts the address the server found.
  if (data && !h.address && data.address) { h.address = data.address; savePrefs(); }
  renderHomePanel();
}
