"""normalize: street keys (a city's names against Nominatim's), display names, time ranges
and house numbers; the committed FGBs' keys."""

import re
from pathlib import Path

import geopandas
import pytest

from broombuster import normalize

_ROOT = Path(__file__).parent.parent
_SUFFIXES = (
    "ST AVE AV BLVD BL DR RD CT PL LN WAY TER TERR CIR HWY PKWY PKY EXPY FWY TPKE STREET AVENUE "
    "BOULEVARD DRIVE ROAD COURT PLACE LANE CIRCLE HIGHWAY PARKWAY EXPRESSWAY FREEWAY TURNPIKE"
)
_DIRS = (("N", "NORTH"), ("S", "SOUTH"), ("E", "EAST"), ("W", "WEST"))
_DIRS += (("NE", "NORTHEAST"), ("NW", "NORTHWEST"), ("SE", "SOUTHEAST"), ("SW", "SOUTHWEST"))


@pytest.mark.parametrize("suffix", _SUFFIXES.split())
def test_street_type_is_stripped(suffix):
    assert normalize.street_name(f"GRAND {suffix}") == "GRAND"
    assert normalize.street_name(f"grand {suffix.lower()}.") == "GRAND"


@pytest.mark.parametrize("short,long", _DIRS)
def test_directional_abbreviation_matches_the_word(short, long):
    assert normalize.street_name(f"{short} PARK AVE") == normalize.street_name(f"{long} Park Ave")
    assert normalize.street_name(f"{short.lower()}. Park Ave") == f"{long} PARK"


@pytest.mark.parametrize(
    "a,b",
    [
        ("  grand   avenue ", "GRAND AVE"),
        ("MacArthur Boulevard", "MACARTHUR BLVD"),
        ("100th Ave", "100th Avenue"),
        ("62ND STREET", "62nd Street"),
        ("E 12th St", "East 12th Street"),
        ("N Broadway", "North Broadway"),
        ("N. Park Blvd", "North Park Boulevard"),
        ("N St", "North St"),  # the directional is the whole name
        ("ADELPHIAN WAY", "Adelphian Way"),
    ],
)
def test_city_names_match_nominatim(a, b):
    assert normalize.street_name(a) == normalize.street_name(b)


@pytest.mark.parametrize(
    "raw,key",
    [
        ("BROADWAY", "BROADWAY"),
        ("ST JAMES CT", "ST JAMES"),  # only a trailing type goes
        ("NORTHGATE AVE", "NORTHGATE"),  # a directional only as its own word
        ("", ""),
        ("   ", ""),
        (None, ""),
        (42, ""),
    ],
)
def test_street_key(raw, key):
    assert normalize.street_name(raw) == key


@pytest.mark.parametrize(
    "raw,shown",
    [
        ("Grand Avenue", "Grand Ave"),
        ("MacArthur Boulevard", "Macarthur Blvd"),
        ("East 12th Street", "E 12th St"),
        ("WEST ST", "West St"),
        ("WEST GRAND AVE", "W Grand Ave"),
        ("62ND STREET", "62nd St"),
        ("NW 23RD AVE", "NW 23rd Ave"),
        ("STREET", "St"),
    ],
)
def test_street_display(raw, shown):
    assert normalize.street_display(raw) == shown


@pytest.mark.parametrize(
    "raw,shown",
    [
        ("8AM–10AM", "8AM–10AM"),
        ("8:00 AM -11:00 AM", "8AM–11AM"),
        ("12:00 PM • 3:00 PM", "12PM–3PM"),
        ("7:30 AM - 9:00 AM", "7:30AM–9AM"),
        ("8AM to 10AM", "8AM–10AM"),
        ("8AM—10AM", "8AM–10AM"),
        ("1 0:00 AM -1: 00 PM", "10AM–1PM"),  # PDF stray spaces
        ("morning", "morning"),
        ("N/A", "N/A"),
        ("", "N/A"),
        (None, "N/A"),
    ],
)
def test_time_display(raw, shown):
    assert normalize.time_display(raw) == shown


@pytest.mark.parametrize(
    "raw,n",
    [
        ("6321-6323", 6321),
        ("1703;1711", 1703),
        ("100,102", 100),
        ("200/202", 200),
        ("100 A", 100),
        ("1234A", 1234),
        ("  0042  ", 42),
        ("", None),
        (None, None),
        ("ABC", None),
    ],
)
def test_house_number(raw, n):
    assert normalize.house_number(raw) == n


@pytest.mark.parametrize(
    "fgb",
    [
        "oakland/StreetSweeping.fgb",
        "san_francisco/StreetSweeping.fgb",
        "berkeley/StreetSweeping.fgb",
        "alameda/StreetSweeping.fgb",
        "chicago/StreetSweepingZones.fgb",
    ],
)
def test_committed_names_are_upper_case_with_their_keys(fgb):
    gdf = geopandas.read_file(_ROOT / "data" / fgb)
    names = gdf["STREET_NAME"].fillna("")
    assert not [n for n in names if re.search(r"[a-z]", n)]
    assert {"STREET_KEY", "STREET_DISPLAY"} <= set(gdf.columns)
    for n, k in zip(names.iloc[:50], gdf["STREET_KEY"].fillna("").iloc[:50], strict=True):
        if n.strip():
            assert k == normalize.street_name(n)
