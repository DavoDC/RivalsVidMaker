"""Tests for src/oldcomp_cuts.py: clip boundary detection, segment pairing with the clip list, and event capture rows."""

import json
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

import oldcomp_cuts
import oldcomp_extract
import oldcomp_match

REPO = Path(__file__).resolve().parent.parent
STEM = "2025-09-13_THOR HIGHLIGHTS, MULTIKILLS [SEP 2025][Part 2]"
TITLE = "THOR HIGHLIGHTS, MULTIKILLS [SEP 2025][Part 2]"
YID = "abcdefghijk"
CLIPS = [datetime(2025, 9, 1, 10, 0, 0), datetime(2025, 9, 1, 11, 0, 0), datetime(2025, 9, 1, 12, 0, 0)]


def _clip_entries(starts):
    return [{"index": i + 1, "raw_name": f"THOR_{d:%Y-%m-%d_%H-%M-%S}.mp4", "capture_dt": d} for i, d in enumerate(starts)]


def _ffmpeg():
    local = REPO / "dependencies" / "ffmpeg" / "ffmpeg.exe"
    if local.exists():
        return str(local)
    found = shutil.which("ffmpeg")
    if not found:
        pytest.skip("no ffmpeg available")
    return found


def test_segments_are_cut_points_plus_the_ends_and_pair_in_order():
    res = oldcomp_cuts.pair_segments([10.0, 25.0], 40.0, _clip_entries(CLIPS))
    assert res["status"] == "paired"
    assert res["cut_count"] == 2 and res["segments"] == 3 and res["clips"] == 3
    assert [(p["start_s"], p["end_s"]) for p in res["pairs"]] == [(0.0, 10.0), (10.0, 25.0), (25.0, 40.0)]
    assert res["pairs"][1]["clip_name"] == "THOR_2025-09-01_11-00-00.mp4"
    assert res["pairs"][1]["capture_dt"] == "2025-09-01T11:00:00"


def test_count_mismatch_reports_both_counts_and_pairs_nothing():
    res = oldcomp_cuts.pair_segments([10.0], 40.0, _clip_entries(CLIPS))
    assert res["status"] == "count_mismatch"
    assert res["segments"] == 2 and res["clips"] == 3
    assert res["pairs"] == []


def test_no_clip_entries_or_no_duration_pair_nothing():
    assert oldcomp_cuts.pair_segments([10.0], 40.0, [])["status"] == "no_clips"
    assert oldcomp_cuts.pair_segments([10.0], None, _clip_entries(CLIPS[:2]))["status"] == "no_duration"


def test_unparsed_clip_name_blocks_pairing():
    clips = _clip_entries(CLIPS[:2])
    clips[1]["capture_dt"] = None
    res = oldcomp_cuts.pair_segments([10.0], 40.0, clips)
    assert res["status"] == "unparsed_clip_name"
    assert res["pairs"] == []


def test_cut_past_the_end_is_ignored_so_segment_count_stays_honest():
    res = oldcomp_cuts.pair_segments([10.0, 45.0], 40.0, _clip_entries(CLIPS[:2]))
    assert res["segments"] == 2
    assert res["status"] == "paired"


def test_event_gets_segment_capture_plus_offset_inside_segment():
    pairing = oldcomp_cuts.pair_segments([10.0, 25.0], 40.0, _clip_entries(CLIPS))
    events = [{"tier": "QUAD", "ts": 12.0}, {"tier": "DOUBLE", "ts": 13.0}, {"tier": "HEXA", "ts": 39.5}]
    rows = oldcomp_cuts.event_capture_rows(events, pairing)
    assert [r["tier"] for r in rows] == ["QUAD", "HEXA"]
    assert rows[0]["capture_dt"] == "2025-09-01T11:00:02"
    assert rows[0]["offset_s"] == 2.0 and rows[0]["segment"] == 1
    assert rows[1]["capture_dt"] == "2025-09-01T12:00:14.500000"
    assert rows[1]["offset_s"] == 14.5


def test_no_rows_when_pairing_did_not_happen():
    pairing = oldcomp_cuts.pair_segments([10.0], 40.0, _clip_entries(CLIPS))
    assert oldcomp_cuts.event_capture_rows([{"tier": "QUAD", "ts": 12.0}], pairing) == []


def test_parse_ffmpeg_output_reads_duration_and_scene_times_and_drops_zero():
    err = ("  Duration: 00:01:02.50, start: 0.000000, bitrate: 900 kb/s\n"
           "[Parsed_showinfo_3 @ 0x1] n:   0 pts:      0 pts_time:0       pos:  1\n"
           "[Parsed_showinfo_3 @ 0x1] n:   1 pts:  20000 pts_time:10.5    pos:  2\n"
           "[Parsed_showinfo_3 @ 0x1] n:   2 pts:  50000 pts_time:25      pos:  3\n")
    got = oldcomp_cuts.parse_ffmpeg_output(err)
    assert got["duration_s"] == 62.5
    assert got["cut_times"] == [10.5, 25.0]


def test_parse_ffmpeg_output_without_duration_says_none():
    assert oldcomp_cuts.parse_ffmpeg_output("nothing useful")["duration_s"] is None


def _make_video(path: Path, ffmpeg: str):
    """Three solid 2 s colour clips joined with hard cuts at 2 s and 4 s, 6 s in all."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for colour in ("red", "lime", "blue"):
        cmd += ["-f", "lavfi", "-i", f"color=c={colour}:s=160x120:d=2:r=10"]
    cmd += ["-filter_complex", "[0][1][2]concat=n=3:v=1:a=0[v]", "-map", "[v]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)


def test_detect_cuts_finds_hard_joins_in_a_generated_video(tmp_path):
    ff = _ffmpeg()
    video = tmp_path / "joined.mp4"
    _make_video(video, ff)
    res = oldcomp_cuts.detect_cuts(video, ff, timeout_s=120)
    assert res["status"] == "ok"
    assert res["duration_s"] == pytest.approx(6.0, abs=0.2)
    assert len(res["cut_times"]) == 2
    assert res["cut_times"][0] == pytest.approx(2.0, abs=0.3)
    assert res["cut_times"][1] == pytest.approx(4.0, abs=0.3)


def test_detect_cuts_respects_its_timeout(tmp_path):
    ff = _ffmpeg()
    video = tmp_path / "joined.mp4"
    _make_video(video, ff)
    assert oldcomp_cuts.detect_cuts(video, ff, timeout_s=0.001)["status"] == "timeout"


def _meta(tmp_path, events):
    meta = tmp_path / "meta"
    (meta / "channel" / YID).mkdir(parents=True)
    (meta / "channel" / YID / "description.txt").write_text(
        "Video List:\n" + "\n".join(c["raw_name"] for c in _clip_entries(CLIPS)) + "\n", encoding="utf-8")
    (meta / "scan" / STEM).mkdir(parents=True)
    (meta / "scan" / STEM / "summary.json").write_text(json.dumps({"events": events}), encoding="utf-8")
    return meta


def test_build_record_pairs_and_match_stem_full_gives_capture_to_quad_events(tmp_path):
    events = [{"tier": "QUAD", "ts": 12.0}, {"tier": "DOUBLE", "ts": 5.0}]
    meta = _meta(tmp_path, events)
    rec = oldcomp_cuts.build_record(meta, STEM, YID, "ffmpeg", timeout_s=5,
                                    video=tmp_path / "x.mp4",
                                    detector=lambda v, f, timeout_s: {"status": "ok", "cut_times": [10.0, 25.0],
                                                                      "duration_s": 40.0})
    assert rec["status"] == "ok" and rec["paired"] is True
    assert (rec["cut_count"], rec["segments"], rec["clip_entries"]) == (2, 3, 3)
    index = [{"id": YID, "title": TITLE}]
    full = oldcomp_match.match_stem_full(meta, STEM, index, None, cuts=rec)
    quad = [m for m in full["matched"] if m["event_ts"] == 12.0]
    assert quad and quad[0]["capture_dt"] == "2025-09-01T11:00:02"
    assert quad[0]["method"] == "cuts"
    assert full["cut_pairing"]["status"] == "paired"
    assert not any(e["ts"] == 12.0 for e in full["unmatched_events"])


def test_match_stem_full_without_cuts_is_unchanged(tmp_path):
    meta = _meta(tmp_path, [{"tier": "QUAD", "ts": 12.0}])
    full = oldcomp_match.match_stem_full(meta, STEM, [{"id": YID, "title": TITLE}], None)
    assert full["matched"] == []
    assert full["cut_pairing"] is None
    assert [e["ts"] for e in full["unmatched_events"]] == [12.0]


def test_plan_for_stem_takes_description_clock_from_cut_rows(tmp_path):
    from oldcomp_extract import plan_for_stem
    events = [{"tier": "QUAD", "ts": 12.0}]
    meta = _meta(tmp_path, events)
    rec = oldcomp_cuts.build_record(meta, STEM, YID, "ffmpeg", timeout_s=5, video=tmp_path / "x.mp4",
                                    detector=lambda v, f, timeout_s: {"status": "ok", "cut_times": [10.0, 25.0],
                                                                      "duration_s": 40.0})
    full = oldcomp_match.match_stem_full(meta, STEM, [{"id": YID, "title": TITLE}], None, cuts=rec)
    planned = plan_for_stem(meta, STEM, "THOR", matches=full)
    assert planned["plan"][0]["clock"] == "description"
    # The event is 2 s into segment 1 (clip 11:00:00), so the event is 11:00:02; the plan starts PRE_S before it.
    start = datetime(2025, 9, 1, 11, 0, 2) - timedelta(seconds=oldcomp_extract.PRE_S)
    assert planned["plan"][0]["clip_name"].startswith(f"THOR_{start:%Y-%m-%d_%H-%M-%S}")


def test_match_all_reads_cut_records_from_cuts_dir(tmp_path):
    events = [{"tier": "QUAD", "ts": 12.0}]
    meta = _meta(tmp_path, events)
    cuts_dir = tmp_path / "cuts"
    cuts_dir.mkdir()
    rec = oldcomp_cuts.build_record(meta, STEM, YID, "ffmpeg", video=tmp_path / "x.mp4",
                                    detector=lambda v, f, timeout_s: {"status": "ok", "cut_times": [10.0, 25.0],
                                                                      "duration_s": 40.0})
    oldcomp_cuts.cuts_path(cuts_dir, STEM).write_text(json.dumps(rec, default=str), encoding="utf-8")
    out_dir = tmp_path / "match"
    rows = oldcomp_match.match_all(meta, [STEM], [{"id": YID, "title": TITLE}], {}, out_dir, cuts_dir=cuts_dir)
    assert rows[0]["matched"][0]["capture_dt"] == "2025-09-01T11:00:02"
    written = json.loads((out_dir / (STEM + ".match.json")).read_text(encoding="utf-8"))
    assert written["matched"][0]["method"] == "cuts"


def test_card_correlation_is_one_for_the_reference_and_ignores_brightness():
    ref = np.arange(16, dtype=np.uint8).reshape(4, 4) * 10
    assert oldcomp_cuts.card_correlation(ref, oldcomp_cuts.standardize(ref)) == pytest.approx(1.0)
    dimmer = (ref // 2).astype(np.uint8)
    assert oldcomp_cuts.card_correlation(dimmer, oldcomp_cuts.standardize(ref)) == pytest.approx(1.0, abs=0.02)


def test_card_correlation_of_a_flat_frame_or_flat_reference_is_zero():
    ref = np.arange(16, dtype=np.uint8).reshape(4, 4)
    assert oldcomp_cuts.card_correlation(np.zeros((4, 4), np.uint8), oldcomp_cuts.standardize(ref)) == 0.0
    assert oldcomp_cuts.card_correlation(ref, oldcomp_cuts.standardize(np.zeros((4, 4)))) == 0.0


def test_card_runs_are_contiguous_samples_above_threshold():
    series = [(0.0, 0.1), (0.5, 0.9), (1.0, 0.2), (1.5, 0.8), (2.0, 0.7), (2.5, 0.1)]
    assert oldcomp_cuts.card_runs(series, 0.6) == [(0.5, 0.5), (1.5, 2.0)]


def test_card_run_still_open_at_the_end_is_closed():
    assert oldcomp_cuts.card_runs([(0.0, 0.1), (0.5, 0.9)], 0.6) == [(0.5, 0.5)]


def test_pair_cards_uses_each_card_end_as_a_join_and_pairs_in_order():
    runs = [(25.5, 30.0), (58.0, 58.5), (95.0, 100.5)]
    res = oldcomp_cuts.pair_cards(runs, _clip_entries(CLIPS))
    assert res["status"] == "paired"
    assert res["card_count"] == 3 and res["segments"] == 3
    assert [(p["start_s"], p["end_s"]) for p in res["pairs"]] == [(0.0, 30.0), (30.0, 58.5), (58.5, 100.5)]
    assert res["pairs"][2]["clip_name"] == "THOR_2025-09-01_12-00-00.mp4"


def test_pair_cards_count_mismatch_pairs_nothing():
    runs = [(25.5, 30.0), (58.0, 58.5)]
    res = oldcomp_cuts.pair_cards(runs, _clip_entries(CLIPS))
    assert res["status"] == "count_mismatch"
    assert res["card_count"] == 2 and res["clips"] == 3 and res["pairs"] == []


def test_pair_cards_with_no_cards_says_so():
    assert oldcomp_cuts.pair_cards([], _clip_entries(CLIPS))["status"] == "no_cards"


def _card_video(path: Path, ffmpeg: str):
    """4 s of 1920x1080 testsrc at 4 fps: the reference crop is taken from its first frame."""
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=size=1920x1080:rate=4:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(path)], check=True, capture_output=True, timeout=120)


def test_detect_end_cards_finds_the_reference_frame_in_a_generated_video(tmp_path):
    ff = _ffmpeg()
    video = tmp_path / "cards.mp4"
    _card_video(video, ff)
    raw = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", str(video), "-map", "0:v:0", "-vf",
                          "crop=400:400:760:340,select=eq(n\\,0)", "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "gray", "pipe:1"], check=True, capture_output=True, timeout=120).stdout
    ref = np.frombuffer(raw, dtype=np.uint8).reshape(400, 400)
    res = oldcomp_cuts.detect_end_cards(video, ff, ref, timeout_s=120, thr=0.9)
    assert res["status"] == "ok"
    assert res["duration_s"] == pytest.approx(4.0, abs=0.3)
    assert res["card_runs"] and res["card_runs"][0][0] == pytest.approx(0.0, abs=0.01)
    assert len(res["series"]) >= 6


def test_detect_end_cards_without_a_reference_says_so(tmp_path):
    assert oldcomp_cuts.detect_end_cards(tmp_path / "x.mp4", "ffmpeg", None)["status"] == "no_reference"


def test_cards_as_cuts_turns_card_ends_into_cut_times_and_the_last_card_into_the_duration():
    runs = [(25.5, 30.0), (58.0, 58.5), (95.0, 100.5)]
    det = oldcomp_cuts.cards_as_cuts({"status": "ok", "card_runs": runs, "duration_s": 885.0})
    assert det["status"] == "ok"
    assert det["cut_times"] == [30.0, 58.5]
    assert det["duration_s"] == 100.5


def test_cards_as_cuts_passes_a_failed_detection_through():
    det = oldcomp_cuts.cards_as_cuts({"status": "timeout", "card_runs": [], "duration_s": None})
    assert det["status"] == "timeout"


def test_build_record_stores_the_cut_times_from_the_end_card_detector(tmp_path):
    meta = _meta(tmp_path, [])
    runs = [(25.5, 30.0), (58.0, 58.5), (95.0, 100.5)]
    rec = oldcomp_cuts.build_record(meta, STEM, YID, "ffmpeg", timeout_s=5, video=tmp_path / "x.mp4",
                                    detector=lambda v, f, timeout_s: oldcomp_cuts.cards_as_cuts(
                                        {"status": "ok", "card_runs": runs, "duration_s": 885.0}))
    assert rec["status"] == "ok"
    assert rec["cut_times"] == [30.0, 58.5]
    assert rec["segments"] == 3 and rec["clip_entries"] == 3 and rec["paired"] is True


def test_cached_record_reuses_an_ok_record_for_the_same_video(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    rec = {"stem": "v", "status": "ok", "video": str(video), "video_size": 1}
    oldcomp_cuts.write_record(tmp_path, "v", rec)
    assert oldcomp_cuts.cached_record(tmp_path, "v", video)["status"] == "ok"


def test_cached_record_ignores_failed_changed_or_corrupt_records(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    oldcomp_cuts.write_record(tmp_path, "v", {"status": "timeout", "video_size": 1})
    assert oldcomp_cuts.cached_record(tmp_path, "v", video) is None
    oldcomp_cuts.write_record(tmp_path, "v", {"status": "ok", "video_size": 99})
    assert oldcomp_cuts.cached_record(tmp_path, "v", video) is None
    oldcomp_cuts.cuts_path(tmp_path, "v").write_text("{broken", encoding="utf-8")
    assert oldcomp_cuts.cached_record(tmp_path, "v", video) is None


def test_parse_black_runs_reads_blackdetect_lines():
    err = ("[blackdetect @ 0x1] black_start:28.9667 black_end:29.5 black_duration:0.53\n"
           "[blackdetect @ 0x1] black_start:50.3667 black_end:50.8667 black_duration:0.5\n")
    assert oldcomp_cuts.parse_black_runs(err) == [(28.967, 29.5), (50.367, 50.867)]


def test_parse_black_runs_empty_when_no_black():
    assert oldcomp_cuts.parse_black_runs("frame=1 fps=2") == []
