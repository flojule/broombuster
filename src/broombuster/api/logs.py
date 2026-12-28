"""Logs as JSON lines: the app's own to stderr (journald), one line per request to the
access log beside the database, kept KEEP_DAYS days. scripts/traffic.py reports on it.

A request line identifies no person: no position, address, name, account or token (the query
string is left out but for its region, and a calendar link's path is masked), no IP address
(a refused request keeps its network), and a visitor ID that changes every day."""

import functools
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request

from broombuster import config
from broombuster.cities import REGIONS

KEEP_DAYS = 90
_DAY = "%Y-%m-%d"
MAX_DAY_BYTES = 50_000_000  # a flood stops the day's log here, not the disk
SESSION_COOKIE = "bb_session"  # auth.py sets it
DEVICES = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mozilla/", "Desktop"))
_BOT = re.compile(r"bot\b|crawl|spider|slurp|preview|scan|externalhit|headless", re.I)

log = logging.getLogger(__name__)
_access = logging.getLogger("broombuster.access")
_RECORD_FIELDS = (
    *("rid", "method", "path", "status", "ms", "region"),
    *("visitor", "signed_in", "country", "agent", "ref", "net"),
)


class JsonFormatter(logging.Formatter):
    """One JSON object per line, so the logs can be filtered with jq."""

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        out.update({k: getattr(record, k) for k in _RECORD_FIELDS if hasattr(record, k)})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


class DailyFile(logging.Handler):
    """access-<date>.jsonl in a folder, one a day of up to MAX_DAY_BYTES; those older than
    KEEP_DAYS are deleted at startup and at each new day."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self._folder, self._day, self._file = Path(folder), "", None
        self._open(time.strftime(_DAY))

    def _open(self, day: str) -> None:
        file = (self._folder / f"access-{day}.jsonl").open("a", encoding="utf-8")
        self.close()
        self._file, self._day, self._full = file, day, False
        oldest = time.strftime(_DAY, time.localtime(time.time() - KEEP_DAYS * 86400))
        for f in self._folder.glob("access-*.jsonl"):
            if f.name < f"access-{oldest}.jsonl":
                f.unlink()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            day = time.strftime(_DAY, time.localtime(record.created))
            if day != self._day:
                self._open(day)
            if self._file.tell() < MAX_DAY_BYTES:
                self._file.write(self.format(record) + "\n")
                self._file.flush()
            elif not self._full:
                self._full = True
                log.warning("access log full for today: %s", self._file.name)
        except Exception:  # a full disk must not fail the request
            self.handleError(record)

    def close(self) -> None:
        if self._file:
            self._file.close()
        super().close()


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # Our request log replaces uvicorn's access log; uvicorn's own loggers keep
    # their handlers, so route them through the JSON one too.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers, lg.propagate = [], True
    if folder := config.access_log_dir():
        _access.handlers, _access.propagate = [DailyFile(folder)], False


@functools.lru_cache(maxsize=1)
def _day_key(day: str) -> bytes:
    """The day's secret, in memory only: once it is gone, no visitor ID can be traced back."""
    return secrets.token_bytes(32)


def _visitor(client: str, ua: str) -> str:
    """The same for one browser on one network, until midnight or a restart."""
    key = _day_key(time.strftime(_DAY))
    return hmac.new(key, f"{client}|{ua}".encode(), hashlib.sha256).hexdigest()[:12]


def _agent(ua: str) -> str:
    """A browser's kind of device; a program's own name."""
    if _BOT.search(ua):
        return ua[:200]
    return next((name for sign, name in DEVICES if sign in ua), ua[:200])


def _network(client: str) -> str | None:
    """The IPv4 /24 or IPv6 /48 the client is in: enough to look up or block, not one home."""
    try:
        net = ipaddress.ip_network(client)
    except ValueError:
        return None
    return str(net.supernet(new_prefix=24 if net.version == 4 else 48))


def _other_site(request: Request) -> str | None:
    """The host of the site that linked here."""
    try:
        host = urlsplit(request.headers.get("referer", "")).hostname
        own = request.url.hostname
    except ValueError:  # a malformed Referer or Host
        return None
    return host[:100] if host and host != own else None


def log_request(
    request: Request, *, rid: str, path: str, status: int | None, ms: int, client: str
) -> None:
    """One line; `client` is the network a limit counts against (web.client_key)."""
    ua = request.headers.get("user-agent", "")
    region = request.query_params.get("region")
    fields = {
        "rid": rid,
        "method": request.method[:10],
        "path": path[:200],
        "status": status,
        "ms": ms,
        "region": region if region in REGIONS else None,
        "visitor": _visitor(client, ua),
        "signed_in": SESSION_COOKIE in request.cookies,
        "country": request.headers.get("cf-ipcountry", "")[:2] or None,
        "agent": _agent(ua),
        "ref": _other_site(request),
        "net": _network(client) if status and 400 <= status < 500 else None,
    }
    _access.info("request", extra={k: v for k, v in fields.items() if v is not None})
