"""The source normalizers (schemas.py) on synthetic rows, and the committed city data."""

import datetime
import functools
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas
import pandas as pd
import pytest
import shapely.geometry

from broombuster import analysis, data_loader, schemas
from broombuster.cities import CITIES, REGIONS


def _dates(code: str) -> list[datetime.date]:
    assert code.startswith("DATES:"), code
    return [datetime.date.fromisoformat(d) for d in code[6:].split(",")]


# Helpers

_REQUIRED_COLUMNS = {
    "STREET_NAME",
    "DAY_EVEN",
    "DAY_ODD",
    "DESC_EVEN",
    "DESC_ODD",
    "TIME_EVEN",
    "TIME_ODD",
    "L_F_ADD",
    "L_T_ADD",
    "R_F_ADD",
    "R_T_ADD",
}

_LINE = shapely.geometry.LineString([(0, 0), (1, 0)])
_POLY = shapely.geometry.Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])


def _assert_schema(gdf: geopandas.GeoDataFrame, label: str) -> None:
    missing = _REQUIRED_COLUMNS - set(gdf.columns)
    assert not missing, f"{label}: missing columns {missing}"
    assert len(gdf) > 0, f"{label}: GeoDataFrame is empty"


# Integration - load real data files (no network calls required)


# The sweep-code grammar (data/README.md) that frontend/js/urgency.js evaluates.
_DATE = r"\d{4}-\d{2}-\d{2}"
_CODE_RE = re.compile(rf"(?:TH|SU|M|T|W|F|S)+(?:E|[1-5]+)?|E|DATES:{_DATE}(?:,{_DATE})*")


def _assert_codes_parse(gdf, city):
    """Every real DAY_* code is a sweep rule, a no-sweep marker or an undated marker."""
    codes = set(gdf["DAY_EVEN"].dropna()) | set(gdf["DAY_ODD"].dropna())
    bad = sorted(
        c
        for c in codes
        if not analysis.is_no_sweep_code(c)
        and c not in analysis.UNDATED_CODES
        and c != "NT"  # urgency.js COURTESY: swept, nobody ticketed
        and not _CODE_RE.fullmatch(c.strip().upper())
    )
    assert not bad, f"{city}: unparseable day codes {bad[:10]}"


# Each city file is read once; the tests below only read the frames.
_city = functools.cache(data_loader.load_city_data)


@pytest.mark.parametrize("city", sorted(CITIES))
def test_committed_city_keeps_the_schema_and_grammar(city):
    gdf = _city(city)
    _assert_schema(gdf, city)
    _assert_codes_parse(gdf, city)


def test_chicago_zones_are_named_and_swept_alike_on_both_sides():
    gdf = _city("chicago_all")
    assert gdf["STREET_NAME"].str.startswith("WARD ").all()
    assert gdf["STREET_DISPLAY"].str.startswith("Ward ").all()
    swept = gdf[gdf["DAY_EVEN"].notna()]
    assert (swept["DAY_EVEN"] == swept["DAY_ODD"]).all()
    assert all(_dates(str(c)) for c in swept["DAY_EVEN"].unique())


@pytest.mark.freshness
def test_chicago_dates_cover_this_season():
    """From April 1 the data must have this year's dates (the city republishes each
    spring: see data/manifests/chicago_all.yaml)."""
    today = datetime.datetime.now(ZoneInfo("America/Chicago")).date()
    if today < datetime.date(today.year, 4, 1):
        pytest.skip("the season starts in April")
    codes = _city("chicago_all")["DAY_EVEN"].dropna().unique()
    years = {d.year for code in codes for d in _dates(str(code))}
    assert today.year in years, f"Chicago sweep dates end in {max(years)}: rebuild the data"


def test_region_frames_tag_each_city(
    bay_area_gdf, socal_gdf, central_ca_gdf, portland_gdf, bellingham_gdf, chicago_gdf
):
    for gdf, region in (
        (bay_area_gdf, "bay_area"),
        (socal_gdf, "socal"),
        (central_ca_gdf, "central_ca"),
        (portland_gdf, "portland"),
        (bellingham_gdf, "bellingham"),
        (chicago_gdf, "chicago"),
    ):
        _assert_schema(gdf, region)
        assert gdf.crs.to_epsg() == 4326
        assert set(gdf["_city"]) == set(REGIONS[region]["cities"])


# Unit - SF normalizer with a synthetic GeoDataFrame


def _make_sf_gdf(rows: list[dict]) -> geopandas.GeoDataFrame:
    """Build a minimal DataSF-shaped GeoDataFrame from a list of row dicts."""
    df = pd.DataFrame(rows)
    df["geometry"] = _LINE
    return geopandas.GeoDataFrame(df, crs="EPSG:4326")


class TestNormalizeSF:
    def test_even_side_only_sets_day_even(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "MARKET ST",
                    "blockside": "EVEN",
                    "week_day": "1",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 1,
                    "week_2_of_month": 0,
                    "week_3_of_month": 1,
                    "week_4_of_month": 0,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["DAY_EVEN"].iloc[0] == "M13"
        assert pd.isna(out["DAY_ODD"].iloc[0])

    def test_odd_side_only_sets_day_odd(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "MARKET ST",
                    "blockside": "ODD",
                    "week_day": "5",
                    "from_hour": 9,
                    "to_hour": 11,
                    "week_1_of_month": 0,
                    "week_2_of_month": 1,
                    "week_3_of_month": 0,
                    "week_4_of_month": 1,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["DAY_ODD"].iloc[0] == "F24"
        assert pd.isna(out["DAY_EVEN"].iloc[0])

    def test_both_side_sets_both_columns(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "VALENCIA ST",
                    "blockside": "BOTH",
                    "week_day": "3",
                    "from_hour": 7,
                    "to_hour": 9,
                    "week_1_of_month": 1,
                    "week_2_of_month": 1,
                    "week_3_of_month": 1,
                    "week_4_of_month": 1,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["DAY_EVEN"].iloc[0] == "WE"
        assert out["DAY_ODD"].iloc[0] == "WE"

    def test_every_week_flags_produce_E_suffix(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "HAYES ST",
                    "blockside": "EVEN",
                    "week_day": "4",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 1,
                    "week_2_of_month": 1,
                    "week_3_of_month": 1,
                    "week_4_of_month": 1,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["DAY_EVEN"].iloc[0] == "THE"

    def test_no_flags_produces_E_suffix(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "PINE ST",
                    "blockside": "EVEN",
                    "week_day": "2",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 0,
                    "week_2_of_month": 0,
                    "week_3_of_month": 0,
                    "week_4_of_month": 0,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["DAY_EVEN"].iloc[0] == "TE"

    def test_time_string_format(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "OAK ST",
                    "blockside": "EVEN",
                    "week_day": "1",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 1,
                    "week_2_of_month": 0,
                    "week_3_of_month": 0,
                    "week_4_of_month": 0,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["TIME_EVEN"].iloc[0] == "8AM–10AM"

    def test_street_name_uppercased(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "market st",
                    "blockside": "EVEN",
                    "week_day": "1",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 1,
                    "week_2_of_month": 0,
                    "week_3_of_month": 0,
                    "week_4_of_month": 0,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert out["STREET_NAME"].iloc[0] == "MARKET ST"

    def test_unknown_day_produces_null_code(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "UNKNOWN ST",
                    "blockside": "EVEN",
                    "week_day": "99",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 1,
                    "week_2_of_month": 0,
                    "week_3_of_month": 0,
                    "week_4_of_month": 0,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        assert pd.isna(out["DAY_EVEN"].iloc[0])

    @staticmethod
    def _lr_row(lr, blockside, week_day="1"):
        return {
            "corridor": "MARKET ST",
            "cnn": "100",
            "cnnrightleft": lr,
            "blockside": blockside,
            "week_day": week_day,
            "from_hour": 8,
            "to_hour": 10,
            "week_1_of_month": 1,
            "week_2_of_month": 0,
            "week_3_of_month": 1,
            "week_4_of_month": 0,
            "week_5_of_month": 1,
        }

    def test_left_right_rows_fill_side_buckets_with_compass_labels(self):
        gdf = _make_sf_gdf([self._lr_row("L", "North"), self._lr_row("R", "South", "2")])
        out = schemas._normalize_sf(gdf)
        left, right = out.iloc[0], out.iloc[1]
        assert left["DAY_EVEN"] == "M135" and pd.isna(left["DAY_ODD"])
        assert right["DAY_ODD"] == "T135" and pd.isna(right["DAY_EVEN"])
        # Synthetic parity maps the geometric side (left/right) to the buckets.
        assert (left["L_F_ADD"], left["R_F_ADD"]) == (0, 1)
        assert list(out["SIDE_EVEN"]) == ["North", "North"]
        assert list(out["SIDE_ODD"]) == ["South", "South"]

    def test_missing_blockside_uses_opposite_then_geometry(self):
        # Only the right side is labeled -> left is its opposite.
        out = schemas._normalize_sf(
            _make_sf_gdf([self._lr_row("L", None), self._lr_row("R", "SouthWest", "2")])
        )
        assert out["SIDE_EVEN"].iloc[0] == "Northeast"
        # No labels at all -> from geometry: an eastward line has north on its left.
        out = schemas._normalize_sf(_make_sf_gdf([self._lr_row("L", None)]))
        assert (out["SIDE_EVEN"].iloc[0], out["SIDE_ODD"].iloc[0]) == ("North", "South")

    def test_schema_contract(self):
        gdf = _make_sf_gdf(
            [
                {
                    "corridor": "TEST ST",
                    "blockside": "BOTH",
                    "week_day": "1",
                    "from_hour": 8,
                    "to_hour": 10,
                    "week_1_of_month": 1,
                    "week_2_of_month": 0,
                    "week_3_of_month": 0,
                    "week_4_of_month": 0,
                    "week_5_of_month": 0,
                }
            ]
        )
        out = schemas._normalize_sf(gdf)
        _assert_schema(out, "_normalize_sf")


# Unit - Chicago normalizer with a synthetic GeoDataFrame


def _make_chicago_gdf(rows: list[dict]) -> geopandas.GeoDataFrame:
    df = pd.DataFrame(rows)
    df["geometry"] = _POLY
    return geopandas.GeoDataFrame(df, crs="EPSG:4326")


class TestNormalizeChicago:
    def test_street_name_ward_section_format(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17,18", "may": "15,16"}])
        out = schemas._normalize_chicago(gdf)
        assert out["STREET_NAME"].iloc[0] == "WARD 05, SECTION 03"
        assert out["STREET_DISPLAY"].iloc[0] == "Ward 05, Section 03"

    def test_street_name_zero_padded(self):
        gdf = _make_chicago_gdf([{"ward": 1, "section": 1, "april": "1"}])
        out = schemas._normalize_chicago(gdf)
        assert out["STREET_DISPLAY"].iloc[0] == "Ward 01, Section 01"

    def test_day_code_starts_with_DATES(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17,18", "may": "15,16"}])
        out = schemas._normalize_chicago(gdf)
        code = out["DAY_EVEN"].iloc[0]
        assert isinstance(code, str) and code.startswith("DATES:")

    def test_day_code_contains_valid_iso_dates(self):
        # Year is inferred from the data, so assert the month/day are present
        # regardless of which calendar year inference selects.
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17", "may": "15"}])
        out = schemas._normalize_chicago(gdf)
        code = out["DAY_EVEN"].iloc[0]
        assert "-04-17" in code
        assert "-05-15" in code

    def test_day_code_parseable_by_analysis(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17,18", "may": "15,16"}])
        out = schemas._normalize_chicago(gdf)
        code = out["DAY_EVEN"].iloc[0]
        result = _dates(code)
        # Year-agnostic: every requested month/day is expanded, and inference
        # lands them all on weekdays (Mon-Fri), never weekends.
        md = {(d.month, d.day) for d in result}
        assert {(4, 17), (4, 18), (5, 15), (5, 16)} <= md
        assert all(d.weekday() < 5 for d in result)

    def test_even_odd_identical(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17,18"}])
        out = schemas._normalize_chicago(gdf)
        assert out["DAY_EVEN"].iloc[0] == out["DAY_ODD"].iloc[0]

    def test_empty_schedule_produces_null_code(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3}])
        out = schemas._normalize_chicago(gdf)
        assert pd.isna(out["DAY_EVEN"].iloc[0])

    def test_invalid_day_number_skipped(self):
        gdf = _make_chicago_gdf([{"ward": 1, "section": 1, "april": "99,17"}])
        out = schemas._normalize_chicago(gdf)
        code = out["DAY_EVEN"].iloc[0]
        # day 99 is invalid so it should be absent; day 17 should be present
        assert "-04-17" in code
        assert "-04-99" not in code

    def test_desc_contains_month_abbreviation(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17,18", "may": "15,16"}])
        out = schemas._normalize_chicago(gdf)
        desc = out["DESC_EVEN"].iloc[0]
        assert desc and ("Apr" in desc or "May" in desc)

    def test_schema_contract(self):
        gdf = _make_chicago_gdf([{"ward": 5, "section": 3, "april": "17,18"}])
        out = schemas._normalize_chicago(gdf)
        _assert_schema(out, "_normalize_chicago")


def _weekday_pairs_for(year: int) -> list:
    """(month, day) pairs that all fall on weekdays in `year` (Apr-Jun sample)."""
    import calendar

    pairs = []
    for m in (4, 5, 6):
        for d in range(1, calendar.monthrange(year, m)[1] + 1):
            if datetime.date(year, m, d).weekday() < 5:
                pairs.append((m, d))
    return pairs


class TestInferChicagoYear:
    def test_picks_year_with_weekday_alignment(self):
        # Days that are all weekdays in 2025 (Wed-start) should resolve to 2025
        # even when the reference year is 2026 (2025 is in the +-1 window).
        pairs = _weekday_pairs_for(2025)
        assert schemas._infer_chicago_year(pairs, 2026) == 2025

    def test_prefers_ref_year_on_tie(self):
        # A single mid-week date is a weekday in several adjacent years; ties
        # resolve to the reference year.
        pairs = [(6, 15)]  # Jun 15: weekday in 2026 (Mon) — also other years
        assert schemas._infer_chicago_year(pairs, 2026) == 2026

    def test_empty_pairs_returns_ref_year(self):
        assert schemas._infer_chicago_year([], 2026) == 2026

    def test_raises_when_no_recent_year_fits(self):
        # Every day of a month always includes ~2/7 weekend days in any year,
        # so no candidate year clears the threshold -> fail fast, not silent.
        import pytest

        pairs = [(4, d) for d in range(1, 31)]  # all of April
        with pytest.raises(ValueError, match="stale"):
            schemas._infer_chicago_year(pairs, 2026)


# Unit - Oakland normalizer with a synthetic GeoDataFrame


class TestNormalizeOakland:
    def _make_gdf(self, rows):
        df = pd.DataFrame(rows)
        df["geometry"] = _LINE
        return geopandas.GeoDataFrame(df, crs="EPSG:4326")

    def test_street_name_combines_name_and_type(self):
        gdf = self._make_gdf(
            [
                {
                    "NAME": "TELEGRAPH",
                    "TYPE": "AVE",
                    "DAY_EVEN": "ME",
                    "DAY_ODD": "ME",
                    "L_F_ADD": 1000,
                    "L_T_ADD": 1100,
                    "R_F_ADD": 1001,
                    "R_T_ADD": 1099,
                }
            ]
        )
        out = schemas._normalize_oakland(gdf)
        assert out["STREET_NAME"].iloc[0] == "TELEGRAPH AVE"

    def test_schema_contract(self):
        gdf = self._make_gdf(
            [
                {
                    "NAME": "BROADWAY",
                    "TYPE": "ST",
                    "DAY_EVEN": "WE",
                    "DAY_ODD": "WE",
                    "L_F_ADD": 1,
                    "L_T_ADD": 99,
                    "R_F_ADD": 2,
                    "R_T_ADD": 98,
                }
            ]
        )
        out = schemas._normalize_oakland(gdf)
        _assert_schema(out, "_normalize_oakland")


# Unit - prebuilt normalizer (Berkeley / Alameda)


class TestNormalizePrebuilt:
    def _make_gdf(self, rows):
        df = pd.DataFrame(rows)
        df["geometry"] = _LINE
        return geopandas.GeoDataFrame(df, crs="EPSG:4326")

    def test_passthrough_with_all_columns_present(self):
        gdf = self._make_gdf(
            [
                {
                    "STREET_NAME": "SHATTUCK AVE",
                    "DAY_EVEN": "ME",
                    "DAY_ODD": "TE",
                    "DESC_EVEN": "Every Mon, 8AM–10AM",
                    "DESC_ODD": "Every Tue, 8AM–10AM",
                    "TIME_EVEN": "8AM–10AM",
                    "TIME_ODD": "8AM–10AM",
                    "L_F_ADD": 1000,
                    "L_T_ADD": 1100,
                    "R_F_ADD": 1001,
                    "R_T_ADD": 1099,
                }
            ]
        )
        out = schemas._normalize_prebuilt(gdf)
        assert out["STREET_NAME"].iloc[0] == "SHATTUCK AVE"
        assert out["DAY_EVEN"].iloc[0] == "ME"

    def test_missing_columns_filled_with_none(self):
        gdf = self._make_gdf([{"STREET_NAME": "PARK ST"}])
        out = schemas._normalize_prebuilt(gdf)
        for col in ("DAY_EVEN", "DAY_ODD", "DESC_EVEN", "DESC_ODD", "TIME_EVEN", "TIME_ODD"):
            assert col in out.columns
            assert pd.isna(out[col].iloc[0])

    def test_schema_contract(self):
        gdf = self._make_gdf(
            [
                {
                    "STREET_NAME": "PARK ST",
                    "DAY_EVEN": "FE",
                    "DAY_ODD": "FE",
                    "DESC_EVEN": "Fri",
                    "DESC_ODD": "Fri",
                    "TIME_EVEN": "8AM–10AM",
                    "TIME_ODD": "8AM–10AM",
                    "L_F_ADD": 1,
                    "L_T_ADD": 99,
                    "R_F_ADD": 2,
                    "R_T_ADD": 98,
                }
            ]
        )
        _assert_schema(schemas._normalize_prebuilt(gdf), "_normalize_prebuilt")


# build_city_fgb replaces the FGB only after a successful rebuild


class TestBuildCityFgb:
    def _setup(self, tmp_path, monkeypatch):
        city = {
            "name": "Testville",
            "fgb_path": "out/test.fgb",
            "schema": "prebuilt",
            "source": {"local_path": "raw/src.geojson"},
        }
        monkeypatch.setitem(data_loader.CITIES, "testville", city)
        monkeypatch.setattr(data_loader, "_ROOT", str(tmp_path))
        raw = tmp_path / "raw" / "src.geojson"
        raw.parent.mkdir()
        gdf = geopandas.GeoDataFrame(
            {
                "STREET_NAME": ["a st"],
                "DAY_EVEN": ["ME"],
                "DAY_ODD": ["TE"],
                "DESC_EVEN": ["Every Mon"],
                "DESC_ODD": ["Every Tue"],
                "TIME_EVEN": ["8AM-10AM"],
                "TIME_ODD": ["8AM-10AM"],
            },
            geometry=[_LINE],
            crs="EPSG:4326",
        )
        gdf.to_file(raw, driver="GeoJSON")
        return raw, gdf

    def test_build_then_load(self, tmp_path, monkeypatch):
        self._setup(tmp_path, monkeypatch)
        data_loader.build_city_fgb("testville")
        out = data_loader.load_city_data("testville")
        assert list(out["STREET_NAME"]) == ["A ST"]  # upper-cased by the normalizer
        assert list(out["STREET_DISPLAY"]) == ["A St"]
        assert list(out["_city"]) == ["testville"]

    def test_failed_build_keeps_old_fgb(self, tmp_path, monkeypatch):
        raw, gdf = self._setup(tmp_path, monkeypatch)
        data_loader.build_city_fgb("testville")
        fgb = tmp_path / "out" / "test.fgb"
        before = fgb.read_bytes()
        gdf.iloc[0:0].to_file(raw, driver="GeoJSON")  # empty input → refused
        with pytest.raises(ValueError, match="empty"):
            data_loader.build_city_fgb("testville")
        assert fgb.read_bytes() == before
        assert sorted(p.name for p in fgb.parent.iterdir()) == ["test.fgb"]


def test_compact_region_reads_back_the_same_values(bay_area_3857):
    """The server's frame (per-city reprojection, categorical text) holds the same values as
    the plain one: str where there is text, NaN where there is none."""
    got = data_loader.load_region_data("bay_area", crs="EPSG:3857", compact=True)
    assert list(got.columns) == list(bay_area_3857.columns) and got.crs == bay_area_3857.crs
    text = [c for c in got.columns if isinstance(got[c].dtype, pd.CategoricalDtype)]
    assert {"STREET_KEY", "DAY_EVEN", "SIDE_ODD", "_city"} <= set(text)
    for c in got.columns:
        if c != "geometry":
            a, b = got[c].to_numpy(object), bay_area_3857[c].to_numpy(object)
            assert pd.Series(a).equals(pd.Series(b)), c
    assert got.geometry.geom_equals_exact(bay_area_3857.geometry, tolerance=0).all()
    row = got.iloc[0]
    assert isinstance(row.get("STREET_KEY"), str) and row.get("STREET_KEY") == row["STREET_KEY"]


def test_region_cache_round_trips_and_follows_the_data(tmp_path, monkeypatch):
    """The startup cache (api/state.py) gives back the loaded frame, and is rebuilt when a
    city's FGB changes."""
    from broombuster.api import state
    from broombuster.cities import CITIES, REGIONS
    from broombuster.config import REPO_ROOT

    ck = REGIONS["chicago"]["cities"][0]
    fgb = tmp_path / "city.fgb"
    fgb.write_bytes((Path(REPO_ROOT) / CITIES[ck]["fgb_path"]).read_bytes())
    monkeypatch.setitem(CITIES[ck], "fgb_path", str(fgb))
    cache = tmp_path / "cache"
    monkeypatch.setenv("BB_CACHE_DIR", str(cache))
    first = state._load_region("chicago")
    (cached,) = cache.iterdir()
    again = state._load_region("chicago")
    assert again.dtypes.equals(first.dtypes) and again.crs == first.crs
    assert again.drop(columns="geometry").equals(first.drop(columns="geometry"))
    assert again.geometry.geom_equals_exact(first.geometry, tolerance=0).all()
    os.utime(fgb, ns=(0, fgb.stat().st_mtime_ns + 1))  # the FGB changed: a new cache file
    state._load_region("chicago")
    assert [p.name for p in cache.iterdir()] != [cached.name]
    assert len(list(cache.iterdir())) == 1
