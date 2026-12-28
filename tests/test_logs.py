"""The access log (api/logs.py): what a line holds, its daily cap, the limit on probing, and
the traffic report (scripts/traffic.py)."""

import json
import logging
import time
from datetime import UTC, datetime

import pytest
import traffic
from fastapi.testclient import TestClient

from broombuster.api import logs, web
from broombuster.api.app import app


def _from(ip, **headers):
    """A client behind the tunnel with this visitor IP."""
    tunnel = TestClient(app, client=("127.0.0.1", 50000))
    tunnel.headers.update({"cf-connecting-ip": ip, "user-agent": "Test", **headers})
    return tunnel


@pytest.fixture
def access_log(tmp_path, monkeypatch):
    """The access log in a file, as on the server; calling it reads the lines."""
    handler = logs.DailyFile(str(tmp_path))
    monkeypatch.setattr(logs._access, "handlers", [handler])
    monkeypatch.setattr(logs._access, "propagate", False)
    logs._access.setLevel(logging.INFO)
    yield lambda: [json.loads(x) for f in tmp_path.iterdir() for x in f.read_text().splitlines()]
    logs._access.setLevel(logging.NOTSET)
    handler.close()


def test_a_line_tells_the_purpose_but_not_the_place_or_person(access_log):
    c = _from("203.0.113.9", **{"cf-ipcountry": "US", "referer": "https://news.example/a?q=me"})
    c.get("/api/closures?region=bay_area")
    c.get("/api/geocode?q=&region=somewhere%20private")
    c.get("/api/calendar/secret-token.ics")
    c.post("/api/check", content=b"x" * (web.MAX_BODY_BYTES + 1))
    c.get("/", headers={"referer": "http://["})
    ok, bad, cal, big, page = access_log()
    assert (ok["path"], ok["status"], ok["region"]) == ("/api/closures", 200, "bay_area")
    assert (ok["country"], ok["ref"], ok["signed_in"]) == ("US", "news.example", False)
    assert "net" not in ok and "net" not in page and "ref" not in page
    assert bad["status"] == 422 and bad["net"] == "203.0.113.0/24" and "region" not in bad
    assert cal["path"] == "/api/calendar/…" and big["status"] == 413
    text = json.dumps([ok, bad, cal, big, page])
    assert not any(s in text for s in ("private", "secret", "q=me", "203.0.113.9"))


def test_a_visitor_is_one_browser_on_one_network(access_log):
    for c in (_from("2001:db8::1"), _from("2001:db8::2"), _from("2001:db8:0:1::1")):
        c.get("/health")
    _from("2001:db8::1", **{"user-agent": "Other"}).get("/health")
    a, same, network, browser = (r["visitor"] for r in access_log())
    assert a == same and len({a, network, browser}) == 3


def test_a_visitor_id_does_not_outlive_its_day(monkeypatch):
    def visitor(day):
        monkeypatch.setattr(logs.time, "strftime", lambda _: day)
        return logs._visitor("203.0.113.9", "Test")

    first, same, next_day = visitor("2026-12-27"), visitor("2026-12-27"), visitor("2026-12-28")
    assert first == same and len({first, next_day, visitor("2026-12-27")}) == 3  # the key is gone


def test_a_browser_is_logged_as_its_device_and_a_refusal_as_its_network():
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15"
    google = "Mozilla/5.0 (Linux; Android 6.0.1) (compatible; Googlebot/2.1)"
    names = [logs._agent(ua) for ua in (iphone, "Mozilla/5.0 (X11)", google, "curl/8", "")]
    assert names == ["iPhone", "Desktop", google, "curl/8", ""]
    nets = [logs._network(web.client_key(ip)) for ip in ("198.51.100.7", "2001:db8:1:2::3", "?")]
    assert nets == ["198.51.100.0/24", "2001:db8:1::/48", None]


def test_a_flood_stops_the_days_log_not_the_disk(access_log, monkeypatch, caplog):
    monkeypatch.setattr(logs, "MAX_DAY_BYTES", 500)
    c = _from("203.0.113.9")
    for _ in range(10):
        c.get("/health")
    assert 0 < len(access_log()) < 5
    assert caplog.text.count("access log full") == 1


def test_each_day_has_its_file_and_old_ones_are_deleted(tmp_path):
    for day in ("2020-01-01", time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))):
        (tmp_path / f"access-{day}.jsonl").write_text("{}\n")
    handler = logs.DailyFile(str(tmp_path))  # at startup
    assert len(list(tmp_path.iterdir())) == 2  # yesterday's and today's
    (tmp_path / "access-2020-01-01.jsonl").write_text("{}\n")
    record = logging.makeLogRecord({"msg": "request", "created": time.time() + 86400})
    handler.emit(record)  # at a new day
    handler.close()
    files = sorted(tmp_path.iterdir())
    assert len(files) == 3 and json.loads(files[-1].read_text())["msg"] == "request"


def test_a_client_probing_for_pages_is_refused_everything_for_a_minute(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(web.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(web, "RATE_LIMIT", True)
    monkeypatch.setattr(web, "_limiter", web.RateLimiter())
    monkeypatch.setattr(web, "MISS_LIMIT", 3)
    prober, other = _from("203.0.113.9"), _from("203.0.113.10")
    for i in range(3):
        assert prober.get(f"/{i}.php").status_code == 404
        now[0] += 25
    script = "/js/app.js?v=" + web._current_version("/js/app.js")
    refused = prober.get(script)
    assert refused.status_code == 429 and refused.headers["cache-control"] == "no-store"
    assert "immutable" in other.get(script).headers["cache-control"]
    now[0] += 30  # 55 s after the last miss
    assert prober.get("/health").status_code == 429
    now[0] += 6
    assert prober.get("/health").status_code == 200


def _rows(visitor, *requests, agent="iPhone", **more):
    now = datetime.now(UTC)
    for method, path, status in requests:
        r = {"visitor": visitor, "method": method, "path": path, "status": status, "agent": agent}
        yield {"at": now, "signed_in": False, **r, **more}


def test_the_report_tells_people_from_bots_and_probers(capsys):
    loaded = (("GET", "/", 200), ("GET", "/api/cities", 200))
    rows = [
        *_rows("a", *loaded, ("POST", "/api/check", 200), ("GET", "/favicon.ico", 404)),
        *_rows("b", ("GET", "/", 200), agent="Desktop"),  # reads the page, runs no script
        *_rows("c", *loaded, agent="Googlebot/2.1 \x1b[31m"),
        *_rows("d", *((("GET", f"/{i}.php", 404)) for i in range(3)), net="203.0.113.0/24"),
        *_rows("e", ("GET", "/api/calendar/…", 200), agent="Google-Calendar"),
        *_rows("f", *[("GET", "/api/calendar/…", 404)] * 4, agent="iOS/18 dataaccessd"),  # revoked
        *_rows("g", ("GET", "/api/rules", 200)),  # the open app, on another network
    ]
    traffic.report(rows)
    out = capsys.readouterr().out
    lines = [line.split() for line in out.splitlines()]
    assert ["person", "2", "5"] in lines and ["bot", "2", "3"] in lines
    assert ["prober", "1", "3"] in lines and ["calendar", "app", "2", "5"] in lines
    assert ["Check", "a", "car", "1", "1"] in lines and ["Calendar", "feed", "1", "1"] in lines
    assert any(line[:3] == ["203.0.113.0/24", "?", "3"] for line in lines)
    assert "\x1b" not in out  # a visitor's text cannot drive the terminal
