"""Which street, and which side of it, a point is on: the nearest segment (or the zone
holding it), the side from geometry and the segment's address-range parity (never from a
geocoded house number)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyproj
import shapely
from shapely.geometry import Point

from broombuster import analysis, normalize
from broombuster.cities import CITIES, city_for_point, region_bbox

_TRANSFORMER_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
to_3857 = _TRANSFORMER_4326_TO_3857.transform  # (lon, lat) -> EPSG:3857 (x, y); arrays too

# Max car-to-centerline distance for the car and home flows: past it, a car is likelier on a
# street without data than on the nearest one (every validation point lies within 16 m).
CAR_MAX_DISTANCE_M = 20.0
CITY_MAX_DISTANCE_M = 60.0  # a home stands farther from its street than a car
# Past CAR_MAX_DISTANCE_M, how far the car's page still names the nearest street.
NEARBY_STREET_M = 60.0

# A border street drawn by two cities: how much farther (EPSG:3857 m) the other city's swept
# line may be than an unswept nearest line and still win (Woolsey St, Oakland | Berkeley).
BORDER_EXTRA_M = analysis.BORDER_M

MERCATOR_MAX_LAT = 85.05112878  # EPSG:3857 covers latitudes up to this


def mercator_scale(lat: float) -> float:
    """EPSG:3857 units per ground meter at a latitude."""
    if not abs(lat) <= MERCATOR_MAX_LAT:
        raise ValueError(f"latitude {lat} is outside EPSG:3857")
    return 1.0 / math.cos(math.radians(lat))


class NoSegmentNearby(Exception):
    """Raised when no street segment is within max_distance_m of the car."""


@dataclass(frozen=True)
class ResolvedCar:
    segment: Any  # The authoritative GDF row (pandas Series)
    street_name: str  # Canonical upper-case name from the segment
    street_display: str  # Short display form (STREET_DISPLAY or derived)
    side: str | None  # "even" | "odd" | None (None when unknown)
    distance_m: float  # Point-to-line distance in meters
    projected_point: tuple[float, float]  # Nearest point on centerline (EPSG:3857)
    is_polygon: bool  # True when the segment is a polygon (zone-based data)

    @property
    def label(self) -> str:
        """Display name, falling back to the canonical name."""
        return self.street_display or self.street_name


def resolve_car_segment(gdf_3857, lat: float, lon: float, *, max_distance_m: float = 40.0):
    """The zone holding the point, else the nearest line within max_distance_m (raises
    NoSegmentNearby past it). side is None for a zone or when both ranges are ambiguous."""
    car_x, car_y = to_3857(lon, lat)
    car_pt = Point(car_x, car_y)
    k = mercator_scale(lat)
    # Wider than max_distance_m: a zone holding the point may have a far bbox center.
    cand = np.asarray(gdf_3857.sindex.query(car_pt.buffer(max(max_distance_m * 3.0, 100.0) * k)))
    # Vectorized over the candidates in sindex order, so ties resolve as a row scan would.
    geoms = np.asarray(gdf_3857.geometry.values[cand], dtype=object)
    valid = ~(shapely.is_missing(geoms) | shapely.is_empty(geoms))
    type_ids = shapely.get_type_id(geoms)
    is_poly = valid & ((type_ids == 3) | (type_ids == 6))  # Polygon | MultiPolygon

    inside = np.flatnonzero(is_poly)
    inside = inside[shapely.contains(geoms[inside], car_pt)]
    if len(inside):
        return _resolved(gdf_3857.iloc[int(cand[inside[0]])], None, 0.0, (car_x, car_y), True)

    lines = np.flatnonzero(valid & ~is_poly)
    dists = shapely.distance(car_pt, geoms[lines])
    j = int(np.argmin(dists)) if len(lines) else None
    if j is None or dists[j] > max_distance_m * k:
        raise NoSegmentNearby(
            f"No street segment within {max_distance_m:.0f} m of ({lat:.5f}, {lon:.5f})"
        )
    j = _swept_border_twin(gdf_3857, cand[lines], dists, j, car_pt, max_distance_m * k, k)
    row = gdf_3857.iloc[int(cand[lines[j]])]
    proj = row.geometry.interpolate(row.geometry.project(car_pt))
    side = _one_side_line(row) or _determine_side(row, car_pt, proj)
    return _resolved(row, side, float(dists[j]) / k, (float(proj.x), float(proj.y)), False)


def _resolved(row, side, distance_m, point, is_polygon) -> ResolvedCar:
    return ResolvedCar(
        segment=row,
        street_name=normalize.clean_text(row.get("STREET_NAME")),
        street_display=normalize.clean_text(row.get("STREET_DISPLAY") or row.get("STREET_NAME")),
        side=side,
        distance_m=distance_m,
        projected_point=point,
        is_polygon=is_polygon,
    )


def nearest_segment(
    gdf_3857, lat: float, lon: float, max_distance_m: float = CAR_MAX_DISTANCE_M
) -> ResolvedCar | None:
    """Nearest segment of any city within max_distance_m, or None.

    No city filter: bboxes overlap and city centers mislead near borders.
    """
    try:
        return resolve_car_segment(gdf_3857, lat, lon, max_distance_m=max_distance_m)
    except NoSegmentNearby:
        return None


def in_region(region_key: str, lat: float, lon: float) -> bool:
    """Whether a point lies in the region's bbox (cities.region_bbox)."""
    lat0, lon0, lat1, lon1 = region_bbox(region_key)
    return lat0 <= lat <= lat1 and lon0 <= lon <= lon1


def locate(gdf_3857, lat: float, lon: float, region_key: str):
    """(ResolvedCar | None, city_key) for a point in a region; None outside its bbox.

    The city is the nearest segment's, also of one too far for a car; with none within
    CITY_MAX_DISTANCE_M, cities.city_for_point guesses from the manifest.
    """
    inside = gdf_3857 is not None and in_region(region_key, lat, lon)
    resolved = nearest_segment(gdf_3857, lat, lon) if inside else None
    near = resolved
    if inside and near is None:
        near = nearest_segment(gdf_3857, lat, lon, CITY_MAX_DISTANCE_M)
    city = near.segment.get("_city") if near is not None else None
    return resolved, (city if city in CITIES else city_for_point(lat, lon, region_key))


def _unswept(row) -> bool:
    return all(analysis.is_no_sweep_code(row.get(f"DAY_{s}")) for s in ("EVEN", "ODD"))


def _swept_border_twin(gdf_3857, idx, dists, j: int, car_pt, limit: float, scale: float) -> int:
    """Position in idx of the line for the car: the nearest (j), unless it is unswept and another
    city draws the same street alongside, with a schedule, within BORDER_EXTRA_M farther and
    within limit (EPSG:3857 units; scale: units per ground meter)."""
    best = gdf_3857.iloc[int(idx[j])]
    if "_city" not in gdf_3857 or not _unswept(best):
        return j
    for k in np.argsort(dists, kind="stable"):
        if dists[k] > min(dists[j] + BORDER_EXTRA_M * scale, limit):
            break
        row = gdf_3857.iloc[int(idx[k])]
        if (
            row.get("_city") != best.get("_city")
            and analysis.street_key(row) == analysis.street_key(best)
            and not _unswept(row)
            and 0 < row.geometry.project(car_pt) < row.geometry.length  # alongside, not end to end
        ):
            return int(k)
    return j


def _one_side_line(row) -> str | None:
    """The side a curb line stands for: Oakland draws major streets as one line per curb, the
    other side coded MS ("major street uses 2 lines"). A car nearest that line is on its side."""
    codes = {s: str(row.get(f"DAY_{s.upper()}") or "").strip().upper() for s in ("even", "odd")}
    if codes["even"] == "MS" and codes["odd"] not in ("", "MS"):
        return "odd"
    if codes["odd"] == "MS" and codes["even"] not in ("", "MS"):
        return "even"
    return None


def _determine_side(row, car_pt, proj_pt) -> str | None:
    """'even' | 'odd' | None: the side of the centerline the car is on (cross product at the
    nearest line segment; on the line counts as right) mapped by the address parity."""
    ab = _nearest_vertex_pair(row.geometry, proj_pt)
    if ab is None:
        return None
    ax, ay, bx, by = ab
    left = (bx - ax) * (car_pt.y - ay) - (by - ay) * (car_pt.x - ax) > 0
    return _side_parity(row, left)


_OTHER = {"even": "odd", "odd": "even"}


def _side_parity(row, left: bool) -> str | None:
    """A side's parity: its own range's, else the complement of the other side's."""
    own, other = ("L", "R") if left else ("R", "L")
    p = _parity(row.get(f"{own}_F_ADD"), row.get(f"{own}_T_ADD"))
    return p or _OTHER.get(_parity(row.get(f"{other}_F_ADD"), row.get(f"{other}_T_ADD")))


_COMPASS = ("East", "Southeast", "South", "Southwest", "West", "Northwest", "North", "Northeast")


def side_labels(resolved: ResolvedCar | None) -> tuple[str, str]:
    """(even, odd) side names as the street card gives them (js/signs.js sideNames): the
    row's SIDE_EVEN / SIDE_ODD, else the compass point each side lies at, else Even / Odd."""
    labels = analysis.side_labels(resolved.segment if resolved else None)
    if resolved is None or resolved.is_polygon or labels != analysis.DEFAULT_SIDE_LABELS:
        return labels
    left = even_on_left(resolved.segment)
    at = Point(*resolved.projected_point)
    ab = _nearest_vertex_pair(resolved.segment.geometry, at)
    if left is None or ab is None:
        return labels
    ax, ay, bx, by = ab
    ex, ey = (ay - by, bx - ax) if left else (by - ay, ax - bx)  # the even side's normal (y north)
    i = round(math.atan2(-ey, ex) / (math.pi / 4)) % 8  # screen angle, y down (as the card)
    return _COMPASS[i], _COMPASS[(i + 4) % 8]


def nearby_street(gdf_3857, lat: float, lon: float) -> tuple[str, float] | None:
    """(name, meters) of the nearest street within NEARBY_STREET_M (past CAR_MAX_DISTANCE_M)."""
    try:
        r = resolve_car_segment(gdf_3857, lat, lon, max_distance_m=NEARBY_STREET_M)
    except NoSegmentNearby:
        return None
    return (r.label, r.distance_m) if r.label and not r.is_polygon else None


def even_on_left(row) -> bool | None:
    """Whether the row's even side lies left of its digitized direction; None if unknown."""
    p = _side_parity(row, True)
    return None if p is None else p == "even"


def _nearest_vertex_pair(geom, pt):
    """(ax, ay, bx, by) of the line segment of geom nearest pt (a MultiLineString: of its
    nearest part); None for other or degenerate geometries."""
    if geom.geom_type not in ("LineString", "MultiLineString"):
        return None
    part = min(getattr(geom, "geoms", [geom]), key=pt.distance)
    c = np.asarray(part.coords, dtype=float)[:, :2]
    a, d = c[:-1], c[1:] - c[:-1]
    len2 = (d * d).sum(axis=1)
    if not (len2 > 0).any():
        return None
    t = np.clip(
        ((pt.x - a[:, 0]) * d[:, 0] + (pt.y - a[:, 1]) * d[:, 1]) / np.where(len2 > 0, len2, 1),
        0,
        1,
    )
    dist = np.where(len2 > 0, ((a + t[:, None] * d - (pt.x, pt.y)) ** 2).sum(axis=1), np.inf)
    i = int(np.argmin(dist))
    return (*a[i], *c[i + 1])


def _parity(addr_from, addr_to) -> str | None:
    """'even' or 'odd' when both ends of a range share it, else None."""
    a, b = _safe_int(addr_from), _safe_int(addr_to)
    if a is None or b is None or a % 2 != b % 2:
        return None
    return "odd" if a % 2 else "even"


def _safe_int(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None
