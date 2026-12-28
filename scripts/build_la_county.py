#!/usr/bin/env python3
"""
Build data/<city>/StreetSweeping.geojson for a place in Los Angeles County.

    python scripts/build_la_county.py <city>    # a key of CITIES below

Input:  data/<city>/centerlines.geojson  county address centerlines (CAMS) in the place
        data/<city>/<other>.geojson      the place's sweeping lines or zones
(all fetched by scripts/rebuild_city_data.py <city>)

A curb line gives its schedule to the side of the block it runs along; a zone gives it to
both sides. Two days in a zone without the side ("Monday/Tuesday") both count on both sides,
and one every other week without the weeks counts every week. Hours without AM / PM that
could be night hours are left out: the whole day counts.
"""

import re
from pathlib import Path

import citykit
import geopandas
import pandas as pd
import shapely
from curbkit import (
    MIN_COVER,
    NOT_SWEPT,
    UTM,
    axes,
    compass,
    curb_rows,
    day_words,
    entry,
    hours,
    main,
    no_day,
    rows,
    zone_rows,
)

from broombuster import normalize

_SPEC = citykit.COUNTY_CENTERLINES["los_angeles"]
_WHITTIER_NEAR_M = 10  # a Whittier strip starts at most this far from its centerline


# -- Blocks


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
    return out.to_crs(UTM).explode(ignore_index=True)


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
            time = f"From {start[1]}{start[2]}"
        if not days or "AS NEEDED" in freq:
            return no_day(time) if posted else NOT_SWEPT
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
    def of(zones):  # one entry per hours and weeks
        when: dict = {}
        for _, z in zones.iterrows():
            weeks = "Every" if z["Weeks"] == "Weekly" else z["Weeks"]
            when.setdefault((citykit.time_text(z["Posted_Time"]), weeks), []).append(z["Day_Short"])
        return [entry(f"{w} {' '.join(days)}", t) for (t, w), days in when.items()]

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
            return []  # swept on request, the airport
        time = None
        if m:
            end = m[4] or "a"  # "1030-1130"
            h = int(m[1][:-2] if len(m[1]) > 2 else m[1])
            start = m[2] or ("p" if h == 12 else end)
            time = f"{clock(m[1], start)}-{clock(m[3], end)}"
        return [entry(f"Every {' & '.join(days)}", time)]

    return zone_rows(lines, read("zones"), of)


def burbank(lines, read):
    timed, days = read("hours"), read("days")
    zones = pd.concat([timed, days.assign(time=None)], ignore_index=True)

    def of(z):  # where the two layers differ, the days of both
        return [
            entry(
                f"Every {' '.join(z['sweep_day'])}", next(filter(None, z["time"].map(hours)), None)
            )
        ]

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
        return entry(f"Every {d}", hours(t)) if day_words(d) else NOT_SWEPT

    return curb_rows(lines, segs, map(of, segs["day"], segs["time"]))


def lancaster(lines, read):
    segs = pd.concat([read("residential"), read("arterials")], ignore_index=True)

    def of(week, day, t):
        if not day_words(day):
            return NOT_SWEPT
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
    return zone_rows(lines, zones, lambda z: [entry(z["words"].iloc[0])])


def whittier(lines, read):
    """Strips along one side (or both) of a named street, drawn over its lots."""
    zones = read("posted").to_crs(UTM)
    typos = {"Phildelphia St": "Philadelphia St", "Boradway Ave": "Broadway Ave"}
    zones["name"] = zones["StreetName"].replace(typos).map(_name_key)
    near = lines.assign(name=lines["STREET_NAME"].map(_name_key)).reset_index(names="block")
    zones["geometry"] = zones.geometry.make_valid().buffer(_WHITTIER_NEAR_M)
    pairs = near.merge(zones, on="name", suffixes=("", "_zone"))
    inside = shapely.intersection(pairs.geometry.values, pairs["geometry_zone"].values)
    pairs = pairs[shapely.length(inside) >= MIN_COVER * pairs.geometry.length]
    sides: dict = {}
    for _, p in pairs.iterrows():
        e = entry(f"Every {p['Day']}", f"{p['BeginTime']}-{p['EndTime']}")
        for s, facing in zip("LR", compass(p["geometry"], p["StreetSide"]), strict=True):
            if p["StreetSide"] == facing or p["StreetSide"] not in (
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
            return NOT_SWEPT
        h = t.hour
        return entry(f"Every {day}", f"From {(h - 1) % 12 + 1}{'AM' if h < 12 else 'PM'}")

    return curb_rows(lines, segs, map(of, segs["Sweep"], segs["Day"], segs["Time"]))


def redondo_beach(lines, read):
    segs = read("sides").reset_index(drop=True)
    entries = [
        entry(f"Every {d}", t) if day_words(d) else NOT_SWEPT
        for d, t in zip(segs["SWEEPDAY"], segs["SWEEPHOURS"], strict=True)
    ]
    return curb_rows(lines, axes(segs), entries)


def pico_rivera(lines, read):
    segs = read("sweeping")

    def of(kind, days, t):
        if kind == "SEPARATE SWEEP TIMES":
            return no_day()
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
        lines, read("zones"), lambda z: [entry(f"Every {z['DAY'].iloc[0]}", z["TIME2"].iloc[0])]
    )


def culver_city(lines, read):
    segs = read("sweeping")
    # New two-hour windows apply only where the new sign is up; the old ones are not published.
    return curb_rows(lines, segs, [entry(f"Every {d}") for d in segs["DAY_"]])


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
    geom = segs.to_crs(UTM).geometry
    picked = [geom[i].offset_curve(4 if side == "L" else -4) for i, side, _ in entries]
    moved = geopandas.GeoDataFrame(geometry=picked, crs=UTM)
    return curb_rows(lines, moved, [e for _, _, e in entries])


def lakewood(lines, read):
    return zone_rows(
        lines,
        read("zones"),
        lambda z: [entry(f"Every {z['DAY'].iloc[0]}", z["SWEEP_TIME"].iloc[0])],
    )


def covina(lines, read):
    # Every other week, which only in a yearly calendar: every week. Hours: the city's signs.
    time = {"A": "7AM-11AM", "B": "11AM-3PM"}

    def of(z):
        z = z.iloc[0]
        return [entry(f"Every {z['Day']}", time[z["Schedule"]])]

    return zone_rows(lines, read("zones"), of)


def monrovia(lines, read):
    # The 2015 layers give one day per street; the city now names two per area.
    now = {"MONDAY": "Mon Tue", "TUESDAY": "Tue Wed", "WEDNESDAY": "Tue Wed", "THURSDAY": "Thu Fri"}
    segs = pd.concat([read(d) for d in ("mon", "tue", "wed", "thu")], ignore_index=True)
    return curb_rows(lines, segs, [entry(f"Every {now[d]}") for d in segs["SCHED_DAY"]])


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


if __name__ == "__main__":
    main(CITIES, blocks)
