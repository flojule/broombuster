"""Traffic report from the access log: who comes, what for, and who probes.

On the server: python3 scripts/traffic.py [--days 7] [folder]
Standard library only. A visitor is one browser on one network for one day, so the same person
counts again the next day, or on moving between Wi-Fi and mobile data."""

import argparse
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

LOGS = "/var/lib/broombuster"  # access-<date>.jsonl, by api/logs.py
TOP = 10

# What a request that succeeded was for, by its method and path.
PURPOSES = (
    ("Open the app", r"GET /"),
    ("Read a street", r"GET /api/rules"),
    ("Search an address", r"GET /api/geocode"),
    ("Check a car", r"POST /api/check"),
    ("Check a home", r"POST /api/check-home"),
    ("Weather alerts", r"GET /api/alerts"),
    ("Save, synced", r"PUT /api/me/prefs"),
    ("Calendar feed", r"GET /api/calendar/.*"),  # by a calendar app
    ("Turn on reminders", r"POST /api/push"),
    ("Sign up", r"POST /auth/passkey/register/verify"),
    ("Sign in", r"POST /auth/passkey/login/verify"),
    ("Invite", r"POST /api/me/invite"),
)
CALENDAR = r"/api/calendar/.*"
# Files browsers and phones ask any site for, and calendar links since revoked.
HARMLESS = re.compile(
    r"/favicon\.ico|/apple-touch-icon[\w-]*\.png|/robots\.txt|/\.well-known/.*|" + CALENDAR
)
REFUSALS = ("not found", "too many", "sign-in", "other")
DEVICES = ("iPhone", "iPad", "Android", "Desktop")  # what api/logs.py calls a browser


def read(folder: Path, since: datetime) -> Iterator[dict]:
    """The requests since then, in the day files that can hold some."""
    first = f"access-{since.astimezone().date()}.jsonl"
    for f in sorted(f for f in folder.glob("access-*.jsonl") if f.name >= first):
        with f.open(encoding="utf-8") as lines:
            for n, line in enumerate(lines, 1):
                try:
                    r = json.loads(line)
                    r["at"] = datetime.fromisoformat(r["ts"])
                except ValueError:
                    print(f"{f.name}:{n}: unreadable line skipped")  # cut by a power loss
                    continue
                if r["at"] >= since:
                    yield r


def missed(r: dict) -> bool:
    """A page that does not exist here, which a visitor following links never asks for."""
    return r.get("status") in (404, 405) and not HARMLESS.fullmatch(r["path"])


def refusal(r: dict) -> str:
    """Which of REFUSALS a 4xx request was."""
    if missed(r):
        return "not found"
    if r["status"] == 429:
        return "too many"
    return "sign-in" if r["path"].startswith("/auth/") else "other"


def kind(rows: list[dict]) -> str:
    """person, bot, calendar app or prober, from all of a visitor's requests that day."""
    if sum(map(missed, rows)) >= 3:
        return "prober"
    if all(re.fullmatch(CALENDAR, r["path"]) for r in rows):
        return "calendar app"
    # The page's own script calls the API: a crawler that only reads pages does not.
    calls = any(r["path"].startswith("/api/") and (r.get("status") or 500) < 400 for r in rows)
    return "person" if calls and rows[0]["agent"] in DEVICES else "bot"


def table(title: str, head: Iterable[str], rows: Iterable[Iterable]) -> None:
    # Visitors write some of these values: non-ASCII and control characters are escaped.
    cells = [[str(c).encode("unicode_escape").decode()[:70] for c in row] for row in rows]
    print(f"\n{title}")
    if not cells:
        print("  none")
        return
    cells.insert(0, list(head))
    widths = [max(map(len, col)) for col in zip(*cells, strict=True)]
    for row in cells:
        print("  " + "  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip())


def visitors_by(visitors: dict[str, list[dict]], key) -> list[tuple[str, int]]:
    """How many visitors have each value of key(request); None is left out."""
    count: Counter[str] = Counter()
    for rows in visitors.values():
        count.update({key(r) for r in rows} - {None})
    return count.most_common(TOP)


def report(rows: Iterable[dict]) -> None:
    by_visitor: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_visitor[r["visitor"]].append(r)
    kinds: dict[str, dict[str, list[dict]]] = defaultdict(dict)
    for v, rs in by_visitor.items():
        kinds[kind(rs)][v] = rs
    people = kinds["person"]

    summary = [(k, len(vs), sum(map(len, vs.values()))) for k, vs in sorted(kinds.items()) if vs]
    table("Visitors", ("kind", "visitors", "requests"), summary)

    days: dict[str, set[str]] = defaultdict(set)
    signed_in: dict[str, set[str]] = defaultdict(set)
    for v, rs in people.items():
        for r in rs:
            day = r["at"].date().isoformat()
            days[day].add(v)
            if r["signed_in"]:
                signed_in[day].add(v)
    per_day = [(d, len(vs), len(signed_in[d])) for d, vs in sorted(days.items())]
    table("People per day", ("day", "people", "signed in"), per_day)

    uses = []
    for name, pattern in PURPOSES:
        hits = [
            v
            for v, rs in (people | kinds["calendar app"]).items()
            for r in rs
            if (r.get("status") or 500) < 400
            and re.fullmatch(pattern, f"{r['method']} {r['path']}")
        ]
        uses.append((name, len(set(hits)), len(hits)))
    table("What people do", ("purpose", "visitors", "times"), uses)

    table("Regions", ("region", "people"), visitors_by(people, lambda r: r.get("region")))
    table("Countries", ("country", "people"), visitors_by(people, lambda r: r.get("country")))
    table("Coming from", ("site", "people"), visitors_by(people, lambda r: r.get("ref")))
    table("Devices", ("device", "people"), visitors_by(people, lambda r: r["agent"]))
    table("Bots", ("program", "visitors"), visitors_by(kinds["bot"], lambda r: r["agent"]))

    every = [r for rs in by_visitor.values() for r in rs]
    misses = Counter(r["path"] for r in every if missed(r))
    table("Pages probed", ("path", "requests"), misses.most_common(TOP))
    refused: dict[str, list[dict]] = defaultdict(list)
    for r in every:
        if "net" in r and not HARMLESS.fullmatch(r["path"]):
            refused[r["net"]].append(r)
    worst = []
    for net, rs in sorted(refused.items(), key=lambda kv: -len(kv[1]))[:TOP]:
        why = Counter(refusal(r) for r in rs)
        last = max(r["at"] for r in rs).strftime("%Y-%m-%d %H:%M")
        worst.append((net, rs[-1].get("country", "?"), *(why[w] for w in REFUSALS), last))
    table("Refused, by network", ("network", "country", *REFUSALS, "last"), worst)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("folder", nargs="?", type=Path, default=Path(LOGS))
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()
    if not any(args.folder.glob("access-*.jsonl")):
        ap.error(f"no access log in {args.folder}")
    since = datetime.now(UTC) - timedelta(days=args.days)
    print(f"Last {args.days} days, {args.folder}")
    report(read(args.folder, since))


if __name__ == "__main__":
    main()
