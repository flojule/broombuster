#!/usr/bin/env python3
"""
Build data/<city>/StreetSweeping.geojson for a city whose source is a map or a street list.

    python scripts/build_from_maps.py <city>    # a key of CITIES below

Input:  data/<city>/tl_2026_<county>_edges.zip  the county's streets (Census TIGER/Line)
        data/<city>/*.pdf, *.geojson            the city's map, dates, signs or routes
(all fetched by scripts/rebuild_city_data.py <city>)
        data/richmond/zones.fgb                 zones of the city's map (committed)
"""

import datetime
import re

import citykit
import geopandas
import numpy as np
import pdfplumber
import shapely
from curbkit import (
    MIN_COVER,
    UTM,
    along,
    curb_rows,
    entry,
    main,
    no_day,
    rows,
    tiger_blocks,
    zone_entries,
)

_HEADING = {"N": (0, 1), "E": (1, 0), "S": (0, -1), "W": (-1, 0)}
_HEADING |= {"NE": (1, 1), "NW": (-1, 1), "SE": (1, -1), "SW": (-1, -1)}
_OPPOSITE = {"NE": "SW", "SW": "NE", "NW": "SE", "SE": "NW"}
_CURB_M = 10  # a curb is about this far from the centerline


# -- Street lists


def picked(lines, street, where=None) -> list:
    """Blocks of `street`: all, a house number range (lo, hi), or from cross street to cross
    street ("A St", "B St")."""
    if where is None:
        got = citykit.blocks_named(lines, street).index
    elif isinstance(where[0], int):
        own = citykit.blocks_named(lines, street)
        got = own.index[citykit.in_range(own, *where)]
    else:
        got = citykit.between(lines, street, *where)
    if not len(got):
        raise ValueError(f"no blocks: {street} {where or ''}")
    return list(got)


def facing(line, heading) -> str:
    """The side ("L" or "R") of a block that faces `heading` (a key of _HEADING)."""
    (x0, y0), (x1, y1) = line.coords[0][:2], line.coords[-1][:2]
    hx, hy = _HEADING[heading]
    return "L" if (x1 - x0) * hy - (y1 - y0) * hx > 0 else "R"


def sided(lines, items):
    """Rows of [(block, heading or None for both sides, entry)]."""
    sides: dict = {}
    for b, heading, e in items:
        got = sides.setdefault(b, {"L": [], "R": []})
        for s in facing(lines.geometry[b], heading) if heading else "LR":
            got[s] += [e] if e not in got[s] else []
    return rows(lines, sides)


def listed(lines, table):
    """Rows of a street list [(entry, heading or None, street, where)]."""
    return sided(lines, [(b, h, e) for e, h, *street in table for b in picked(lines, *street)])


# https://www.recology.com/recology-sonoma-marin/rohnert-park/schedule/ "Timed Streets"; no
# hours given. Left out: View Dr (not in the county's streets) and Golf Course Dr 1000-1031
# south side (its blocks run north), both Friday.
_ROHNERT_PARK = {
    "Mon": [
        ("E", "Cam Colegio", (7500, 7785)),
        ("W", "Cam Colegio", ("Southwest Blvd", "E Cotati Ave")),
    ],
    "Tue": [
        (None, "Crisobol Rd", None),  # Cristobal Rd
        (None, "Beverly Dr", ("Bonnie Ave", "E Cotati Ave")),
        (None, "Adrian Dr", ("Southwest Blvd", "College View Dr")),
        ("W", "Boris Ct", None),
    ],
    "Wed": [
        ("E", "Cam Colegio", ("E Cotati Ave", "Southwest Blvd")),
        (None, "Santa Cruz Way", ("Country Club Dr", "San Benito Way")),
        ("N", "Eleanor Ave", (1000, 1018)),
        (None, "Emily Ave", (1157, 1199)),
        (None, "Joanne Ct", None),
        (None, "Kirsten Ct", None),
    ],
    "Thu": [
        (None, "Seed Farm Dr", ("Enterprise Dr", "Santa Alicia Dr")),
        (None, "Country Club Dr", ("Golf Course Dr", "Fairway Dr")),
        (None, "Civic Center Dr", ("Country Club Dr", "San Simeon Dr")),
        (None, "Copeland Creek Dr", ("Country Club Dr", "Meadow Pines Ave")),
        ("E", "Boris Ct", None),
    ],
    "Fri": [(None, "Avram Ave", None)],
}


def rohnert_park(lines, read):
    days = _ROHNERT_PARK.items()
    return listed(lines, [(entry(f"Every {day}"), *r) for day, streets in days for r in streets])


# The downtown map: red, blue and green streets.
_VALLEJO = {
    "Every Mon, Wed": [
        ("Capitol St", ("Santa Clara St", "Sonoma Blvd")),
        ("Virginia St", ("Sacramento St", "Sutter St")),
        ("Georgia St", ("Santa Clara St", "Sutter St")),
        ("York St", ("Sacramento St", "Sutter St")),
        ("Maine St", ("Marin St", "Sutter St")),
    ],
    "Every Tue, Thu": [
        ("Santa Clara St", ("Capitol St", "Maine St")),
        ("Sacramento St", ("Capitol St", "Maine St")),
        ("Marin St", (249, 821)),
        ("Marin St", ("Georgia St", "Maine St")),
        ("Sonoma Blvd", (1501, 1919)),
        ("Sutter St", (717, 899)),
    ],
    "1st Mon": [("Maine St", ("Santa Clara St", "Marin St"))],
}


# The Central Business District map: red and blue streets.
_BELLINGHAM = {
    "Every Tue": [
        ("Prospect St", None),
        ("Grand St", ("Lottie St", "W Champion St")),
        ("N Commercial St", ("Lottie St", "W Champion St")),
        ("Unity St", None),
        ("Bay St", None),
        ("Commercial St", None),
        ("Cornwall Ave", ("W Champion St", "W Chestnut St")),
        ("Railroad Ave", ("E Champion St", "E Maple St")),
        ("N State St", ("E Champion St", "Boulevard St")),
        ("N Forest St", ("E Champion St", "N State St")),
    ],
    "Every Wed": [
        ("Lottie St", ("Grand St", "N Commercial St")),
        ("Central Ave", ("Grand St", "Unity St")),
        ("Flora St", ("Prospect St", "Unity St")),
        ("W Champion St", None),
        ("E Champion St", None),
        ("W Holly St", (100, 699)),
        ("E Holly St", ("Cornwall Ave", "N Forest St")),
        ("W Magnolia St", None),
        ("E Magnolia St", ("Cornwall Ave", "N Forest St")),
        ("W Chestnut St", ("Bay St", "Cornwall Ave")),
        ("E Chestnut St", ("Cornwall Ave", "N Forest St")),
        ("E Maple St", ("Cornwall Ave", "N Forest St")),
        ("E Laurel St", ("Railroad Ave", "N Forest St")),
    ],
}


def by_day(schedule, time):
    """A city with one list of streets per weekday, both sides alike."""
    table = [(entry(w, time), None, *r) for w, streets in schedule.items() for r in streets]
    return lambda lines, read: listed(lines, table)


# Pages of the posted-route maps, blocks (first, last) and the way the side drawn black
# faces; the other side is the red one. El Camino Real ("as needed") is left out.
_PALO_ALTO = [
    [("SW", "Fulton St", 200, 600)],
    [
        ("NW", "Homer Ave", 400, 700),
        ("NW", "Channing Ave", 300, 700),
        ("SW", "Fulton St", 1000, 1200),
        ("NW", "Forest Ave", 600, 700),
    ],
    [
        ("SW", "Webster St", 700, 900),
        ("NE", "Cowper St", 700, 900),
        ("SW", "Waverley St", 700, 900),
        ("SW", "Kipling St", 800, 800),
    ],
    [
        ("SW", "Emerson St", 700, 900),
        ("NE", "Ramona St", 700, 900),
        ("SW", "Bryant St", 700, 1000),
        ("SW", "Scott St", 900, 900),
        ("SE", "Addison Ave", 100, 400),
    ],
    [("NW", "College Ave", 200, 400), ("NE", "Ash St", 2000, 2100)],
    [
        ("NW", "Sherman Ave", 100, 400),
        ("NW", "Sheridan Ave", 100, 400),
        ("SE", "Grant Ave", 100, 400),
    ],
]
_PAIR_RE = re.compile(r"(\d\d/\d\d/\d\d)\s*&\s*(\d\d/\d\d/\d\d)")


def palo_alto(lines, read):
    """The posted routes: the dates of each side; hours are not published."""
    table = []
    with pdfplumber.open(read("2027-posted-no-parking-street-sweeping-maps.pdf")) as pdf:
        for page, streets in zip(pdf.pages, _PALO_ALTO, strict=True):
            pairs = _PAIR_RE.findall(page.extract_text())
            black, red = (
                [datetime.datetime.strptime(d, "%m/%d/%y").date() for d in side]  # noqa: DTZ007 (a date)
                for side in zip(*pairs, strict=True)
            )
            black, red = (
                (citykit.dates_code(days), f"{days[0]:%a}, {len(days)} times a year", None)
                for days in (black, red)
            )
            for face, street, lo, hi in streets:
                where = street, (lo, hi + 98)
                table += [(black, face, *where), (red, _OPPOSITE[face], *where)]
    return listed(lines, table)


# -- Richmond


def richmond(lines, read):
    """The zones of the city's map, each side its own zone; a side with signs takes their day
    (and keeps the zone's when they differ).
    Commercial streets (weekly, the day not published) stay unknown."""
    zones = read("zones.fgb")
    weekly = zones["SCHEDULE"].str.startswith("Weekly")

    def of(z):
        return [entry(day, z["TIME"].iloc[0]) for day in z["SCHEDULE"].iloc[0].split(", ")]

    commercial = zone_entries(lines, zones[weekly], lambda z: [no_day("4AM-7AM")])
    rest = lines.drop(index=list(commercial))
    sides = {b: {"L": es, "R": es} for b, es in commercial.items()}
    for s, off in (("L", _CURB_M), ("R", -_CURB_M)):
        curbs = rest.set_geometry(shapely.offset_curve(rest.geometry.values, off), crs=UTM)
        curbs = curbs[curbs.geometry.length > 0]
        for b, es in zone_entries(curbs, zones[~weekly], of).items():
            sides.setdefault(b, {})[s] = es
    for (b, s), es in posted(rest, read("signs").to_crs(UTM)).items():
        if b in sides:
            zone = sides[b].get(s, [])
            told = {e[0] for e in es} <= {e[0] for e in zone}
            hours = zone[0][2] if zone else None
            sides[b][s] = [(*e[:2], hours) for e in es] + ([] if told else zone)
    return rows(lines, sides)


# Signs' street names the county spells otherwise.
_SIGN_STREETS = {
    "Melville Square": "Melville Sq",
    "Point Pinole Ct": "Pt Pinole Ct",
    "V\u00eda Verdi": "Via Verdi",
}


def posted(lines, signs) -> dict:
    """{(block, side): [entry]} of signs, each on the nearest block of its street."""
    out: dict = {}
    matched = 0
    for street, own in signs.groupby("Street"):
        blocks = citykit.blocks_named(lines, _SIGN_STREETS.get(street, street))
        if blocks.empty:
            continue
        for _, sign in own.iterrows():
            away = blocks.distance(sign.geometry)
            b = away.idxmin()
            if away[b] > 2 * _CURB_M:
                continue
            line, p = blocks.geometry[b], sign.geometry
            at = line.project(p)
            q, r = line.interpolate(max(at - 1, 0)), line.interpolate(at + 1)
            left = (r.x - q.x) * (p.y - q.y) - (r.y - q.y) * (p.x - q.x) > 0
            e = entry(sign["Sweeping_Day_"])
            got = out.setdefault((b, "L" if left else "R"), [])
            got += [e] if e not in got else []
            matched += 1
    print(f"  {matched} of {len(signs)} signs matched to blocks")
    return out


# -- East Palo Alto

# Line colors of the map's legend.
_EPA = {
    (1.0, 0.0, 1.0): ("Every Mon", "8AM-12PM"),
    (0.867, 0.0, 0.431): ("Every Wed", "8AM-12PM"),
    (1.0, 0.749, 0.498): ("Every Thu", "8AM-12PM"),
    (1.0, 0.498, 0.0): ("Every Fri", "8AM-12PM"),
    (0.498, 1.0, 1.0): ("Every Mon, Wed", "4AM-7AM"),
    (0.0, 0.0, 1.0): ("2nd & 4th Fri", "10AM-2PM"),
    (0.498, 0.624, 1.0): ("2nd & 4th Thu", "10AM-2PM"),
    (0.647, 0.0, 0.867): ("1st Mon", "8AM-12PM"),
    (0.875, 0.498, 1.0): ("3rd Mon", "8AM-12PM"),
    (0.0, 0.722, 0.361): ("2nd Mon", "8AM-12PM"),
    (0.757, 0.867, 0.431): ("4th Mon", "8AM-12PM"),
    (0.0, 0.584, 0.584): ("1st Wed", "8AM-12PM"),
    (0.431, 0.867, 0.867): ("3rd Wed", "8AM-12PM"),
    (0.0, 1.0, 0.0): ("2nd Wed", "8AM-12PM"),
    (0.749, 1.0, 0.498): ("4th Wed", "8AM-12PM"),
    (0.722, 0.361, 0.0): ("1st Thu", "12PM-4PM"),
    (0.867, 0.647, 0.431): ("3rd Thu", "12PM-4PM"),
    (0.722, 0.18, 0.0): ("1st & 3rd Thu", "12PM-4PM"),
    (1.0, 0.498, 0.624): ("1st Thu", "8AM-12PM"),
    (1.0, 0.0, 0.498): ("1st Fri", "8AM-12PM"),
}
_CURB_WIDTH = 1.5  # points; thicker lines are the legend's and the city limit
_DASH_M2 = 16.5  # a dash of a "Non-Enforceable" curb, 15.2 m long, drawn 1 m wide
# Map points (x, up) to UTM 10N as complex numbers: scale * p + origin, fitted to the streets.
_EPA_SCALE, _EPA_ORIGIN = 1.595951 + 0.0409945j, 573904.085 + 4145008.81j


def east_palo_alto(lines, read):
    """Each curb is a line in its schedule's color: solid where enforced, else dashed."""
    with pdfplumber.open(read("street_sweeping_map.pdf")) as pdf:
        page = pdf.pages[0]
        drawn = [
            (tuple(round(c, 3) for c in o["stroking_color"]), o["pts"])
            for o in page.lines + page.curves
            if o["linewidth"] < _CURB_WIDTH and len(o.get("stroking_color") or ()) == 3
        ]
        height = page.height
    curbs = [(c, pts) for c, pts in drawn if c in _EPA]
    shapes = []
    for _, pts in curbs:
        z = _EPA_SCALE * np.array([complex(x, height - y) for x, y in pts]) + _EPA_ORIGIN
        shapes.append(shapely.LineString(np.column_stack([z.real, z.imag])))
    colors = [c for c, _ in curbs]
    segs = geopandas.GeoDataFrame({"color": colors}, geometry=shapes, crs=citykit.UTM)
    # A solid line comes in pieces that touch.
    runs = segs.set_geometry(segs.buffer(0.5)).dissolve("color").explode().reset_index()
    hit = segs.sjoin(runs, predicate="within")
    run = hit.loc[hit["color_left"] == hit["color_right"], "index_right"]
    solid = run.map(runs.area > _DASH_M2).reindex(segs.index)
    return curb_rows(
        lines, segs, [entry(*_EPA[c], enforced=s) for c, s in zip(colors, solid, strict=True)]
    )


# -- Portland

# The zones where cars are ticketed and towed, with their one day of the season:
# https://www.portland.gov/transportation/maintenance/leaf-day
_LEAF_DAYS = {
    datetime.date(2026, 11, 19): ("NW 7", "NW 9"),
    datetime.date(2026, 11, 25): ("NW 2",),
    datetime.date(2026, 12, 17): ("NW 3", "NW 4"),
    datetime.date(2026, 12, 18): ("NE 14",),
    datetime.date(2026, 12, 31): ("NW 6", "NW 8"),
    datetime.date(2027, 1, 7): ("SW 1", "SW 2"),
}


def portland(lines, read):
    """Leaf Day routes along the streets; a route noted "West side" is that side only."""
    routes = read("leaf_routes")
    days = {zone: day for day, zones in _LEAF_DAYS.items() for zone in zones}
    routes = routes[routes["Route"].isin(days)].reset_index(drop=True)
    hits = along(lines, routes, 2 * _CURB_M)
    hits["day"] = hits["seg"].map(routes["Route"].map(days))
    hits["heading"] = hits["seg"].map(routes["Comments"].fillna("").str[:1])
    cover = hits.groupby(["block", "heading", "day"])["m"].sum()
    cover = cover / cover.index.get_level_values("block").map(lines.geometry.length)
    return sided(
        lines,
        [
            (b, heading or None, (citykit.dates_code([day]), f"Leaf Day {day:%b} {day.day}", None))
            for b, heading, day in cover.index[cover >= MIN_COVER]
        ],
    )


CITIES = {
    "richmond": richmond,
    "east_palo_alto": east_palo_alto,
    "palo_alto": palo_alto,
    "vallejo": by_day(_VALLEJO, "5AM-7AM"),
    "rohnert_park": rohnert_park,
    "portland": portland,
    "bellingham": by_day(_BELLINGHAM, "2AM-6AM"),
}


if __name__ == "__main__":
    main(CITIES, tiger_blocks)
