"""Tests for src/oldcomp_fingerprint.py: head/tail hash and mtime baseline for the OldCompilations sources."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

import oldcomp_fingerprint
from oldcomp_guard import OldCompViolation

REPO = Path(__file__).resolve().parent.parent
BODY = b"0123456789"


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def test_fingerprint_small_file_hashes_whole_file_for_head_and_tail(tmp_path):
    p = tmp_path / "a.mp4"
    p.write_bytes(BODY)
    fp = oldcomp_fingerprint.fingerprint(p)
    assert fp["bytes"] == 10
    assert fp["mtime_ns"] == p.stat().st_mtime_ns
    assert fp["head_sha256"] == _sha(BODY) and fp["tail_sha256"] == _sha(BODY)


def test_fingerprint_head_and_tail_windows_are_independent(tmp_path):
    p = tmp_path / "a.mp4"
    p.write_bytes(BODY)
    fp = oldcomp_fingerprint.fingerprint(p, chunk=4)
    assert fp["head_sha256"] == _sha(b"0123")
    assert fp["tail_sha256"] == _sha(b"6789")


def test_changing_first_byte_changes_only_head_hash(tmp_path):
    p = tmp_path / "a.mp4"
    p.write_bytes(BODY)
    before = oldcomp_fingerprint.fingerprint(p, chunk=4)
    p.write_bytes(b"X" + BODY[1:])
    after = oldcomp_fingerprint.fingerprint(p, chunk=4)
    assert after["head_sha256"] != before["head_sha256"]
    assert after["tail_sha256"] == before["tail_sha256"]


def test_changing_last_byte_changes_only_tail_hash(tmp_path):
    p = tmp_path / "a.mp4"
    p.write_bytes(BODY)
    before = oldcomp_fingerprint.fingerprint(p, chunk=4)
    p.write_bytes(BODY[:-1] + b"X")
    after = oldcomp_fingerprint.fingerprint(p, chunk=4)
    assert after["tail_sha256"] != before["tail_sha256"]
    assert after["head_sha256"] == before["head_sha256"]


def _video_tree(tmp_path):
    root, meta = tmp_path / "OldCompilations", tmp_path / "OldCompilationsMeta"
    root.mkdir()
    meta.mkdir()
    (root / "2026-01-01_A.mp4").write_bytes(BODY)
    (root / "2026-01-02_B.mp4").write_bytes(b"other")
    (root / "notes.txt").write_text("not a video", encoding="utf-8")
    return root, meta


def test_record_all_writes_one_entry_per_mp4_into_meta(tmp_path):
    root, meta = _video_tree(tmp_path)
    oldcomp_fingerprint.record_all(root, meta)
    data = json.loads((meta / "source_fingerprint.json").read_text(encoding="utf-8"))
    assert sorted(data["videos"]) == ["2026-01-01_A", "2026-01-02_B"]
    assert data["videos"]["2026-01-01_A"]["head_sha256"] == _sha(BODY)
    assert data["chunk_bytes"] == oldcomp_fingerprint.CHUNK_BYTES


def test_record_all_leaves_no_tmp_file_and_touches_nothing_in_root(tmp_path):
    root, meta = _video_tree(tmp_path)
    before = sorted((str(p), p.stat().st_mtime_ns) for p in root.iterdir())
    oldcomp_fingerprint.record_all(root, meta)
    assert not (meta / "source_fingerprint.json.tmp").exists()
    assert sorted((str(p), p.stat().st_mtime_ns) for p in root.iterdir()) == before


def test_record_all_never_rebaselines_an_existing_stem(tmp_path):
    root, meta = _video_tree(tmp_path)
    oldcomp_fingerprint.record_all(root, meta)
    first = json.loads((meta / "source_fingerprint.json").read_text(encoding="utf-8"))["videos"]["2026-01-01_A"]
    (root / "2026-01-01_A.mp4").write_bytes(b"changed source")
    (root / "2026-01-03_C.mp4").write_bytes(b"new source")
    result = oldcomp_fingerprint.record_all(root, meta)
    data = json.loads((meta / "source_fingerprint.json").read_text(encoding="utf-8"))
    assert data["videos"]["2026-01-01_A"] == first
    assert "2026-01-03_C" in data["videos"]
    assert result["added"] == ["2026-01-03_C"] and result["kept"] == ["2026-01-01_A", "2026-01-02_B"]


def test_record_all_refuses_to_write_inside_oldcompilations(tmp_path):
    root, _ = _video_tree(tmp_path)
    with pytest.raises(OldCompViolation):
        oldcomp_fingerprint.record_all(root, root)


def test_fingerprint_subcommand_writes_baseline(tmp_path, capsys):
    root, meta = _video_tree(tmp_path)
    spec = importlib.util.spec_from_file_location("oldcomp_cli", REPO / "scripts" / "oldcomp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rc = mod.main(["fingerprint", "--root", str(root), "--meta", str(meta)])
    out = capsys.readouterr().out
    assert rc == 0 and "2 added" in out
    assert (meta / "source_fingerprint.json").exists()
