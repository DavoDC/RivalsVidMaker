"""
Tests for batcher.py - clip grouping logic.
"""

from pathlib import Path

import pytest

from batcher import Batch, make_batches
from clip_scanner import Clip


def make_clips(durations: list[float]) -> list[Clip]:
    return [Clip(path=Path(f"clip_{i}.mp4"), duration=d) for i, d in enumerate(durations)]


class TestMakeBatches:

    # ── Golden path ───────────────────────────────────────────────────────────

    def test_single_batch_when_all_clips_fit(self):
        clips = make_clips([30.0] * 30)      # 900s total, exactly at target
        batches = make_batches(clips, target=900)
        assert len(batches) == 1
        assert len(batches[0].clips) == 30

    def test_splits_to_second_batch_on_overflow(self):
        # 30 clips × 30s = 900s fits; 31st clip pushes total to 930s → spills
        clips = make_clips([30.0] * 31)
        batches = make_batches(clips, target=900)
        assert len(batches) == 2
        assert len(batches[0].clips) == 30
        assert len(batches[1].clips) == 1

    def test_batch_numbers_are_sequential(self):
        clips = make_clips([500.0, 500.0, 500.0])
        batches = make_batches(clips, target=900)
        assert [b.number for b in batches] == [1, 2, 3]

    def test_total_duration_is_sum_of_clips(self):
        clips = make_clips([10.0, 20.0, 30.0])
        batches = make_batches(clips, target=900)
        assert batches[0].total_duration == pytest.approx(60.0)

    def test_duration_str_format(self):
        clips = make_clips([90.0])   # 1m 30s
        batches = make_batches(clips, target=900)
        assert batches[0].duration_str == "1m 30s"

    # ── Edge cases ────────────────────────────────────────────────────────────

    def test_empty_list_returns_empty(self):
        assert make_batches([]) == []

    def test_single_clip(self):
        clips = make_clips([60.0])
        batches = make_batches(clips, target=900)
        assert len(batches) == 1
        assert batches[0].clips[0].duration == 60.0

    def test_clip_longer_than_target_goes_in_its_own_batch(self):
        # A single oversized clip must still be included
        clips = make_clips([1200.0])
        batches = make_batches(clips, target=900)
        assert len(batches) == 1

    def test_all_clips_longer_than_target(self):
        clips = make_clips([1000.0, 1000.0, 1000.0])
        batches = make_batches(clips, target=900)
        assert len(batches) == 3

    # ── End-card trim ─────────────────────────────────────────────────────────

    def test_clip_trim_end_defaults_to_zero(self):
        assert Clip(path=Path("a.mp4"), duration=10.0).trim_end == 0.0

    def test_total_duration_subtracts_trim_end(self):
        clips = [Clip(path=Path("a.mp4"), duration=100.0, trim_end=5.5),
                 Clip(path=Path("b.mp4"), duration=50.0)]
        batches = make_batches(clips, target=900)
        assert batches[0].total_duration == pytest.approx(144.5)

    def test_packing_uses_trimmed_length(self):
        # 31 clips of 30 s would overflow 900 s; trimmed to 29 s they all fit (899 s)
        clips = [Clip(path=Path(f"clip_{i}.mp4"), duration=30.0, trim_end=1.0) for i in range(31)]
        batches = make_batches(clips, target=900)
        assert len(batches) == 1
        assert len(batches[0].clips) == 31

    # ── Cold open: the best clip leads each video ─────────────────────────────

    def test_penta_among_quads_leads_the_batch(self):
        clips = [
            Clip(path=Path("THOR_2026-03-01_10-00-00_QUAD.mp4"), duration=60.0),
            Clip(path=Path("THOR_2026-03-01_11-00-00_PENTA.mp4"), duration=40.0),
            Clip(path=Path("THOR_2026-03-01_12-00-00_QUAD.mp4"), duration=90.0),
        ]
        batches = make_batches(clips, target=900)
        assert [c.name for c in batches[0].clips] == [
            "THOR_2026-03-01_11-00-00_PENTA.mp4",
            "THOR_2026-03-01_10-00-00_QUAD.mp4",
            "THOR_2026-03-01_12-00-00_QUAD.mp4",
        ]

    def test_tier_ties_go_to_the_longer_clip(self):
        clips = [
            Clip(path=Path("a_QUAD.mp4"), duration=30.0),
            Clip(path=Path("b_QUAD.mp4"), duration=50.0),
            Clip(path=Path("c_TRIPLE.mp4"), duration=90.0),
        ]
        batches = make_batches(clips, target=900)
        assert [c.name for c in batches[0].clips] == ["b_QUAD.mp4", "a_QUAD.mp4", "c_TRIPLE.mp4"]

    def test_tier_ranks_hexa_over_penta_over_quad_over_triple(self):
        clips = [
            Clip(path=Path("a_TRIPLE.mp4"), duration=10.0),
            Clip(path=Path("b_HEXA.mp4"), duration=10.0),
            Clip(path=Path("c_PENTA.mp4"), duration=10.0),
        ]
        batches = make_batches(clips, target=900)
        assert [c.name for c in batches[0].clips][0] == "b_HEXA.mp4"

    def test_no_tiered_clip_keeps_the_order(self):
        clips = [Clip(path=Path(f"clip_{i}.mp4"), duration=float(10 + i)) for i in range(4)]
        batches = make_batches(clips, target=900)
        assert [c.name for c in batches[0].clips] == [c.name for c in clips]

    def test_double_and_ko_are_not_ranked(self):
        clips = [
            Clip(path=Path("a_DOUBLE.mp4"), duration=100.0),
            Clip(path=Path("b_KO.mp4"), duration=90.0),
            Clip(path=Path("c.mp4"), duration=30.0),
        ]
        batches = make_batches(clips, target=900)
        assert [c.name for c in batches[0].clips] == ["a_DOUBLE.mp4", "b_KO.mp4", "c.mp4"]

    def test_each_video_gets_its_own_best_clip_first(self):
        clips = [
            Clip(path=Path("a_TRIPLE.mp4"), duration=500.0),
            Clip(path=Path("b_HEXA.mp4"), duration=400.0),
            Clip(path=Path("c_QUAD.mp4"), duration=500.0),
            Clip(path=Path("d_PENTA.mp4"), duration=400.0),
        ]
        batches = make_batches(clips, target=900)
        assert [c.name for c in batches[0].clips] == ["b_HEXA.mp4", "a_TRIPLE.mp4"]
        assert [c.name for c in batches[1].clips] == ["d_PENTA.mp4", "c_QUAD.mp4"]

    def test_cold_open_does_not_change_batch_sizes(self):
        clips = [Clip(path=Path("x_HEXA.mp4"), duration=500.0),
                 Clip(path=Path("y.mp4"), duration=500.0)]
        batches = make_batches(clips, target=900)
        assert len(batches) == 2
        assert batches[0].total_duration == 500.0

    # ── Idempotency ───────────────────────────────────────────────────────────

    def test_idempotent(self):
        clips = make_clips([30.0] * 10)
        b1 = make_batches(clips, target=900)
        b2 = make_batches(clips, target=900)
        assert len(b1) == len(b2)
        assert [len(b.clips) for b in b1] == [len(b.clips) for b in b2]
