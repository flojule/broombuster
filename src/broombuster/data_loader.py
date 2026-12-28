"""City FlatGeobufs: load at runtime, build from raw input (schema: data/README.md)."""

import os
from pathlib import Path

import geopandas
import pandas as pd
import yaml
from shapely.geometry import box as _shapely_box

from broombuster.cities import CITIES, REGIONS
from broombuster.config import REPO_ROOT as _ROOT
from broombuster.schemas import SCHEMA_COLS, SCHEMA_PROFILES


def load_city_data(city_key: str) -> geopandas.GeoDataFrame:
    """A city's normalized GeoDataFrame (EPSG:4326), tagged with `_city`."""
    gdf = geopandas.read_file(os.path.join(_ROOT, CITIES[city_key]["fgb_path"]))
    gdf["_city"] = city_key
    return gdf


def load_region_data(
    region_key: str, crs: str = "EPSG:4326", compact: bool = False
) -> geopandas.GeoDataFrame:
    """Every city of a region in one GeoDataFrame, reprojected once after the concat;
    compact: text columns become categoricals (values still read back as str)."""
    parts = [load_city_data(ck) for ck in REGIONS[region_key]["cities"]]
    src = parts[0].crs
    parts = [g if g.crs.equals(src) else g.to_crs(src) for g in parts]
    gdf = geopandas.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=src)
    if compact:
        _categorize(gdf)
    return gdf if gdf.crs.equals(crs) else gdf.to_crs(crs)


def _categorize(gdf: geopandas.GeoDataFrame) -> None:
    """Turn every text column into a categorical, in place."""
    for c in gdf.columns:
        if c != gdf.geometry.name and pd.api.types.infer_dtype(gdf[c], skipna=True) == "string":
            gdf[c] = gdf[c].astype("category")


def apply_corrections(gdf: geopandas.GeoDataFrame, path: str) -> geopandas.GeoDataFrame:
    """Edit raw rows per a corrections file: each entry's `set` on the rows equal to its `match`."""
    with open(os.path.join(_ROOT, path), encoding="utf-8") as fh:
        entries = yaml.safe_load(fh) or []
    gdf = gdf.copy()
    for e in entries:
        hit = pd.Series(True, index=gdf.index)
        for col, val in e["match"].items():
            hit &= gdf[col].astype(str).str.strip() == str(val)
        if not hit.any():
            raise ValueError(f"{path}: no raw row matches {e['match']}; the source changed")
        for col, val in e["set"].items():
            gdf.loc[hit, col] = str(val)
    return gdf


def write_fgb(gdf, path: Path) -> None:
    """Write beside the target, then rename, so a failed write keeps the old file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.fgb")
    try:
        gdf.to_file(tmp, driver="FlatGeobuf")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def build_city_fgb(city_key: str) -> geopandas.GeoDataFrame:
    """Normalize a city's raw input (`source.local_path`) and write its FGB.

    The existing FGB is replaced only after the new one is written.
    """
    city = CITIES[city_key]
    src = os.path.join(_ROOT, city["source"]["local_path"])
    if not os.path.exists(src):
        raise FileNotFoundError(f"{city['name']}: raw input {src} is missing")
    gdf = geopandas.read_file(src)

    # Optional geographic clip; bbox coords are always degrees.
    if "bbox" in city:
        lat_min, lon_min, lat_max, lon_max = city["bbox"]
        clip = _shapely_box(lon_min, lat_min, lon_max, lat_max)
        gdf_4326 = gdf.to_crs("EPSG:4326") if gdf.crs and not gdf.crs.equals("EPSG:4326") else gdf
        gdf = gdf[gdf_4326.geometry.intersects(clip)].copy()

    if city.get("corrections"):
        gdf = apply_corrections(gdf, city["corrections"])

    fn = SCHEMA_PROFILES.get(city["schema"])
    if fn is None:
        raise ValueError(f"Unknown schema {city['schema']!r}; known: {sorted(SCHEMA_PROFILES)}")
    gdf = fn(gdf)
    if gdf.empty:
        raise ValueError(f"{city['name']}: normalized data is empty; keeping existing files")

    fgb_path = os.path.join(_ROOT, city["fgb_path"])
    out = gdf[[c for c in SCHEMA_COLS if c in gdf.columns] + ["geometry"]]
    if out.crs and not out.crs.equals("EPSG:4326"):
        out = out.to_crs("EPSG:4326")
    write_fgb(out, Path(fgb_path))
    return out
