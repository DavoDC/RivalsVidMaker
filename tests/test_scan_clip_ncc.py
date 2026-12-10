"""scan_clip routes through the NCC detector by default and falls back to OCR when NCC cannot run."""

import pytest

import ko_detect


def _fake_video_scan(events, timeline):
    def fake(video_path, *, checkpoint_dir, **kw):
        assert kw.get("detector") == "ncc"
        return {"events": events, "timeline": timeline}
    return fake


@pytest.fixture
def no_cache(monkeypatch):
    saved = []
    monkeypatch.setattr(ko_detect, "cache_load", lambda p: (False, None))
    monkeypatch.setattr(ko_detect, "cache_save", lambda *a, **k: saved.append((a, k)))
    monkeypatch.setattr(ko_detect, "get_duration", lambda p: 20.0)
    return saved


def test_default_clip_detector_is_ncc():
    assert ko_detect.CLIP_DETECTOR == "ncc"


def test_ncc_result_has_the_scan_clip_shape(monkeypatch, no_cache):
    events = [{"tier": "DOUBLE", "ts": 6.0}, {"tier": "QUAD", "ts": 12.0}]
    timeline = [(6.0, "DOUBLE"), (9.0, None), (12.0, "QUAD"), (13.5, "QUAD"), (15.0, None)]
    monkeypatch.setattr(ko_detect, "scan_video", _fake_video_scan(events, timeline))
    monkeypatch.setattr(ko_detect, "extract_frames",
                        lambda *a, **k: pytest.fail("OCR path must not run when NCC works"))
    result = ko_detect.scan_clip("clip.mp4")
    assert result == {"tier": "QUAD", "start_ts": 6.0, "max_ts": 12.0, "end_ts": 14.5, "events": events}
    assert no_cache and no_cache[0][1]["scan_pass"] == 1


def test_ncc_with_no_events_returns_none_and_caches_the_null(monkeypatch, no_cache):
    monkeypatch.setattr(ko_detect, "scan_video", _fake_video_scan([], [(1.0, None)]))
    assert ko_detect.scan_clip("clip.mp4") is None
    assert no_cache[0][0][1] is None


def test_falls_back_to_ocr_when_ncc_raises(monkeypatch, no_cache):
    def boom(*a, **k):
        raise RuntimeError("ncc unusable")
    monkeypatch.setattr(ko_detect, "scan_video", boom)
    monkeypatch.setattr(ko_detect, "extract_frames", lambda *a, **k: [])
    monkeypatch.setattr(ko_detect, "_scan_frames", lambda frames, debug, stop_early=True: {"tier": "TRIPLE"})
    assert ko_detect.scan_clip("clip.mp4") == {"tier": "TRIPLE"}


def test_use_pass2_keeps_the_ocr_path(monkeypatch, no_cache):
    monkeypatch.setattr(ko_detect, "scan_video",
                        lambda *a, **k: pytest.fail("pass 2 is an OCR feature, NCC must not run"))
    monkeypatch.setattr(ko_detect, "extract_frames", lambda *a, **k: [])
    monkeypatch.setattr(ko_detect, "_scan_frames", lambda frames, debug, stop_early=True: None)
    assert ko_detect.scan_clip("clip.mp4", use_pass2=True) is None
