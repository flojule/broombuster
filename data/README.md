# Data

Each city: `manifests/<city>.yaml` (`regions.yaml` groups cities, sets timezone and map view) and a committed
FlatGeobuf at the manifest's `fgb_path`, loaded by the server at startup. Pipeline: [docs/architecture.md](../docs/architecture.md#data-build).

## Rebuild

```bash
uv run --extra scripts python scripts/rebuild_city_data.py [city ...]   # inputs per the manifest's source: block
uv run python scripts/build_pmtiles.py           # map tiles; needs tippecanoe at TIPPECANOE_VERSION
uv run python scripts/build_layers.py [city ...] [--theme parking ...]   # extra layers
uv run --extra scripts python scripts/build_icons.py   # app icons; needs the system cairo library
```

| Tool | macOS | Ubuntu |
|---|---|---|
| tippecanoe | `brew install tippecanoe` | build the pinned release from github.com/felt/tippecanoe |
| cairo | `brew install cairo` | `sudo apt install libcairo2` |

Commit the `.fgb`, `frontend/tiles/*.pmtiles` and `frontend/coverage.geojson` outputs. A new city needs a manifest, and a normalizer in
`schemas.SCHEMA_PROFILES` if its source format is new. A rebuild with no `git diff` means the committed data
equals the source.

## Sources

Street View validated ([validation](../docs/validation.md)): Oakland, San Francisco, Berkeley, Alameda. Every other region: unvalidated.

| City | Schedule | Blocks and sides | Enforced where |
|---|---|---|---|
| Oakland | city sweeping layer (ArcGIS; behind the city's map) | same layer | codes other than no-sweep; `MISSING` -> `POSTED` |
| San Francisco | DataSF `yhqp-riqs` | same dataset; rows without geometry take the cnn's centerline (`3psu-pn9h`); curbs outside the county (Census TIGER) dropped | weekday rows; `Holiday` rows not used |
| Berkeley | city PDFs: day, AM/PM per address range | city centerlines (ArcGIS) | `mech_sweep = enforced`, or blank with a PDF row; enforced without a PDF row -> `POSTED`; `exempt` (opted out) -> `NS`; other classes -> `NT` |
| Alameda | city sweeping map (ArcGIS, no geometry) | county centerlines (ArcGIS), city names renamed to the county's | signed sides; unsigned -> `NT` |
| Chicago | Data Portal zones, one dataset per year | same dataset | every zone |
| Vacaville | Recology layer (ArcGIS): weekly, or every other week (green / yellow calendar) | same layer (Solano County centerlines) | every row: no source says unticketed; no signs on 3 Street View blocks |
| Sonoma County (unincorporated) | Recology layer (ArcGIS): 4-week rotation per 2026 calendar, or weekly | same layer, no ranges | every row: Recology asks to move cars; no signs on 3 Street View blocks |
| Fairfield | city residential areas (monthly, twice Nov–Jan) and commercial routes (ArcGIS) | Solano County centerlines (ArcGIS), city-owned | every row: no source says unticketed; no signs on 3 Street View blocks |
| Benicia | city areas (ArcGIS, 2023) + Republic Services 2025 brochure (industrial, downtown, 100 blocks off First St) | Solano County centerlines (ArcGIS), city-owned | every row: brochure asks to move cars; no signs on 3 Street View blocks |
| Napa | city route areas (ArcGIS): monthly, twice Oct–Jan | city sweeping-contract segments (ArcGIS) | every row: city asks to move cars; no signs on 3 Street View blocks |
| San Ramon | city zones (ArcGIS), named by schedule | Contra Costa streets: Census TIGER/Line EDGES 2026 (public domain) | every zone; tickets not published (assumed); "Commercial" zone `POSTED` |
| Danville | town zones (ArcGIS): monthly day | Contra Costa TIGER/Line EDGES | every zone; tickets not published (assumed); corridors (twice a month) and downtown (weekly) not in the source |
| Oakley | city street list (PDF, 2025-03) | city route lines (ArcGIS) on Contra Costa TIGER/Line EDGES | every listed street; tickets not published (assumed) |
| Pittsburg | city zones and commercial routes (ArcGIS) | Contra Costa TIGER/Line EDGES | zones with `Code_Enforcement = Yes`, others `NT`; commercial routes assumed enforced |
| San Rafael | city sweeper zones 2025 (ArcGIS), Apr–Oct 2026 | city swept streets (ArcGIS) | Canal residential zone only (No Parking Mon 8–10 AM signs read in Street View); elsewhere NT: page says "Move cars", no ordinance in SRMC 5.40/5.60, no signs seen |
| Mill Valley | Mill Valley Refuse street lists | Marin County roads (MarinMap, as is) | none (NT): no ordinance or request found, no signs seen |
| Corte Madera | Mill Valley Refuse street lists + Town public works PDF | Marin County roads | none (NT): Town page asks nothing of parked cars, no signs seen |
| Tiburon | Mill Valley Refuse street lists | Marin County roads | none (NT): no ordinance or request found, no signs seen |
| Sausalito | city sweeping table | Marin County roads | none (NT): "please try to minimize on-street parking", no signs seen |
| Belvedere | city route lists (route N = week N, Thu or Fri) | Marin County roads | none (NT): page asks nothing of parked cars, no signs seen |
| South San Francisco | city sweeping lookup (ArcGIS, 2021): day, weeks, posted No Parking | same layer | posted No Parking only; sweeping itself NT; "Mon-Tue" signs (side not on file) count both days |
| Daly City | city schedule page: odd / even side weekday and hours | county centerlines (ArcGIS) by name, parts by cross streets | every listed side; block of a multi-part street not placed: the days of every part |
| San Mateo | city sweeping parcels (ArcGIS): day, weeks, hours | county centerlines, side by address parity | every side (city names no unticketed sides); bi-weekly Saturday: every Saturday |
| Millbrae | city sweeping parcels (ArcGIS): day, hours, car removal | county centerlines, side by address parity | "posted mandatory car removal"; "requested" NT; no word kept enforced |
| San Bruno | city sweeping routes (ArcGIS): weeks, day, hours | county centerlines within 15 m of a curb route | routes with posted hours; others NT |
| San Mateo County (unincorporated) | county Public Works routes (ArcGIS) | same layer | routes with hours (ordinance schedules); others NT |
| Burlingame | city sweeping sections (ArcGIS, 2018): day, hours, track | county centerlines in the section | weekly and downtown sections; tracks A / B NT |
| Menlo Park | city sweeping districts (ArcGIS): day, seasonal frequency | county centerlines in the district | none: NT (no hours or signs published) |
| Dublin | city swept-street lines (ArcGIS): 1st & 3rd or 2nd & 4th weekday | same lines, both sides | every line (enforcement unpublished) |
| Livermore | city route polygons (ArcGIS): one weekday a month; "Call 960-8020" routes `POSTED` | county centerlines (ArcGIS), both sides | every route (enforcement unpublished) |
| Emeryville | city route lines (ArcGIS): week, weekday, 8 AM–12 PM or 8 PM–5 AM | county centerlines (ArcGIS); curb lines give sides | every line |
| San Leandro | city zones, commercial routes, posted streets (ArcGIS) | county centerlines (ArcGIS), both sides | every block (enforcement unpublished); posted streets `POSTED` |
| Hayward | city PDF: week, weekday per address range and parity; window not given (all day) | county centerlines (ArcGIS) | every row (city: cited on sweeping days) |
| Albany | city zone pages, transcribed in `albany/zones.yaml`: odd side 3rd, even side 4th Wed/Thu, window per zone | county centerlines (ArcGIS) | every listed street |
| San Jose | city routes (ArcGIS, CC BY City of San Jose): residential day/week/posted hours; major roads one row per side | city centerlines by `CENTERLINEID` | `Signed Route` rows; residential two-window signs (one window per side, side not published) get one span on both sides |
| Cupertino | city signed segments + 8 zones (ArcGIS) | county centerlines (ArcGIS) | signed segments; zones NT |
| Milpitas | Milpitas Sanitation routes (ArcGIS), no hours | county centerlines | enforcement not published per street: every block (pilot areas sign a 2-hour window, not published) |
| Los Gatos | town route polygons (ArcGIS) | county centerlines | none: no parking restrictions (NT) |
| Los Angeles County (unincorporated) | county Public Works curb lines (ArcGIS): days, frequency, hours; medians and alleys left out | Los Angeles County centerlines (ArcGIS) | every line but `POSTED = No` (NT); a blank is taken as posted (assumed) |
| Los Angeles (city) | city posted routes (ArcGIS): two days a route, weeks 1 & 3 or 2 & 4, hours | Los Angeles County centerlines (ArcGIS) | every route, both days on both sides |
| Long Beach | city sweeping zones (ArcGIS): two days, hours | Los Angeles County centerlines (ArcGIS) | every zone, both days on both sides; weekly (assumed) |
| Burbank | city day zones and commercial hours zones (ArcGIS) | Los Angeles County centerlines (ArcGIS) | every zone, both days on both sides; where the two layers differ, the days of both |
| Glendale | city sweeping lines (ArcGIS): day, hours | Los Angeles County centerlines (ArcGIS) | every line; weekly (assumed); no day given -> `POSTED` |
| Santa Monica | city sweeping lines (ArcGIS): day, hours without AM / PM | Los Angeles County centerlines (ArcGIS) | every line; a start of 7 to 12 is read as daytime (assumed), others left out |
| Lancaster | city residential and arterial lines (ArcGIS): weeks, day, hours | Los Angeles County centerlines (ArcGIS) | every line |
| Palmdale | city zones with their dates (ArcGIS), read as the 2025 calendar (assumed: the layer names no year) | Los Angeles County centerlines (ArcGIS) | every zone; hours not published |
| Whittier | city posted restrictions (ArcGIS), by street name and side | Los Angeles County centerlines (ArcGIS) | every strip, every week |
| Pomona | city sweeping lines (ArcGIS): weeks, day, AM or PM | Los Angeles County centerlines (ArcGIS) | every line |
| Carson | city sweeping lines (ArcGIS): day, start hour | Los Angeles County centerlines (ArcGIS) | `Sweep` other than `No` |
| Redondo Beach | city side strips (ArcGIS): day, hours | Los Angeles County centerlines (ArcGIS) | strips with a day |
| Pico Rivera | city sweeping lines (ArcGIS): days, hours | Los Angeles County centerlines (ArcGIS) | every line; `SEPARATE SWEEP TIMES` -> `POSTED` |
| Monterey Park | city sweeping lines (ArcGIS): day, hours | Los Angeles County centerlines (ArcGIS) | every line |
| Cerritos | city zones (ArcGIS): day, hours | Los Angeles County centerlines (ArcGIS) | every zone; holiday weeks (one day later) not modeled |
| Culver City | city sweeping lines (ArcGIS): day | Los Angeles County centerlines (ArcGIS) | every line; hours left out (the published two-hour window applies only where the new sign is up) |
| Inglewood | city sweeping lines (ArcGIS): day and hours per side | Los Angeles County centerlines (ArcGIS) | every side with a day; 8 AM–3 PM signs, being replaced by 7 AM–1 PM ones, get the span of both |
| Lakewood | city zones (ArcGIS): day, hours | Los Angeles County centerlines (ArcGIS) | every zone |
| Covina | city zones (ArcGIS): two days, every other week | Los Angeles County centerlines (ArcGIS) | every zone, every week, both days on both sides (which weeks is only in a yearly calendar) |
| Monrovia | city street lines (ArcGIS, 2015), with the two days per area the city now names | Los Angeles County centerlines (ArcGIS) | every line, both days on both sides; hours not published |
| El Segundo | city street lines (ArcGIS, 2021): day, hours | Los Angeles County centerlines (ArcGIS) | every line (enforcement not confirmed) |
| Anaheim | city zones (ArcGIS): day, AM or PM; hours from the city page | Orange County TIGER/Line EDGES | every zone; weekly |
| Irvine | city centerlines (ArcGIS): day sweeps and contractor night sweeps | Orange County TIGER/Line EDGES | every line; few streets appear posted, which ones is not published |
| Huntington Beach | city zones (ArcGIS): weeks, day, hours | Orange County TIGER/Line EDGES | every zone |
| Orange | city zones (ArcGIS): day | Orange County TIGER/Line EDGES | every zone; weekly (assumed); hours not published |
| Lake Forest | city centerlines (ArcGIS): weeks, day, hours | Orange County TIGER/Line EDGES | every line; no weeks given: weekly |
| Buena Park | city zones, noon–3 PM streets and arterials (ArcGIS) | Orange County TIGER/Line EDGES | every zone; arterials follow their own signs -> `POSTED`; private and unposted streets left out |
| San Clemente | city centerlines (ArcGIS): schedule text | Orange County TIGER/Line EDGES | every line with a schedule |
| La Habra | city zones (ArcGIS): day, AM or PM; "Alternate Days" zones take the days of the city's signs in them | Orange County TIGER/Line EDGES | every zone, every sign day on both sides |
| Placentia | city zones (ArcGIS): day, weeks | Orange County TIGER/Line EDGES | every zone; hours not published |
| Rancho Santa Margarita | city posted streets (ArcGIS): weeks, day, hours | Orange County TIGER/Line EDGES | every line |
| Brea | city zones (ArcGIS): weeks, day, hours | Orange County TIGER/Line EDGES | every zone |
| Dana Point | city curb lines (ArcGIS): day, hours | Orange County TIGER/Line EDGES | every line; `ARTERIAL` without hours; no word on which are ticketed (assumed all) |
| Riverside | city zones (ArcGIS): day, route; weeks from the route number, as on the city's map (2015); hours from the city page | Riverside County TIGER/Line EDGES | every zone; holidays from the city's 2026 calendar |
| Moreno Valley | city zones and calendar table (ArcGIS), dates to the end of 2027 | Riverside County TIGER/Line EDGES | every zone; hours not published |
| Corona | city areas (ArcGIS), dates to February 2027, continued every 14 days | Riverside County TIGER/Line EDGES | every area; hours not published |
| Menifee | city centerlines (ArcGIS): weeks, day; the city counts full weeks (read as Monday to Friday) | Riverside County TIGER/Line EDGES | every line with a day; hours not published |
| Eastvale | city zones (ArcGIS): weeks, day, hours | Riverside County TIGER/Line EDGES | zones with a day |
| San Jacinto | city zones (ArcGIS): weeks, day; hours from the city code | Riverside County TIGER/Line EDGES | every zone |
| San Bernardino | city zones (ArcGIS, 2024): weeks, day | San Bernardino County TIGER/Line EDGES | every zone; the code allows tickets, practice not confirmed; hours not published |
| Ontario | city sign inventory (ArcGIS): day, AM or PM; the direction a sign faces gives its side | San Bernardino County TIGER/Line EDGES | signed block sides; weekly (assumed) |
| Chino | city zones (ArcGIS): weeks, day | San Bernardino County TIGER/Line EDGES | every zone; hours not published |
| San Diego | city open data: schedule text per block, with sides, hours, odd or even months | same dataset | `posted = P`; others NT |
| Chula Vista | city zones (ArcGIS): every other month; hours from the city page | San Diego County TIGER/Line EDGES | every zone; tickets need posted signs, not mapped by the city |
| Carlsbad | city centerlines (ArcGIS, 2020): weeks, day, posted hours | San Diego County TIGER/Line EDGES | `HASSWEEPPA = YES`; others NT |
| Vista | city zones (ArcGIS): weeks, day, hours | San Diego County TIGER/Line EDGES | every zone |
| San Marcos | city centerlines (ArcGIS): weeks, day | San Diego County TIGER/Line EDGES | "Posted" lines; others NT |
| La Mesa | city posted areas (ArcGIS): weeks, day, hours, side; other areas | San Diego County TIGER/Line EDGES | posted areas; others NT |
| Oxnard | city curb lines (ArcGIS): weeks, day, hours | Ventura County TIGER/Line EDGES | every line with a day |
| Ventura | city centerlines (ArcGIS): sweep code, read with the city map's legend | Ventura County TIGER/Line EDGES | every coded line; downtown and "posted area" codes -> `POSTED`; private and unswept left out; hours not published |
| Santa Barbara | city curb lines (ArcGIS): schedule text | Santa Barbara County TIGER/Line EDGES | every line but "Not Swept" |
| Salinas | city curb lines (ArcGIS): weeks, day, hours | Monterey County TIGER/Line EDGES | every line; signs still being installed (city) |
| Fresno | city residential zones (ArcGIS): one weekday a month; hours from the city page | Fresno County TIGER/Line EDGES | every zone; tickets only where posted, not mapped by the city |
| Visalia | city zones (ArcGIS): one weekday a month | Tulare County TIGER/Line EDGES | every zone; tickets only where posted, not mapped by the city; hours not published |
| Richmond | city map (PDF): two days a month per zone, hours; city signs (ArcGIS): the day of each side | Contra Costa County TIGER/Line EDGES | every zone; without a sign, both days on both sides; commercial streets (weekly, day not published) -> `POSTED` |
| East Palo Alto | city map (PDF): each curb in the color of its schedule | San Mateo County TIGER/Line EDGES | solid curbs; dashed ("Non-Enforceable") -> `NT` |
| Palo Alto | city posted routes (PDF): dates of each side, 2027 | Santa Clara County TIGER/Line EDGES | posted routes only; hours not published; El Camino Real ("as needed") left out |
| Vallejo | city downtown map (PDF, 2018), read by hand | Solano County TIGER/Line EDGES | downtown only |
| Rohnert Park | hauler's "Timed Streets" list, read by hand | Sonoma County TIGER/Line EDGES | listed streets only; hours not published |
| Portland | city Leaf Day routes (ArcGIS); dates from the city page | Multnomah County TIGER/Line EDGES | tow zones only (NW 2-4 and 6-9, SW 1-2, NE 14), one day a season; hours not published |
| Bellingham | city downtown map (PDF, 2025), read by hand | Whatcom County TIGER/Line EDGES | downtown only |

Southern and Central California (`scripts/build_la_county.py`, `scripts/build_california.py`, shared code in `scripts/curbkit.py`):
a curb line gives its schedule to the block side it runs along, a centerline or a zone to both sides; two days without a side count
on both. Holidays and tickets come from search excerpts of the city pages (Riverside's holidays: its calendar).
`richmond/zones.fgb` holds the hatched areas of the city's map, taken by color (`scripts/build_from_maps.py`). TIGER/Line: Census 2026, public domain.

San Mateo County centerlines: County of San Mateo ISD GIS, which cannot vouch for their accuracy.

SF `Holiday` rows (824, every one on a curb with weekday rows) are Public Works' holiday runs; the
holidays file follows SFMTA enforcement. SF sides follow `blockside` where `cnnrightleft` names the
opposite curb (`schemas.sf_on_left`). Berkeley's signs read 9 AM–12 noon (AM routes) and 12:30–3:30 PM (PM routes). `tests/test_api.py` pins signs
read on the street.

## Manifest keys

- `source:` → raw inputs: `url` (download), `arcgis` (`{file: layer URL | {url, where}}`), `files` (the build
  reads exactly these), `build` (script producing `local_path`, with its arguments).
- `holidays:` → `holidays/<city>.yaml`: published holidays and what each suspends: `sweeping`,
  `sweeping_day` (SF: only sweeps starting at 6 AM or later; night cleaning stays enforced) or `trash` (moved by
  `trash.holiday_rule`: `shift_week` or `next_day`).
- `corrections:` → `<city>/corrections.yaml`: raw-row edits where posted signs (Street View) contradict the
  source; each entry's `set` applies to rows equal to its `match`; a match on no row stops the build.
- `trash:` → `{kind: recollect, area, service_id}` (pickups looked up by address, Oakland) or `{kind: weekly}`
  (the user picks the home's day).
- `layers:` → extra map layers. Permit areas never overlap: within a city the first by label keeps a shared
  edge, across cities the newer source. Chicago's permit zones by address: `chicago/permit_zones.csv`.
- `streetview_since:` → `YYYY-MM`: oldest Street View imagery `scripts/validate_streetview.py` counts as
  evidence of today's signs.
- `places/markets.yaml`: farmers markets, kept by hand.

## Columns

| Column | |
|---|---|
| `STREET_NAME`, `STREET_KEY`, `STREET_DISPLAY` | Upper-case name, comparison key, display form |
| `DAY_EVEN`, `DAY_ODD` | Sweep code per side; empty = none |
| `DESC_*`, `TIME_*` | Source description; time window (`8AM–11AM`; bare `AM`/`PM` = morning/afternoon route; `From 7AM` = no end given); empty or no end = the whole day |
| `L_F_ADD`, `L_T_ADD`, `R_F_ADD`, `R_T_ADD` | Address ranges, to pick the car's side |
| `SIDE_EVEN`, `SIDE_ODD` | Optional side labels (SF compass sides) |
| `geometry` | Street line, or zone polygon (Chicago) |

## Sweep codes

```
code     := DAYS [ "E" | ORDINALS ] | "E" | "DATES:" yyyy-mm-dd{,yyyy-mm-dd}
DAYS     := TH SU M T W F S (one or more)
ORDINALS := week-of-month digits 1..5
```

`ME` = every Monday, `M13` = 1st and 3rd Monday, `TTH` = Tuesdays and Thursdays, `E` = every day.

| Code | Meaning | Shown |
|---|---|---|
| `POSTED` (`analysis.UNDATED_CODES`) | swept on a day no source gives (Oakland's `S` / `SU`; a side the source leaves blank) | "No data"; opened, "Day not published" and the hours if known |
| `NT` | swept, nobody ticketed (unsigned sides, courtesy programs) | the description ("1st Tue, no tickets"), never urgent |
| `analysis.NO_SWEEP_CODES` (`N`, `NS`, `MS`, …) | no sweeping | "No sweeping" |

`scripts/citykit.py` turns schedule words ("1st & 3rd Tuesday") into codes for the city build scripts.
