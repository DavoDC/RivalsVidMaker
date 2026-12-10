"""capture writes a manifest.json per scenario folder: the build sha, the dirty flag, the time and
exactly the shots this run wrote. No browser, no server: the browser is faked."""
import json

from gui import capture


class FakeBrowser:
    def visit(self, url, png, width, tab, height=900, eval_js=None):
        png.write_bytes(b"png")
        return ("<html></html>", "", tab)


def _patch_build(monkeypatch):
    monkeypatch.setattr(capture.build_info, "describe",
                        lambda *a, **k: {"sha": "abc1234", "date": "x", "time": "x", "dirty": False})


def test_manifest_lists_only_this_runs_shots(tmp_path, monkeypatch):
    _patch_build(monkeypatch)
    stale = tmp_path / "old-1024.png"
    stale.write_bytes(b"stale")

    capture.capture(FakeBrowser(), "http://x", tmp_path, ["clips", "activity"], [1440])

    m = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert m["sha"] == "abc1234"
    assert m["dirty"] is False
    assert m["shots"] == ["activity-1440.png", "clips-1440.png"]
    assert "old-1024.png" not in m["shots"]
    assert stale.exists(), "a stale shot is listed as stale, never deleted"


def test_manifest_rewritten_each_run(tmp_path, monkeypatch):
    _patch_build(monkeypatch)

    capture.capture(FakeBrowser(), "http://x", tmp_path, ["clips"], [1440])
    capture.capture(FakeBrowser(), "http://x", tmp_path, ["activity"], [1440])

    m = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert m["shots"] == ["activity-1440.png"]
