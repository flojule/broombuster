#!/usr/bin/env python3
"""
Build data/<city>/StreetSweeping.geojson for a California city outside Los Angeles County.

    python scripts/build_california.py <city>    # a key of CITIES below

Input:  data/<city>/tl_2026_<county>_edges.zip  the county's streets (Census TIGER/Line)
        data/<city>/<layer>.geojson             the city's sweeping lines, zones or signs
(all fetched by scripts/rebuild_city_data.py <city>)
"""

import datetime
import re

import citykit
import geopandas
import pandas as pd
import shapely
from curbkit import (
    NOT_SWEPT,
    UTM,
    compass,
    curb_rows,
    day_words,
    entry,
    main,
    no_day,
    rows,
    said,
    zone_rows,
)

from broombuster.cities import CITIES as MANIFESTS

_SIGN_NEAR_M = 15  # a sign stands at most this far from its street's centerline


def blocks(data_dir) -> geopandas.GeoDataFrame:
    """The TIGER/Line streets in the city's bbox (UTM); San Diego's are its own."""
    if data_dir.name == "san_diego":
        raw = geopandas.read_file(data_dir / "street_sweeping_datasd.geojson")
        ranges = "llowaddr", "lhighaddr", "rlowaddr", "rhighaddr"
        own = citykit.standard_lines(raw, raw["rd20full"], ranges).assign(IN_L=True, IN_R=True)
        own = own.to_crs(UTM).explode()
        return own[~own.index.duplicated()]
    lat0, lon0, lat1, lon1 = MANIFESTS[data_dir.name]["bbox"]
    (path,) = data_dir.glob("tl_*_edges.zip")
    out = citykit.centerlines(path, "tiger", bbox=(lon0, lat0, lon1, lat1))
    return out.assign(IN_L=True, IN_R=True).to_crs(UTM).explode(ignore_index=True)


def one_side(out, facing):
    """`out` with only the side of each block that faces `facing`."""
    out = out.copy()
    for i, line in out.to_crs(UTM).geometry.items():
        left = compass(line, facing)[0]
        parity = citykit.parity_sides(out.loc[i].to_dict()) or {"L": "EVEN", "R": "ODD"}
        other = parity["R" if facing == left else "L"]
        out.loc[i, [f"DAY_{other}", f"DESC_{other}", f"TIME_{other}"]] = None
    return out


def street_rows(lines, segs, entries):
    """Rows from centerlines, each with its list of entries: both sides alike."""
    pairs = [(i, e) for i, es in zip(segs.index, entries, strict=True) for e in es]
    picked = segs.loc[[i for i, _ in pairs]].reset_index(drop=True)
    return curb_rows(lines, picked, [e for _, e in pairs], sided=False)


def alternate_months(words, odd: bool, time=None):
    """entry of a weekday swept in the odd (or even) months only."""
    days = citykit.month_by_month(lambda _, m: words if m % 2 == odd else None)
    _, desc, t = entry(words, time)
    return citykit.dates_code(days), f"{desc}, {'odd' if odd else 'even'} months", t


# -- Places: each returns rows from its blocks and its layers (read(name))


def zoned(of):
    """A city whose zones each give one schedule: of(zone) -> entry."""
    return lambda lines, read: zone_rows(lines, read("zones"), lambda z: [of(z.iloc[0])])


def drawn(of, *, sided=False):
    """A city whose lines each give one schedule, of(line) -> entry: curb lines (sided) or
    centerlines."""

    def rows_of(lines, read):
        segs = read("sweeping")
        return curb_rows(lines, segs, [of(r) for _, r in segs.iterrows()], sided=sided)

    return rows_of


def dated(words, time=None, *, enforced=True):
    """entry of a schedule field; a value without a weekday ("NoSweep", "County") is not one."""
    return entry(words, time, enforced=enforced) if day_words(words) else NOT_SWEPT


def irvine(lines, read):
    """The city's day sweeps and its contractor's night sweeps."""
    segs = read("sweeping")
    mine = [dated(f"{r['IN_HOUSE_WEEK']} {r['IN_HOUSE_STAFF_DAY']}", r["IN_HOUSE_STAFF_TIME"])
            for _, r in segs.iterrows()]  # fmt: skip
    theirs = [dated(f"{r['CONTRACTOR_WEEK']} {r['CONTRACTOR_DAY']}", r["CONTRACTOR_TIME"])
              for _, r in segs.iterrows()]  # fmt: skip
    return street_rows(lines, segs, [list(es) for es in zip(mine, theirs, strict=True)])


def buena_park(lines, read):
    out = zone_rows(
        lines, read("zones"), lambda z: [entry(f"Every {z['DOWFull'].iloc[0]}", "8AM-12PM")]
    )
    own = read("noon"), read("other")  # streets with other hours, or their own signs
    named = [entry(f"Every {d}", "12PM-3PM") for d in own[0]["DOWFull"]]
    vary = [NOT_SWEPT if n.startswith(("N/A", "Not posted")) else no_day() for n in own[1]["Notes"]]
    exact = street_rows(lines, pd.concat(own, ignore_index=True), [[e] for e in [*named, *vary]])
    taken = set(exact.geometry.to_wkb())
    return pd.concat([out[~out.geometry.to_wkb().isin(taken)], exact], ignore_index=True)


def san_clemente(lines, read):
    segs = read("sweeping")

    def of(text):
        if "(S side" in str(text):  # "2nd & 4th Monday (S side), 4th Monday & 4th Tuesday (N side)"
            return [entry(w, "7AM-1PM") for w in ("2nd & 4th Monday", "4th Tuesday")]
        return [said(text)]

    return street_rows(lines, segs, map(of, segs["ScheduleDateTime"]))


def la_habra(lines, read):
    zones, signs = read("zones"), read("signs").to_crs(UTM)
    near = zones.to_crs(UTM).geometry.buffer(_SIGN_NEAR_M)

    def of(z):
        text = z["Day_Time"].iloc[0]
        if text != "Alternate Days":
            return [_half_day(text, "7AM-12PM", "11AM-4PM")]
        here = signs[signs.within(near[z.index[0]])]  # one day per side: the days its signs name
        named = {entry(f"Every {d}", t) for d, t in zip(here["Day"], here["Hours"], strict=True)}
        return sorted(named, key=str) or [no_day()]

    return zone_rows(lines, zones, of)


def _half_day(text, morning, afternoon):
    """ "Monday AM" -> every Monday, in the hours AM stands for."""
    return entry(f"Every {text}", afternoon if text.upper().endswith("PM") else morning)


def dana_point(r):
    # "5 30AM - 6 30AM"; "ARTERIAL" streets give no hours
    return dated(r["Day"], re.sub(r"(\d) ?30(?=[AP]M)", r"\1:30", str(r["Time"]).upper()))


def riverside(lines, read):
    """Routes with an odd number are swept in the 1st & 3rd weeks, even ones in the 2nd & 4th;
    "206/7" is 207 on the odd side and 206 on the even side, "30911" the same day AM and PM."""

    def of(z, odd):
        route = str(z["StreetSweepRoute"])
        first = odd if "/" in route else int(route[2] if route[:1].isdigit() else 0) % 2
        half = ("P", "A")[odd] if route == "30911" else route[-1]
        time = {"A": "7:30AM-11:30AM", "P": "11:30AM-3:30PM"}.get(half)
        return dated(f"{'1st & 3rd' if first else '2nd & 4th'} {z['StreetSweepDay']}", time)

    zones = read("zones")
    odd, out = (zone_rows(lines, zones, lambda z, o=o: [of(z.iloc[0], o)]) for o in (True, False))
    # Without house numbers (sides named by compass), both schedules count on both sides.
    known = out.reindex(columns=["SIDE_EVEN"])["SIDE_EVEN"].isna()
    cols = ["DAY_ODD", "DESC_ODD", "TIME_ODD"]
    differ = (odd[cols].fillna("") != out[cols].fillna("")).any(axis=1)
    out.loc[known, cols] = odd.loc[known, cols]
    return pd.concat([out, odd[~known & differ]], ignore_index=True)


def corona(z):
    """Every 14 days from the first date given, past the last one (their rhythm has held)."""
    end = datetime.date(citykit.sweep_years()[1], 12, 31)
    days = pd.date_range(pd.to_datetime(z["Sweep1"], unit="ms").date(), end, freq="14D").date
    return citykit.dates_code(days), f"Every other {day_words(z['DAY'])[0]}", None


def moreno_valley(lines, read):
    dates = read("calendar").groupby("SCHEDULE")["SCHEDULEDATE"].agg(list)

    def of(z):
        name = z["STREET_SCH"].iloc[0]  # "Blue Monday"
        days = pd.to_datetime(dates[name], unit="ms").date
        return [(citykit.dates_code(days), f"Every other {day_words(name)[0]}", None)]

    return zone_rows(lines, read("zones"), of)


def menifee(r):
    """The city counts full weeks, Monday to Friday here: "1st & 3rd Friday" is the Friday
    after the 1st and 3rd Monday."""
    if not day_words(r["SS_Days"]):
        return NOT_SWEPT
    after = datetime.timedelta(["Mon", "Tue", "Wed", "Thu", "Fri"].index(*day_words(r["SS_Days"])))
    mondays = re.sub(r"[A-Z][a-z]+day", "Monday", r["SS_Days"])
    days = [d + after for d in citykit.month_by_month(lambda *_: mondays)]
    return citykit.dates_code(days), f"{entry(r['SS_Days'])[1]}, full weeks", None


# The side of the street a sign for this direction of travel stands on.
_CURB = {"North": "East", "South": "West", "East": "South", "West": "North"}


def ontario(lines, read):
    """Signs, each on its side of the nearest street that runs its way."""
    signs = read("signs").to_crs(UTM)
    n, b = signs.sindex.query(lines.geometry, predicate="dwithin", distance=_SIGN_NEAR_M)[::-1]
    away = shapely.distance(lines.geometry.values[b], signs.geometry.values[n])
    sides, matched = {}, set()
    for i, block in pd.DataFrame({"n": n, "b": b, "m": away}).sort_values("m")[["n", "b"]].values:
        sign, line = signs.iloc[i], lines.geometry.iloc[block]
        curb = _CURB[sign["sign_orientation"]]
        if i in matched or curb not in compass(line):
            continue
        matched.add(i)
        got = sides.setdefault(lines.index[block], {"L": [], "R": []})
        got = got["LR"[compass(line).index(curb)]]
        e = _half_day(sign["street_sweeping_sign_descriptio"], "7AM-12PM", "12PM-5PM")
        got += [e] if e not in got else []
    print(f"  {len(matched)} of {len(signs)} signs matched to blocks")
    return rows(lines, sides)


def chula_vista(z):
    words, months = z["SweepDay"].split("/")  # "1ST THUR / ODD MOS"
    return alternate_months(words, "ODD" in months, "7AM-4PM")


def carlsbad(r):
    weeks = "Every" if r["Weeks"] == "All" else str(r["Weeks"]).replace("-", " & ")
    days = str(r["Day"]).replace("M/W/F", "Mon Wed Fri")
    return dated(f"{weeks} {days}", r["RESTRICTED"], enforced=r["HASSWEEPPA"] == "YES")


_LA_MESA_WEEKS = ("Every", "1st", "2nd", "3rd", "4th", "Every")  # 0 and 5: also in its weekly layer


def la_mesa(lines, read):
    """Posted areas, some for one side of the street; elsewhere nobody is ticketed."""

    def signed(z):
        a, b = z["HOURS"].split("-")  # "0400-0630"
        noon = "PM" if b >= "12" else "AM"
        time = f"{int(a[:2])}:{a[2:]}AM-{int(b[:2])}:{b[2:]}{noon}"
        return entry(f"{z['WEEK']} {z['DAY']}", time)

    posted = read("posted")
    out, done = [], set()
    for facing, zones in posted.groupby("Side"):
        part = zone_rows(lines, zones, lambda z: [signed(z.iloc[0])])
        done |= set(part.geometry.to_wkb())
        out.append(part if facing == "Both" else one_side(part, facing))

    def unsigned(z):
        z = z.iloc[0]
        return [entry(f"{_LA_MESA_WEEKS[z['WEEK']]} {z['DAY']}", enforced=False)]

    rest = zone_rows(lines, read("areas"), unsigned)
    out.append(rest[~rest.geometry.to_wkb().isin(done)])
    return pd.concat(out, ignore_index=True)


def san_marcos(r):
    # "Tuesday 1/3/5", "Monday Weekly/Posted 7-10", "Thursday Early Morning/Posted 7-5PM"
    words, posted, sign = r["DayWeek"].partition("/Posted")
    time = {" 7-10": "7AM-10AM", " 7-5PM": "7AM-5PM"}.get(sign)
    return entry(re.sub(r"(\d-\d-\d) 1$", r"\1", words), time, enforced=bool(posted))


def oxnard(r):
    if r["Weekday"] == "FriSatSun":
        return entry("Every Fri Sat Sun", "11PM-6AM")
    time = {"8:00 to 12:00": "8AM-12PM", "12:30 to 4:30": "12:30PM-4:30PM"}.get(r["HOURS"])
    return dated(f"{r['WEEK']:.0f} & {r['ANDWEEK']:.0f} {r['Weekday']}", time)


_VENTURA = {  # the city map's legend
    "C1": "1st & 3rd Tue", "C2": "1st & 3rd Thu", "TW": "2nd & 4th Tue", "PK": "3rd Tue, 3rd Wed",
}  # fmt: skip


def ventura(r):
    code = str(r["SWEEPCODE"])
    if code in ("DT", "PA"):  # downtown and posted areas, whose days the city does not give
        return no_day()
    if m := re.fullmatch(r"([1-4]+)([MTWJF])", code):  # "13M": 1st & 3rd Monday
        day = {"M": "Mon", "T": "Tue", "W": "Wed", "J": "Thu", "F": "Fri"}[m[2]]
        return entry(f"{' & '.join(m[1])} {day}")
    return entry(_VENTURA[code]) if code in _VENTURA else NOT_SWEPT


def santa_barbara(r):
    text = r["Schedule"].replace("2x A Month", "every other week")
    return NOT_SWEPT if text == "Not Swept" else said(text)


_FACING = {"N": "North", "S": "South", "E": "East", "W": "West"}


def san_diego(lines, read):
    raw = read("street_sweeping_datasd")
    sides = {}
    for i, r in raw.iterrows():
        got = {"L": [], "R": []}
        facing = dict(zip("LR", compass(lines.geometry[i]), strict=True))
        for text in r[["schedule", "schedule2"]].dropna():
            for where, e in san_diego_text(text, posted=r["posted"] == "P"):
                named = [s for s in "LR" if facing[s] in where]
                for s in named or "LR":  # a side this block's direction does not have: both
                    got[s] += [e] if e not in got[s] else []
        if got["L"] or got["R"]:
            sides[i] = got
    return rows(lines, sides)


def san_diego_text(text, *, posted=True) -> list:
    """[(compass sides, entry)] of "Posted (7am - 10am), Even Month, NS 1st Thu, SS 1st Wed".
    Hours and months hold until others are given; sides named without a day take the next."""
    posted &= "Not Posted" not in text
    time = months = None
    waiting, out = [], []
    text = re.sub(r"((?:Mon|Tue|Wed|Thu|Fri)\w*),[ &]*(?=Mon|Tue|Wed|Thu|Fri)", r"\1 & ", text)
    for part in re.split(r"[,;]", re.sub(r"Not Posted|Every Month", " ", text)):
        span = re.search(r"\d+\s*[ap]m\s*(?:-|to)\s*\d+\s*[ap]m", part, re.I)
        time = span[0] if span else time
        months = m[1] if (m := re.search(r"\b(Odd|Even) Month", part)) else months
        names = re.findall(r"\b([NS]?[EW]|[NS])S\b", part)
        where = {_FACING[c] for name in names for c in name}
        words = part.replace(span[0], " ") if span else part
        words = re.sub(r"\b[NSEW]{1,2}S\b|(Odd|Even) Month|[()]", " ", words)
        words = " ".join(words.split())
        if not day_words(words):
            waiting += [(where, time)] if where else []
            continue
        for sides, t in [*waiting, *([(where, time)] if where or not waiting else [])]:
            if not posted:
                desc = entry(words)[1] + (f", {months.lower()} months" if months else "")
                e = citykit.COURTESY, f"{desc}, no tickets", None
            else:
                e = alternate_months(words, months == "Odd", t) if months else entry(words, t)
            out.append((sides, e))
        waiting = []
    return out or ([(set(), no_day(time))] if posted else [])


CITIES = {
    "anaheim": zoned(lambda z: _half_day(z["SWEEP_DAY"], "8AM-12PM", "12PM-4PM")),
    "irvine": irvine,
    "huntington_beach": zoned(lambda z: entry(z["SweepDay"], z["SweepTime"])),
    "orange": zoned(lambda z: entry(f"Every {z['DAY_']}")),
    "lake_forest": drawn(lambda r: dated(f"{r['Week']} {r['SweepingDa']}", r["SweepingTi"])),
    "buena_park": buena_park,
    "san_clemente": san_clemente,
    "la_habra": la_habra,
    "placentia": zoned(lambda z: entry(z["Day_Weeks"])),
    "rancho_santa_margarita": drawn(
        lambda r: entry(r["DAY"].replace("PM-Friday AM", ""), r["TIME"])
    ),
    "brea": zoned(
        lambda z: entry(f"{z['WEEK']} {z['DAY']}", z["TIME"].replace("10-12 PM", "10AM-12PM"))
    ),
    "dana_point": drawn(dana_point, sided=True),
    "riverside": riverside,
    "moreno_valley": moreno_valley,
    "corona": zoned(corona),
    "menifee": drawn(menifee),
    "eastvale": zoned(lambda z: dated(f"{z['Weeks']} {z['Day']}", z["Time"])),
    "san_jacinto": zoned(lambda z: entry(z["SCHEDULE"], "8AM-4PM")),
    "san_bernardino": zoned(lambda z: entry(z["PickupDays"])),
    "ontario": ontario,
    "chino": zoned(lambda z: entry(z["DAY_TIME"])),
    "san_diego": san_diego,
    "chula_vista": zoned(chula_vista),
    "carlsbad": drawn(carlsbad),
    "vista": zoned(lambda z: said(z["Schedule"])),
    "san_marcos": drawn(san_marcos),
    "la_mesa": la_mesa,
    "oxnard": drawn(oxnard, sided=True),
    "ventura": drawn(ventura),
    "santa_barbara": drawn(santa_barbara, sided=True),
    "salinas": drawn(lambda r: said(r["Label"]), sided=True),
    "fresno": zoned(lambda z: dated(z["SweepLabel"], "6AM-2:30PM")),
    "visalia": zoned(lambda z: entry(z["ROUTE"])),
}


if __name__ == "__main__":
    main(CITIES, blocks)
