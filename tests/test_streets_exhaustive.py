"""Each city's most common streets, from the committed FlatGeobuf: the name is indexed, and a car
mid-block resolves to that street with its schedule."""

import pytest
from pyproj import Transformer

from broombuster import analysis, data_loader, normalize, resolve
from broombuster.cities import CITIES


def _name_index(gdf) -> dict:
    """{STREET_KEY: [row labels]}."""
    return {k: list(ix) for k, ix in gdf.groupby("STREET_KEY").groups.items() if k}


def _load_city(city_key):
    try:
        gdf = data_loader.load_city_data(city_key)
    except FileNotFoundError:
        pytest.skip(f"Data for {city_key} not available; build the FGBs")
    return gdf


@pytest.mark.parametrize("city_key", list(CITIES.keys()))
def test_common_streets_index_and_schedule(city_key):
    gdf = _load_city(city_key)
    # choose up to 8 most frequent street names to exercise
    names = []
    if "STREET_NAME" in gdf.columns:
        vc = gdf["STREET_NAME"].dropna().astype(str).value_counts()
        # filter out empty/whitespace names
        names = [n for n in vc.index.tolist() if isinstance(n, str) and n.strip()][:8]
    if not names:
        pytest.skip(f"No STREET_NAME values for {city_key}")

    gdf3857 = gdf.to_crs("EPSG:3857")
    to_4326 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    name_idx = _name_index(gdf)

    for name in names:
        norm = normalize.street_name(name)
        assert norm in name_idx, f"Name index missing {norm} ({name}) in {city_key}"
        inds = name_idx[norm]
        assert inds, f"No indices for {name} in {city_key}"

        # A car parked mid-block on the street (inside the zone, for polygons).
        geom = gdf3857.loc[inds[0]].geometry
        assert geom is not None and not geom.is_empty
        if geom.geom_type in ("Polygon", "MultiPolygon"):
            pt = geom.representative_point()
        else:
            pt = geom.interpolate(0.5, normalized=True)
        lon, lat = to_4326.transform(pt.x, pt.y)
        r = resolve.resolve_car_segment(gdf3857, lat, lon)

        if r.is_polygon:
            assert r.segment.geometry.contains(pt), f"{name} in {city_key}: zone not containing"
            continue
        assert r.distance_m < 1.0, f"{name} in {city_key}: resolved {r.distance_m:.1f} m away"
        same_line = r.segment.geometry.equals(geom)  # one line drawn under two names (freeways)
        assert r.segment["STREET_KEY"] == norm or same_line, f"{name} in {city_key}: {r.label}"
        even, odd = analysis.schedules_for_all_matching_rows(gdf3857, r)
        texts = [
            r.segment.get(c)
            for c in ("DAY_EVEN", "DAY_ODD", "DESC_EVEN", "DESC_ODD", "TIME_EVEN", "TIME_ODD")
        ]
        has_schedule = even or odd or any(isinstance(x, str) and x.strip() for x in texts)
        assert has_schedule, f"Resolved segment for {name} in {city_key} missing schedule info"
