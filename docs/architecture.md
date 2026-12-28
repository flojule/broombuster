# Architecture

![Architecture](architecture.svg)

Dashed boxes are run by others. Exact versions: `uv.lock` and [frontend/vendor/README.md](../frontend/vendor/README.md).

## Code

| Part | Does | Built on |
|---|---|---|
| `src/broombuster/api/` | HTTP: API, passkey sign-in, reminders, static files | FastAPI, Uvicorn, webauthn, cryptography, brotli, SQLite |
| `src/broombuster/` | Nearest curb, sweep dates, holidays, layers, live feeds | geopandas, shapely, pyproj, pandas, numpy, PyYAML, requests |
| `frontend/` | Installable web app: classic scripts, no build step | MapLibre GL JS, PMTiles (both vendored) |
| `scripts/` | City, layer, tile and icon builds; Street View and layout checks; traffic report | tippecanoe, pdfplumber, cairosvg, Playwright |
| `deploy/` | Host install, update, smoke test | systemd, uv, gh, cloudflared |

Sweep codes are evaluated twice, by the same rules: `frontend/js/urgency.js` (map, card, calendar) and
`schedule.py` (calendar feed, reminders). `tests/test_holidays.py` checks that the two agree.

## Requests

| Function | Path |
|---|---|
| Street at the target | Read from the map tiles by `signs.js` and `urgency.js`; no server call |
| Saved car | `POST /api/check` → `resolve.py` (nearest curb) → `analysis.py` (codes per side) |
| Parking rules | `GET /api/rules` → `layers.py` |
| Calendar subscription | `GET /api/calendar/<token>.ics` → `calfeed.py` |
| Reminder | `push.py`, every 60 s → `calfeed.py` → push service → `sw.js` notification; claimed per device in SQLite, so sent once; a failed send is retried for 30 min |
| Sign-in | `/auth/passkey/*` → `auth.py`; session cookie, 30 days, stored hashed |

Sign-in is on when `BB_BASE_URL` is set. An account has up to 10 members, each with their own passkey, added by a
single-use link valid 7 days. There is no account recovery: a lost passkey is a lost account.

## Outside services

A failed source means "nothing known", never an error. Results are cached in memory; closures refresh every
15 min in the background.

| Service | For | Called by |
|---|---|---|
| OpenFreeMap | Basemap | Browser |
| Nominatim (OpenStreetMap) | Address search, both ways; 1 request/s | `gps.py` |
| DataSF, Oakland ArcGIS, 511.org (`BB_511_API_KEY`) | Closures | `feeds.py` |
| weather.gov | Red Flag, snow and flood alerts | `alerts.py` |
| Recollect | Oakland trash days | `trash.py` |
| Apple, Google, Mozilla, Microsoft push | Reminders | `push.py` |

## Data build

Run on a development machine, then commit the outputs. Commands and formats: [data/README.md](../data/README.md).

| Script | Reads | Writes |
|---|---|---|
| `rebuild_city_data.py` | `data/manifests/<city>.yaml` and its sources | `data/<city>/*.fgb` |
| `build_layers.py` | `layer_sources.py`, `data/places/` | `data/<city>/<theme>.fgb` (server), `frontend/layers/` (map) |
| `build_pmtiles.py` | The outputs above | `frontend/tiles/`, `frontend/coverage.geojson` (city names and covered areas, zoomed out) |

The map uses a layer's `.pmtiles` while its name matches the GeoJSON's hash, else the GeoJSON.

## Deploy

Every commit on `main` that passes CI is deployed. The Pi polls every 2 min (`auto-update.sh`), then `update.sh`:

```
git reset, uv sync ── fails ──▶ back to the previous commit, retried on the next run
   ▼
restart, /health within 3 min, smoke.sh ── fails ──▶ previous commit redeployed, this one skipped (.deploy-bad)
   ▼
done
```

### Logs

| Log | Read with |
|---|---|
| App errors and deploys | `journalctl -u broombuster -u broombuster-update` |
| Requests, one JSON line each, a file per day, 90 days | `python3 scripts/traffic.py --days 7` |

A request's `rid` (its `X-Request-ID` header) is in both. Requests Cloudflare answers from its cache or blocks never reach
the server, so are in neither. To keep a network out for good, block it in Cloudflare (Security > WAF).

### Host setup

1. `./deploy/install.sh`: units, `.env`, and a sudoers rule that allows only the service restart. Rerun it after a unit change.
2. `gh auth login` with a fine-grained token: this repository only, Actions read.
3. Cloudflare Zero Trust > Networks > Tunnels: create `broombuster`, run its install command, route
   `broombuster.com` to `HTTP localhost:8000`. SSL/TLS > Edge Certificates: enable HSTS.
4. In `.env`, set `BB_BASE_URL=https://broombuster.com` and restart. It is the passkey domain: changing it orphans every passkey.
5. GitHub: protect `main` (pull request and passing CI required).

Opt-in: `git config broombuster.verifyCommits true` deploys only commits `git verify-commit` accepts. Import GitHub's
key for merges made on github.com: `curl -fsSL https://github.com/web-flow.gpg | gpg --import`.

### Where state lives

| What | Where | Committed |
|---|---|---|
| Accounts, saved places, push subscriptions | `/var/lib/broombuster/users.sqlite` (local: `data/`) | No |
| Push signing key | `vapid.pem`, beside the database | No |
| Request log | `access-<date>.jsonl`, beside the database | No |
| Startup cache of the loaded cities | `/var/lib/broombuster/region-*.pickle`, rebuilt when the data changes | No |
| Settings | `.env`; every variable is listed in `config.py` | No |
| City data | `data/`, `frontend/tiles/`, `frontend/layers/` | Yes |

## Security

- The server listens on 127.0.0.1 only; the tunnel is the way in. The client IP is `CF-Connecting-IP`, validated.
- The app's unit sees an empty home with a read-only repository, and writes only `/var/lib/broombuster`. The update unit
  can also write the repository and the `uv` and `gh` folders. After a unit change: `sudo systemd-analyze security broombuster`.
- The Content-Security-Policy allows only this site and OpenFreeMap. `BB_CSP=report-only` relaxes it for debugging.
- Rate limits are per IPv4 address or IPv6 /64 (`LIMITS` and `MISS_LIMIT` in `api/web.py`).

## Caching

| URL | Browser and Cloudflare |
|---|---|
| `?v=<hash of that file>` | 1 year, immutable |
| Tiles without `?v=` | 1 hour |
| `/`, `sw.js`, other files | Revalidated each time |
| `/api/*`, `/auth/*`, `/health` | Never stored |

The service worker answers `?v=` files from its cache, and the page from the network first; it leaves `/api/*` and `/tiles/*` alone.
