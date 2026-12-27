"""Logs as JSON lines: the app's own to stderr (journald), one line per request to the
access log (BB_ACCESS_LOG), kept KEEP_DAYS days. scripts/traffic.py reports on it.

A request line never holds a position, address, name, account or token: the query string is
left out but for its region, and a calendar link's path is masked. The IP address is there
only when the request was refused (4xx)."""

import functools
import hashlib
import hmac
import json
import logging
import os
import secrets
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request

from broombuster import config
from broombuster.cities import REGIONS

KEEP_DAYS = 90
MAX_DAY_BYTES = 50_000_000  # a flood stops the day's log here, not the disk
SESSION_COOKIE = "bb_session"  # auth.py sets it

log = logging.getLogger(__name__)
_access = logging.getLogger("broombuster.access")
_RECORD_FIELDS = (
    *("rid", "method", "path", "status", "ms", "region"),
    *("visitor", "signed_in", "country", "ua", "ref", "ip"),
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


class DailyFile(TimedRotatingFileHandler):
    """A new file at midnight; the last KEEP_DAYS are kept, each up to MAX_DAY_BYTES."""

    def __init__(self, path: str) -> None:
        super().__init__(path, when="midnight", backupCount=KEEP_DAYS, encoding="utf-8")
        self._full = False

    def emit(self, record: logging.LogRecord) -> None:
        if not self.shouldRollover(record) and self.stream.tell() >= MAX_DAY_BYTES:
            if not self._full:
                log.warning("access log full for today: %s", self.baseFilename)
            self._full = True
            return
        self._full = False
        super().emit(record)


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
    if path := config.access_log_path():
        _visitor_key()  # made now if missing, not in a request
        file = DailyFile(path)
        file.setFormatter(JsonFormatter())
        _access.handlers, _access.propagate = [file], False


@functools.cache
def _visitor_key() -> bytes:
    """The secret in visitor.key, made there (mode 600) when missing; kept in memory
    without an access log."""
    path = config.access_log_path()
    if path is None:
        return secrets.token_bytes(32)
    file = Path(path).with_name("visitor.key")
    try:
        key = file.read_bytes()
    except FileNotFoundError:
        key = secrets.token_bytes(32)
        with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(key)
    if len(key) != 32:
        raise RuntimeError(f"{file} is not a 32-byte key: delete it to make a new one.")
    return key


def _visitor(client: str, ua: str) -> str:
    """The same for one browser on one network; not reversible without the key."""
    return hmac.new(_visitor_key(), f"{client}|{ua}".encode(), hashlib.sha256).hexdigest()[:12]


def _other_site(request: Request) -> str | None:
    """The host of the site that linked here."""
    try:
        host = urlsplit(request.headers.get("referer", "")).hostname
        own = request.url.hostname
    except ValueError:  # a malformed Referer or Host
        return None
    return host[:100] if host and host != own else None


def log_request(
    request: Request, *, rid: str, path: str, status: int | None, ms: int, ip: str, client: str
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
        "ua": ua[:200],
        "ref": _other_site(request),
        "ip": ip if status and 400 <= status < 500 else None,
    }
    _access.info("request", extra={k: v for k, v in fields.items() if v is not None})
