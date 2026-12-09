"""--launch and --stop kill the port owner only when it answers /api/build as RivalsVidMaker.

A fix agent once killed an unknown process on a spare port. Offline: taskkill, /api/build and the
listener are monkeypatched, so nothing is started or killed.
"""
from gui import launcher

OURS = {"line": "RivalsVidMaker abc1234 01/01/2026", "boot_id": "b1"}
FOREIGN = {"line": "OtherApp 9f9f9f9 01/01/2026", "boot_id": "x"}


def _rig(monkeypatch, build, pid):
    """`pid` holds the port until a taskkill names it; `build` is the /api/build answer (None = silent)."""
    calls = {"kill": []}

    def fake_find(port):
        return None if calls["kill"] else pid

    def fake_fetch(port):
        if build is None:
            raise OSError("no answer")
        return build

    def fake_run(cmd, **kw):
        if cmd and cmd[0] == "taskkill":
            calls["kill"].append(cmd)

        class Done:
            stdout = ""
            stderr = ""
            returncode = 0
        return Done()

    monkeypatch.setattr(launcher, "find_listener", fake_find)
    monkeypatch.setattr(launcher, "_fetch_build", fake_fetch)
    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    monkeypatch.setattr(launcher.time, "sleep", lambda s: None)
    monkeypatch.setattr(launcher, "log_line", lambda *a, **k: None)
    return calls


def test_stop_leaves_a_foreign_port_owner_alone(monkeypatch):
    calls = _rig(monkeypatch, FOREIGN, 18156)
    assert launcher.stop(8499) == 1
    assert calls["kill"] == []


def test_stop_leaves_a_silent_port_owner_alone(monkeypatch):
    calls = _rig(monkeypatch, None, 18156)
    assert launcher.stop(8499) == 1
    assert calls["kill"] == []


def test_stop_kills_our_own_instance(monkeypatch):
    calls = _rig(monkeypatch, OURS, 4242)
    assert launcher.stop(8473) == 0
    assert calls["kill"] and calls["kill"][0][:3] == ["taskkill", "/PID", "4242"]


def test_launch_refuses_when_a_foreign_process_holds_the_port(monkeypatch):
    calls = _rig(monkeypatch, FOREIGN, 18156)
    preflights, spawned = [], []

    def no_popen(*a, **k):
        spawned.append(a)
        raise OSError("spawn blocked in test")

    try:
        rc = launcher.launch(8499, [], dialog=False, browser=False, popen=no_popen, listener=lambda port: 18156,
                             preflight_fn=lambda port: preflights.append(port) or [])
    except OSError:
        rc = "spawned"
    assert calls["kill"] == []
    assert spawned == [] and preflights == []
    assert rc not in (0, "spawned")
