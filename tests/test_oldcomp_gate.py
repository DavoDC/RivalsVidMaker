"""Tests for src/oldcomp_gate.py: the read-only delete-safety report."""

import hashlib
import importlib.util
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import os

import oldcomp_extract
import oldcomp_fingerprint
import oldcomp_gate

REPO = Path(__file__).resolve().parent.parent
STEM = "2026-01-31_THOR TEST"
VER = "long-scan-3"
END_LINE = "Report only. Nothing deleted. Deletion needs David's explicit approval in a later message."


def _tree(tmp_path, *, events=None, clock="description", duration=120.0, size=1000):
    root, meta, staging = tmp_path / "OldCompilations", tmp_path / "OldCompilationsMeta", tmp_path / "staging"
    root.mkdir(parents=True)
    staging.mkdir()
    (root / (STEM + ".mp4")).write_bytes(b"x" * size)
    (meta / "channel" / "abc").mkdir(parents=True)
    (meta / "channel" / "abc" / "description.txt").write_text("d", encoding="utf-8")
    (meta / "channel" / "abc" / "abc.info.json").write_text("{}", encoding="utf-8")
    (meta / "source.json").write_text(json.dumps({"videos": [
        {"stem": STEM, "bytes": size, "duration_s": duration, "youtube_id": "abc"}]}), encoding="utf-8")
    sd = meta / "scan" / STEM
    sd.mkdir(parents=True)
    events = events if events is not None else [{"tier": "QUAD", "ts": 50.0}, {"tier": "DOUBLE", "ts": 5.0}]
    (sd / "summary.json").write_text(json.dumps({"stem": STEM, "scanner_version": VER, "duration": duration,
                                                 "events": events}), encoding="utf-8")
    for i in range(int(-(-duration // 60))):
        (sd / f"chunk_{i:04d}.json").write_text(json.dumps({
            "scanner_version": VER, "chunk": i, "first_idx": i * 900, "fps": 15, "scores": [0] * 900,
            "source_bytes": size}), encoding="utf-8")
    matched = None if clock == "standin" else {round(e["ts"], 3): datetime(2026, 1, 31, 12, 0, 0) for e in events}
    plan = oldcomp_extract.plan_extraction(events, STEM, lambda s, t: datetime(2026, 1, 31, 0, 0, int(t) % 60),
                                           "THOR", matched_dt=matched)

    def run(cmd):
        Path(cmd[-1]).write_bytes(b"clip" + cmd[cmd.index("-ss") + 1].encode())
        return 0
    oldcomp_extract.extract_stem(str(root / (STEM + ".mp4")), STEM, "THOR", plan, staging, "ffmpeg", [], run=run)
    oldcomp_fingerprint.record_all(root, meta)
    return root, meta, staging


def _gate(t):
    return oldcomp_gate.gate_all(t[0], t[1], t[2], VER)[0]


def test_complete_description_clock_video_is_safe(tmp_path):
    r = _gate(_tree(tmp_path))
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_standin_clock_is_ok(tmp_path):
    r = _gate(_tree(tmp_path, clock="standin"))
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_standin_clip_still_needs_its_file(tmp_path):
    t = _tree(tmp_path, clock="standin")
    next(t[2].glob("STANDIN_*.mp4")).unlink()
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE" and any("staged file missing" in x for x in r["reasons"])


def test_manifest_missing_an_event_is_not_extracted(tmp_path):
    t = _tree(tmp_path)
    m = oldcomp_extract.manifest_path(t[2], STEM)
    data = json.loads(m.read_text(encoding="utf-8"))
    data["clips"] = []
    m.write_text(json.dumps(data), encoding="utf-8")
    assert any("not extracted" in x for x in _gate(t)["reasons"])


def test_no_manifest_file_is_not_safe(tmp_path):
    t = _tree(tmp_path)
    other = tmp_path / "empty"
    other.mkdir()
    r = oldcomp_gate.gate_all(t[0], t[1], other, VER)[0]
    assert r["verdict"] == "NOT SAFE" and any("manifest" in x for x in r["reasons"])


def test_sha_mismatch(tmp_path):
    t = _tree(tmp_path)
    next(t[2].glob("*.mp4")).write_bytes(b"changed")
    assert any("sha256 mismatch" in x for x in _gate(t)["reasons"])


def test_missing_staged_file(tmp_path):
    t = _tree(tmp_path)
    # Point the manifest at a name that is not on disk.
    m = oldcomp_extract.manifest_path(t[2], STEM)
    data = json.loads(m.read_text(encoding="utf-8"))
    data["clips"][0]["staged_name"] = "ghost.mp4"
    m.write_text(json.dumps(data), encoding="utf-8")
    assert any("staged file missing" in x for x in _gate(t)["reasons"])


def test_source_size_change_is_not_safe(tmp_path):
    t = _tree(tmp_path)
    (t[0] / (STEM + ".mp4")).write_bytes(b"y" * 5)
    assert any("size" in x for x in _gate(t)["reasons"])


def test_scan_gap(tmp_path):
    t = _tree(tmp_path, duration=180.0)
    chunk = t[1] / "scan" / STEM / "chunk_0001.json"
    chunk.write_text(chunk.read_text(encoding="utf-8").replace('"first_idx": 900', '"first_idx": 1000'),
                     encoding="utf-8")
    assert any("gap" in x for x in _gate(t)["reasons"])


def test_scan_missing_last_chunk_is_short_coverage(tmp_path):
    t = _tree(tmp_path, duration=180.0)
    (t[1] / "scan" / STEM / "chunk_0002.json").write_text("{}", encoding="utf-8")
    assert any("scanner_version" in x or "coverage" in x for x in _gate(t)["reasons"])


def test_wrong_scanner_version(tmp_path):
    t = _tree(tmp_path)
    r = oldcomp_gate.gate_all(t[0], t[1], t[2], "other-version")[0]
    assert any("scanner_version" in x for x in r["reasons"])


def test_missing_description_and_info(tmp_path):
    t = _tree(tmp_path)
    d = t[1] / "channel" / "abc"
    d.joinpath("description.txt").write_bytes(b"")
    assert _gate(t)["verdict"] == "SAFE"
    t2 = _tree(tmp_path / "b")
    (t2[1] / "source.json").write_text(json.dumps({"videos": [
        {"stem": STEM, "bytes": 1000, "duration_s": 120.0, "youtube_id": None}]}), encoding="utf-8")
    assert any("youtube" in x for x in _gate(t2)["reasons"])


def test_corrupt_summary_is_not_safe_not_a_crash(tmp_path):
    t = _tree(tmp_path)
    (t[1] / "scan" / STEM / "summary.json").write_text("not json", encoding="utf-8")
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE" and r["reasons"]


def test_every_local_video_gets_a_row_even_without_any_data(tmp_path):
    root, meta = tmp_path / "OldCompilations", tmp_path / "OldCompilationsMeta"
    root.mkdir()
    meta.mkdir()
    (root / "2026-01-01_A.mp4").write_bytes(b"1")
    (root / "2026-01-02_B.mp4").write_bytes(b"1")
    rows = oldcomp_gate.gate_all(root, meta, tmp_path / "none", VER)
    assert [r["verdict"] for r in rows] == ["NOT SAFE", "NOT SAFE"]
    assert all(r["reasons"] for r in rows)


def test_report_ends_with_report_only_line_and_gate_writes_nothing(tmp_path):
    t = _tree(tmp_path)
    before = sorted((str(p), p.stat().st_mtime_ns) for p in tmp_path.rglob("*"))
    text = oldcomp_gate.format_report(oldcomp_gate.gate_all(t[0], t[1], t[2], VER))
    assert text.rstrip().endswith(END_LINE)
    assert sorted((str(p), p.stat().st_mtime_ns) for p in tmp_path.rglob("*")) == before


def test_gate_subcommand_exits_zero_and_prints_table(tmp_path, capsys):
    t = _tree(tmp_path, clock="standin")
    next(t[2].glob("STANDIN_*.mp4")).unlink()
    spec = importlib.util.spec_from_file_location("oldcomp_cli", REPO / "scripts" / "oldcomp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    empty_archive = tmp_path / "ClipArchive"
    empty_archive.mkdir()
    rc = mod.main(["gate", "--root", str(t[0]), "--meta", str(t[1]), "--staging", str(t[2]),
                   "--archive", str(empty_archive)])
    out = capsys.readouterr().out
    assert rc == 0 and "NOT SAFE" in out and out.rstrip().endswith(END_LINE)


def _edit_manifest(staging, fn):
    m = oldcomp_extract.manifest_path(staging, STEM)
    data = json.loads(m.read_text(encoding="utf-8"))
    fn(data["clips"])
    m.write_text(json.dumps(data), encoding="utf-8")


def test_quad_inside_penta_chain_clip_is_covered(tmp_path):
    # Chain QUAD(10) -> PENTA(12): one clip, tier PENTA, window covers both events.
    t = _tree(tmp_path, events=[{"tier": "QUAD", "ts": 10.0}, {"tier": "PENTA", "ts": 12.0}])
    r = _gate(t)
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_event_outside_every_window_is_not_extracted(tmp_path):
    t = _tree(tmp_path, events=[{"tier": "QUAD", "ts": 50.0}])
    _edit_manifest(t[2], lambda clips: clips[0].update(start_s=100.0, end_s=110.0))
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE"
    assert any("50.0s QUAD not extracted" in x for x in r["reasons"])


def test_clip_with_lower_tier_than_event_fails(tmp_path):
    t = _tree(tmp_path, events=[{"tier": "PENTA", "ts": 50.0}])
    _edit_manifest(t[2], lambda clips: clips[0].update(tier="QUAD"))
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE"
    assert any("50.0s PENTA not extracted" in x for x in r["reasons"])


def test_old_manifest_without_windows_fails_clearly(tmp_path):
    t = _tree(tmp_path, events=[{"tier": "QUAD", "ts": 50.0}])
    def strip_windows(clips):
        for c in clips:
            del c["start_s"], c["end_s"]
    _edit_manifest(t[2], strip_windows)
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE"
    assert any("no clip windows" in x and "re-extract" in x for x in r["reasons"])


def _write_chunk(meta, idx, version, n_scores=900, first_idx=None, fps=15, size=1000):
    sd = meta / "scan" / STEM
    body = {"scanner_version": version, "chunk": idx, "first_idx": idx * 900 if first_idx is None else first_idx,
            "fps": fps, "scores": [0] * n_scores, "source_bytes": size}
    (sd / f"chunk_{idx:04d}.json").write_text(json.dumps(body), encoding="utf-8")


def test_orphan_old_version_chunks_after_current_ones_are_ignored(tmp_path):
    # Re-scan wrote chunks 0..2 at the current version; stale long-scan-2 chunks 3..4 were left behind.
    t = _tree(tmp_path, duration=180.0)
    _write_chunk(t[1], 3, "long-scan-2", first_idx=99999, fps=10)
    _write_chunk(t[1], 4, "long-scan-2", first_idx=1, fps=10)
    r = _gate(t)
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_bad_version_or_unreadable_chunk_below_highest_current_still_fails(tmp_path):
    for label, content in [("stale", None), ("unreadable", "not json")]:
        t = _tree(tmp_path / label, duration=180.0)
        _write_chunk(t[1], 3, "long-scan-2", first_idx=99999, fps=10)
        chunk = t[1] / "scan" / STEM / "chunk_0001.json"
        if content is None:
            _write_chunk(t[1], 1, "long-scan-2")
        else:
            chunk.write_text(content, encoding="utf-8")
        r = _gate(t)
        assert r["verdict"] == "NOT SAFE", label
        assert any("scanner_version wrong or chunk unreadable in chunks [1]" in x for x in r["reasons"]), label


def test_real_coverage_shortfall_with_current_chunks_still_fails(tmp_path):
    t = _tree(tmp_path, duration=180.0)
    _write_chunk(t[1], 2, VER, n_scores=100)  # chunk 2 current version but only 100 frames: ends at 126.7s
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE"
    assert any("coverage ends" in x for x in r["reasons"])


def _rebaseline(t, chunk):
    (t[1] / "source_fingerprint.json").unlink()
    oldcomp_fingerprint.record_all(t[0], t[1], chunk_bytes=chunk)


def test_intact_source_has_no_fingerprint_reason(tmp_path):
    t = _tree(tmp_path)
    assert _gate(t)["reasons"] == []


def test_changed_head_byte_is_reported_as_head_only(tmp_path):
    t = _tree(tmp_path)
    _rebaseline(t, 16)
    src = t[0] / (STEM + ".mp4")
    src.write_bytes(b"y" + src.read_bytes()[1:])
    reasons = _gate(t)["reasons"]
    assert "source head hash differs" in reasons
    assert "source tail hash differs" not in reasons


def test_changed_tail_byte_is_reported_as_tail_only(tmp_path):
    t = _tree(tmp_path)
    _rebaseline(t, 16)
    src = t[0] / (STEM + ".mp4")
    src.write_bytes(src.read_bytes()[:-1] + b"y")
    reasons = _gate(t)["reasons"]
    assert "source tail hash differs" in reasons
    assert "source head hash differs" not in reasons


def test_changed_mtime_alone_is_reported(tmp_path):
    t = _tree(tmp_path)
    src = t[0] / (STEM + ".mp4")
    st = src.stat()
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert _gate(t)["reasons"] == ["source mtime differs"]


def test_missing_fingerprint_file_is_not_safe(tmp_path):
    t = _tree(tmp_path)
    (t[1] / "source_fingerprint.json").unlink()
    r = _gate(t)
    assert r["verdict"] == "NOT SAFE" and r["reasons"] == ["no source fingerprint baseline"]


def test_stem_without_fingerprint_entry_is_not_safe(tmp_path):
    t = _tree(tmp_path)
    p = t[1] / "source_fingerprint.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["videos"] = {}
    p.write_text(json.dumps(data), encoding="utf-8")
    assert "no source fingerprint baseline" in _gate(t)["reasons"]


def test_hash_helper_matches_hashlib(tmp_path):
    p = tmp_path / "f"
    p.write_bytes(b"abc")
    assert oldcomp_extract.sha256_file(p) == hashlib.sha256(b"abc").hexdigest()


def _clip_name(t):
    return json.loads(oldcomp_extract.manifest_path(t[2], STEM).read_text(encoding="utf-8"))["clips"][0]["clip_name"]


def _shift(name, secs):
    m = re.match(r"^(.+?)_(\d{4}-\d\d-\d\d)_(\d\d-\d\d-\d\d)_(\w+)\.mp4$", name)
    dt = datetime.strptime(f"{m[2]}_{m[3]}", "%Y-%m-%d_%H-%M-%S") + timedelta(seconds=secs)
    return f"{m[1]}_{dt:%Y-%m-%d_%H-%M-%S}_{m[4]}.mp4"


def _archive_with(tmp_path, names):
    arch = tmp_path / "ClipArchive"
    for n in names:  # nested on purpose: the archive index walks the whole folder
        p = arch / "THOR" / "2026" / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"a")
    return arch


def _archive_gate(t, arch):
    return oldcomp_gate.gate_all(t[0], t[1], t[2], VER, archive=arch)[0]


def test_exact_name_in_archive_is_safe(tmp_path):
    t = _tree(tmp_path)
    r = _archive_gate(t, _archive_with(tmp_path, [_clip_name(t)]))
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_near_duplicate_within_15s_same_tier_is_safe(tmp_path):
    t = _tree(tmp_path)
    r = _archive_gate(t, _archive_with(tmp_path, [_shift(_clip_name(t), 2)]))
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_same_tier_16s_away_is_not_in_archive(tmp_path):
    t = _tree(tmp_path)
    name = _clip_name(t)
    r = _archive_gate(t, _archive_with(tmp_path, [_shift(name, 16)]))
    assert r["verdict"] == "NOT SAFE" and f"clip not in archive: {name}" in r["reasons"]


def test_same_time_other_tier_is_not_in_archive(tmp_path):
    t = _tree(tmp_path)
    name = _clip_name(t)
    r = _archive_gate(t, _archive_with(tmp_path, [name.replace("_QUAD.mp4", "_PENTA.mp4")]))
    assert r["verdict"] == "NOT SAFE" and f"clip not in archive: {name}" in r["reasons"]


def test_missing_clip_gives_reason_and_not_safe(tmp_path):
    t = _tree(tmp_path)
    name = _clip_name(t)
    r = _archive_gate(t, _archive_with(tmp_path, []))
    assert r["verdict"] == "NOT SAFE" and f"clip not in archive: {name}" in r["reasons"]


def test_archive_none_keeps_old_behaviour(tmp_path):
    t = _tree(tmp_path)
    r = oldcomp_gate.gate_all(t[0], t[1], t[2], VER, archive=None)[0]
    assert r["verdict"] == "SAFE" and r["reasons"] == []


def test_report_names_the_checks_not_run(tmp_path):
    text = oldcomp_gate.format_report(oldcomp_gate.gate_all(*_tree(tmp_path), VER))
    assert "Not checked: segmentation count, manual review." in text
    assert "description validation" not in text
