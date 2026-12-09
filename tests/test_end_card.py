"""
Tests for end_card.py - detecting the dark hammer end card at the tail of a clip.

card_seconds is pure; detect_card_seconds is tested with a stubbed subprocess so
no ffmpeg is needed. The real-clip check lives outside the repo.
"""

import subprocess
from pathlib import Path

import pytest

import end_card
from end_card import card_seconds, detect_card_seconds


def tail(bright_samples: int, total: int, step: float = 0.5) -> list[float]:
    """Luma samples: the first `bright_samples` are gameplay (bright), the rest dark."""
    return [120.0] * bright_samples + [18.0] * (total - bright_samples)


class TestCardSeconds:

    def test_card_present_is_measured_minus_breath(self):
        # tail 10 s, step 0.5 s, 20 samples; gameplay covers indices 0..9 so the
        # card starts at 10 * 0.5 = 5.0 s and runs 5.0 s; breath 0.3 leaves 4.7 s.
        lumas = tail(bright_samples=10, total=20)
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == pytest.approx(4.7)

    def test_no_card_when_gameplay_runs_to_the_end(self):
        lumas = [120.0] * 20
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == 0.0

    def test_all_dark_is_not_trimmed(self):
        # No bright sample means the gameplay end is unknown: fail open, trim nothing.
        lumas = [18.0] * 20
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == 0.0

    def test_all_bright_is_not_trimmed(self):
        lumas = [200.0] * 20
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == 0.0

    def test_card_shorter_than_min_card_is_not_trimmed(self):
        # gameplay to index 18 -> card starts at 9.5 s, card is 0.5 s < min_card 1.0
        lumas = tail(bright_samples=19, total=20)
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == 0.0

    def test_card_exactly_min_card_is_trimmed_by_breath(self):
        # gameplay to index 17 -> card 1.0 s, equal to min_card -> 1.0 - 0.3
        lumas = tail(bright_samples=18, total=20)
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == pytest.approx(0.7)

    def test_last_bright_sample_wins_over_an_earlier_gap(self):
        # a dark dip inside gameplay does not start the card early
        lumas = [120.0, 18.0, 18.0, 120.0] + [18.0] * 16
        assert card_seconds(lumas, step=0.5, tail_len=10.0) == pytest.approx(
            10.0 - 4 * 0.5 - 0.3
        )

    def test_empty_samples_are_not_trimmed(self):
        assert card_seconds([], step=0.25, tail_len=10.0) == 0.0

    def test_threshold_is_inclusive(self):
        # luma exactly at threshold counts as gameplay (>= threshold)
        lumas = [30.0] * 10 + [18.0] * 10
        assert card_seconds(lumas, step=0.5, tail_len=10.0, threshold=30.0) == pytest.approx(4.7)


class _Done:
    def __init__(self, stderr: str, returncode: int = 0):
        self.stderr = stderr
        self.returncode = returncode
        self.stdout = ""


def _yavg_stderr(values: list[float]) -> str:
    lines = []
    for i, v in enumerate(values):
        lines.append(f"frame:{i}    pts:{i}   pts_time:{i * 0.25}")
        lines.append(f"lavfi.signalstats.YAVG={v:.3f}")
    return "\n".join(lines) + "\n"


class TestDetectCardSeconds:

    def test_parses_yavg_and_returns_card_length(self, monkeypatch, tmp_path):
        # 10 s tail sampled at 4 fps = 40 samples; gameplay for 20 samples (5 s), then card.
        values = [120.0] * 20 + [18.0] * 20
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            return _Done(_yavg_stderr(values))

        monkeypatch.setattr(end_card.subprocess, "run", fake_run)
        clip = tmp_path / "THOR_2026-03-17_22-23-09_QUAD.mp4"
        # duration 30 s -> window starts at 20 s; card = 10 - 20*0.25 = 5.0 -> 4.7
        result = detect_card_seconds(clip, 30.0, Path("ffmpeg"))
        assert result == pytest.approx(4.7)

        cmd = seen["cmd"]
        assert cmd[0] == "ffmpeg"
        assert cmd[cmd.index("-ss") + 1] == "20.0"
        assert "fps=4,signalstats,metadata=print:key=lavfi.signalstats.YAVG" in cmd
        assert cmd[-1] == "-"

    def test_window_starts_at_zero_for_short_clips(self, monkeypatch, tmp_path):
        seen = {}

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            return _Done(_yavg_stderr([120.0] * 8))

        monkeypatch.setattr(end_card.subprocess, "run", fake_run)
        detect_card_seconds(tmp_path / "x.mp4", 6.0, Path("ffmpeg"))
        assert seen["cmd"][seen["cmd"].index("-ss") + 1] == "0.0"

    def test_no_card_returns_zero(self, monkeypatch, tmp_path):
        monkeypatch.setattr(end_card.subprocess, "run",
                            lambda cmd, **kw: _Done(_yavg_stderr([120.0] * 40)))
        assert detect_card_seconds(tmp_path / "x.mp4", 30.0, Path("ffmpeg")) == 0.0

    def test_uses_no_window_creationflags(self, monkeypatch, tmp_path):
        seen = {}

        def fake_run(cmd, **kwargs):
            seen.update(kwargs)
            return _Done(_yavg_stderr([120.0] * 40))

        monkeypatch.setattr(end_card.subprocess, "run", fake_run)
        detect_card_seconds(tmp_path / "x.mp4", 30.0, Path("ffmpeg"))
        assert seen["creationflags"] == end_card.winproc.NO_WINDOW

    def test_subprocess_error_fails_open_to_zero(self, monkeypatch, tmp_path):
        def boom(cmd, **kwargs):
            raise OSError("ffmpeg missing")

        monkeypatch.setattr(end_card.subprocess, "run", boom)
        assert detect_card_seconds(tmp_path / "x.mp4", 30.0, Path("ffmpeg")) == 0.0

    def test_garbage_output_fails_open_to_zero(self, monkeypatch, tmp_path):
        monkeypatch.setattr(end_card.subprocess, "run",
                            lambda cmd, **kw: _Done("no metadata here"))
        assert detect_card_seconds(tmp_path / "x.mp4", 30.0, Path("ffmpeg")) == 0.0

    def test_zero_duration_returns_zero_without_running(self, monkeypatch, tmp_path):
        def should_not_run(cmd, **kwargs):
            raise AssertionError("ffmpeg must not run for a zero-length clip")

        monkeypatch.setattr(end_card.subprocess, "run", should_not_run)
        assert detect_card_seconds(tmp_path / "x.mp4", 0.0, Path("ffmpeg")) == 0.0
