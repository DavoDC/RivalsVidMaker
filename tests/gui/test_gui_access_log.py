"""Per-request access log for the GUI: pure ASGI, every path points at pytest's tmp_path, never data/logs/access.jsonl."""
import asyncio
import json
from datetime import datetime
from pathlib import Path

from gui import access_log, security

PORT = 8476
GOOD_HOST = f"127.0.0.1:{PORT}"


def make_scope(method="GET", path="/", headers=(), client=("127.0.0.1", 50000), kind="http"):
    raw = [(b"host", GOOD_HOST.encode())] + [(k.encode(), v.encode()) for k, v in headers]
    scope = {"type": kind, "method": method, "path": path, "headers": raw}
    if client is not None:
        scope["client"] = client
    return scope


def run_stack(scope, path, app=None, body=b""):
    """Run AccessLog(LoopbackGuard(app)) once. Returns (app_calls, sent_messages)."""
    app_calls = []
    sent = []

    async def inner(s, receive, send):
        app_calls.append(s)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    stack = access_log.AccessLog(security.LoopbackGuard(app or inner, lambda: PORT), path=path)
    asyncio.run(stack(scope, receive, send))
    return app_calls, sent


def read_lines(path: Path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_default_path_is_repo_data_logs_access_jsonl():
    assert access_log.DEFAULT_PATH == Path(access_log.__file__).resolve().parents[2] / "data" / "logs" / "access.jsonl"


def test_one_line_per_http_request_with_exact_keys(tmp_path):
    log = tmp_path / "access.jsonl"
    run_stack(make_scope(path="/tab/compile", headers=[("User-Agent", "pytest-agent")]), log)
    lines = read_lines(log)
    assert len(lines) == 1
    assert set(lines[0]) == {"time", "ip", "method", "path", "status", "user_agent"}
    assert lines[0]["method"] == "GET"
    assert lines[0]["path"] == "/tab/compile"
    assert lines[0]["status"] == 200
    assert lines[0]["user_agent"] == "pytest-agent"
    assert lines[0]["ip"] == "127.0.0.1"


def test_time_is_iso8601_with_offset(tmp_path):
    log = tmp_path / "access.jsonl"
    run_stack(make_scope(), log)
    stamp = read_lines(log)[0]["time"]
    parsed = datetime.fromisoformat(stamp)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset() is not None


def test_query_string_never_logged(tmp_path):
    log = tmp_path / "access.jsonl"
    run_stack(make_scope(path="/state.json"), log)
    scope = make_scope(path="/state.json")
    scope["query_string"] = b"token=SECRETVALUE&x=1"
    run_stack(scope, log)
    text = log.read_text(encoding="utf-8")
    assert "SECRETVALUE" not in text
    assert "?" not in json.loads(text.splitlines()[-1])["path"]


def test_body_cookie_and_token_never_logged(tmp_path):
    log = tmp_path / "access.jsonl"
    scope = make_scope(method="POST", path="/api/run", headers=[
        ("Cookie", "session=COOKIEVALUE"),
        ("X-RVM-Token", "TOKENVALUE"),
        ("Authorization", "Bearer AUTHVALUE"),
    ])
    run_stack(scope, log, body=b"BODYVALUE")
    text = log.read_text(encoding="utf-8")
    for secret in ("COOKIEVALUE", "TOKENVALUE", "AUTHVALUE", "BODYVALUE"):
        assert secret not in text


def test_forwarded_for_honoured_only_from_loopback_peer_last_entry(tmp_path):
    log = tmp_path / "access.jsonl"
    scope = make_scope(client=("127.0.0.1", 50000))
    scope["headers"].append((b"x-forwarded-for", b"10.9.9.9, 100.101.102.103"))
    assert access_log.client_ip("127.0.0.1", "10.9.9.9, 100.101.102.103") == "100.101.102.103"
    assert access_log.client_ip("192.0.2.7", "100.101.102.103") == "192.0.2.7"
    assert access_log.client_ip("127.0.0.1", None) == "127.0.0.1"
    assert access_log.client_ip("::1", " 100.64.0.5 ") == "100.64.0.5"


def test_forwarded_for_ignored_from_remote_peer_in_log(tmp_path):
    log = tmp_path / "access.jsonl"
    scope = make_scope(client=("192.0.2.7", 50000))
    scope["headers"].append((b"x-forwarded-for", b"100.101.102.103"))
    run_stack(scope, log)
    assert read_lines(log)[0]["ip"] == "192.0.2.7"


def test_length_caps_applied(tmp_path):
    log = tmp_path / "access.jsonl"
    run_stack(make_scope(path="/" + "p" * 500, headers=[("User-Agent", "u" * 900)]), log)
    rec = read_lines(log)[0]
    assert len(rec["path"]) == access_log.MAX_FIELD
    assert len(rec["user_agent"]) == access_log.MAX_UA


def test_rotation_shifts_and_keeps_three(tmp_path):
    log = tmp_path / "access.jsonl"
    for i in range(12):  # each line is 9 bytes, so a 10-byte cap rotates every second write
        access_log.write(str(log), {"n": i}, cap=10, keep=3)
    assert log.exists()
    assert (tmp_path / "access.jsonl.1").exists()
    assert (tmp_path / "access.jsonl.2").exists()
    assert (tmp_path / "access.jsonl.3").exists()
    assert not (tmp_path / "access.jsonl.4").exists()


def test_status_is_the_guard_refusal_when_guard_refuses(tmp_path):
    log = tmp_path / "access.jsonl"
    app_calls, sent = run_stack(make_scope(), log)
    assert app_calls and sent[0]["status"] == 200
    bad = make_scope(path="/evil")
    bad["headers"] = [(b"host", b"evil.example:8476")]
    app_calls, sent = run_stack(bad, log)
    assert app_calls == []
    assert sent[0]["status"] == 403
    assert read_lines(log)[-1]["status"] == 403


def test_websocket_not_logged(tmp_path):
    log = tmp_path / "access.jsonl"
    run_stack(make_scope(kind="websocket", path="/_nicegui_ws/socket"), log)
    assert read_lines(log) == []


def test_logging_failure_never_breaks_request(tmp_path):
    blocker = tmp_path / "is_a_directory"
    blocker.mkdir()
    app_calls, sent = run_stack(make_scope(), blocker)
    assert len(app_calls) == 1
    assert sent[0]["status"] == 200
    assert sent[1]["body"] == b"ok"


def test_app_exception_is_logged_as_500_and_reraised(tmp_path):
    log = tmp_path / "access.jsonl"

    async def boom(s, receive, send):
        raise RuntimeError("handler failed")

    try:
        run_stack(make_scope(), log, app=boom)
    except RuntimeError:
        pass
    else:
        raise AssertionError("exception was swallowed")
    assert read_lines(log)[0]["status"] == 500
