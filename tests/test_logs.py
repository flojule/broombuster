"""The access log (api/logs.py): what a line holds, its daily cap, the limit on probing, and
the traffic report (scripts/traffic.py)."""

import json
import logging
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
    path = tmp_path / "access.jsonl"
    monkeypatch.setenv("BB_ACCESS_LOG", str(path))
    logs._visitor_key.cache_clear()
    handler = logs.DailyFile(str(path))
    handler.setFormatter(logs.JsonFormatter())
    monkeypatch.setattr(logs._access, "handlers", [handler])
    monkeypatch.setattr(logs._access, "propagate", False)
    monkeypatch.setattr(logs._access, "level", logging.INFO)
    logs._access.manager._clear_cache()
    yield lambda: [json.loads(x) for x in path.read_text().splitlines()]
    handler.close()
    logs._visitor_key.cache_clear()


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
    assert "ip" not in ok and "ip" not in page and "ref" not in page
    assert bad["status"] == 422 and bad["ip"] == "203.0.113.9" and "region" not in bad
    assert cal["path"] == "/api/calendar/…" and big["status"] == 413
    text = json.dumps([ok, bad, cal, big, page])
    assert not any(s in text for s in ("private", "secret", "q=me"))


def test_a_visitor_is_one_browser_on_one_network(access_log):
    for c in (_from("2001:db8::1"), _from("2001:db8::2"), _from("2001:db8:0:1::1")):
        c.get("/health")
    _from("2001:db8::1", **{"user-agent": "Other"}).get("/health")
    a, same, network, browser = (r["visitor"] for r in access_log())
    assert a == same and len({a, network, browser}) == 3


def test_a_flood_stops_the_days_log_not_the_disk(access_log, monkeypatch, caplog):
    monkeypatch.setattr(logs, "MAX_DAY_BYTES", 500)
    c = _from("203.0.113.9")
    for _ in range(10):
        c.get("/health")
    assert 0 < len(access_log()) < 5
    assert caplog.text.count("access log full") == 1


def test_a_client_probing_for_pages_is_refused_everything(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT", True)
    monkeypatch.setattr(web, "_limiter", web.RateLimiter())
    monkeypatch.setattr(web, "MISS_LIMIT", 3)
    prober, other = _from("203.0.113.9"), _from("203.0.113.10")
    assert [prober.get(f"/{i}.php").status_code for i in range(5)] == [404] * 3 + [429] * 2
    assert prober.get("/health").status_code == 429
    assert other.get("/health").status_code == 200


def _rows(visitor, *requests, ua="Mozilla/5.0 (iPhone)", **more):
    now = datetime.now(UTC)
    for method, path, status in requests:
        r = {"visitor": visitor, "method": method, "path": path, "status": status, "ua": ua}
        yield {"at": now, "signed_in": False, **r, **more}


def test_the_report_tells_people_from_bots_and_probers(capsys):
    loaded = (("GET", "/", 200), ("GET", "/api/cities", 200))
    rows = [
        *_rows("a", *loaded, ("POST", "/api/check", 200), ("GET", "/favicon.ico", 404)),
        *_rows("b", ("GET", "/", 200), ua="Mozilla/5.0"),  # reads the page, runs no script
        *_rows("c", *loaded, ua="Googlebot/2.1 \x1b[31m"),
        *_rows("d", *((("GET", f"/{i}.php", 404)) for i in range(3)), ip="203.0.113.9"),
        *_rows("e", ("GET", "/api/calendar/…", 200), ua="Google-Calendar"),
    ]
    traffic.report(rows)
    out = capsys.readouterr().out
    lines = [line.split() for line in out.splitlines()]
    assert ["person", "1", "4"] in lines and ["bot", "2", "3"] in lines
    assert ["prober", "1", "3"] in lines and ["calendar", "app", "1", "1"] in lines
    assert ["Check", "a", "car", "1", "1"] in lines
    assert any(line[:3] == ["203.0.113.9", "?", "3"] for line in lines)
    assert "\x1b" not in out  # a visitor's text cannot drive the terminal
