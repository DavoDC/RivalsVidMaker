"""Tests for src/oldcomp_runall.py and the run-all subcommand (no scan, no ffmpeg)."""

import importlib.util
from pathlib import Path

import oldcomp_runall

REPO = Path(__file__).resolve().parent.parent


def test_character_from_stem():
    assert oldcomp_runall.character_from_stem("2025-05-18_THOR HIGHLIGHTS [FEB]") == "THOR"
    assert oldcomp_runall.character_from_stem("2025-06-01_SQUIRREL_GIRL x") == "SQUIRREL GIRL"
    assert oldcomp_runall.character_from_stem("2025-06-01_unknown hero") is None


def test_stages_are_three_in_order_with_rescan_estimate():
    stages = oldcomp_runall.stages([{"stem": "a", "duration": 600.0}, {"stem": "b", "duration": 1800.0}], "long-scan-4")
    assert [s["name"] for s in stages] == ["rescan", "extract", "gate"]
    assert abs(stages[0]["est_s"] - 40 * 2.7) < 0.1  # 40 video-minutes
    assert stages[1]["est_s"] is None
    assert "long-scan-4" in stages[0]["desc"]


def test_format_dry_run_lists_stages_and_estimate():
    stages = oldcomp_runall.stages([{"stem": "a", "duration": 6000.0}], "long-scan-4")
    text = oldcomp_runall.format_dry_run(stages)
    assert text.count("stage ") == 3
    assert "rescan" in text and "extract" in text and "gate" in text
    assert "270" in text  # 100 min * 2.7 s = 270 s


def test_run_all_order_and_skips_stems_without_character():
    calls = []
    rows = oldcomp_runall.run_all(
        stems=["2025-05-18_THOR A", "2025-05-19_mystery"],
        rescan=lambda: calls.append("rescan"),
        extract=lambda stem, character: calls.append(("extract", stem, character)),
        gate=lambda: calls.append("gate") or ["row"])
    assert calls == ["rescan", ("extract", "2025-05-18_THOR A", "THOR"), "gate"]
    assert rows["skipped_no_character"] == ["2025-05-19_mystery"]
    assert rows["gate"] == ["row"]


def test_cli_scan_success_exits_0_and_writes_done_line(tmp_path, capsys, monkeypatch):
    # BL-158: the final "done:" emit ran after run_log was closed -> ValueError, exit 1.
    # scan_all is stubbed (monkeypatch restores it) so no video is scanned; only the CLI log/exit path runs.
    root = tmp_path / "OldCompilations"
    root.mkdir()
    meta = tmp_path / "m"
    spec = importlib.util.spec_from_file_location("oldcomp_cli_scan", REPO / "scripts" / "oldcomp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def fake_scan_all(**kw):
        kw["log"]("scanning stub")
        return {"scanned": 0, "skipped": 0, "failed": 0, "plan": []}

    monkeypatch.setattr(mod.oldcomp_scan, "scan_all", fake_scan_all)
    rc = mod.main(["scan", "--root", str(root), "--meta", str(meta), "--state", str(tmp_path / "s.json")])
    assert rc == 0
    log_text = (meta / "_scan_run.log").read_text(encoding="utf-8")
    assert "scanning stub" in log_text
    assert log_text.rstrip().endswith("done: scanned=0 skipped=0 failed=0")
    assert "done: scanned=0 skipped=0 failed=0" in capsys.readouterr().out


def test_cli_run_all_dry_run_prints_three_stages(tmp_path, capsys):
    root = tmp_path / "OldCompilations"
    root.mkdir()
    (root / "2025-05-18_THOR A.mp4").write_bytes(b"x")
    spec = importlib.util.spec_from_file_location("oldcomp_cli", REPO / "scripts" / "oldcomp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.ko_detect.get_duration = lambda p: 60.0
    rc = mod.main(["run-all", "--dry-run", "--root", str(root), "--meta", str(tmp_path / "m"),
                   "--state", str(tmp_path / "s.json"), "--staging", str(tmp_path / "st")])
    out = capsys.readouterr().out
    assert rc == 0 and out.count("stage ") == 3
    assert not (tmp_path / "m").exists() and not (tmp_path / "st").exists()
