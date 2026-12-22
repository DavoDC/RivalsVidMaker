"""Per-request access log for the local GUI server: one JSON line per HTTP request in data/logs/access.jsonl.

Fields: time (ISO 8601 with offset), ip, method, path (no query string), status, user_agent.
Never written: request bodies, cookies, authorization headers, tokens, query strings. Every string is capped (MAX_FIELD for
ip, method and path; MAX_UA for the User-Agent) and JSON-encoded, so a header value cannot forge a field or start a new line.
Client ip: X-Forwarded-For is trusted only when the socket peer is loopback, and then its LAST entry is taken (the same
convention as RaphaelDashboard's access_log.py).
A logging failure is swallowed so it can never break a request.
Rotation: at 20 MB the file moves to .1 and older backups shift up, 3 kept.
Pattern copied from RaphaelDashboard/src/raphael/access_log.py.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = REPO_ROOT / "data" / "logs" / "access.jsonl"
CAP_BYTES = 20 * 1024 * 1024
KEEP = 3
MAX_UA = 300
MAX_FIELD = 200  # ip, method and path are cut to this
LOOPBACK = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
_lock = threading.Lock()


def client_ip(peer, xff):
    """The forwarded client only when the direct peer is loopback: the last X-Forwarded-For entry. Otherwise the peer."""
    if peer in LOOPBACK and xff:
        last = xff.split(",")[-1].strip()
        if last:
            return last
    return peer


def rotate(path, cap=CAP_BYTES, keep=KEEP):
    """Shift path -> .1 -> .2 ... -> .keep once the file reaches cap bytes; the oldest is overwritten."""
    try:
        if os.path.getsize(path) < cap:
            return
    except OSError:
        return
    for i in range(keep, 0, -1):
        src = path if i == 1 else f"{path}.{i - 1}"
        if os.path.exists(src):
            os.replace(src, f"{path}.{i}")


def write(path, rec, cap=CAP_BYTES, keep=KEEP):
    line = json.dumps(rec, ensure_ascii=True, separators=(",", ":")) + "\n"
    with _lock:
        os.makedirs(os.path.dirname(str(path)) or ".", exist_ok=True)
        rotate(path, cap, keep)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)


def _header(scope, name: bytes):
    for key, value in scope.get("headers", []) or []:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def _path(scope):
    return (scope.get("path") or "").split("?", 1)[0].split("#", 1)[0]


def record(path, scope, status):
    """Build one access record from an HTTP scope and the response status, and append it. Never raises."""
    try:
        client = scope.get("client") or ("", 0)
        peer = client[0] if client else ""
        xff = _header(scope, b"x-forwarded-for")
        rec = {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "ip": (client_ip(peer, xff) or "")[:MAX_FIELD],
            "method": (scope.get("method") or "")[:MAX_FIELD],
            "path": _path(scope)[:MAX_FIELD],
            "status": status,
            "user_agent": (_header(scope, b"user-agent") or "")[:MAX_UA],
        }
        write(path, rec)
    except Exception:
        pass


class AccessLog:
    """Pure ASGI middleware: logs one line per HTTP request, after the inner app has finished. Websockets and lifespan
    events are not logged. An exception from the inner app is logged as 500 and re-raised."""

    def __init__(self, app, path=DEFAULT_PATH):
        self.app = app
        self.path = path

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        status = {"code": None}

        async def send_tracked(message):
            if message.get("type") == "http.response.start" and status["code"] is None:
                status["code"] = message.get("status")
            await send(message)

        try:
            await self.app(scope, receive, send_tracked)
        except Exception:
            record(self.path, scope, status["code"] or 500)
            raise
        record(self.path, scope, status["code"] or 500)
