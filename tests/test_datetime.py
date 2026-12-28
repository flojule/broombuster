"""Dates and times end to end: source normalizers, the committed data, and the
frontend's evaluation and display (frontend/js/urgency.js, run under node).

The JS is checked against independent Python oracles (datetime / zoneinfo)
over every code and time window in the committed data, not only hand-picked
cases.
"""

import datetime
import json
import re
import shutil
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas
import pandas as pd
import pytest
import shapely.geometry

from broombuster import analysis, normalize, schedule, schemas
from broombuster.cities import REGIONS

_DIR = Path(__file__).parent
_FRONTEND = _DIR.parent / "frontend" / "js"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not available")


def js(*calls):
    """Results of BroomUrgency calls: js(("fn", [args]), ...)."""
    out = subprocess.run(
        ["node", str(_DIR / "_js_call.js")],
        input=json.dumps(calls),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(out)


def ymd(d: datetime.date) -> dict:
    return {"y": d.year, "m": d.month, "d": d.day}


def now(d: datetime.date, hh: int = 12, mm: int = 0) -> dict:
    return {**ymd(d), "min": hh * 60 + mm}


WED = datetime.date(2026, 10, 14)

# -- Independent oracles

_TOKENS = {"M": 0, "T": 1, "W": 2, "TH": 3, "F": 4, "S": 5, "SU": 6}


def oracle_days(code: str):
    """(weekdays, week-of-month ordinals or None) for a weekly code, else None."""
    m = re.fullmatch(r"((?:TH|SU|M|T|W|F|S)*)(E?|[1-5]+)", code.strip().upper())
    if analysis.is_no_sweep_code(code) or not m or not (m[1] or m[2] == "E"):
        return None
    days = {_TOKENS[t] for t in re.findall(r"TH|SU|M|T|W|F|S", m[1])} or set(range(7))
    return days, ({int(c) for c in m[2]} if m[2].isdigit() else None)


def oracle_sweeps(code: str, day: datetime.date) -> bool:
    """Whether `code` sweeps on `day`; nth weekday counted by enumeration."""
    if code.upper().startswith("DATES:"):
        return day.isoformat() in {s.strip() for s in code[6:].split(",")}
    parsed = oracle_days(code)
    if parsed is None or day.weekday() not in parsed[0]:
        return False
    nth = sum(1 for k in range(1, day.day + 1) if day.replace(day=k).weekday() == day.weekday())
    return parsed[1] is None or nth in parsed[1]


_WD = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def parse_label(line: str):
    """(weekdays, ordinals or None) named by a display line's day label."""
    label = line.split(" · ")[0]
    if label.startswith("Every day"):
        return set(range(7)), None
    days = set()
    for a, b in re.findall(
        r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun)(?:–(Mon|Tue|Wed|Thu|Fri|Sat|Sun))?", label
    ):
        days |= set(range(_WD.index(a), _WD.index(b or a) + 1))
    ords = set()
    for a, b in re.findall(r"([1-5])(?:st|nd|rd|th)\b(?:–([1-5])(?:st|nd|rd|th))?", label):
        ords |= set(range(int(a), int(b or a) + 1))
    return days, (ords or None)


# -- Data under test


@pytest.fixture(scope="module")
def all_rows(bay_area_gdf, socal_gdf, central_ca_gdf, chicago_gdf):
    return pd.concat([bay_area_gdf, socal_gdf, central_ca_gdf, chicago_gdf], ignore_index=True)


@pytest.fixture(scope="module")
def data_codes(all_rows):
    codes = pd.concat([all_rows["DAY_EVEN"], all_rows["DAY_ODD"]]).dropna().unique()
    return sorted(
        c
        for c in codes
        if normalize.is_text(c)
        and not analysis.is_no_sweep_code(c)
        and c not in analysis.UNDATED_CODES
        and c != "NT"  # no tickets: shown by its description (DISPLAY_CASES)
    )


@pytest.fixture(scope="module")
def data_times(all_rows):
    s = pd.concat([all_rows["TIME_EVEN"], all_rows["TIME_ODD"]])
    return sorted(t for t in s.dropna().unique() if normalize.clean_text(t))


SYNTHETIC_CODES = [
    "E",
    "ME",
    "M13",
    "M135",
    "M245",
    "TTHS",
    "MTWTHF",
    "SSU",
    "SUE",
    "FE",
    "TH5",
    "me",
    " THE ",
    "MWF",
    "THFE",
    "F1",
    "W4",
]


# -- Sweep days: JS vs oracle


@needs_node
def test_dates_in_range_match_oracle_for_every_code(data_codes):
    start, end = datetime.date(2026, 1, 1), datetime.date(2028, 12, 31)  # 2028 is a leap year
    weekly = [c for c in data_codes if not c.startswith("DATES:")] + SYNTHETIC_CODES
    dated = [c for c in data_codes if c.startswith("DATES:")]
    codes = weekly + dated
    got = js(*[("datesInRange", [c, ymd(start), ymd(end)]) for c in codes])
    days = [start + datetime.timedelta(n) for n in range((end - start).days + 1)]
    for code, dates in zip(codes, got, strict=True):
        want = [ymd(d) for d in days if oracle_sweeps(code, d)]
        assert dates == want, code


# -- Region-local clock


@needs_node
@pytest.mark.parametrize("region", sorted(REGIONS))
def test_now_for_time_zone_matches_zoneinfo(region):
    tz = REGIONS[region]["tz"]
    t0 = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
    instants = [t0 + datetime.timedelta(minutes=97 * k) for k in range(5500)]
    # Every 5 minutes around each DST change and the local midnights next to it.
    for day in ("2026-03-08", "2026-11-01"):
        base = datetime.datetime.fromisoformat(day + "T00:00:00+00:00")
        instants += [base + datetime.timedelta(minutes=5 * k) for k in range(24 * 12 * 2)]
    got = js(*[("nowForTimeZone", [tz, {"$date": t.isoformat()}]) for t in instants])
    for t, n in zip(instants, got, strict=True):
        loc = t.astimezone(ZoneInfo(tz))
        assert n == {
            "y": loc.year,
            "m": loc.month,
            "d": loc.day,
            "min": loc.hour * 60 + loc.minute,
        }, t


# -- Time windows

TIME_CASES = [
    # raw, display, [start, end] minutes (end < start: runs past midnight)
    ("9:00AM-12:00PM", "9AM–12PM", [540, 720]),
    ("12:00AM-3:00AM", "12AM–3AM", [0, 180]),
    ("12:30PM-3:30PM", "12:30PM–3:30PM", [750, 930]),
    ("10PM–12AM", "10PM–12AM", [1320, 1440]),
    ("10PM-2AM", "10PM–2AM", [1320, 120]),
    ("1 0:00 AM -1: 00 PM", "10AM–1PM", [600, 780]),
    ("12:00 PM-3:00 P,M", "12PM–3PM", [720, 900]),
    ("4:00 AM o 7:00 AM", "4AM–7AM", [240, 420]),
    ("8:00 AM to 9:30 AM", "8AM–9:30AM", [480, 570]),
    ("AM", "AM", [0, 720]),  # Berkeley: a morning route
    ("pm", "PM", [720, 1440]),  # Berkeley: an afternoon route
    ("13:00PM-14:00PM", "13:00PM-14:00PM", None),  # not a clock time: shown as is
    ("0AM-2AM", "0AM-2AM", None),
    ("8AM", "8AM", None),
    ("NA", "N/A", None),
    ("", "N/A", None),
]


@needs_node
@pytest.mark.parametrize("raw,display,window", TIME_CASES)
def test_time_display_and_window(raw, display, window):
    assert js(("timeDisplay", [raw]), ("timeWindow", [raw])) == [display, window]


# Python (calendar feed) and JS read the same: ASCII digits, dates as YYYY-MM-DD only.
PARSER_TIMES = ["\uff18AM-10AM", "8AM-\uff110AM", " am ", "pm", "8AM-10AM", "10PM-2AM"]
PARSER_CODES = [
    "DATES:2026-09-30",
    "DATES: 2026-02-30 , 2026-09-30",
    "DATES:20260930",
    "DATES:2026-W40-3",
    "DATES:\uff12\uff10\uff12\uff16-09-30",
    "DATES:2026-9-30",
    "WE",
]


@needs_node
def test_python_and_js_parse_alike():
    wed = datetime.date(2026, 9, 30)
    got = js(
        *[(fn, [t]) for t in PARSER_TIMES for fn in ("timeDisplay", "timeWindow")],
        *[("sweepsOn", [c, wed.year, wed.month, wed.day]) for c in PARSER_CODES],
    )
    py = [
        *[v for t in PARSER_TIMES for v in (normalize.time_display(t), schedule.time_window(t))],
        *[schedule.sweeps_on(c, wed) for c in PARSER_CODES],
    ]
    assert got == [list(v) if isinstance(v, tuple) else v for v in py]
    assert [schedule.sweeps_on(c, wed) for c in PARSER_CODES] == [1, 1, 0, 0, 0, 0, 1]
    assert normalize.time_display(" am ") == "AM" and schedule.time_window("\uff18AM-10AM") is None


@needs_node
def test_every_data_time_window_parses_and_matches_python(data_times):
    got = js(*[c for t in data_times for c in (("timeDisplay", [t]), ("timeWindow", [t]))])
    for t, disp, win in zip(data_times, got[::2], got[1::2], strict=True):
        assert (win is None) == t.startswith("From "), t  # no end given
        if win is None:
            continue
        assert win[0] != win[1], (t, win)  # end < start: past midnight
        if t.upper() not in ("AM", "PM"):
            assert disp == normalize.time_display(t), t
            assert re.fullmatch(r"\d{1,2}(:\d\d)?[AP]M–\d{1,2}(:\d\d)?[AP]M", disp), t


# -- Urgency verdict around window edges and calendar edges

THU = WED + datetime.timedelta(1)
URGENCY_CASES = [
    ("WE", "8AM-10AM", now(WED, 9, 59), "today"),
    ("WE", "8AM-10AM", now(WED, 10, 0), "today"),
    ("WE", "8AM-10AM", now(WED, 10, 1), "safe"),
    ("WE", "8AM-10AM", now(WED, 0, 0), "today"),
    ("WE", "10PM-12AM", now(WED, 23, 59), "today"),
    ("WE", "AM", now(WED, 11, 59), "today"),
    ("WE", "AM", now(WED, 12, 1), "safe"),
    ("WE", "PM", now(WED, 23, 0), "today"),
    ("WE", "10PM-2AM", now(WED, 23, 0), "today"),  # running past midnight
    ("WE", "10PM-2AM", now(THU, 1, 0), "today"),  # ... into Thursday
    ("WE", "10PM-2AM", now(THU, 2, 1), "safe"),
    ("WE", "", now(WED, 23, 59), "today"),  # untimed: all day
    ("WE", "garbled", now(WED, 23, 59), "today"),
    # A sweep starting within 6 hours is today's problem, even past midnight.
    ("THE", "12AM-3AM", now(WED, 23, 0), "today"),
    ("THE", "12AM-3AM", now(WED, 18, 0), "today"),
    ("THE", "12AM-3AM", now(WED, 17, 59), "tomorrow"),
    ("THE", "2AM-6AM", now(WED, 20, 0), "today"),
    ("THE", "2AM-6AM", now(WED, 19, 59), "tomorrow"),
    ("THE", "8AM-10AM", now(WED, 23, 59), "tomorrow"),
    ("THE", "AM", now(WED, 18, 0), "today"),  # morning route: from midnight
    ("THE", "", now(WED, 18, 0), "today"),  # untimed: from midnight
    ("THE", "PM", now(WED, 23, 59), "tomorrow"),
    ("THE", "12AM-3AM", now(THU, 0, 0), "today"),
    ("F1", "1AM-3AM", now(datetime.date(2026, 12, 31), 20), "today"),  # into next year
    ("FE", "8AM-10AM", now(datetime.date(2026, 12, 31), 12), "tomorrow"),  # year rollover
    ("F1", "8AM-10AM", now(datetime.date(2026, 12, 31), 12), "tomorrow"),
    ("TU5", "8AM-10AM", now(WED), "nodata"),  # not a code: unknown, never clear (D3)
    ("NT", "8AM-10AM", now(WED), "safe"),  # courtesy sweep, no tickets
    ("NS", "", now(WED), "safe"),  # no sweeping
    ("T5", "8AM-10AM", now(datetime.date(2028, 2, 28), 12), "tomorrow"),  # Feb 29, 5th Tue
    ("DATES:2026-03-01", "", now(datetime.date(2026, 2, 28), 12), "tomorrow"),
]


@needs_node
@pytest.mark.parametrize("code,time,at,want", URGENCY_CASES)
def test_check_day_sweeping(code, time, at, want):
    assert js(("checkDaySweeping", [[{"code": code, "time": time}], at])) == [want]


DEADLINE_CASES = [
    ([("WE", "9AM-11AM")], now(WED, 7, 0), {"state": "by", "at": "9AM"}),
    ([("WE", "9AM-11AM")], now(WED, 10, 0), {"state": "running", "at": "11AM"}),
    ([("WE", "9AM-11AM")], now(WED, 11, 1), None),
    ([("WE", "")], now(WED, 20, 0), {"state": "today", "at": None}),
    ([("THE", "9:30AM-11AM")], now(WED, 12, 0), {"state": "tomorrow", "at": "9:30AM"}),
    ([("THE", "")], now(WED, 12, 0), {"state": "tomorrow", "at": None}),
    ([("THE", "12AM-3AM")], now(WED, 20, 0), {"state": "by", "at": "midnight"}),
    ([("WE", "10PM-2AM")], now(THU, 1, 0), {"state": "running", "at": "2AM"}),
    # The running window wins over a later one; the sooner start wins among starts.
    ([("WE", "2PM-4PM"), ("WE", "9AM-11AM")], now(WED, 10, 0), {"state": "running", "at": "11AM"}),
    ([("WE", "2PM-4PM"), ("WE", "12PM-1PM")], now(WED, 10, 0), {"state": "by", "at": "12PM"}),
]


@needs_node
@pytest.mark.parametrize("entries,at,want", DEADLINE_CASES)
def test_sweep_deadline(entries, at, want):
    es = [{"code": c, "time": t} for c, t in entries]
    assert js(("sweepDeadline", [es, at])) == [want]
    # Due exactly when the verdict says the car must move.
    assert (want is not None) == (js(("checkDaySweeping", [es, at]))[0] != "safe")


# The street card's answer (js/signs.js sideVerdict): never "Clear until" for an unknown day.
VERDICT_CASES = [
    ([("WE", "9AM-11AM")], now(WED, 7, 0), "today", "Today 9AM"),
    ([("WE", "9AM-11AM")], now(WED, 10, 0), "today", "Sweeping now"),
    ([("WE", "9AM-11AM")], now(WED, 12, 0), "safe", "Clear until Wed Oct 21 9AM"),
    ([("THE", "9AM-11AM")], now(WED, 7, 0), "tomorrow", "Tomorrow 9AM"),
    ([("THE", "12AM-3AM")], now(WED, 20, 0), "today", "Tonight midnight"),
    ([("WE", "")], now(WED, 7, 0), "today", "Today"),
    ([], now(WED), "none", "No sweeping"),
    ([("BOGUS", "9AM-11AM")], now(WED), "nodata", "No data"),
    ([("BOGUS", ""), ("THE", "9AM-11AM")], now(WED, 7, 0), "tomorrow", "Tomorrow 9AM"),
]
_VERDICT_JS = r"""
const fs = require('fs'), [dir] = process.argv.slice(1);
require(dir + '/urgency.js');
const src = f => fs.readFileSync(`${dir}/${f}`, 'utf8');
const fn = (f, name) => src(f).match(new RegExp(`^function ${name}\\([\\s\\S]*?^}`, 'm'))[0];
const monthDay = src('core.js').match(/^const monthDay = .*$/m)[0];
const verdict = new Function([monthDay, fn('signs.js', 'clearUntilWords'),
  fn('signs.js', 'sideVerdict'), 'return sideVerdict;'].join('\n'))();
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(([rows, at]) => {
  const entries = rows.map(([code, , time]) => ({ code, time }));
  const { u, text } = verdict({ entries, lines: rows, rows: [rows, []] }, at, null);
  return [u, text];
})));
"""


@needs_node
def test_street_card_verdict():
    cases = [[[[c, "", t] for c, t in rows], at] for rows, at, _, _ in VERDICT_CASES]
    out = subprocess.run(
        ["node", "-e", _VERDICT_JS, str(_FRONTEND)],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert json.loads(out) == [[u, text] for *_, u, text in VERDICT_CASES]


# A side keeps its color (js/signs.js evenFirst) whichever way its street was drawn.
_EVEN_FIRST_JS = r"""
const fs = require('fs'), src = fs.readFileSync(process.argv[1] + '/signs.js', 'utf8');
const cut = (a, b) => src.slice(src.indexOf(a), src.indexOf(b));
const evenFirst = new Function(cut('const _COMPASS', '// [even, odd] side names')
  + cut('const _isFirst', '// [index in') + cut('const _evenFirst', "// A rule's row")
  + 'return evenFirst;')();
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(([coordinates, even_left], id) =>
  evenFirst({ id, properties: { even_left }, geometry: { type: 'LineString', coordinates } }))));
"""


@needs_node
def test_side_color_ignores_drawing_direction():
    north, east = [[-122.4, 37.7], [-122.4, 37.8]], [[-122.4, 37.7], [-122.3, 37.7]]
    # The even side lies: west, west, east, north, north, south.
    cases = [(north, True), (north[::-1], False), (north, False)]
    cases += [(east, True), (east[::-1], False), (east, False)]
    out = subprocess.run(
        ["node", "-e", _EVEN_FIRST_JS, str(_FRONTEND)],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert json.loads(out) == [True, True, False, True, True, False]


# The 6 h lead counts real time: a DST night is 23 h (Mar 8 2026) or 25 h (Nov 1 2026).
# SF Sunday 4AM-6AM: 4AM PDT (11:00Z) is 6 h after 9PM PST; 4AM PST (12:00Z) after 11PM PDT.
DST_CASES = [
    ("2026-03-07T20:59:00-08:00", "tomorrow"),
    ("2026-03-07T21:00:00-08:00", "today"),
    ("2026-03-07T21:30:00-08:00", "today"),
    ("2026-10-31T22:30:00-07:00", "tomorrow"),
    ("2026-10-31T23:00:00-07:00", "today"),
]


@needs_node
@pytest.mark.parametrize("iso,want", DST_CASES)
def test_lead_counts_real_time_across_dst(iso, want):
    es = [{"code": "SUE", "time": "4AM-6AM"}]
    at = {"$now": ["America/Los_Angeles", iso]}
    verdict, deadline = js(("checkDaySweeping", [es, at]), ("sweepDeadline", [es, at]))
    assert verdict == want
    assert deadline == {"state": "by" if want == "today" else "tomorrow", "at": "4AM"}
    t = datetime.datetime.fromisoformat(iso)
    sunday = t.date() + datetime.timedelta(days=1)
    start = datetime.datetime.combine(sunday, datetime.time(4), ZoneInfo("America/Los_Angeles"))
    assert (start - t <= datetime.timedelta(hours=6)) == (want == "today")  # the Python oracle


# -- Schedule display


@needs_node
def test_display_names_every_sweep_day_of_every_code(data_codes):
    weekly = [c for c in data_codes if not c.startswith("DATES:")] + SYNTHETIC_CODES
    got = js(*[("formatScheduleSide", [[[c, "", "8AM-10AM"]], now(WED)]) for c in weekly])
    for code, lines in zip(weekly, got, strict=True):
        assert len(lines) == 1, (code, lines)
        assert parse_label(lines[0]) == oracle_days(code), (code, lines)


DISPLAY_CASES = [
    # Undated (Oakland S / SU): the hours, no dates.
    (
        [["POSTED", "", "9AM-12PM"]],
        ["Day not published · 9AM–12PM"],
    ),
    # No tickets (Pittsburg zones without code enforcement): the description only.
    ([["NT", "1st & 3rd Tue, 6AM–4PM, no tickets", None]], ["1st & 3rd Tue, 6AM–4PM, no tickets"]),
    ([["MWF", "Every Mon, Wed, Fri", "9:00AM-12:00PM"]], ["Mon, Wed, Fri · 9AM–12PM"]),
    ([["MTWTHF", "", "8AM-10AM"]], ["Mon–Fri · 8AM–10AM"]),
    ([["E", "Everyday", "9:00AM-12:00PM"]], ["Every day · 9AM–12PM"]),
    ([["E", "Every day", "4AM–5AM"]], ["Every day · 4AM–5AM"]),
    ([["ME", "", "8AM-10AM"], ["M13", "", "8AM-10AM"]], ["Mon · 8AM–10AM"]),
    ([["M13", "", "8AM-10AM"], ["W13", "", "8AM-10AM"]], ["Mon, Wed 1st & 3rd · 8AM–10AM"]),
    ([["ME", "", "8AM-10AM"], ["ME", "", "12PM-2PM"]], ["Mon · 8AM–10AM", "Mon · 12PM–2PM"]),
    ([["F1", "1st Fri", "AM"]], ["Fri 1st · AM"]),
    ([["TTHS", "", "NA"]], ["Tue, Thu, Sat"]),
    ([["DATES:2026-10-13,2026-10-14,2026-10-16,2026-11-20", "", ""]], ["Oct 14, 16"]),
    ([["DATES:2026-12-30,2027-01-02", "", ""]], ["Dec 30; Jan 2"]),
    ([["DATES:2026-10-01", "", ""]], []),  # season over
]


@needs_node
@pytest.mark.parametrize("entries,lines", DISPLAY_CASES)
def test_format_schedule_side(entries, lines):
    assert js(("formatScheduleSide", [entries, now(WED)])) == [lines]


DAY_TEXT_CASES = [
    ([["even", "9:00AM-12:00PM"], ["odd", "9AM–12PM"]], "9AM–12PM"),
    ([["even", "9AM-12PM"]], "Even side 9AM–12PM"),
    ([["odd", "9AM-12PM"]], "Odd side 9AM–12PM"),
    ([["even", "8AM-10AM"], ["odd", "12PM-2PM"]], "Even 8AM–10AM, Odd 12PM–2PM"),
    ([["even", "8AM-10AM"], ["even", "12PM-2PM"]], "Even side 8AM–10AM, 12PM–2PM"),
    ([["even", "12PM-2PM"], ["even", "9AM-11AM"]], "Even side 9AM–11AM, 12PM–2PM"),  # in time order
    ([["even", ""], ["odd", ""]], ""),  # no hours (Chicago): no time
]


@needs_node
@pytest.mark.parametrize("items,text", DAY_TEXT_CASES)
def test_calendar_day_text(items, text):
    items = [{"side": s, "time": t} for s, t in items]
    assert js(("dayText", [items, ["Even", "Odd"]])) == [text]


@needs_node
def test_day_label_and_iso_day():
    days = [datetime.date(2026, 10, 14), datetime.date(2027, 1, 1), datetime.date(2028, 2, 29)]
    got = js(*[("dayLabel", [ymd(d)]) for d in days], *[("isoDay", [ymd(d)]) for d in days])
    assert got == [d.strftime("%a %b %-d") for d in days] + [d.isoformat() for d in days]


# -- Frontend reads the clock only through the region-local helper


def test_frontend_uses_region_clock():
    """Browser-local calendar fields would put a Bay Area car on Chicago's day."""
    allowed = {("core.js", "_isNight"), ("urgency.js", "d.get")}  # unknown-zone fallback
    pat = re.compile(
        r"\.(getDate|getDay|getHours|getMinutes|getMonth|getFullYear|"
        r"toDateString|toLocaleDateString|toLocaleTimeString|toLocaleString)\("
    )
    bad = []
    for f in sorted(_FRONTEND.glob("*.js")):
        if f.name.startswith("maplibre"):
            continue
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if pat.search(line) and not any(f.name == a and k in line for a, k in allowed):
                bad.append(f"{f.name}:{n}: {line.strip()}")
            if "nowForTimeZone(" in line and f.name not in ("core.js", "urgency.js"):
                bad.append(f"{f.name}:{n}: use regionNow() — {line.strip()}")
    assert not bad, "\n".join(bad)


# -- Source normalizers


def _sf(**kw):
    row = {
        "corridor": "MARKET ST",
        "blockside": "EVEN",
        "week_day": "1",
        "from_hour": 8,
        "to_hour": 10,
        **{f"week_{n}_of_month": 0 for n in range(1, 6)},
    }
    row.update(kw)
    gdf = geopandas.GeoDataFrame(
        [row], geometry=[shapely.geometry.LineString([(0, 0), (1, 0)])], crs="EPSG:4326"
    )
    return schemas._normalize_sf(gdf).iloc[0]


@pytest.mark.parametrize(
    "fh,th,want",
    [
        (0, 2, "12AM–2AM"),
        (10, 12, "10AM–12PM"),
        (12, 14, "12PM–2PM"),
        (22, 24, "10PM–12AM"),  # hour 24 is midnight, not noon
        (0, 24, "12AM–12AM"),
        (6.5, 8, "6:30AM–8AM"),  # half hours are kept
        ("7", "9", "7AM–9AM"),
    ],
)
def test_sf_time_window(fh, th, want):
    r = _sf(from_hour=fh, to_hour=th)
    time, desc = r["TIME_EVEN"], r["DESC_EVEN"]
    assert time == want
    assert desc.endswith(", " + want)


def test_sf_missing_hours_are_untimed():
    r = _sf(from_hour=None, to_hour=10)
    assert not normalize.clean_text(r.TIME_EVEN)
    assert not normalize.clean_text(r.DESC_EVEN).endswith("N/A")


def _oakland(code, desc):
    gdf = geopandas.GeoDataFrame(
        [
            {
                "NAME": "Grand",
                "TYPE": "Ave",
                "DAY_EVEN": code,
                "DAY_ODD": code,
                "DescDayEve": desc,
                "DescDayOdd": desc,
                "DescTimeEv": "9:00AM-12:00PM",
                "DescTimeOd": "9:00AM-12:00PM",
            }
        ],
        geometry=[shapely.geometry.LineString([(0, 0), (1, 0)])],
        crs="EPSG:4326",
    )
    return schemas._normalize_oakland(gdf).iloc[0]


def test_oakland_mon_to_fri_code():
    """Oakland codes "Every Mon to Fri" as MF, which reads as Mon and Fri only."""
    assert _oakland("MF", "Every Mon to Fri").DAY_EVEN == "MTWTHF"
    assert _oakland("MFE", "Every Mon and Fri").DAY_EVEN == "MFE"


_DESC_DAY = {
    "Mon": 0,
    "Tue": 1,
    "Tues": 1,
    "Wed": 2,
    "Thu": 3,
    "Thurs": 3,
    "Fri": 4,
    "Sat": 5,
    "Sun": 6,
}


def _desc_days(desc: str):
    """Weekdays a weekly source description names ("Every Mon to Fri", "1st and 3rd Wed")."""
    if re.search(r"every\s*day", desc, re.I):
        return set(range(7))
    names = re.findall(r"\b(Mon|Tues?|Wed|Thu(?:rs)?|Fri|Sat|Sun)\b", desc)
    days = {_DESC_DAY[n] for n in names}
    if re.search(r"\bto\b", desc) and len(names) == 2:
        days = set(range(_DESC_DAY[names[0]], _DESC_DAY[names[1]] + 1))
    return days


@pytest.mark.parametrize("region", ["bay_area", "socal", "central_ca"])
def test_committed_codes_agree_with_their_descriptions(region, request):
    """A code's weekdays are the ones its source description names."""
    gdf = request.getfixturevalue(f"{region}_gdf")
    bad = set()
    for side in ("EVEN", "ODD"):
        for city, code, desc in zip(
            gdf["_city"],
            gdf[f"DAY_{side}"],
            gdf[f"DESC_{side}"],
            strict=True,
        ):
            parsed = oracle_days(code) if normalize.is_text(code) else None
            if parsed and normalize.clean_text(desc) and parsed[0] != _desc_days(desc):
                bad.add((city, code, desc))
    assert not bad, sorted(bad)


def test_chicago_dates_are_weekdays_in_season(chicago_gdf):
    for code in chicago_gdf["DAY_EVEN"].dropna().unique():
        for d in code[6:].split(","):
            day = datetime.date.fromisoformat(d)
            assert day.weekday() < 5 and 4 <= day.month <= 11, (code[:40], d)


def test_format_dates_by_month_across_years():
    days = [datetime.date(2026, 12, 30), datetime.date(2026, 12, 31), datetime.date(2027, 1, 4)]
    assert analysis.format_dates_by_month(days) == "Dec 30, 31; Jan 4"


@needs_node
def test_calendar_day_text_for_a_known_side_has_no_side_label():
    items = [{"side": "even", "time": "9AM-11AM"}]
    assert js(("dayText", [items, ["West", "East"], True])) == ["9AM–11AM"]


@needs_node
def test_a_year_round_date_list_runs_out_but_a_season_ends():
    """Past its last date a list covering the year has no off-season: the day is unknown
    ('nodata'), while a seasonal list (Chicago, Apr-Nov) is over until next spring ('safe')."""
    dates = ",".join(f"2027-{m:02d}-14" for m in range(1, 13))
    year_round = [{"code": "DATES:" + dates, "time": ""}]
    seasonal = [{"code": "DATES:2026-04-01,2026-06-01,2026-11-15", "time": ""}]
    after = {"y": 2027, "m": 12, "d": 15, "min": 600}
    winter = {"y": 2026, "m": 12, "d": 1, "min": 600}
    got = js(
        ("checkDaySweeping", [year_round, after, None]),
        ("seasonOver", [year_round, after]),
        ("checkDaySweeping", [seasonal, winter, None]),
        ("seasonOver", [seasonal, winter]),
    )
    assert got == ["nodata", None, "safe", {"y": 2026}]


@needs_node
def test_date_lists_across_a_new_year():
    """A monthly list Jul-Jun is year-round (runs out after June); a Nov-Mar season is over
    until Nov 14 and runs out once that day passes without new dates."""
    span = ",".join(f"{2026 + (m < 7)}-{m:02d}-14" for m in (*range(7, 13), *range(1, 7)))
    winter = "2026-11-14,2026-12-14,2027-01-14,2027-02-14,2027-03-14"
    got = js(
        ("unknownReason", ["DATES:" + span, {"y": 2027, "m": 7, "d": 20, "min": 600}]),
        ("unknownReason", ["DATES:" + winter, {"y": 2027, "m": 7, "d": 20, "min": 600}]),
        ("unknownReason", ["DATES:" + winter, {"y": 2027, "m": 11, "d": 15, "min": 600}]),
    )
    assert got == ["expired", "", "expired"]


@needs_node
def test_a_sweep_after_midnight_is_tonight_not_today():
    """18:30 Tue, Wed 12-6AM: 'today' (move tonight) though Tue's own window is over."""
    entries = [{"code": "W", "time": "12AM-6AM"}, {"code": "T", "time": "12AM-6AM"}]
    tue_evening = now(datetime.date(2026, 11, 17), 18, 30)
    tue_night = now(datetime.date(2026, 11, 17), 3, 0)
    got = js(
        ("checkDaySweeping", [entries, tue_evening, None]),
        ("sweptLaterToday", [entries, tue_evening, None]),
        ("sweptLaterToday", [entries, tue_night, None]),
    )
    assert got == ["today", False, True]


def test_week_starts_on_sunday_in_us_regions():
    """The calendar's weeks start on Sunday in a US region's zone, Monday elsewhere (ISO)."""
    wed = {"y": 2026, "m": 11, "d": 25}
    sun = {"y": 2026, "m": 11, "d": 29}
    got = js(
        ("sundayFirst", ["America/Los_Angeles"]),
        ("sundayFirst", ["Europe/Paris"]),
        ("weekStart", [wed, True]),
        ("weekStart", [wed, False]),
        ("weekColumn", [sun, True]),
        ("weekColumn", [sun, False]),
        ("weekdayOrder", [True]),
    )
    assert got == [
        True,
        False,
        {"y": 2026, "m": 11, "d": 22},
        {"y": 2026, "m": 11, "d": 23},
        0,
        6,
        [6, 0, 1, 2, 3, 4, 5],
    ]


def test_region_clock_read_once_a_minute_stays_exact():
    """The clock kept per zone and minute still gives each instant its zone's wall clock."""
    got = js(
        ("nowForTimeZone", ["America/Chicago", {"$date": "2026-11-24T05:59:30Z"}]),
        ("nowForTimeZone", ["America/Chicago", {"$date": "2026-11-24T06:00:10Z"}]),
        ("nowForTimeZone", ["America/Los_Angeles", {"$date": "2026-11-24T06:00:20Z"}]),
        ("nowForTimeZone", ["America/Chicago", {"$date": "2026-11-24T06:00:50Z"}]),
    )
    assert got == [
        {"y": 2026, "m": 11, "d": 23, "min": 23 * 60 + 59},
        {"y": 2026, "m": 11, "d": 24, "min": 0},
        {"y": 2026, "m": 11, "d": 23, "min": 22 * 60},
        {"y": 2026, "m": 11, "d": 24, "min": 0},
    ]
