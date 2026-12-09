"""
Tests for the end-card trim in plan_compile: detection is cached per clip,
trimmed lengths drive the plan timeline, and the trim survives the clone used
at apply time. The scan, KO and duplicate steps are stubbed out.
"""

from pathlib import Path
from types import SimpleNamespace

import pipeline
import clip_cache
from clip_scanner import Clip


def _config(tmp_path: Path, trim: bool = True):
    return SimpleNamespace(
        cache_dir=tmp_path / "cache",
        ffprobe=Path("ffprobe"),
        ffmpeg=Path("ffmpeg"),
        tesseract=Path("tesseract"),
        trim_end_card=trim,
    )


def _clip(folder: Path, name: str, duration: float) -> Clip:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"clip bytes " + name.encode())
    return Clip(path=path, duration=duration)


def _stub_plan(monkeypatch, clips_factory):
    """Stub the folder scan and the non-trim steps of plan_compile."""
    monkeypatch.setattr(pipeline, "_resolve_folder", lambda cfg, character: clips_factory.folder)
    monkeypatch.setattr(
        pipeline, "scan_folder",
        lambda folder, ffprobe, protect_recent=0, cache_dir=None: clips_factory.make(),
    )
    monkeypatch.setattr(pipeline, "_scan_batch", lambda batch, config: ({}, {}))
    monkeypatch.setattr(pipeline, "_duplicate_pairs", lambda config, char, clips: [])


class _Factory:
    def __init__(self, folder: Path, clips: list[Clip]):
        self.folder = folder
        self._clips = clips

    def make(self) -> list[Clip]:
        # fresh Clip objects each scan, as a real scan would return
        return [Clip(path=c.path, duration=c.duration) for c in self._clips]


def _detect_counter(monkeypatch, value: float = 5.0) -> list:
    calls = []

    def fake_detect(path, duration, ffmpeg):
        calls.append(path.name)
        return value

    monkeypatch.setattr(pipeline, "detect_card_seconds", fake_detect)
    return calls


class TestTrimAll:

    def test_probes_overlap_and_each_clip_keeps_its_own_result(self, tmp_path, monkeypatch):
        import threading
        folder = tmp_path / "THOR"
        clips = [_clip(folder, f"THOR_2026-03-{d:02d}_10-00-00.mp4", 60.0) for d in range(1, 5)]
        barrier = threading.Barrier(2, timeout=5)  # only passes if two probes run at once

        def fake_detect(path, duration, ffmpeg):
            barrier.wait()
            return float(path.name[13:15])

        monkeypatch.setattr(pipeline, "detect_card_seconds", fake_detect)
        pipeline._trim_all(_config(tmp_path), clips, tmp_path / "cache", workers=2)
        assert [c.trim_end for c in clips] == [1.0, 2.0, 3.0, 4.0]


class TestPlanTrim:

    def test_each_clip_is_probed_once_then_read_from_cache(self, tmp_path, monkeypatch):
        folder = tmp_path / "THOR"
        clips = [_clip(folder, "THOR_2026-03-17_22-23-09_QUAD.mp4", 60.0),
                 _clip(folder, "THOR_2026-03-18_10-00-00.mp4", 40.0)]
        _stub_plan(monkeypatch, _Factory(folder, clips))
        calls = _detect_counter(monkeypatch, value=5.0)
        cfg = _config(tmp_path)

        pipeline.plan_compile(cfg, folder, 900)
        pipeline.plan_compile(cfg, folder, 900)

        assert sorted(calls) == sorted(c.path.name for c in clips)

    def test_detected_card_is_stored_in_the_clip_cache(self, tmp_path, monkeypatch):
        folder = tmp_path / "THOR"
        clips = [_clip(folder, "THOR_2026-03-17_22-23-09_QUAD.mp4", 60.0)]
        _stub_plan(monkeypatch, _Factory(folder, clips))
        _detect_counter(monkeypatch, value=4.7)
        cfg = _config(tmp_path)

        pipeline.plan_compile(cfg, folder, 900)

        cache_dir = clip_cache.character_cache_dir(cfg.cache_dir, "THOR")
        hit, entry = clip_cache.cache_load(str(clips[0].path), str(cache_dir))
        assert hit is True
        assert entry["card_seconds"] == 4.7

    def test_cache_entry_without_card_key_is_probed(self, tmp_path, monkeypatch):
        # an older cache entry (duration only) is valid: the card key is simply not there yet
        folder = tmp_path / "THOR"
        clip = _clip(folder, "THOR_2026-03-17_22-23-09_QUAD.mp4", 60.0)
        cfg = _config(tmp_path)
        cache_dir = clip_cache.character_cache_dir(cfg.cache_dir, "THOR")
        clip_cache.cache_save(str(clip.path), str(cache_dir), duration=60.0)
        _stub_plan(monkeypatch, _Factory(folder, [clip]))
        calls = _detect_counter(monkeypatch, value=4.7)

        pipeline.plan_compile(cfg, folder, 900)

        assert calls == [clip.path.name]

    def test_trim_off_never_detects(self, tmp_path, monkeypatch):
        folder = tmp_path / "THOR"
        clips = [_clip(folder, "THOR_2026-03-17_22-23-09_QUAD.mp4", 60.0)]
        _stub_plan(monkeypatch, _Factory(folder, clips))
        calls = _detect_counter(monkeypatch, value=4.7)

        plan = pipeline.plan_compile(_config(tmp_path, trim=False), folder, 900)

        assert calls == []
        assert plan.batches[0].clips[0].duration_s == 60.0

    def test_plan_timeline_uses_trimmed_lengths(self, tmp_path, monkeypatch):
        folder = tmp_path / "THOR"
        clips = [_clip(folder, "THOR_2026-03-17_22-23-09_QUAD.mp4", 60.0),
                 _clip(folder, "THOR_2026-03-18_10-00-00.mp4", 30.0)]
        _stub_plan(monkeypatch, _Factory(folder, clips))
        # first clip trims 5.0 s, second trims nothing
        values = {clips[0].path.name: 5.0, clips[1].path.name: 0.0}
        monkeypatch.setattr(pipeline, "detect_card_seconds",
                            lambda path, duration, ffmpeg: values[path.name])

        plan = pipeline.plan_compile(_config(tmp_path), folder, 900)

        first, second = plan.batches[0].clips
        assert first.duration_s == 55.0
        assert second.start_s == 55.0
        assert plan.batches[0].duration_s == 85.0

    def test_clone_keeps_the_trim_for_apply(self, tmp_path, monkeypatch):
        folder = tmp_path / "THOR"
        clips = [_clip(folder, "THOR_2026-03-17_22-23-09_QUAD.mp4", 60.0)]
        _stub_plan(monkeypatch, _Factory(folder, clips))
        _detect_counter(monkeypatch, value=4.7)

        plan = pipeline.plan_compile(_config(tmp_path), folder, 900)
        cloned = pipeline._clone(plan, clips[0].path.name)

        assert cloned.trim_end == 4.7
        assert cloned.playable_duration == 60.0 - 4.7
