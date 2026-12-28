"""Sweeping lines, zones and street lists onto street blocks (scripts/build_la_county.py,
scripts/build_california.py, scripts/build_from_maps.py): a curb line gives its schedule to
the side of the block it runs along, a centerline or a zone to both sides. Two days without
a side both count on both sides."""

import re
import sys
from pathlib import Path

import citykit
import geopandas
import numpy as np
import pandas as pd
import shapely

from broombuster import normalize, schedule
from broombuster.cities import CITIES as MANIFESTS
from broombuster.config import REPO_ROOT

UTM = "EPSG:26911"  # UTM 11N; lengths are within 0.3 % on the rest of the West Coast
NOT_SWEPT = (None, None, None)
_STEP_M = 8  # sampling step along a curb line
_ON_LINE_M = 1.5  # a sweeping line this close to the centerline stands for both sides
_LANES_M = 4.0  # two curb lines of one street are at least this far apart
_PARALLEL = 0.87  # cosine: within 30 deg
MIN_COVER = 0.4  # share of a block side a schedule must run along
_DAYS = {d.upper(): d for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")}
_DAY_RE = "|".join(_DAYS).replace("MON", "MON(?!TH)")  # not "monthly"


# -- Schedule words


def entry(words, time=None, *, enforced=True):
    """citykit.side_entry; hours that do not read, are empty or run past 8 AM the next day
    (typos in the source) are left out."""
    time = re.sub(r"\b([ap])\.m\.", r"\1m", str(time or ""), flags=re.I)
    time = re.sub(r"\b12\s*NOON", "12PM", time, flags=re.I)
    time = re.sub(r"\b(\d+)\.(\d\d)", r"\1:\2", time)
    code, desc, t = citykit.side_entry(words, time, enforced=enforced)
    win = schedule.time_window(t)
    typo = win and (win[0] == win[1] or (win[1] < win[0] and win[1] > 8 * 60))
    if typo or (t and not win and not t.startswith("From ")):
        t = None
    return code, desc, t


_SPAN_RE = re.compile(
    r"\d{1,2}(?::\d\d)? ?(?:[ap]m)? ?(?:-|–|to) ?\d{1,2}(?::\d\d)? ?[ap]m\b", re.I
)


def said(text, *, enforced=True):
    """entry of one text with the hours in it: "Mondays 1am – 4am" (the 1 and 4 are no weeks)."""
    span = _SPAN_RE.search(str(text or ""))
    return entry(_SPAN_RE.sub(" ", str(text or "")), span and span[0], enforced=enforced)


def hours(raw) -> str | None:
    """ "9-11" -> "9AM-11AM", "10-12" -> "10AM-12PM", "12-3" -> "12PM-3PM": the daytime
    reading when the start is 7 to 12, else None."""
    m = re.fullmatch(r"\s*(\d{1,2})(:\d\d)?\s*-+\s*(\d{1,2})(:\d\d)?\s*", str(raw or ""))
    if not m:
        return normalize.clean_text(raw)
    a, b = int(m[1]), int(m[3])
    if not 7 <= a <= 12:
        return None
    pm = b == 12 or b < a or a == 12
    return f"{a}{m[2] or ''}{'PM' if a == 12 else 'AM'}-{b}{m[4] or ''}{'PM' if pm else 'AM'}"


def day_words(text) -> list[str]:
    """Weekdays named in `text`, in order: "Tuesday/Wednesday" -> ["Tue", "Wed"]."""
    return [_DAYS[d.upper()] for d in re.findall(_DAY_RE, str(text), re.I)]


def no_day(time=None):
    """Swept, on a day the source does not give."""
    return citykit.UNKNOWN, citykit.UNKNOWN_DESC, entry("Every Mon", time)[2]


# -- Geometry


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
    segs = segs.to_crs(UTM).explode()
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


def curb_rows(lines, segs, entries, reach_m=22.0, *, sided=True) -> geopandas.GeoDataFrame:
    """Rows from sweeping lines: each block side with the entries (one per segment) that run
    along it; both sides alike when the lines are centerlines (sided=False)."""
    entries = pd.Series(list(entries), index=segs.index)
    segs = segs[[e[0] is not None for e in entries]]
    hits = along(lines, segs, reach_m)
    if not sided:
        hits["side"] = "C"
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
            if sum(own.values()) < MIN_COVER:  # no curb line: the one on the centerline
                own = {e: own.get(e, 0) + got["C"].get(e, 0) for e in {**own, **got["C"]}}
            if sum(own.values()) >= MIN_COVER:
                ranked = sorted(own, key=lambda e: (-own[e], str(e)))
                keep = [e for e in ranked if own[e] >= MIN_COVER] or ranked[:1]
                paid = [e for e in ranked if e[0] != citykit.COURTESY]
                # A shorter ticketed stretch outweighs an unticketed one.
                ticketed = [e for e in paid if e in keep] or [
                    e for e in paid if own[e] >= MIN_COVER / 2
                ]
                sides.setdefault(b, {})[s] = ticketed or keep[:1]
    used = hits.loc[hits["block"].isin(sides), "seg"].nunique()
    print(f"  {used} of {len(segs)} sweeping lines matched to blocks")
    return rows(lines, sides)


def zone_entries(lines, zones, entry_of) -> dict:
    """{line: [entry]}: entry_of(its zones, the one covering most first), a zone counting when
    it holds at least half the line."""
    zones = zones.to_crs(UTM)
    zones["geometry"] = zones.geometry.make_valid()
    b, z = zones.sindex.query(lines.geometry.values, predicate="intersects")
    share = shapely.length(
        shapely.intersection(lines.geometry.values[b], zones.geometry.values[z])
    ) / shapely.length(lines.geometry.values[b])
    hit = pd.DataFrame({"b": lines.index.values[b], "z": z, "share": share})
    hit = hit[hit["share"] >= 0.5].sort_values("share", ascending=False, kind="stable")
    got = {
        block: [e for e in entry_of(zones.iloc[g["z"].tolist()]) if e[0] is not None]
        for block, g in hit.groupby("b", sort=True)
    }
    return {block: es for block, es in got.items() if es}


def zone_rows(lines, zones, entry_of) -> geopandas.GeoDataFrame:
    """Rows from zones: each block with its zone_entries on both sides."""
    got = zone_entries(lines, zones, entry_of)
    return rows(lines, {block: {"L": es, "R": es} for block, es in got.items()})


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
            rec["SIDE_EVEN"], rec["SIDE_ODD"] = compass(rec["geometry"])
        got = {parity[s]: es for s, es in got.items() if rec[f"IN_{s}"]}
        for i in range(max(map(len, got.values()), default=0)):
            row = dict(rec)
            for side, es in got.items():
                e = es[i] if i < len(es) else NOT_SWEPT
                row[f"DAY_{side}"], row[f"DESC_{side}"], row[f"TIME_{side}"] = e
            out.append(row)
    gdf = geopandas.GeoDataFrame(out, geometry="geometry", crs=UTM).to_crs("EPSG:4326")
    gdf["STREET_NAME"] = gdf["STREET_NAME"].map(citykit.street_label)
    return gdf.drop(columns=["IN_L", "IN_R"])


def compass(line, like=None) -> tuple[str, str]:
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

    return polys.to_crs(UTM).set_geometry(polys.to_crs(UTM).geometry.map(axis))


# -- Command line


def tiger_blocks(data_dir) -> geopandas.GeoDataFrame:
    """The TIGER/Line streets in the city's bbox (UTM), both sides in the city."""
    lat0, lon0, lat1, lon1 = MANIFESTS[data_dir.name]["bbox"]
    (path,) = data_dir.glob("tl_*_edges.zip")
    out = citykit.centerlines(path, "tiger", bbox=(lon0, lat0, lon1, lat1))
    return out.assign(IN_L=True, IN_R=True).to_crs(UTM).explode(ignore_index=True)


def main(places: dict, blocks) -> None:
    """Build data/<city>/StreetSweeping.geojson, the city named on the command line: `places`
    gives its function(blocks, read), `blocks(data_dir)` its blocks (UTM, with IN_L / IN_R);
    read("zones") is the frame of zones.geojson, read("map.pdf") the path of that file."""
    if len(sys.argv) != 2 or sys.argv[1] not in places:
        sys.exit(f"usage: {Path(sys.argv[0]).name} <{'|'.join(places)}>")
    city = sys.argv[1]
    data_dir = Path(REPO_ROOT) / "data" / city

    def read(name):
        path = data_dir / (name if "." in name else f"{name}.geojson")
        if path.suffix == ".pdf":
            return path
        g = geopandas.read_file(path)
        drawn = g.geometry.notna() & ~g.geometry.is_empty
        return g[drawn].reset_index(drop=True) if drawn.any() else g  # a table has no shapes

    lines = blocks(data_dir)
    out = places[city](lines, read)
    print(f"  {len(out)} rows on {len(lines)} blocks in {city}")
    citykit.write(out, data_dir / "StreetSweeping.geojson")
