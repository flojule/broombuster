"""Street name, time and house number normalization shared by every city and source."""

import re


def is_text(v) -> bool:
    """True only for non-empty strings (filters NaN, None, floats)."""
    return isinstance(v, str) and v.strip() != ""


# Placeholder strings source data uses for "no value".
_PLACEHOLDERS = frozenset({"", "N/A", "NA", "NONE", "NAN"})


def clean_text(v) -> str:
    """Stripped string, or "" for non-strings and placeholders ("N/A", "nan", …)."""
    s = v.strip() if isinstance(v, str) else ""
    return "" if s.upper() in _PLACEHOLDERS else s


# -- Street name

# A trailing street type, abbreviated or spelled out.
_SUFFIX_RE = re.compile(
    r"\b(ST|AVE|AV|BLVD|BL|DR|RD|CT|PL|LN|WAY|TER|TERR|"
    r"CIR|HWY|PKWY|PKY|EXPY|FWY|TPKE|"
    r"STREET|AVENUE|BOULEVARD|DRIVE|ROAD|COURT|PLACE|LANE|"
    r"CIRCLE|HIGHWAY|PARKWAY|EXPRESSWAY|FREEWAY|TURNPIKE)\.?\s*$",
    re.IGNORECASE,
)

_WHITESPACE_RE = re.compile(r"\s+")

# Leading directional abbreviation -> its full word.
_DIR_EXPAND = {
    "N": "NORTH",
    "S": "SOUTH",
    "E": "EAST",
    "W": "WEST",
    "NE": "NORTHEAST",
    "NW": "NORTHWEST",
    "SE": "SOUTHEAST",
    "SW": "SOUTHWEST",
}

# A leading directional followed by more name; longest alternatives first.
_DIR_PREFIX_RE = re.compile(
    r"^(NORTHEAST|NORTHWEST|SOUTHEAST|SOUTHWEST|NORTH|SOUTH|EAST|WEST|"
    r"NE|NW|SE|SW|N|S|E|W)\s+(?=\S)"
)


def street_name(raw: str) -> str:
    """Street comparison key: upper case, no periods, leading directional spelled out, no
    street type ("N. Park Blvd" -> "NORTH PARK", "E 12th St" -> "EAST 12TH")."""
    return _SUFFIX_RE.sub("", _street_core(raw)).strip()


def _street_core(raw: str) -> str:
    """street_name with its street type."""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    n = _WHITESPACE_RE.sub(" ", raw.upper().replace(".", "")).strip()
    return _DIR_PREFIX_RE.sub(lambda m: _DIR_EXPAND.get(m.group(1), m.group(1)) + " ", n)


# Street type -> its short display form.
_SUFFIX_ABBR = {
    word: abbr
    for abbr, words in (
        ("St", "STREET ST"),
        ("Ave", "AVENUE AVE AV"),
        ("Blvd", "BOULEVARD BLVD BL"),
        ("Dr", "DRIVE DR"),
        ("Rd", "ROAD RD"),
        ("Ct", "COURT CT"),
        ("Pl", "PLACE PL"),
        ("Ln", "LANE LN"),
        ("Way", "WAY"),
        ("Ter", "TERRACE TER TERR"),
        ("Cir", "CIRCLE CIR"),
        ("Hwy", "HIGHWAY HWY"),
        ("Pkwy", "PARKWAY PKWY PKY"),
        ("Expy", "EXPRESSWAY EXPY"),
        ("Fwy", "FREEWAY FWY"),
        ("Tpke", "TURNPIKE TPKE"),
    )
    for word in words.split()
}
# NORTH or N -> N
_DIR_ABBR = {name: abbr for abbr, word in _DIR_EXPAND.items() for name in (abbr, word)}
_ORDINAL_TOKEN_RE = re.compile(r"(\d+)([A-Za-z]+)")


def street_display(raw: str) -> str:
    """Title case, short type and leading directional: "East 12th Street" -> "E 12th St";
    a directional that is the whole name stays ("West St")."""
    toks = raw.replace(".", " ").split() if isinstance(raw, str) else []
    if not toks:
        return ""
    head = _DIR_ABBR.get(toks[0].upper())
    if head and all(t.upper() in _SUFFIX_ABBR for t in toks[1:]):
        head = None
    rest = toks[1:] if head else toks
    tail = _SUFFIX_ABBR.get(rest[-1].upper())
    if tail:
        rest = rest[:-1]
    words = [
        m[1] + m[2].lower() if (m := _ORDINAL_TOKEN_RE.fullmatch(t)) else t.title() for t in rest
    ]
    return " ".join(p for p in (head, *words, tail) if p)


def street_name_typed(raw: str) -> str:
    """street_name keeping the street type, abbreviated: "West 23rd Place" -> "WEST 23RD PL"
    (keys streets that differ only by type, as Chicago's permit zones do)."""
    toks = raw.upper().replace(".", " ").split() if isinstance(raw, str) else []
    if len(toks) > 1 and toks[-1] in _SUFFIX_ABBR:
        return f"{_street_core(' '.join(toks[:-1]))} {_SUFFIX_ABBR[toks[-1]].upper()}"
    return _street_core(raw)


# -- Time display

# A clock range in any separator style ("8AM-10AM", "8:00 AM to 10:00 AM"), tolerating PDF
# stray spaces ("1 0:00 AM -1: 00 PM"); ASCII digits only, as urgency.js TIME_RANGE_RE.
TIME_RANGE_RE = re.compile(
    r"([0-9]\s*[0-9]?)\s*(?::\s*([0-9]\s*[0-9]))?\s*(A[\s,]*M|P[\s,]*M)"
    r"[\s,]*(?:[-–—•·o]|to)\s*"
    r"([0-9]\s*[0-9]?)\s*(?::\s*([0-9]\s*[0-9]))?\s*(A[\s,]*M|P[\s,]*M)",
    re.IGNORECASE,
)


def clock_parts(h: str, m: str | None, ap: str) -> tuple[int, int, str]:
    """(hour, minute, "AM"|"PM") from captured groups, minus PDF stray spaces."""
    return (
        int(re.sub(r"\s+", "", h)),
        int(re.sub(r"\s+", "", m)) if m else 0,
        re.sub(r"[\s,]+", "", ap).upper(),
    )


def _fmt_part(h: str, m: str | None, ap: str) -> str:
    hh, mn, ap = clock_parts(h, m, ap)
    return f"{hh}:{mn:02d}{ap}" if mn else f"{hh}{ap}"


def time_display(raw: str) -> str:
    """A clock range as "8AM–9:30AM"; a bare AM / PM upper-cased; anything else as given
    ("N/A" for a placeholder), as urgency.js timeDisplay."""
    if not isinstance(raw, str):
        return "N/A"
    s = raw.strip()
    if s.upper() in _PLACEHOLDERS:
        return "N/A"
    match = TIME_RANGE_RE.search(s)
    if not match:
        return s.upper() if s.upper() in ("AM", "PM") else s
    h1, m1, ap1, h2, m2, ap2 = match.groups()
    if not all(
        1 <= hh <= 12 and mn <= 59
        for hh, mn, _ in (clock_parts(h1, m1, ap1), clock_parts(h2, m2, ap2))
    ):
        return s
    return f"{_fmt_part(h1, m1, ap1)}–{_fmt_part(h2, m2, ap2)}"


# -- Sweep schedule display

# Weekday display forms, Mon=0..Sun=6.
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# A bare run of week-of-month digits 1-5 (never "10", a year or "1st").
_BARE_ORD_RE = re.compile(r"(?<!\w)([1-5]{1,5})(?!\w)")
_ORD_SUFFIX = {"1": "st", "2": "nd", "3": "rd"}


def pretty_ordinals(text: str) -> str:
    """Bare week-of-month digit runs -> ordinals: "13" -> "1st & 3rd", "1234" -> "1st–4th"
    (urgency.js _prettyOrdinals)."""

    def _repl(m: re.Match) -> str:
        ds = m[1]
        parts = [d + _ORD_SUFFIX.get(d, "th") for d in ds]
        if len(ds) >= 3 and int(ds[-1]) - int(ds[0]) == len(ds) - 1:
            return f"{parts[0]}–{parts[-1]}"
        if len(parts) == 1:
            return parts[0]
        return ", ".join(parts[:-1]) + " & " + parts[-1]

    return _BARE_ORD_RE.sub(_repl, text)


# -- House number

_HOUSE_NUM_RE = re.compile(r"\s*(\d+)")


def house_number(raw: str) -> int | None:
    """The leading integer of a house-number field ("1703;1711", "100 A"), else None."""
    m = _HOUSE_NUM_RE.match(raw) if isinstance(raw, str) else None
    return int(m[1]) if m else None
