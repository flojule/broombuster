#!/usr/bin/env python3
"""
Build data/<city>/StreetSweeping.geojson for a place in Los Angeles County.

    python scripts/build_la_county.py <city>    # a key of CITIES below

Input:  data/<city>/centerlines.geojson  county address centerlines (CAMS) in the place
        data/<city>/<other>.geojson      the place's sweeping lines or zones
(all fetched by scripts/rebuild_city_data.py <city>)

A curb line gives its schedule to the side of the block it runs along; a zone gives it to
both sides. Two days in a zone without the side ("Monday/Tuesday"), a schedule that is not
current and one that names no weeks are "check the sign". Hours without AM / PM that could
be night hours, and start times without an end, are left to the sign too.
"""

import re
import sys
from pathlib import Path

import citykit
import geopandas
import numpy as np
import pandas as pd
import pdf_city
import shapely

from broombuster import normalize, schedule
from broombuster.config import REPO_ROOT

_UTM = "EPSG:26911"  # UTM 11N
_SPEC = citykit.COUNTY_CENTERLINES["los_angeles"]
_NOT_SWEPT = (None, None, None)
_STEP_M = 8  # sampling step along a curb line
_ON_LINE_M = 1.5  # a sweeping line this close to the centerline stands for both sides
_LANES_M = 4.0  # two curb lines of one street are at least this far apart
_PARALLEL = 0.87  # cosine: within 30 deg
_WHITTIER_NEAR_M = 10  # a Whittier strip starts at most this far from its centerline
_MIN_COVER = 0.4  # share of a block side a schedule must run along
HOURS_ON_SIGN = "Hours: see sign"  # none, or none that reads, in the data
_DAYS = {d.upper(): d for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")}


# -- Schedule words


def entry(words, time=None, *, enforced=True):
    """citykit.side_entry; hours that do not read, are empty or run past 8 AM the next day
    (typos in the source) are left to the sign."""
    time = re.sub(r"\b([ap])\.m\.", r"\1m", str(time or ""), flags=re.I)
    time = re.sub(r"\b12\s*NOON", "12PM", time, flags=re.I)
    time = re.sub(r"\b(\d+)\.(\d\d)", r"\1:\2", time)
    code, desc, t = citykit.side_entry(words, time, enforced=enforced)
    win = schedule.time_window(t)
    typo = win and (win[0] == win[1] or (win[1] < win[0] and win[1] > 8 * 60))
    if typo or (t and not win and not t.endswith("see sign")):
        t = HOURS_ON_SIGN
    return code, desc, t


def hours(raw) -> str | None:
    """ "9-11" -> "9AM-11AM", "10-12" -> "10AM-12PM", "12-3" -> "12PM-3PM": the daytime
    reading when the start is 7 to 12, else "3-5, see sign"."""
    m = re.fullmatch(r"\s*(\d{1,2})(:\d\d)?\s*-+\s*(\d{1,2})(:\d\d)?\s*", str(raw or ""))
    if not m:
        return normalize.clean_text(raw)
    a, b = int(m[1]), int(m[3])
    if not 7 <= a <= 12:
        return see_sign(f"{m[1]}{m[2] or ''}–{m[3]}{m[4] or ''}")
    pm = b == 12 or b < a or a == 12
    return f"{a}{m[2] or ''}{'PM' if a == 12 else 'AM'}-{b}{m[4] or ''}{'PM' if pm else 'AM'}"


def see_sign(text: str) -> str:
    """Hours the data gives only in part: shown as written, no time window."""
    return f"{text}, see sign"


def day_words(text) -> list[str]:
    """Weekdays named in `text`, in order: "Tuesday/Wednesday" -> ["Tue", "Wed"]."""
    return [_DAYS[d.upper()] for d in re.findall("|".join(_DAYS), str(text), re.I)]


def no_day(time=None, words=citykit.UNKNOWN_DESC):
    """Swept, on a day the source does not give: check the sign."""
    return citykit.UNKNOWN, words, entry("Every Mon", time)[2]


def either(days, time=None, note=""):
    """Swept on one of `days`, the source not saying which side when: check the sign."""
    words = " or ".join(days)
    return citykit.UNKNOWN, f"{words}{f', {note}' if note else ''}", citykit.time_text(time)


# -- Geometry


def blocks(data_dir: Path) -> geopandas.GeoDataFrame:
    """The place's blocks (UTM): STREET_NAME, address ranges and IN_L / IN_R, whether each
    side is in the place."""
    raw = geopandas.read_file(data_dir / "centerlines.geojson")
    raw = raw[raw.geometry.notna()].reset_index(drop=True)
    # A highway is there twice, by number ("SR 1") and by name: the name stays.
    number = raw["FullName"].fillna("").str.match(r"(SR|US|I) \d+")
    line = raw.geometry.normalize().to_wkb()
    named = set(line[~number & raw["FullName"].notna()])
    raw = raw[~(number & line.isin(named))].reset_index(drop=True)
    out = citykit.standard_lines(raw, raw[_SPEC["name"]], _SPEC["ranges"])
    place = PLACE.get(data_dir.name) or data_dir.name.replace("_", " ").title()
    for s, other in ("LR", "RL"):
        out[f"IN_{s}"] = raw[f"LCity_{s}"].fillna(raw[f"LCity_{other}"]).eq(place)
        lo_hi = out[[f"{s}_F_ADD", f"{s}_T_ADD"]]
        lo, hi = lo_hi.min(axis=1, skipna=False), lo_hi.max(axis=1, skipna=False)
        out[f"{s}_F_ADD"], out[f"{s}_T_ADD"] = lo, hi
    out = out[(out["STREET_NAME"] != "") & (out["IN_L"] | out["IN_R"])]
    return out.to_crs(_UTM).explode(ignore_index=True)


def _directions(lines, at):
    """Unit directions of `lines` at distances `at` along them."""
    a = shapely.get_coordinates(shapely.line_interpolate_point(lines, np.maximum(at - 1, 0)))
    b = shapely.get_coordinates(shapely.line_interpolate_point(lines, at + 1))
    d = b - a
    return d / np.maximum(np.hypot(*d.T), 1e-9)[:, None]


def along(lines: geopandas.GeoDataFrame, segs: geopandas.GeoDataFrame, reach_m: float):
    """[(block, side "L"/"R"/"C" (on the centerline), segment, meters)]: each segment sampled
    along its length, each sample given to the nearest block within reach_m running the same
    way."""
    segs = segs.to_crs(_UTM).explode()
    segs = segs[segs.geometry.length > 0]
    geom = segs.geometry.values
    n = np.maximum(np.ceil(segs.geometry.length.values / _STEP_M).astype(int), 1)
    seg = np.repeat(np.arange(len(segs)), n)
    k = np.arange(len(seg)) - np.repeat(np.cumsum(n) - n, n)
    step = (segs.geometry.length.values / n)[seg]
    at = (k + 0.5) * step
    pts, dirs = shapely.line_interpolate_point(geom[seg], at), _directions(geom[seg], at)
    p, b = lines.sindex.query(pts, predicate="dwithin", distance=reach_m)
    line = lines.geometry.values[b]
    pos = shapely.line_locate_point(line, pts[p])
    ldir = _directions(line, pos)
    off = shapely.get_coordinates(pts[p]) - shapely.get_coordinates(
        shapely.line_interpolate_point(line, pos)
    )
    hit = pd.DataFrame({"p": p, "block": lines.index.values[b], "dist": np.hypot(*off.T)})
    hit["cross"] = ldir[:, 0] * off[:, 1] - ldir[:, 1] * off[:, 0]
    hit = hit[np.abs((ldir * dirs[p]).sum(axis=1)) >= _PARALLEL]
    hit = hit.sort_values("dist", kind="stable").drop_duplicates("p")
    hit["seg"], hit["m"] = segs.index.values[seg[hit["p"]]], step[hit["p"]]
    # Lines drawn off the centerlines' position: when a block's outermost lines both lie on
    # one side of it, their middle stands for the centerline.
    line_off = hit.groupby(["block", "seg"])["cross"].mean().groupby("block").agg(["min", "max"])
    lo, hi = line_off["min"], line_off["max"]
    shifted = (hi - lo >= _LANES_M) & ((lo > -_ON_LINE_M) | (hi < _ON_LINE_M))
    cross = hit["cross"] - hit["block"].map(((lo + hi) / 2).where(shifted, 0.0))
    hit["side"] = np.select([cross > _ON_LINE_M, cross < -_ON_LINE_M], ["L", "R"], "C")
    return hit.groupby(["block", "side", "seg"], as_index=False)["m"].sum()


def curb_rows(lines, segs, entries, reach_m=22.0) -> geopandas.GeoDataFrame:
    """Rows from sweeping lines: each block side with the entries (one per segment) that run
    along it."""
    entries = pd.Series(list(entries), index=segs.index)
    segs = segs[[e[0] is not None for e in entries]]
    hits = along(lines, segs, reach_m)
    hits["entry"] = hits["seg"].map(entries)
    length = lines.geometry.length
    cover = hits.groupby(["block", "side", "entry"])["m"].sum()
    cover = (cover / cover.index.get_level_values("block").map(length)).to_dict()
    by_side: dict = {}
    for (b, side, e), share in cover.items():
        by_side.setdefault(b, {"L": {}, "R": {}, "C": {}})[side][e] = share
    sides: dict = {}
    for b, got in by_side.items():
        for s in "LR":
            own = got[s]
            if sum(own.values()) < _MIN_COVER:  # no curb line: the one on the centerline
                own = {e: own.get(e, 0) + got["C"].get(e, 0) for e in {**own, **got["C"]}}
            if sum(own.values()) >= _MIN_COVER:
                ranked = sorted(own, key=lambda e: (-own[e], str(e)))
                keep = [e for e in ranked if own[e] >= _MIN_COVER] or ranked[:1]
                ticketed = [e for e in keep if e[0] != citykit.COURTESY]
                sides.setdefault(b, {})[s] = ticketed or keep[:1]
    used = hits.loc[hits["block"].isin(sides), "seg"].nunique()
    print(f"  {used} of {len(segs)} sweeping lines matched to blocks")
    return rows(lines, sides)


def zone_rows(lines, zones, entry_of) -> geopandas.GeoDataFrame:
    """Rows from zones: each block with entry_of(its zones, the one covering most first), a
    zone counting when it holds at least half the block."""
    zones = zones.to_crs(_UTM)
    zones["geometry"] = zones.geometry.make_valid()
    b, z = zones.sindex.query(lines.geometry.values, predicate="intersects")
    share = shapely.length(
        shapely.intersection(lines.geometry.values[b], zones.geometry.values[z])
    ) / shapely.length(lines.geometry.values[b])
    hit = pd.DataFrame({"b": lines.index.values[b], "z": z, "share": share})
    hit = hit[hit["share"] >= 0.5].sort_values("share", ascending=False, kind="stable")
    sides = {}
    for block, g in hit.groupby("b", sort=True):
        e = entry_of(zones.iloc[g["z"].tolist()])
        if e[0] is not None:
            sides[block] = {"L": [e], "R": [e]}
    return rows(lines, sides)


def rows(lines, sides: dict) -> geopandas.GeoDataFrame:
    """Standard-schema rows from {block: {"L"/"R": [entry]}}, one more row per extra entry;
    a side outside the place is left out. A block without addresses names its sides by
    compass."""
    out = []
    for b, got in sides.items():
        rec = lines.loc[b].to_dict()
        parity = citykit.parity_sides(rec)
        if len(parity) == 1 or len(set(parity.values())) == 1:
            s, p = next(iter(parity.items()))
            other = "LR"[s == "L"]  # its own range would contradict its side
            rec[f"{other}_F_ADD"] = rec[f"{other}_T_ADD"] = None
            parity = {s: p, "LR"[s == "L"]: "ODD" if p == "EVEN" else "EVEN"}
        if not parity:
            parity = {"L": "EVEN", "R": "ODD"}
            rec["SIDE_EVEN"], rec["SIDE_ODD"] = _compass(rec["geometry"])
        got = {parity[s]: es for s, es in got.items() if rec[f"IN_{s}"]}
        for i in range(max(map(len, got.values()), default=0)):
            row = dict(rec)
            for side, es in got.items():
                e = es[i] if i < len(es) else _NOT_SWEPT
                row[f"DAY_{side}"], row[f"DESC_{side}"], row[f"TIME_{side}"] = e
            out.append(row)
    gdf = geopandas.GeoDataFrame(out, geometry="geometry", crs=_UTM).to_crs("EPSG:4326")
    gdf["STREET_NAME"] = gdf["STREET_NAME"].map(pdf_city.street_label)
    return gdf.drop(columns=["IN_L", "IN_R"])


def _compass(line, like=None) -> tuple[str, str]:
    """Compass names of a line's left and right side; on the axis of `like` when given."""
    (x0, y0), (x1, y1) = line.coords[0][:2], line.coords[-1][:2]
    north = {"North": True, "South": True, "East": False, "West": False}.get(like)
    if abs(x1 - x0) >= abs(y1 - y0) if north is None else north:
        return ("North", "South") if x1 >= x0 else ("South", "North")
    return ("West", "East") if y1 >= y0 else ("East", "West")


def axes(polys: geopandas.GeoDataFrame) -> geopandas.GeoDataFrame:
    """Strip polygons as the long center line of their minimum rotated rectangle."""

    def axis(p):
        c = np.array(p.minimum_rotated_rectangle.exterior.coords)
        a, b = (c[0] + c[1]) / 2, (c[2] + c[3]) / 2
        if np.hypot(*(b - a)) < np.hypot(*(c[1] - c[0])):
            a, b = (c[1] + c[2]) / 2, (c[3] + c[0]) / 2
        return shapely.LineString([a, b])

    return polys.to_crs(_UTM).set_geometry(polys.to_crs(_UTM).geometry.map(axis))


# -- Places: each returns rows from its blocks and its layers (read(name))


def la_county(lines, read):
    segs = read("sweeping")
    kind = segs["STREET_TYPE"].fillna("").str.upper()
    segs = segs[~kind.isin(["MEDIAN", "ALLEY"])].reset_index(drop=True)

    def of(r):
        posted = str(r["POSTED"] or "").strip().upper() != "NO"  # blank: assumed posted
        freq = str(r["FREQUENCY"] or "").upper()
        time = str(r["TIME"] or "").strip()
        days = day_words(r["SCHEDULE"])
        if start := re.fullmatch(r"(\d+):\s?00 ([AP]M)", time):
            time = see_sign(f"From {start[1]}{start[2]}")
        elif "ALL DAY" in time.upper():
            time = None
        elif not schedule.time_window(citykit.time_text(time)):
            time = HOURS_ON_SIGN
        if not days or "AS NEEDED" in freq:
            often = {"AS NEEDED": "Swept as needed", "MONTHLY": "Swept monthly, day not published"}
            return no_day(time, often.get(freq, citykit.UNKNOWN_DESC)) if posted else _NOT_SWEPT
        weeks = "2nd & 4th" if "WEEK 2 AND WEEK 4" in freq else "Every"
        return entry(f"{weeks} {' & '.join(days)}", time, enforced=posted)

    entries = [of(r) for _, r in segs.iterrows()]
    # "3:00 AM - 1:30 PM Mon, 2:00 AM - 10:00 AM Friday": one entry per day.
    extra, more = [], []
    for i, t in segs["TIME"].fillna("").items():
        parts = [p for p in t.split(",") if day_words(p) and re.search(r"\d", p)]
        if len(parts) > 1:
            each = [entry(f"Every {day_words(p)[0]}", re.sub(r"[A-Za-z]+$", "", p.strip()))
                    for p in parts]  # fmt: skip
            entries[i] = each[0]
            extra += [i] * (len(each) - 1)
            more += each[1:]
    segs = pd.concat([segs, segs.loc[extra]], ignore_index=True)
    return curb_rows(lines, segs, entries + more)


def los_angeles(lines, read):
    def of(zones):
        when: dict = {}  # (hours, weeks) -> days
        for _, z in zones.iterrows():
            days = when.setdefault((citykit.time_text(z["Posted_Time"]), z["Weeks"]), set())
            days.update(day_words(z["Day_Short"]))
        order = list(_DAYS.values()).index
        when = {k: sorted(ds, key=order) for k, ds in when.items()}
        (time, weeks), days = next(iter(when.items()))
        if len(when) == 1:
            if weeks == "Weekly":
                return entry(f"Every {' & '.join(days)}", time)
            return either(days, time, f"weeks {weeks}")
        each = sorted(when.items(), key=lambda w: (order(w[1][0]), str(w[0])))
        return either([
            f"{', '.join(ds)} {t} ({'weekly' if w == 'Weekly' else f'weeks {w}'})"
            for (t, w), ds in each
        ])  # fmt: skip

    return zone_rows(lines, read("routes"), of)


def long_beach(lines, read):
    def clock(t, half):  # "1230", "p" -> "12:30PM"
        h, m = (t[:-2], t[-2:]) if len(t) > 2 else (t, "00")
        return f"{int(h)}{'' if m == '00' else ':' + m}{half}M"

    def of(zones):
        z = zones.iloc[0]
        days = day_words(z["DAYS"])
        m = re.fullmatch(r"(\d+)([ap]?)-(\d+)([ap]?)", str(z["HOUR"]))
        if not days:
            return _NOT_SWEPT  # swept on request, the airport
        time = None
        if m:
            end = m[4] or "a"  # "1030-1130"
            h = int(m[1][:-2] if len(m[1]) > 2 else m[1])
            start = m[2] or ("p" if h == 12 else end)
            time = f"{clock(m[1], start)}-{clock(m[3], end)}"
        return either(days, time) if len(days) > 1 else entry(f"Every {days[0]}", time)

    return zone_rows(lines, read("zones"), of)


def burbank(lines, read):
    timed, days = read("hours"), read("days")
    zones = pd.concat([timed, days.assign(time=None)], ignore_index=True)

    def of(z):  # where the two layers differ, the days of both
        named = dict.fromkeys(d for text in z["sweep_day"] for d in day_words(text))
        return either(named, next((hours(t) for t in z["time"] if t), None))

    return zone_rows(lines, zones, of)


def glendale(lines, read):
    segs = read("sweeping")

    def of(day, t):
        t = re.sub(r"(\d)30(?=[AP]M)", r"\1:30", str(t or "").upper())  # "630AM"
        if not day:
            return no_day(hours(t))
        return entry(f"Every {day}", hours(re.sub(r"^(\d+-\d+)PM$", r"\1", t)))

    return curb_rows(lines, segs, map(of, segs["Day"], segs["Time"]))


def santa_monica(lines, read):
    segs = read("sweeping")
    sets = {"MWF": "Mon Wed Fri", "TRSat": "Tue Thu Sat"}

    def of(d, t):
        d = sets.get(d, d)
        return entry(f"Every {d}", hours(t)) if day_words(d) else _NOT_SWEPT

    return curb_rows(lines, segs, map(of, segs["day"], segs["time"]))


def lancaster(lines, read):
    segs = pd.concat([read("residential"), read("arterials")], ignore_index=True)

    def of(week, day, t):
        if not day_words(day):
            return _NOT_SWEPT
        return entry(f"{week.replace('-', ' & ')} {day_words(day)[0]}", hours(t))

    return curb_rows(lines, segs, map(of, segs["Week"], segs["Day"], segs["Hours"]))


def palmdale(lines, read):
    zones = read("zones")
    months = [pd.Timestamp(2000, m, 1).month_name() for m in range(1, 13)]
    words = []
    for _, z in zones.iterrows():
        # The layer names no year: 2025, the one whose dates are weekdays (Mon-Fri).
        dates = [pd.Timestamp(2025, m, int(d)) for m, name in enumerate(months, 1)
                 for d in str(z[name]).split(",")]  # fmt: skip
        got = {(d.day_name(), (d.day - 1) // 7 + 1) for d in dates}
        if len({d for d, _ in got}) != 1 or dates[0].weekday() > 4:
            raise ValueError(f"zone {z['Zone']}: not one weekday")
        words.append(f"{' & '.join(str(n) for _, n in sorted(got))} {dates[0].day_name()}")
    zones["words"] = words
    return zone_rows(lines, zones, lambda z: entry(z["words"].iloc[0], HOURS_ON_SIGN))


def whittier(lines, read):
    """Strips along one side (or both) of a named street, drawn over its lots."""
    zones = read("posted").to_crs(_UTM)
    typos = {"Phildelphia St": "Philadelphia St", "Boradway Ave": "Broadway Ave"}
    zones["name"] = zones["StreetName"].replace(typos).map(_name_key)
    near = lines.assign(name=lines["STREET_NAME"].map(_name_key)).reset_index(names="block")
    zones["geometry"] = zones.geometry.make_valid().buffer(_WHITTIER_NEAR_M)
    pairs = near.merge(zones, on="name", suffixes=("", "_zone"))
    inside = shapely.intersection(pairs.geometry.values, pairs["geometry_zone"].values)
    pairs = pairs[shapely.length(inside) >= _MIN_COVER * pairs.geometry.length]
    sides: dict = {}
    for _, p in pairs.iterrows():
        e = entry(f"Every {p['Day']}", f"{p['BeginTime']}-{p['EndTime']}")
        for s, compass in zip("LR", _compass(p["geometry"], p["StreetSide"]), strict=True):
            if p["StreetSide"] == compass or p["StreetSide"] not in (
                "North",
                "South",
                "East",
                "West",
            ):
                got = sides.setdefault(p["block"], {"L": [], "R": []})[s]
                got += [e] if e not in got else []
    print(f"  {pairs['OBJECTID'].nunique()} of {len(zones)} strips matched to blocks")
    return rows(lines, sides)


def _name_key(name) -> str:
    """ "S PAINTER AVE" / "Painter Ave" -> "PAINTER"."""
    words = re.sub(r"[^A-Z0-9 ]", "", str(name or "").upper()).split()
    words = words[1:] if len(words) > 2 and words[0] in ("N", "S", "E", "W") else words
    return " ".join(words[:-1] if len(words) > 1 else words)


def pomona(lines, read):
    segs = read("sweeping")
    times = {"AM": "AM", "PM": "PM", "Early Route": "AM", "5a-7a": "5AM-7AM"}
    pairs = zip(segs["Day_of_Week"], segs["Time_of_Day"], strict=True)
    return curb_rows(lines, segs, [entry(d, times.get(t)) for d, t in pairs])


def carson(lines, read):
    segs = read("sweeping")

    def of(swept, day, t):
        if swept == "No" or not day_words(day):
            return _NOT_SWEPT
        h = t.hour
        return entry(f"Every {day}", see_sign(f"From {(h - 1) % 12 + 1}{'AM' if h < 12 else 'PM'}"))

    return curb_rows(lines, segs, map(of, segs["Sweep"], segs["Day"], segs["Time"]))


def redondo_beach(lines, read):
    segs = read("sides").reset_index(drop=True)
    entries = [
        entry(f"Every {d}", t) if day_words(d) else _NOT_SWEPT
        for d, t in zip(segs["SWEEPDAY"], segs["SWEEPHOURS"], strict=True)
    ]
    return curb_rows(lines, axes(segs), entries)


def pico_rivera(lines, read):
    segs = read("sweeping")

    def of(kind, days, t):
        if kind == "SEPARATE SWEEP TIMES":
            return citykit.UNKNOWN, citykit.UNKNOWN_DESC, None
        t = re.sub(r"^(\d+) - ", r"\1 AM - ", str(t).replace("12 NOON", "12 PM"))
        return entry(f"Every {' & '.join(day_words(days))}", t)

    cols = segs["Sweep_Time"], segs["Sweep_Days"], segs["Sweep_Hours"]
    return curb_rows(lines, segs, map(of, *cols))


def monterey_park(lines, read):
    segs = read("sweeping")
    pairs = zip(segs["StreetSweepingDay"], segs["StreetSweepingTime"], strict=True)
    return curb_rows(lines, segs, [entry(f"Every {d}", t) for d, t in pairs])


def cerritos(lines, read):
    return zone_rows(
        lines, read("zones"), lambda z: entry(f"Every {z['DAY'].iloc[0]}", z["TIME2"].iloc[0])
    )


def culver_city(lines, read):
    segs = read("sweeping")
    # New two-hour windows apply only where the new sign is up; the old ones are not published.
    return curb_rows(lines, segs, [
        entry(f"Every {d}", see_sign(re.sub(r"\s*-\s*", "–", t.strip())))
        for d, t in zip(segs["DAY_"], segs["TIME_"], strict=True)
    ])  # fmt: skip


def inglewood(lines, read):
    segs = read("sweeping").explode(ignore_index=True)
    out = []
    for side, day_col, post in (("L", "LStSwpDay", "LStPostTim"), ("R", "RStSwpDay", "PostTime")):
        for i, r in segs.iterrows():
            text = str(r[day_col] or "").upper().replace("WEDNSDAY", "WEDNESDAY")
            t = normalize.clean_text(r[post])
            if text.startswith("EVER"):  # main streets, five days a week
                e = entry("Every Mon Tue Wed Thu Fri", (t or "3:30AM-7AM").replace(".", ":"))
            elif days := day_words(text):
                # 8AM-3PM signs are being replaced by 7AM-1PM ones: the span of both.
                t = t or normalize.clean_text(r["RestricTimePost"])
                span = not t or citykit.time_text(t) == "8AM–3PM"
                e = entry(f"Every {' & '.join(days)}", "7AM-3PM" if span else t)
            else:
                continue
            out.append((i, side, e))
    return curb_rows_by_side(lines, segs, out)


def curb_rows_by_side(lines, segs, entries) -> geopandas.GeoDataFrame:
    """curb_rows for centerlines with one entry per side of their own direction: each side
    moved 4 m off the line."""
    geom = segs.to_crs(_UTM).geometry
    picked = [geom[i].offset_curve(4 if side == "L" else -4) for i, side, _ in entries]
    moved = geopandas.GeoDataFrame(geometry=picked, crs=_UTM)
    return curb_rows(lines, moved, [e for _, _, e in entries])


def lakewood(lines, read):
    return zone_rows(
        lines, read("zones"), lambda z: entry(f"Every {z['DAY'].iloc[0]}", z["SWEEP_TIME"].iloc[0])
    )


def covina(lines, read):
    # Every other week, the weeks only in a yearly calendar; hours from the city's sign layer.
    time = {"A": "7AM-11AM", "B": "11AM-3PM"}

    def of(z):
        z = z.iloc[0]
        return either(day_words(z["Day"]), time[z["Schedule"]], "every other week")

    return zone_rows(lines, read("zones"), of)


def monrovia(lines, read):
    # The 2015 layers give one day per street; the city now names two per area.
    now = {"MONDAY": "Mon Tue", "TUESDAY": "Tue Wed", "WEDNESDAY": "Tue Wed", "THURSDAY": "Thu Fri"}
    segs = pd.concat([read(d) for d in ("mon", "tue", "wed", "thu")], ignore_index=True)
    return curb_rows(lines, segs, [either(now[d].split()) for d in segs["SCHED_DAY"]])


def el_segundo(lines, read):
    segs = pd.concat([read(d) for d in ("mon", "tue", "wed", "thu", "fri")], ignore_index=True)
    cols = zip(segs["Day"], segs["Start"], segs["End_"], strict=True)
    return curb_rows(lines, segs, [entry(f"Every {d}", f"{a}-{b}") for d, a, b in cols])


PLACE = {"la_county": "Unincorporated"}  # LCity_L / LCity_R, when not the key's title
CITIES = {f.__name__: f for f in (
    la_county, los_angeles, long_beach, burbank, glendale, santa_monica, lancaster, palmdale,
    whittier, pomona, carson, redondo_beach, pico_rivera, monterey_park, cerritos, culver_city,
    inglewood, lakewood, covina, monrovia, el_segundo,
)}  # fmt: skip


def main(city: str) -> None:
    data_dir = Path(REPO_ROOT) / "data" / city

    def read(name):
        g = geopandas.read_file(data_dir / f"{name}.geojson")
        return g[g.geometry.notna() & ~g.geometry.is_empty].reset_index(drop=True)

    lines = blocks(data_dir)
    out = CITIES[city](lines, read)
    print(f"  {len(out)} rows on {len(lines)} blocks in {city}")
    pdf_city.write(out, data_dir / "StreetSweeping.geojson")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in CITIES:
        sys.exit(f"usage: build_la_county.py <{'|'.join(CITIES)}>")
    main(sys.argv[1])
