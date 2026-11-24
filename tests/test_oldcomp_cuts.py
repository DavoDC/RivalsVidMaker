"""Tests for src/oldcomp_cuts.py: clip boundary detection, segment pairing with the clip list, and event capture rows."""

import json
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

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
