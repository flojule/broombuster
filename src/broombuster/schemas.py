"""Per-city source-format normalizers; each returns the standard schema
documented in data/README.md. SCHEMA_PROFILES maps a manifest `schema` name
to its normalizer."""

import datetime
import math

import geopandas
import numpy as np
import pandas as pd

from broombuster import analysis, normalize

SCHEDULE_COLS = ("DAY_EVEN", "DAY_ODD", "DESC_EVEN", "DESC_ODD", "TIME_EVEN", "TIME_ODD")
ADDR_COLS = ("L_F_ADD", "L_T_ADD", "R_F_ADD", "R_T_ADD")
# Standard output schema, in FGB column order.
SCHEMA_COLS = (
    "STREET_NAME",
    "STREET_KEY",
    "STREET_DISPLAY",
    *SCHEDULE_COLS,
    *ADDR_COLS,
    "SIDE_EVEN",
    "SIDE_ODD",
)


def _add_key_and_display(out: geopandas.GeoDataFrame) -> None:
    """Upper-case STREET_NAME; STREET_KEY and STREET_DISPLAY from it (in place)."""
    out["STREET_NAME"] = out["STREET_NAME"].map(lambda v: v.upper() if isinstance(v, str) else v)
    out["STREET_KEY"] = out["STREET_NAME"].map(normalize.street_name)
    out["STREET_DISPLAY"] = out["STREET_NAME"].map(normalize.street_display)


# -- Oakland


# The city layer's coded values (its ArcGIS domains): DAY_* code -> description.
_OAKLAND_DAY_DESC = {
    "E": "Everyday",
    "EEH": "Everyday except Holidays",
    "EESSH": "Everyday except Saturday, Sunday & Holidays",
    "MF": "Every Mon to Fri",
    "FW": "1st Wed",
    # The domain says Sat / Sun, but the signs on these blocks give weekdays (Street View
    # 2025: 36th Ave 800 "2nd & 4th Mon" / "2nd & 4th Tue"; another block "Every Fri").
    "S": "Day as posted on the signs",
    "SU": "Day as posted on the signs",
    "MWF": "Every Mon, Wed, Fri",
    "TTHS": "Every Tues, Thurs, Sat",
    "TTH": "Every Tues and Thurs",
    "TTHE": "Every Tues and Thurs",
    "TFE": "Every Tues and Fri",
    "MTHE": "Every Mon and Thurs",
    "THFE": "Every Thurs and Fri",
    "MFE": "Every Mon and Fri",
    "N": "No Sweeping (Exempt)",
    "NS": "No Sweeping (Within City Of Oakland Limit)",
    "N-S": "No Signage",
    "N-O": "No Odd Addresses",
    "N-E": "No Even Addresses",
    "NS-UC": "No Sweeping (Uncontrol Condition)",
    "NS-H": "No Sweeping (HYW)",
    "NS-O": "No Sweeping (Outside Of The City Limit)",
    "NS-A": "No Sweeping (Alleyways)",
    "O": "There is no this side of the street",
    "DM": "It is shown in the different map.",
    "MS": "Major street uses 2 lines, not center line.",
    # Not a domain value: the layer's blank-schedule marker (San Leandro St, 85 sides).
    "MISSING": "Schedule not published: check the posted sign",  # scripts/citykit.UNKNOWN_DESC
}
# Source codes the sweep-code grammar reads differently (or not at all) -> grammar code.
# Holidays are suspended for every code (data/holidays/oakland.yaml).
_OAKLAND_DAY_CODE = {
    "MF": "MTWTHF",
    "EESSH": "MTWTHF",
    "EEH": "E",
    "FW": "W1",
    "S": "POSTED",  # swept, day unknown: no dates, the description and hours shown
    "SU": "POSTED",
    "MISSING": "POSTED",  # schedule not in the layer: the sign decides
}
_OAKLAND_DAY_NAME = {"M": "Mon", "T": "Tues", "W": "Wed", "TH": "Thurs", "F": "Fri"}
_OAKLAND_ORDINAL = {"1": "1st", "2": "2nd", "3": "3rd", "4": "4th", "5": "5th"}
# TIME_* code -> posted window.
_OAKLAND_TIME = {
    "M1": "12AM–3AM",
    "M2": "3AM–6AM",
    "M23": "2AM–3AM",
    "M68": "6AM–8AM",
    "M3": "9AM–12PM",
    "A1": "12:30PM–3:30PM",
}


def _oakland_desc(code) -> str | None:
    """ "1st and 3rd Mon" for "M13", the domain's text for the other codes."""
    if not isinstance(code, str) or not code.strip():
        return None
    c = code.strip().upper()
    if c in _OAKLAND_DAY_DESC:
        return _OAKLAND_DAY_DESC[c]
    day = c.rstrip("E12345")
    tail = c[len(day) :]
    if day not in _OAKLAND_DAY_NAME:
        return None
    if tail in ("", "E"):
        return f"Every {_OAKLAND_DAY_NAME[day]}"
    return " and ".join(_OAKLAND_ORDINAL[n] for n in tail) + f" {_OAKLAND_DAY_NAME[day]}"


def _normalize_oakland(gdf: geopandas.GeoDataFrame) -> geopandas.GeoDataFrame:
    """Oakland's street sweeping layer (the one behind the city's map): DAY_* are the
    city's codes, close to the sweep-code grammar; TIME_* are window codes."""
    out = gdf.copy()

    def text(col):
        if col not in out:
            return pd.Series("", index=out.index)
        return out[col].fillna("").astype(str).str.strip()

    parts = [text(c) for c in ("PREFIX", "NAME", "TYPE", "SUFFIX")]
    full = parts[0] + " " + parts[1] + " " + parts[2] + " " + parts[3]
    out["STREET_NAME"] = full.str.split().str.join(" ").str.upper()
    _add_key_and_display(out)
    for s in ("EVEN", "ODD"):
        raw = text(f"DAY_{s}").str.upper()
        out[f"DAY_{s}"] = raw.replace(_OAKLAND_DAY_CODE).where(raw != "", other=None)
        out[f"DESC_{s}"] = raw.map(_oakland_desc)
        swept = out[f"DAY_{s}"].map(
            lambda c: normalize.is_text(c) and not analysis.is_no_sweep_code(c)
        )
        out[f"TIME_{s}"] = text(f"TIME_{s}").str.upper().map(_OAKLAND_TIME).where(swept, other=None)
    for col in ADDR_COLS:
        out[col] = pd.to_numeric(out.get(col), errors="coerce")
    return out


# -- San Francisco (DataSF street sweeping schedule, yhqp-riqs): corridor (street), cnn
# (centerline id), cnnrightleft (L / R of its digitized direction), blockside (compass side,
# or ODD / EVEN / BOTH), weekday 1-7 or a name, from / to hour, week 1-5 of month flags.

_SF_DAY_MAP = {
    key: tok
    for tok, keys in zip(
        ("M", "T", "W", "TH", "F", "S", "SU"),
        (
            "1 monday mon",
            "2 tuesday tue tues",
            "3 wednesday wed weds",
            "4 thursday thu thur thurs",
            "5 friday fri",
            "6 saturday sat",
            "7 sunday sun",
        ),
        strict=True,
    )
    for key in keys.split()
}


def _sf_clock(hour: float) -> str:
    """Hour of day 0–24, fractions allowed -> "6AM", "6:30AM"; 0 and 24 are 12AM."""
    hh, mm = divmod(round(hour * 60), 60)
    hh %= 24
    return f"{hh % 12 or 12}{f':{mm:02d}' if mm else ''}{'AM' if hh < 12 else 'PM'}"


def _sf_desc(code, time) -> str:
    """ "Every Mon (every), 8AM–10AM" / "Mon 1st & 3rd of month, 8AM–10AM"."""
    if not isinstance(code, str):
        return "N/A"
    letter = code.rstrip("0123456789E")
    day_label = analysis.WEEKDAY_CODES.get(letter, (None, code))[1]
    suffix = code[len(letter) :]
    desc = (
        f"Every {day_label} (every)"
        if suffix == "E"
        else f"{day_label} {normalize.pretty_ordinals(suffix)} of month"
    )
    return f"{desc}, {time}" if time else desc


# 45 deg sectors counter-clockwise from east.
_COMPASS_SECTORS = (
    *("East", "NorthEast", "North", "NorthWest"),
    *("West", "SouthWest", "South", "SouthEast"),
)
_OPPOSITE_SIDE = {c: _COMPASS_SECTORS[(i + 4) % 8] for i, c in enumerate(_COMPASS_SECTORS)}
_COMPASS_CANON = {k.upper(): k for k in _OPPOSITE_SIDE}


def _left_compass(geom):
    """8-way compass side left of a line's digitized direction (EPSG:4326), or None."""
    if geom is None or geom.is_empty:
        return None
    line = geom if geom.geom_type == "LineString" else geom.geoms[0]
    (x0, y0), (x1, y1) = line.coords[0][:2], line.coords[-1][:2]
    dx = (x1 - x0) * math.cos(math.radians(y0))
    dy = y1 - y0
    if dx == 0 and dy == 0:
        return None
    # Left normal of (dx, dy) is (-dy, dx).
    angle = math.degrees(math.atan2(dx, -dy))
    return _COMPASS_SECTORS[round(angle / 45) % 8]


def sf_on_left(lr, blockside, geom) -> bool | None:
    """True when an SF row's curb is left of geom's digitized direction, None when unknown.

    blockside wins over cnnrightleft when they point to opposite curbs: the posted signs
    follow blockside (Chenery St cnn 3933000, Street View 2022-05: 2nd & 4th Fri on North).
    """
    lr = str(lr).strip().upper()
    if lr not in ("L", "R"):
        return None
    left = lr == "L"
    side = _COMPASS_CANON.get(str(blockside).strip().upper())
    geo_left = _left_compass(geom)
    if side and geo_left:
        geo = geo_left if left else _OPPOSITE_SIDE[geo_left]
        gap = _COMPASS_SECTORS.index(side) - _COMPASS_SECTORS.index(geo)
        if abs((gap + 4) % 8 - 4) > 2:
            left = not left
    return left


def _side_label(compass):
    """ "NorthEast" -> "Northeast"; None stays None."""
    return compass[0] + compass[1:].lower() if isinstance(compass, str) else None


def _normalize_sf(gdf: geopandas.GeoDataFrame) -> geopandas.GeoDataFrame:
    out = gdf.copy()
    c = {col.lower(): col for col in out.columns}  # case-insensitive lookup

    def col(*alts):
        for n in alts:
            if n.lower() in c:
                return c[n.lower()]
        return None

    name_col = col("corridor", "cnn", "street_name")
    side_col = col("blockside", "block_side")
    day_col = col("week_day", "weekday")
    fh_col = col("from_hour", "fromhour")
    th_col = col("to_hour", "tohour")
    week_cols = [(n, col(f"week_{n}_of_month", f"week{n}ofmonth", f"week{n}")) for n in range(1, 6)]

    out["STREET_NAME"] = out[name_col].fillna("").str.strip().str.upper() if name_col else ""
    _add_key_and_display(out)
    out[list(ADDR_COLS)] = np.nan

    raw_day = (
        out[day_col].fillna("").astype(str).str.strip().str.lower()
        if day_col
        else pd.Series("", index=out.index)
    )
    letter_series = raw_day.map(_SF_DAY_MAP).fillna("")  # "" where unmapped

    on_flags = pd.DataFrame(index=out.index)
    for n, wc in week_cols:
        if wc:
            on_flags[n] = out[wc].astype(str).str.strip().isin(["1", "1.0", "true", "True"])
        else:
            on_flags[n] = False
    # One side's weekday split over rows (1st & 3rd + 2nd & 4th): union their weeks.
    key_cols = [k for k in (col("cnn"), col("cnnrightleft"), day_col, fh_col, th_col) if k]
    dup = pd.Series(False, index=out.index)
    if col("cnn") and day_col:
        key = out[key_cols].astype(str).agg("|".join, axis=1)
        on_flags = on_flags.groupby(key).transform("max")
        dup = key.duplicated()

    # "E" when no week or weeks 1-4 are flagged, else the flagged weeks' digits.
    def _suffix(row_flags):
        on = [n for n, v in row_flags.items() if v]
        if not on or set(on) >= {1, 2, 3, 4}:
            return "E"
        return "".join(str(w) for w in sorted(on))

    suffix_series = on_flags.apply(_suffix, axis=1)
    code_series = (letter_series + suffix_series).where(letter_series != "", other=None)

    # "" when the source has no hours.
    def _hours(c):
        return (
            pd.to_numeric(out[c], errors="coerce")
            if c
            else pd.Series(float("nan"), index=out.index)
        )

    time_series = pd.Series(
        [
            f"{_sf_clock(f)}–{_sf_clock(t)}" if pd.notna(f) and pd.notna(t) else ""
            for f, t in zip(_hours(fh_col), _hours(th_col), strict=True)
        ],
        index=out.index,
        dtype=object,
    )

    desc_series = pd.Series(
        [_sf_desc(c, t) for c, t in zip(code_series, time_series, strict=False)],
        index=out.index,
        dtype=object,
    )

    raw_side = (
        out[side_col].fillna("").astype(str).str.strip().str.upper()
        if side_col
        else pd.Series("", index=out.index)
    )
    is_even = raw_side == "EVEN"
    is_odd = raw_side == "ODD"

    # Left of the centerline -> even, right -> odd: synthetic parity (left 0, right 1) maps
    # the car's side onto them; SIDE_EVEN / SIDE_ODD carry the compass labels shown.
    lr_col = col("cnnrightleft")
    if lr_col:
        on_left = [
            sf_on_left(lr, side, g)
            for lr, side, g in zip(out[lr_col], raw_side, out.geometry, strict=True)
        ]
        is_l = pd.Series([v is True for v in on_left], index=out.index)
        is_r = pd.Series([v is False for v in on_left], index=out.index)
        is_even, is_odd = is_even | is_l, is_odd | is_r
        known = is_l | is_r
        for cn, v in (("L_F_ADD", 0), ("L_T_ADD", 0), ("R_F_ADD", 1), ("R_T_ADD", 1)):
            out[cn] = np.where(known, v, np.nan)
        cnn_col = col("cnn")
        cnn = (
            out[cnn_col].astype(str)
            if cnn_col
            else pd.Series(out.index.astype(str), index=out.index)
        )
        compass = raw_side.map(_COMPASS_CANON)
        left = compass.where(is_l).groupby(cnn).transform("first")
        right = compass.where(is_r).groupby(cnn).transform("first")
        left = left.fillna(right.map(_OPPOSITE_SIDE))
        right = right.fillna(left.map(_OPPOSITE_SIDE))
        geo_left = out.geometry.map(_left_compass)
        left = left.fillna(geo_left)
        right = right.fillna(geo_left.map(_OPPOSITE_SIDE))
        out["SIDE_EVEN"] = left.map(_side_label).where(known)
        out["SIDE_ODD"] = right.map(_side_label).where(known)
    is_both = ~is_even & ~is_odd

    for side, on in (("EVEN", is_even | is_both), ("ODD", is_odd | is_both)):
        for col_, series in (("DAY", code_series), ("DESC", desc_series), ("TIME", time_series)):
            out[f"{col_}_{side}"] = series.where(on, other=None)
    return out[~dup]


# -- Chicago (zones with their sweep days as month columns: april .. november hold
# comma-separated day-of-month numbers, no year)

_CHICAGO_MONTHS = {m: i for i, m in enumerate(("april", "may", "june", "july", "august"), 4)} | {
    m: i for i, m in enumerate(("september", "october", "november"), 9)
}
# Chicago sweeps Mon-Fri: the right year puts ~0.3 % of days on weekends, a wrong one ~20 %.
_CHICAGO_MAX_WEEKEND_RATIO = 0.10


def _infer_chicago_year(month_day_pairs, ref_year: int) -> int:
    """The year in ref_year +- 1 placing the fewest (month, day) pairs on weekends (ties:
    nearest ref_year); raises when even it fails _CHICAGO_MAX_WEEKEND_RATIO (a stale
    dataset id in data/manifests/chicago_all.yaml)."""
    pairs = list(month_day_pairs)
    scored = []
    for year in (ref_year, ref_year - 1, ref_year + 1):
        days = [_date(year, m, d) for m, d in pairs]
        days = [d for d in days if d]
        if days:
            weekend = sum(d.weekday() >= 5 for d in days) / len(days)
            scored.append((weekend, abs(year - ref_year), year))
    if not scored:
        return ref_year
    ratio, _, year = min(scored)
    if ratio > _CHICAGO_MAX_WEEKEND_RATIO:
        raise ValueError(
            f"Chicago sweep dates align with no recent year (best {year}: {ratio:.0%} on"
            " weekends). The dataset id in data/manifests/chicago_all.yaml is stale; update it."
        )
    return year


def _date(year: int, month: int, day: int) -> datetime.date | None:
    try:
        return datetime.date(year, month, day)
    except ValueError:  # Apr 31
        return None


def _normalize_chicago(gdf: geopandas.GeoDataFrame) -> geopandas.GeoDataFrame:
    """Chicago's sweeping zones (dataset 2r7q-emq3): a DATES code per zone, its year inferred
    from the days (_infer_chicago_year)."""
    out = gdf.copy()
    out.columns = [c.lower() for c in out.columns]
    per_row = [
        [
            (m, int(tok))
            for col, m in _CHICAGO_MONTHS.items()
            for tok in str(row.get(col, "") or "").split(",")
            if tok.strip().isdecimal()
        ]
        for _, row in out.iterrows()
    ]
    year = _infer_chicago_year(
        (md for pairs in per_row for md in pairs), datetime.datetime.now(datetime.UTC).year
    )
    codes, descs = [], []
    for pairs in per_row:
        dates = [d for m, day in sorted(pairs) if (d := _date(year, m, day))]
        codes.append("DATES:" + ",".join(d.isoformat() for d in dates) if dates else None)
        descs.append(analysis.format_dates_by_month(dates) if dates else None)
    ward, sec = (
        out[c] if c in out else pd.Series("?", index=out.index) for c in ("ward", "section")
    )
    out["STREET_NAME"] = [
        f"Ward {str(w).zfill(2)}, Section {str(n).zfill(2)}" for w, n in zip(ward, sec, strict=True)
    ]
    _add_key_and_display(out)
    out["DAY_EVEN"] = out["DAY_ODD"] = codes
    out["DESC_EVEN"] = out["DESC_ODD"] = descs
    out["TIME_EVEN"] = out["TIME_ODD"] = None
    out[list(ADDR_COLS)] = np.nan
    return out


def _normalize_prebuilt(gdf: geopandas.GeoDataFrame) -> geopandas.GeoDataFrame:
    """A GeoJSON built by scripts/build_<city>_geojson.py: missing standard columns added."""
    out = gdf.copy()
    for col in SCHEDULE_COLS:
        if col not in out.columns:
            out[col] = None
    for col in ADDR_COLS:
        if col not in out.columns:
            out[col] = np.nan
    if "STREET_NAME" in out.columns:
        _add_key_and_display(out)
    else:
        out["STREET_KEY"] = out["STREET_DISPLAY"] = ""
    return out


# Manifest `schema` -> its normalizer.
SCHEMA_PROFILES = {
    "oakland": _normalize_oakland,
    "sf": _normalize_sf,
    "chicago": _normalize_chicago,
    "prebuilt": _normalize_prebuilt,
}
