"""Tests for src/oldcomp_match.py: map local stems to YouTube ids and match description clips to scan events."""

import json
from pathlib import Path

import oldcomp_match

STEM = "2025-05-18_THOR HIGHLIGHTS, MULTIKILLS [FEB-MAY 2025]"
TITLE = "THOR HIGHLIGHTS, MULTIKILLS [FEB-MAY 2025]"
INDEX = [
    {"id": "iViRKtsnKu0", "title": TITLE, "duration": 600.0},
    {"id": "other0000001", "title": "THOR HIGHLIGHTS, MULTIKILLS [AUG 2025]", "duration": 900.0},
]


def test_title_match_is_exact_after_normalising_case_and_punctuation():
    m = oldcomp_match.match_youtube_id(STEM, INDEX)
    assert m["youtube_id"] == "iViRKtsnKu0"
    assert m["method"] == "exact"
    assert m["confidence"] == 1.0


def test_emoji_and_spacing_differences_still_match_exactly():
    rows = [{"id": "ABCDEFGHIJK", "title": "THOR  ⚡ HIGHLIGHTS,  MULTIKILLS [FEB-MAY 2025]"}]
    m = oldcomp_match.match_youtube_id(STEM, rows)
    assert m["youtube_id"] == "ABCDEFGHIJK"
    assert m["method"] == "exact"


def test_small_typo_matches_fuzzily_with_confidence_below_one():
    rows = [{"id": "ABCDEFGHIJK", "title": "THOR HIGHLIGHT, MULTIKILLS [FEB-MAY 2025]"}]
    m = oldcomp_match.match_youtube_id(STEM, rows)
    assert m["youtube_id"] == "ABCDEFGHIJK"
    assert m["method"] == "fuzzy"
    assert 0.85 <= m["confidence"] < 1.0


def test_no_title_close_enough_gives_no_id_rather_than_a_guess():
    rows = [{"id": "zzzzzzzzzzz", "title": "MARVEL RIVALS GAMEPLAY (1st Nov 2025)"}]
    m = oldcomp_match.match_youtube_id(STEM, rows)
    assert m["youtube_id"] is None
    assert m["method"] == "none"


def test_two_equally_close_titles_are_ambiguous_and_refused():
    rows = [{"id": "aaaaaaaaaaa", "title": TITLE + " part"},
            {"id": "bbbbbbbbbbb", "title": TITLE + " PART"}]
    m = oldcomp_match.match_youtube_id(STEM, rows)
    assert m["youtube_id"] is None
    assert m["method"] == "ambiguous"


def test_tier_from_label_understands_game_and_channel_wording():
    assert oldcomp_match.tier_from_label("Quad Kill") == "QUAD"
    assert oldcomp_match.tier_from_label("Quadra!") == "QUAD"
    assert oldcomp_match.tier_from_label("Penta!!! 5 (almost a Hexa)") == "PENTA"
    assert oldcomp_match.tier_from_label("MY FIRST HEXA KILL") == "HEXA"
    assert oldcomp_match.tier_from_label("Triple Kill") == "TRIPLE"
    assert oldcomp_match.tier_from_label("Outro") is None


def _events(*pairs):
    return [{"tier": t, "ts": ts} for t, ts in pairs]


def _parsed(timestamps, clips=()):
    return {"clips": list(clips), "timestamps": timestamps, "format": "timestamps", "unknown": []}


def _ts(start, label):
    return {"timestamp_s": start, "end_s": None, "label": label, "raw": f"{start} - {label}"}


def test_event_matches_timestamp_within_3_seconds():
    events = _events(("QUAD", 105.0))
    parsed = _parsed([_ts(107, "Quadra!")])
    r = oldcomp_match.match_stem_events(events, parsed)
    assert len(r["matched"]) == 1
    row = r["matched"][0]
    assert row["event_ts"] == 105.0
    assert row["tier"] == "QUAD"
    assert row["desc_timestamp_s"] == 107
    assert row["label_tier"] == "QUAD"
    assert r["unmatched_events"] == []
    assert r["unmatched_description_entries"] == []


def test_event_further_than_3_seconds_stays_unmatched_on_both_sides():
    events = _events(("QUAD", 100.0))
    parsed = _parsed([_ts(104, "Quadra!")])
    r = oldcomp_match.match_stem_events(events, parsed)
    assert r["matched"] == []
    assert r["unmatched_events"] == [{"tier": "QUAD", "ts": 100.0}]
    assert r["unmatched_description_entries"] == [_ts(104, "Quadra!")]


def test_only_quad_penta_hexa_events_are_candidates():
    events = _events(("TRIPLE", 50.0), ("DOUBLE", 60.0))
    parsed = _parsed([_ts(50, "Triple")])
    r = oldcomp_match.match_stem_events(events, parsed)
    assert r["matched"] == []
    assert r["unmatched_events"] == []


def test_each_timestamp_is_used_once_and_nearest_wins():
    events = _events(("QUAD", 100.0), ("PENTA", 101.0))
    parsed = _parsed([_ts(101, "Penta!")])
    r = oldcomp_match.match_stem_events(events, parsed)
    assert [m["event_ts"] for m in r["matched"]] == [101.0]
    assert r["unmatched_events"] == [{"tier": "QUAD", "ts": 100.0}]


def test_capture_dt_is_null_when_no_pairing_rule_applies():
    # Timestamp lines carry no capture datetime and the clip list cannot be paired to them,
    # so the matched row must say so instead of inventing one.
    events = _events(("QUAD", 30.0))
    parsed = _parsed([_ts(30, "Quadra!")])
    row = oldcomp_match.match_stem_events(events, parsed)["matched"][0]
    assert row["capture_dt"] is None
    assert row["clip_name"] is None


def test_description_without_timestamps_matches_nothing():
    events = _events(("QUAD", 30.0))
    parsed = {"clips": [], "timestamps": [], "format": "none", "unknown": ["x"]}
    r = oldcomp_match.match_stem_events(events, parsed)
    assert r["matched"] == []
    assert r["unmatched_events"] == [{"tier": "QUAD", "ts": 30.0}]
    assert r["unmatched_description_entries"] == []


def _write_meta(meta, yid, desc_text, stem, events):
    (meta / "channel" / yid).mkdir(parents=True)
    (meta / "channel" / yid / "description.txt").write_text(desc_text, encoding="utf-8")
    (meta / "scan" / stem).mkdir(parents=True)
    (meta / "scan" / stem / "summary.json").write_text(json.dumps({"stem": stem, "events": events}), encoding="utf-8")


def test_match_stem_full_reports_missing_description(tmp_path):
    meta = tmp_path / "meta"
    (meta / "scan" / STEM).mkdir(parents=True)
    (meta / "scan" / STEM / "summary.json").write_text(json.dumps({"events": []}), encoding="utf-8")
    out = oldcomp_match.match_stem_full(meta, STEM, INDEX, source_id="iViRKtsnKu0")
    assert out["status"] == "no_description"
    assert out["youtube_id"] == "iViRKtsnKu0"


def test_match_stem_full_reports_no_youtube_id_without_reading_anything(tmp_path):
    out = oldcomp_match.match_stem_full(tmp_path, STEM, [], source_id=None)
    assert out["youtube_id"] is None
    assert out["status"] == "no_youtube_id"
    assert out["matched"] == []


def test_match_stem_full_end_to_end_with_timestamps(tmp_path):
    meta = tmp_path / "meta"
    desc = "TIMESTAMPS:\n1:45 - Quadra!\n2:00 - Something\n"
    _write_meta(meta, "iViRKtsnKu0", desc, STEM, _events(("QUAD", 105.2), ("PENTA", 400.0)))
    out = oldcomp_match.match_stem_full(meta, STEM, INDEX, source_id=None)
    assert out["status"] == "ok"
    assert out["youtube_id"] == "iViRKtsnKu0"
    assert out["id_source"] == "title"
    assert len(out["matched"]) == 1
    assert out["unmatched_events"] == [{"tier": "PENTA", "ts": 400.0}]
    assert [t["timestamp_s"] for t in out["unmatched_description_entries"]] == [120]


def test_match_stem_full_flags_disagreement_with_source_json(tmp_path):
    meta = tmp_path / "meta"
    _write_meta(meta, "iViRKtsnKu0", "TIMESTAMPS:\n", STEM, [])
    out = oldcomp_match.match_stem_full(meta, STEM, INDEX, source_id="other0000001")
    assert out["youtube_id"] == "iViRKtsnKu0"
    assert out["source_agrees"] is False


def test_match_all_writes_only_to_out_dir_and_not_meta(tmp_path):
    meta = tmp_path / "meta"
    out_dir = tmp_path / "out"
    _write_meta(meta, "iViRKtsnKu0", "TIMESTAMPS:\n1:45 - Quadra!\n", STEM, _events(("QUAD", 105.0)))
    before = sorted(p.relative_to(tmp_path) for p in meta.rglob("*"))
    rows = oldcomp_match.match_all(meta, [STEM], INDEX, {STEM: None}, out_dir)
    assert rows[0]["matched"][0]["event_ts"] == 105.0
    assert (out_dir / (STEM + ".match.json")).exists()
    assert sorted(p.relative_to(tmp_path) for p in meta.rglob("*")) == before


def test_match_all_refuses_out_dir_inside_meta(tmp_path):
    import pytest
    meta = tmp_path / "meta"
    meta.mkdir()
    with pytest.raises(ValueError):
        oldcomp_match.match_all(meta, [], INDEX, {}, meta / "inside")


def test_local_stems_lists_mp4_stems_only(tmp_path):
    (tmp_path / (STEM + ".mp4")).write_bytes(b"")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    assert oldcomp_match.local_stems(tmp_path) == [STEM]


def _load_cli():
    import importlib.util
    repo = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("oldcomp_cli_match", repo / "scripts" / "oldcomp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_match_subcommand_prints_one_row_per_local_stem(tmp_path, capsys):
    root = tmp_path / "OldCompilations"
    root.mkdir()
    (root / (STEM + ".mp4")).write_bytes(b"")
    meta = tmp_path / "meta"
    (meta / "channel_index.json").parent.mkdir(parents=True, exist_ok=True)
    (meta / "channel_index.json").write_text(json.dumps({"rows": INDEX}), encoding="utf-8")
    _write_meta(meta, "iViRKtsnKu0", "TIMESTAMPS:\n1:45 - Quadra!\n", STEM, _events(("QUAD", 105.0)))
    out = tmp_path / "out"
    rc = _load_cli().main(["match", "--root", str(root), "--meta", str(meta), "--out", str(out)])
    assert rc == 0
    text = capsys.readouterr().out
    assert STEM[:40] in text and " y " in text
    assert (out / (STEM + ".match.json")).exists()


def test_match_subcommand_requires_out_argument():
    import pytest
    with pytest.raises(SystemExit):
        _load_cli().main(["match"])


def test_plan_subcommand_accepts_matches_file(tmp_path, capsys):
    meta = tmp_path / "meta"
    (meta / "scan" / STEM).mkdir(parents=True)
    (meta / "scan" / STEM / "summary.json").write_text(
        json.dumps({"events": [{"tier": "QUAD", "ts": 100.0}]}), encoding="utf-8")
    m = tmp_path / "m.json"
    m.write_text(json.dumps({"matched": [{"event_ts": 100.0, "tier": "QUAD",
                                          "capture_dt": "2025-05-18T09:30:00"}]}), encoding="utf-8")
    rc = _load_cli().main(["plan", "--stem", STEM, "--character", "THOR", "--meta", str(meta), "--matches", str(m)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["plan"][0]["clock"] == "description"


# --- capture_dt pairing (Nth clip entry with Nth timestamp line, only when counts agree) ---

CLIPS_3 = ("THOR_2025-05-18_09-30-00.mp4", "THOR_2025-05-18_10-00-00.mp4", "THOR_2025-05-18_11-00-00.mp4")


def _desc_with(stamps_lines, clip_names):
    return ("TIMESTAMPS:\n" + "\n".join(stamps_lines) + "\nVIDEOS:\n" + "\n".join(clip_names) + "\n")


def test_equal_counts_pair_nth_clip_with_nth_timestamp(tmp_path):
    meta = tmp_path / "meta"
    desc = _desc_with(["0:30 - Quadra!", "1:00 - Penta!!!", "2:00 - Quadra!"], CLIPS_3)
    events = _events(("QUAD", 30.5), ("PENTA", 60.0), ("QUAD", 120.2))
    _write_meta(meta, "iViRKtsnKu0", desc, STEM, events)
    out = oldcomp_match.match_stem_full(meta, STEM, INDEX, source_id=None)
    assert out["pairing"] == {"status": "paired", "clips": 3, "stamps": 3}
    by_ts = {m["event_ts"]: m for m in out["matched"]}
    assert by_ts[30.5]["capture_dt"] == "2025-05-18T09:30:00"
    assert by_ts[30.5]["clip_name"] == CLIPS_3[0]
    assert by_ts[60.0]["capture_dt"] == "2025-05-18T10:00:00"
    assert by_ts[120.2]["capture_dt"] == "2025-05-18T11:00:00"


def test_count_mismatch_leaves_capture_dt_none_and_reports_counts(tmp_path):
    meta = tmp_path / "meta"
    desc = _desc_with(["0:30 - Quadra!", "1:00 - Penta!!!"], CLIPS_3)
    _write_meta(meta, "iViRKtsnKu0", desc, STEM, _events(("QUAD", 30.5)))
    out = oldcomp_match.match_stem_full(meta, STEM, INDEX, source_id=None)
    assert out["pairing"] == {"status": "count_mismatch", "clips": 3, "stamps": 2}
    assert len(out["matched"]) == 1
    assert out["matched"][0]["capture_dt"] is None
    assert out["matched"][0]["clip_name"] is None


def test_paired_rows_get_description_clock_in_plan(tmp_path):
    from oldcomp_extract import plan_for_stem
    meta = tmp_path / "meta"
    desc = _desc_with(["0:30 - Quadra!", "1:00 - Penta!!!", "2:00 - Quadra!"], CLIPS_3)
    _write_meta(meta, "iViRKtsnKu0", desc, STEM, _events(("QUAD", 30.5), ("PENTA", 60.0), ("QUAD", 500.0)))
    row = oldcomp_match.match_stem_full(meta, STEM, INDEX, source_id=None)
    plan = plan_for_stem(meta, STEM, "THOR", matches=row)["plan"]
    clocks = {p["start_s"]: p["clock"] for p in plan}
    assert clocks[26.5] == "description"
    assert clocks[56.0] == "description"
    assert clocks[496.0] == "standin"


def _drift_events(stamps, drift):
    return [{"tier": "QUAD", "ts": s + drift(k)} for k, s in enumerate(stamps)]


def test_linear_drift_is_fitted_and_matched_within_3s_of_the_fit():
    stamps = [50.0 + 100.0 * k for k in range(10)]
    noise = [0.4, -0.3, 0.2, -0.1, 0.3, -0.4, 0.1, 0.0, -0.2, 0.25]
    events = [{"tier": "QUAD", "ts": s + 7.0 + 1.6 * k + noise[k]} for k, s in enumerate(stamps)]
    parsed = _parsed([_ts(s, "Quadra!") for s in stamps])
    r = oldcomp_match.match_stem_events(events, parsed)
    assert len(r["matched"]) == 10
    assert all(m["method"] == "fit" for m in r["matched"])
    assert abs(r["fit"]["a"] - 1.016) < 0.002
    assert abs(r["fit"]["b"] - 6.2) < 0.5
    assert r["fit"]["residual_max_s"] <= 0.5
    assert r["unmatched_events"] == [] and r["unmatched_description_entries"] == []


def test_drift_fit_needs_three_unambiguous_anchors():
    events = _events(("QUAD", 107.0), ("QUAD", 400.0))
    parsed = _parsed([_ts(100, "Quadra!"), _ts(380, "Quadra!")])
    r = oldcomp_match.match_stem_events(events, parsed)
    assert r["fit"] is None
    assert r["matched"] == []
    assert len(r["unmatched_events"]) == 2
