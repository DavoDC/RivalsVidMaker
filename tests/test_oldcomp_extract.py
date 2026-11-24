"""Tests for src/oldcomp_extract.py (plan only) and the read-only `plan` subcommand in scripts/oldcomp.py."""

import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import oldcomp_extract

REPO = Path(__file__).resolve().parent.parent
STEM = "2025-05-18_THOR HIGHLIGHTS, MULTIKILLS [FEB-MAY 2025]"


def _capture(stem, t_s):
    # Stand-in clock for tests: a fixed base so the expected names are exact.
    return datetime(2025, 5, 18, 12, 0, 0) + timedelta(seconds=int(t_s))


def test_only_quad_penta_hexa_are_planned():
    events = [{"tier": "DOUBLE", "ts": 10.0}, {"tier": "TRIPLE", "ts": 20.0},
              {"tier": "QUAD", "ts": 30.0}, {"tier": "PENTA", "ts": 50.0}, {"tier": "HEXA", "ts": 70.0}]
    plan = oldcomp_extract.plan_extraction(events, STEM, _capture, "THOR")
    assert [r["tier"] for r in plan] == ["QUAD", "PENTA", "HEXA"]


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


def test_manifest_only_holds_everything_not_planned_in_time_order():
    events = [{"tier": "TRIPLE", "ts": 50.0}, {"tier": "QUAD", "ts": 10.0}, {"tier": "DOUBLE", "ts": 5.0},
              {"tier": "KO", "ts": 1.0}]
    assert oldcomp_extract.manifest_only_events(events) == [
        {"tier": "KO", "ts": 1.0}, {"tier": "DOUBLE", "ts": 5.0}, {"tier": "TRIPLE", "ts": 50.0}]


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
    assert [r["tier"] for r in out["plan"]] == ["PENTA"]
    assert out["manifest_only"] == [{"tier": "DOUBLE", "ts": 15.8}]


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
