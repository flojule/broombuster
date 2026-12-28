"""The calendar subscription feed (iCalendar, RFC 5545): an account's cars' street
sweeping, its homes' trash pickups and the no-sweep holidays of those cities, for
the next DAYS days. Each sweep has two reminders: the evening before and an hour before
(TIMED_ALARMS), so a car parked late still gets one. Web Push (api/push.py) sends the
same sweeps and pickups at times each person picks."""

import datetime
from collections.abc import Callable
from typing import NamedTuple
from zoneinfo import ZoneInfo

from broombuster import holidays, normalize, schedule, trash
from broombuster.cities import REGIONS, city_for_point, region_for_point

DAYS = 365


def _city_guess(lat: float, lon: float) -> str:
    return city_for_point(lat, lon, region_for_point(lat, lon))


TRASH_LOOKUPS = 3  # uncached ReCollect lookups per feed; other homes use cached answers
PRODID = "-//BroomBuster//Sweeping calendar//EN"


class CarSpot(NamedTuple):
    """What /check knows about where a car is."""

    region: str
    city: str
    address: str
    entries: dict  # {"even": [[code, desc, time]], "odd": [...]}
    labels: tuple[str, str]  # the sides' names (even, odd): "North", "Even", ...


# Reminders before a timed sweep (the evening before, an hour before) and an all-day one
# (7PM the evening before, 6AM that day), from its start (an all-day one: its midnight).
_H = datetime.timedelta(hours=1)
TIMED_ALARMS = (-12 * _H, -_H)
DAY_ALARMS = (-5 * _H, 6 * _H)


class Sweep(NamedTuple):
    """One sweep of a car's street (both sides at once, or one)."""

    uid: str
    car_id: str
    car_name: str
    day: datetime.date
    start: datetime.datetime  # local; an all-day sweep: its midnight
    end: datetime.datetime | None  # None: all day
    alarms: tuple[datetime.timedelta, ...]  # reminders, from `start`
    where: str  # address, and the side when only one is swept
    when: str  # "8AM–10AM"; "" all day
    address: str


def _esc(text: str) -> str:
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


def _fold(line: str) -> str:
    """Lines longer than 75 octets continue on the next line after a space."""
    out, raw = [], line.encode()
    while len(raw) > 75:
        cut = 75
        while cut and (raw[cut] & 0xC0) == 0x80:  # don't split a UTF-8 sequence
            cut -= 1
        out.append(raw[:cut].decode())
        raw = b" " + raw[cut:]
    out.append(raw.decode())
    return "\r\n".join(out)


def _at(day: datetime.date, minutes: int, tz) -> datetime.datetime:
    """Local wall time `minutes` after midnight of `day` (1440: the next midnight)."""
    return datetime.datetime.combine(day, datetime.time(), tz) + datetime.timedelta(minutes=minutes)


def _utc(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")


def _trigger(offset: datetime.timedelta) -> str:
    """An alarm offset as an iCalendar duration in whole hours: "-PT12H"."""
    hours = round(offset / _H)
    return f"{'-' if hours < 0 else ''}PT{abs(hours)}H"


def _event(
    uid: str,
    summary: str,
    start,
    end,
    stamp: str,
    alarms: tuple[datetime.timedelta, ...],
    description: str = "",
    location: str = "",
) -> list[str]:
    """One VEVENT; start/end are dates (all-day) or aware datetimes."""
    if isinstance(start, datetime.datetime):
        when = [f"DTSTART:{_utc(start)}", f"DTEND:{_utc(end)}"]
    else:
        when = [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"]
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        *when,
        f"SUMMARY:{_esc(summary)}",
        "TRANSP:TRANSPARENT",
    ]
    if description:
        lines.append(f"DESCRIPTION:{_esc(description)}")
    if location:
        lines.append(f"LOCATION:{_esc(location)}")
    for alarm in alarms:
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_esc(summary)}",
            f"TRIGGER:{_trigger(alarm)}",
            "END:VALARM",
        ]
    lines.append("END:VEVENT")
    return lines


def build(
    prefs: dict,
    locate: Callable[[float, float], CarSpot | None],
    now: datetime.datetime | None = None,
    *,
    days: int = DAYS,
    city_of: Callable[[float, float], str] = _city_guess,
) -> str:
    """The feed for an account's prefs ({"cars": [...], "homes": [...]}); `locate`
    resolves a car's position like /check. A car's side is the one its owner picked
    ("side"), else both. `city_of` gives a home's city (default: guessed from the bboxes)."""
    now = now or datetime.datetime.now(datetime.UTC)
    stamp = _utc(now)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:BroomBuster",
        "X-PUBLISHED-TTL:PT6H",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
    ]
    cities_seen: dict[str, str] = {}  # city -> region, for the holidays
    for sw in sweeps(prefs, locate, now, days=days, seen=cities_seen):
        summary = f"Move {sw.car_name}: street sweeping"
        if sw.end is None:
            span = (sw.day, sw.day + datetime.timedelta(days=1))
        else:
            span = (sw.start, sw.end)
        desc = f"{sw.where}, {sw.when}" if sw.when else sw.where
        lines += _event(sw.uid, summary, *span, stamp, sw.alarms, desc, sw.address)

    for pk in pickups(prefs, now, city_of=city_of):
        lines += _event(
            pk.uid,
            f"{pk.label} · trash day: {', '.join(pk.streams).lower()}",
            pk.day,
            pk.day + datetime.timedelta(days=1),
            stamp,
            DAY_ALARMS[:1],
            location=pk.address,
        )

    for city, region in cities_seen.items():
        today = now.astimezone(ZoneInfo(REGIONS[region]["tz"])).date()
        last = today + datetime.timedelta(days=days)
        for day, h in sorted(holidays.for_city(city).items()):
            kind = next((k for k in _NO_SWEEP if k in h["suspends"]), None)
            if kind and today <= day <= last:
                uid = f"holiday-{city}-{day:%Y%m%d}@broombuster"
                next_day = day + datetime.timedelta(days=1)
                lines += _event(uid, _NO_SWEEP[kind] + h["name"], day, next_day, stamp, ())

    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


def sweeps(
    prefs: dict,
    locate: Callable[[float, float], CarSpot | None],
    now: datetime.datetime,
    *,
    days: int = DAYS,
    seen: dict | None = None,
):
    """The sweeps of an account's cars from today for `days` days, in each car's city
    clock. A car's side is the one its owner picked ("side"), else both. `seen` collects
    city -> region of the cars."""
    for car in prefs.get("cars") or []:
        spot = locate(car["lat"], car["lon"])
        if spot is None:
            continue
        if seen is not None:
            seen[spot.city] = spot.region
        tz = ZoneInfo(REGIONS[spot.region]["tz"])
        today = now.astimezone(tz).date()
        entries = spot.entries
        if car.get("side") in ("even", "odd"):
            entries = {car["side"]: entries.get(car["side"], [])}
        name = car.get("name") or "Car"
        days_ = schedule.sweep_days(
            entries, spot.city, today, today + datetime.timedelta(days=days)
        )
        for day, items in days_:
            sides_at: dict[str, list[str]] = {}  # time -> sides swept then: one sweep each
            for side, time in items:
                sides_at.setdefault(time, []).append(side)
            for time, sides in sides_at.items():
                side = sides[0] if len(set(sides)) == 1 else "both"
                where = spot.address
                if side != "both":
                    where += f", {spot.labels[side == 'odd']} side"
                w = schedule.time_window(time)
                uid = f"sweep-{car['id']}-{day:%Y%m%d}-{side}-{w[0] if w else 'day'}@broombuster"
                if w:
                    end_day = day + datetime.timedelta(days=1) if w[1] <= w[0] else day
                    yield Sweep(
                        uid,
                        car["id"],
                        name,
                        day,
                        _at(day, w[0], tz),
                        _at(end_day, w[1], tz),
                        TIMED_ALARMS,
                        where,
                        normalize.time_display(time),
                        spot.address,
                    )
                else:
                    yield Sweep(
                        uid,
                        car["id"],
                        name,
                        day,
                        _at(day, 0, tz),
                        None,
                        DAY_ALARMS,
                        where,
                        "",
                        spot.address,
                    )


class Pickup(NamedTuple):
    """One trash pickup day at a home."""

    uid: str
    home_id: str
    label: str  # "Home", "Home 2"
    day: datetime.date
    start: datetime.datetime  # its local midnight
    streams: list[str]  # "Garbage", "Recycling", ...
    address: str


def pickups(
    prefs: dict,
    now: datetime.datetime,
    *,
    lookups: int = TRASH_LOOKUPS,
    city_of: Callable[[float, float], str] = _city_guess,
):
    """The trash pickups at an account's homes, by day, in each home's city clock.
    `city_of` gives a home's city. At most `lookups` uncached ReCollect lookups; other
    homes use cached answers."""
    homes = prefs.get("homes") or []
    for i, home in enumerate(homes):
        region = region_for_point(home["lat"], home["lon"])
        if region is None:
            continue
        tz = ZoneInfo(REGIONS[region]["tz"])
        city = city_of(home["lat"], home["lon"])
        today = now.astimezone(tz).date()
        args = (city, home.get("address") or "", today, home.get("collection_day"))
        picks = trash.pickups(*args, network=False)
        if picks is None and lookups > 0:
            lookups -= 1
            picks = trash.pickups(*args)
        by_day: dict[str, list[str]] = {}
        for stream, dates in (picks or {}).items():
            for iso in dates:
                by_day.setdefault(iso, []).append(stream)
        for iso, streams in sorted(by_day.items()):
            day = datetime.date.fromisoformat(iso)
            yield Pickup(
                f"trash-{home['id']}-{day:%Y%m%d}@broombuster",
                home["id"],
                "Home" if len(homes) == 1 else f"Home {i + 1}",
                day,
                _at(day, 0, tz),
                streams,
                home.get("address") or "",
            )


_NO_SWEEP = {"sweeping": "No street sweeping: ", "sweeping_day": "No daytime street sweeping: "}
