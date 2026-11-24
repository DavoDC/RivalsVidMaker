"""Tests for src/oldcomp_extract.py (plan only) and the read-only `plan` subcommand in scripts/oldcomp.py."""

import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import ko_streaks
import oldcomp_extract

REPO = Path(__file__).resolve().parent.parent
STEM = "2025-05-18_THOR HIGHLIGHTS, MULTIKILLS [FEB-MAY 2025]"


def _capture(stem, t_s):
    # Stand-in clock for tests: a fixed base so the expected names are exact.
    return datetime(2025, 5, 18, 12, 0, 0) + timedelta(seconds=int(t_s))


def test_chain_of_double_to_hexa_is_one_clip_from_first_kill_to_peak():
    # Gaps of 10, 10, 20, 20 s are all within the ko_streaks gap, so the whole build-up is one chain.
    events = [{"tier": "DOUBLE", "ts": 10.0}, {"tier": "TRIPLE", "ts": 20.0},
              {"tier": "QUAD", "ts": 30.0}, {"tier": "PENTA", "ts": 50.0}, {"tier": "HEXA", "ts": 70.0}]
    plan = oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR")
    assert len(plan) == 1
    assert plan[0]["tier"] == "HEXA"
    assert plan[0]["chain_tiers"] == ["DOUBLE", "TRIPLE", "QUAD", "PENTA", "HEXA"]
    assert (plan[0]["start_s"], plan[0]["end_s"]) == (6.0, 73.0)


def test_window_is_4s_before_and_3s_after_stamp():
    plan = oldcomp_extract.plan_extraction([{"tier": "QUAD", "ts": 100.0}], STEM, _capture, "THOR")
    row = plan[0]
    assert row["start_s"] == 96.0
    assert row["end_s"] == 103.0
    assert row["ffmpeg_args"] == ["-ss", "96.000", "-t", "7.000"]


def test_start_clamped_at_zero_keeps_end_after_stamp():
    plan = oldcomp_extract.plan_extraction([{"tier": "QUAD", "ts": 1.5}], STEM, _capture, "THOR")
    assert plan[0]["start_s"] == 0.0
    assert plan[0]["end_s"] == 4.5
    assert plan[0]["ffmpeg_args"] == ["-ss", "0.000", "-t", "4.500"]


def test_clip_name_uses_standard_clip_name_format():
    plan = oldcomp_extract.plan_extraction([{"tier": "PENTA", "ts": 100.0}], STEM, _capture, "SQUIRREL GIRL")
    # capture_dt_fn is called with the window start (96 s), so 12:01:36.
    assert plan[0]["clip_name"] == "SQUIRREL GIRL_2025-05-18_12-01-36_PENTA.mp4"


def test_rows_sorted_by_start_and_events_out_of_order_are_fine():
    events = [{"tier": "HEXA", "ts": 300.0}, {"tier": "QUAD", "ts": 60.0}]
    plan = oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR")
    assert [r["tier"] for r in plan] == ["QUAD", "HEXA"]
    assert plan[0]["start_s"] < plan[1]["start_s"]


def test_duplicate_clip_names_refused():
    # Two QUADs in the same second would write the same archive name; the plan must say so.
    events = [{"tier": "QUAD", "ts": 100.0}, {"tier": "QUAD", "ts": 100.4}]
    with pytest.raises(ValueError, match="duplicate"):
        oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR")


def test_empty_and_no_extract_tier_events_give_empty_plan():
    assert oldcomp_extract.plan_extraction([], STEM, _capture, "THOR") == []
    assert oldcomp_extract.plan_extraction([{"tier": "KO", "ts": 5.0}], STEM, _capture, "THOR") == []


def test_manifest_only_holds_events_of_chains_not_planned_in_time_order():
    # KO 1 -> DOUBLE 5 -> QUAD 10 is one planned chain (inside its clip); the TRIPLE 40 s later is alone.
    events = [{"tier": "TRIPLE", "ts": 50.0}, {"tier": "QUAD", "ts": 10.0}, {"tier": "DOUBLE", "ts": 5.0},
              {"tier": "KO", "ts": 1.0}]
    assert oldcomp_extract.manifest_only_events(events) == [{"tier": "TRIPLE", "ts": 50.0}]


def test_lone_triple_is_manifest_only_and_plans_nothing():
    events = [{"tier": "TRIPLE", "ts": 50.0}]
    assert oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR") == []
    assert oldcomp_extract.manifest_only_events(events) == [{"tier": "TRIPLE", "ts": 50.0}]


def test_two_separate_quads_give_two_clips():
    events = [{"tier": "QUAD", "ts": 100.0}, {"tier": "QUAD", "ts": 200.0}]
    plan = oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR")
    assert [(r["start_s"], r["end_s"]) for r in plan] == [(96.0, 103.0), (196.0, 203.0)]
    assert [r["chain_tiers"] for r in plan] == [["QUAD"], ["QUAD"]]


def test_double_triple_quad_penta_chain_gives_one_clip_to_penta_peak():
    events = [{"tier": "DOUBLE", "ts": 100.0}, {"tier": "TRIPLE", "ts": 105.0},
              {"tier": "QUAD", "ts": 110.0}, {"tier": "PENTA", "ts": 115.0}]
    plan = oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR")
    assert len(plan) == 1
    row = plan[0]
    assert row["tier"] == "PENTA"
    assert row["event_ts"] == 115.0
    assert row["chain_tiers"] == ["DOUBLE", "TRIPLE", "QUAD", "PENTA"]
    assert (row["start_s"], row["end_s"]) == (96.0, 118.0)
    assert row["ffmpeg_args"] == ["-ss", "96.000", "-t", "22.000"]


def test_chain_gap_is_the_ko_streaks_constant_inclusive():
    gap = ko_streaks.MAX_STREAK_GAP_SECS
    joined = [{"tier": "QUAD", "ts": 100.0}, {"tier": "PENTA", "ts": 100.0 + gap}]
    split = [{"tier": "QUAD", "ts": 100.0}, {"tier": "PENTA", "ts": 100.0 + gap + 0.5}]
    assert [r["chain_tiers"] for r in oldcomp_extract.plan_extraction(joined, STEM, _capture, "THOR")] == [
        ["QUAD", "PENTA"]]
    assert [r["chain_tiers"] for r in oldcomp_extract.plan_extraction(split, STEM, _capture, "THOR")] == [
        ["QUAD"], ["PENTA"]]


def test_chain_description_clock_anchors_on_any_matched_event_in_chain():
    # The QUAD at 105 s has a description capture time; the chain starts at DOUBLE 100 s, so the
    # window start (96 s) is 9 s before that stamp.
    events = [{"tier": "DOUBLE", "ts": 100.0}, {"tier": "QUAD", "ts": 105.0}]
    matched = {105.0: datetime(2025, 5, 18, 9, 30, 0)}
    plan = oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR", matched_dt=matched)
    assert plan[0]["clock"] == "description"
    assert plan[0]["clip_name"] == "THOR_2025-05-18_09-29-51_QUAD.mp4"


def test_stem_capture_dt_uses_stem_date_and_offset():
    fn = oldcomp_extract.stem_capture_dt(STEM)
    assert fn(STEM, 96.7) == datetime(2025, 5, 18, 0, 1, 36)


def test_stem_capture_dt_refuses_stem_without_date():
    with pytest.raises(ValueError):
        oldcomp_extract.stem_capture_dt("no date here")


def _write_summary(meta, stem, events):
    d = Path(meta) / "scan" / stem
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps({"stem": stem, "events": events}), encoding="utf-8")


def test_plan_for_stem_reads_summary_and_returns_plan_and_manifest(tmp_path):
    meta = tmp_path / "OldCompilationsMeta"
    _write_summary(meta, STEM, [{"tier": "DOUBLE", "ts": 15.8}, {"tier": "PENTA", "ts": 22.5}])
    out = oldcomp_extract.plan_for_stem(meta, STEM, "THOR")
    assert out["stem"] == STEM
    assert out["character"] == "THOR"
    # DOUBLE 6.7 s before PENTA is the same chain, so the DOUBLE is inside the one clip.
    assert [r["tier"] for r in out["plan"]] == ["PENTA"]
    assert out["plan"][0]["chain_tiers"] == ["DOUBLE", "PENTA"]
    assert out["manifest_only"] == []


def test_plan_for_stem_writes_nothing(tmp_path):
    meta = tmp_path / "OldCompilationsMeta"
    _write_summary(meta, STEM, [{"tier": "QUAD", "ts": 30.0}])
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    oldcomp_extract.plan_for_stem(meta, STEM, "THOR")
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


def _load_cli():
    spec = importlib.util.spec_from_file_location("oldcomp_cli", REPO / "scripts" / "oldcomp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_plan_subcommand_prints_json_and_writes_nothing(tmp_path, capsys):
    meta = tmp_path / "OldCompilationsMeta"
    _write_summary(meta, STEM, [{"tier": "HEXA", "ts": 40.0}, {"tier": "TRIPLE", "ts": 9.0}])
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))
    rc = _load_cli().main(["plan", "--stem", STEM, "--character", "THOR", "--meta", str(meta)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["plan"][0]["tier"] == "HEXA"
    assert out["manifest_only"] == [{"tier": "TRIPLE", "ts": 9.0}]
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


def test_matched_event_uses_description_clock_and_is_tagged():
    # Event at 100 s matched to a description capture time: window start = capture - 4 s.
    matched = {100.0: datetime(2025, 5, 18, 9, 30, 0)}
    plan = oldcomp_extract.plan_extraction([{"tier": "QUAD", "ts": 100.0}], STEM, _capture, "THOR",
                                           matched_dt=matched)
    assert plan[0]["clock"] == "description"
    assert plan[0]["clip_name"] == "THOR_2025-05-18_09-29-56_QUAD.mp4"


def test_unmatched_event_stays_standin_and_is_tagged():
    matched = {999.0: datetime(2025, 5, 18, 9, 30, 0)}
    plan = oldcomp_extract.plan_extraction([{"tier": "QUAD", "ts": 100.0}], STEM, _capture, "THOR",
                                           matched_dt=matched)
    assert plan[0]["clock"] == "standin"
    assert plan[0]["clip_name"] == "THOR_2025-05-18_12-01-36_QUAD.mp4"


def test_no_matched_dt_argument_keeps_old_behaviour_marked_standin():
    plan = oldcomp_extract.plan_extraction([{"tier": "QUAD", "ts": 100.0}], STEM, _capture, "THOR")
    assert plan[0]["clock"] == "standin"


def test_plan_for_stem_takes_capture_from_match_rows(tmp_path):
    meta = tmp_path / "OldCompilationsMeta"
    _write_summary(meta, STEM, [{"tier": "QUAD", "ts": 100.0}, {"tier": "PENTA", "ts": 300.0}])
    match = {"matched": [{"event_ts": 100.0, "tier": "QUAD", "capture_dt": "2025-05-18T09:30:00"}]}
    out = oldcomp_extract.plan_for_stem(meta, STEM, "THOR", matches=match)
    by_tier = {r["tier"]: r for r in out["plan"]}
    assert by_tier["QUAD"]["clock"] == "description"
    assert by_tier["QUAD"]["clip_name"] == "THOR_2025-05-18_09-29-56_QUAD.mp4"
    assert by_tier["PENTA"]["clock"] == "standin"


def test_match_row_with_null_capture_is_standin(tmp_path):
    meta = tmp_path / "OldCompilationsMeta"
    _write_summary(meta, STEM, [{"tier": "QUAD", "ts": 100.0}])
    match = {"matched": [{"event_ts": 100.0, "tier": "QUAD", "capture_dt": None}]}
    out = oldcomp_extract.plan_for_stem(meta, STEM, "THOR", matches=match)
    assert out["plan"][0]["clock"] == "standin"


# ---- staged cutting -------------------------------------------------------------------------

import hashlib  # noqa: E402
import re  # noqa: E402


def _fake_run(calls):
    """Fake ffmpeg: records the command and writes the last argument as a small file."""
    def run(cmd):
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"clip:" + cmd[cmd.index("-ss") + 1].encode())
        return 0
    return run


def _rows(clock="description"):
    return [{"tier": "QUAD", "start_s": 96.0, "end_s": 103.0, "event_ts": 100.0,
             "clip_name": "THOR_2025-05-18_09-29-56_QUAD.mp4",
             "clock": clock, "ffmpeg_args": ["-ss", "96.000", "-t", "7.000"]}]


def test_plan_rows_carry_event_ts():
    plan = oldcomp_extract.plan_extraction([{"tier": "QUAD", "ts": 100.0}], STEM, _capture, "THOR")
    assert plan[0]["event_ts"] == 100.0


def test_staging_inside_a_forbidden_root_is_refused(tmp_path):
    root, meta, arch = tmp_path / "OldCompilations", tmp_path / "OldCompilationsMeta", tmp_path / "ClipArchive"
    for p in (root, meta, arch):
        p.mkdir()
    for bad in (root, root / "x", meta / "scan", arch / "THOR"):
        with pytest.raises(Exception):
            oldcomp_extract.assert_staging_allowed(bad, [root, meta, arch])
    oldcomp_extract.assert_staging_allowed(tmp_path / "staging", [root, meta, arch])


def test_standin_rows_get_prefix_and_description_rows_do_not():
    assert oldcomp_extract.staged_name(_rows("standin")[0]) == "STANDIN_THOR_2025-05-18_09-29-56_QUAD.mp4"
    assert oldcomp_extract.staged_name(_rows("description")[0]) == "THOR_2025-05-18_09-29-56_QUAD.mp4"


def test_cut_command_reencodes_with_seek_before_input(tmp_path):
    cmd = oldcomp_extract.cut_command("ffmpeg", "in.mp4", _rows()[0], tmp_path / "o.mp4")
    assert cmd.index("-ss") < cmd.index("-i")
    assert cmd[cmd.index("-c:v") + 1] == "libx264" and "copy" not in cmd
    assert cmd[-1] == str(tmp_path / "o.mp4")


def test_extract_stem_writes_clip_and_manifest_with_matching_sha(tmp_path):
    calls = []
    out = tmp_path / "staging"
    man = oldcomp_extract.extract_stem("in.mp4", STEM, "THOR", _rows("standin"), out, "ffmpeg", [], run=_fake_run(calls))
    clip = out / "STANDIN_THOR_2025-05-18_09-29-56_QUAD.mp4"
    assert clip.exists()
    e = man["clips"][0]
    assert e["sha256"] == hashlib.sha256(clip.read_bytes()).hexdigest()
    assert (e["source_stem"], e["clock"], e["tier"], e["event_ts"]) == (STEM, "standin", "QUAD", 100.0)
    assert (e["start_s"], e["end_s"]) == (96.0, 103.0)
    saved = json.loads(oldcomp_extract.manifest_path(out, STEM).read_text(encoding="utf-8"))
    assert saved["clips"] == man["clips"]


def test_extract_stem_refuses_forbidden_out_before_running(tmp_path):
    root = tmp_path / "OldCompilations"
    root.mkdir()
    calls = []
    with pytest.raises(Exception):
        oldcomp_extract.extract_stem("in.mp4", STEM, "THOR", _rows(), root / "s", "ffmpeg", [root], run=_fake_run(calls))
    assert calls == []


def test_extract_stem_rerun_reuses_matching_clip_and_refuses_unknown_file(tmp_path):
    out = tmp_path / "staging"
    calls = []
    oldcomp_extract.extract_stem("in.mp4", STEM, "THOR", _rows(), out, "ffmpeg", [], run=_fake_run(calls))
    oldcomp_extract.extract_stem("in.mp4", STEM, "THOR", _rows(), out, "ffmpeg", [], run=_fake_run(calls))
    assert len(calls) == 1
    (out / "THOR_2025-05-18_09-29-56_QUAD.mp4").write_bytes(b"tampered")
    with pytest.raises(FileExistsError):
        oldcomp_extract.extract_stem("in.mp4", STEM, "THOR", _rows(), out, "ffmpeg", [], run=_fake_run(calls))


def test_extract_stem_ffmpeg_failure_raises_and_manifest_omits_clip(tmp_path):
    with pytest.raises(RuntimeError):
        oldcomp_extract.extract_stem("in.mp4", STEM, "THOR", _rows(), tmp_path / "s", "ffmpeg", [], run=lambda c: 1)
    assert not oldcomp_extract.manifest_path(tmp_path / "s", STEM).exists()


def test_extract_and_gate_modules_never_delete_or_move():
    forbidden = re.compile(r"os\.remove|os\.unlink|shutil\.move|shutil\.rmtree|os\.rename|os\.replace"
                           r"|\.unlink\(|\.rename\(|\.replace\(|\.rmdir\(|\.touch\(")
    for name in ("oldcomp_extract.py", "oldcomp_gate.py"):
        text = (REPO / "src" / name).read_text(encoding="utf-8")
        assert not forbidden.search(text), name
