"""Traffic report from the access log: who comes, what for, and who probes.

On the server: python3 scripts/traffic.py [--days 7] [/var/lib/broombuster/access.jsonl]
Standard library only. A visitor is one browser on one network, so a phone that moves between
Wi-Fi and mobile data counts more than once."""

import argparse
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

LOG = "/var/lib/broombuster/access.jsonl"
TOP = 10

# What a request is for: the first match of (method, path) on a request that succeeded.
PURPOSES = (
    ("Open the app", r"GET /"),
    ("Read a street", r"GET /api/rules"),
    ("Search an address", r"GET /api/geocode"),
    ("Check a car", r"POST /api/check"),
    ("Check a home", r"POST /api/check-home"),
    ("Weather alerts", r"GET /api/alerts"),
    ("Save, synced", r"PUT /api/me/prefs"),
    ("Calendar feed", r"GET /api/calendar/.*"),
    ("Turn on reminders", r"POST /api/push"),
    ("Sign up", r"POST /auth/passkey/register/verify"),
    ("Sign in", r"POST /auth/passkey/login/verify"),
    ("Invite", r"POST /api/me/invite"),
)
BOT = re.compile(
    r"bot|crawl|spider|slurp|preview|scan|curl|wget|python|go-http|java/|headless", re.I
)
# Files browsers and phones ask any site for.
HARMLESS = re.compile(r"/favicon\.ico|/apple-touch-icon[\w-]*\.png|/robots\.txt|/\.well-known/.*")
REFUSALS = ("not found", "too many", "sign-in", "other")
DEVICES = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"))


def read(log: Path, since: datetime) -> Iterator[dict]:
    """The requests since then, in the day files that can hold some."""
    for f in sorted(log.parent.glob(log.name + "*")):
        if f.stat().st_mtime < since.timestamp():
            continue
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
    """person, bot, calendar app or prober, from all of a visitor's requests."""
    paths = {r["path"] for r in rows}
    if sum(map(missed, rows)) >= 3:
        return "prober"
    if all(p.startswith("/api/calendar/") for p in paths):
        return "calendar app"
    # The page's own script asks for /api/cities: a crawler that only reads pages does not.
    if BOT.search(rows[0].get("ua", "")) or "/api/cities" not in paths:
        return "bot"
    return "person"


def device(ua: str) -> str:
    return next((name for name, sign in DEVICES if sign in ua), "Desktop")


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
    seen_on = Counter(v for vs in days.values() for v in vs)
    print(f"  back on another day: {sum(n > 1 for n in seen_on.values())} of {len(people)}")

    uses = []
    for name, pattern in PURPOSES:
        hits = [
            v
            for v, rs in people.items()
            for r in rs
            if (r.get("status") or 500) < 400
            and re.fullmatch(pattern, f"{r['method']} {r['path']}")
        ]
        uses.append((name, len(set(hits)), len(hits)))
    table("What people do", ("purpose", "people", "times"), uses)

    table("Regions", ("region", "people"), visitors_by(people, lambda r: r.get("region")))
    table("Countries", ("country", "people"), visitors_by(people, lambda r: r.get("country")))
    table("Coming from", ("site", "people"), visitors_by(people, lambda r: r.get("ref")))
    table("Devices", ("device", "people"), visitors_by(people, lambda r: device(r.get("ua", ""))))
    table("Bots", ("browser", "visitors"), visitors_by(kinds["bot"], lambda r: r.get("ua")))

    every = [r for rs in by_visitor.values() for r in rs]
    misses = Counter(r["path"] for r in every if missed(r))
    table("Pages probed", ("path", "requests"), misses.most_common(TOP))
    refused: dict[str, list[dict]] = defaultdict(list)
    for r in every:
        if "ip" in r and not HARMLESS.fullmatch(r["path"]):
            refused[r["ip"]].append(r)
    worst = []
    for ip, rs in sorted(refused.items(), key=lambda kv: -len(kv[1]))[:TOP]:
        why = Counter(refusal(r) for r in rs)
        last = max(r["at"] for r in rs).strftime("%Y-%m-%d %H:%M")
        worst.append((ip, rs[-1].get("country", "?"), *(why[w] for w in REFUSALS), last))
    table("Refused, by address", ("address", "country", *REFUSALS, "last"), worst)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("log", nargs="?", type=Path, default=Path(LOG))
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()
    if not args.log.exists():
        ap.error(f"no access log at {args.log}")
    since = datetime.now(UTC) - timedelta(days=args.days)
    print(f"Last {args.days} days, {args.log}")
    report(read(args.log, since))


if __name__ == "__main__":
    main()
