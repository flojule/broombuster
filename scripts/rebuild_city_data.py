#!/usr/bin/env python3
"""Rebuild cities' .fgb from the raw source in their manifest `source:` block.

    python scripts/rebuild_city_data.py [city ...]   # default: every city
    python scripts/build_pmtiles.py                  # then rebuild the map tiles

source: local_path (raw input), url (downloaded to local_path), arcgis ({file:
layer URL | {url, where}}, saved as GeoJSON next to local_path), files (extra
inputs; URLs are downloaded next to local_path), build (script producing
local_path, with its arguments), notes (how to get inputs by hand).
"""

import subprocess
import sys
from pathlib import Path

import requests

from broombuster import data_loader, layer_sources
from broombuster.cities import CITIES
from broombuster.config import REPO_ROOT

_ROOT = Path(REPO_ROOT)


def _download(url: str, dest: Path) -> None:
    print(f"    GET {url}")
    resp = requests.get(url, timeout=300)
    resp.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(resp.content)


def input_files(city_key: str) -> list[Path]:
    """Local paths of the manifest's `source.files`: a URL lands next to `local_path`,
    named by its last path segment (query dropped)."""
    src = CITIES[city_key]["source"]
    here = (_ROOT / src["local_path"]).parent
    return [
        here / f.split("?")[0].rsplit("/", 1)[-1]
        if f.startswith(("http://", "https://"))
        else _ROOT / f
        for f in src.get("files", [])
    ]


def rebuild(city_key: str) -> None:
    city = CITIES[city_key]
    src = city["source"]
    local = _ROOT / src["local_path"]
    print(f"{city['name']}")
    local.parent.mkdir(parents=True, exist_ok=True)
    if src.get("url"):
        _download(src["url"], local)
    for name, layer in (src.get("arcgis") or {}).items():
        layer = layer if isinstance(layer, dict) else {"url": layer}
        print(f"    GET {layer['url']}")
        gdf, asof = layer_sources.arcgis(layer["url"], where=layer.get("where", "1=1"))
        if gdf.empty:
            sys.exit(f"{layer['url']}: no features")
        gdf.to_file(local.parent / name, driver="GeoJSON")
        print(f"    {name}: {len(gdf):,} features, edited {asof or 'unknown'}")
    for f, path in zip(src.get("files", []), input_files(city_key), strict=True):
        if f.startswith(("http://", "https://")):
            _download(f, path)
        elif not path.exists():
            sys.exit(f"missing {f}:\n{src.get('notes', '')}")
    if src.get("build"):
        subprocess.run([sys.executable, *src["build"].split()], cwd=_ROOT, check=True)
    if not local.exists():
        sys.exit(f"missing {src['local_path']}:\n{src.get('notes', '')}")
    gdf = data_loader.build_city_fgb(city_key)
    print(f"    {city['fgb_path']}: {len(gdf):,} rows")


if __name__ == "__main__":
    for key in sys.argv[1:] or CITIES:
        rebuild(key)
