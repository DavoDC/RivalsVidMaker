"""Thin CLI for the OldCompilations archive run. Logic lives in src/oldcomp_scan.py."""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import ko_detect  # noqa: E402
import json  # noqa: E402
import config  # noqa: E402
import oldcomp_extract  # noqa: E402
import oldcomp_fingerprint  # noqa: E402
import oldcomp_gate  # noqa: E402
import oldcomp_guard  # noqa: E402
import oldcomp_cuts  # noqa: E402
import oldcomp_match  # noqa: E402
import oldcomp_runall  # noqa: E402
import oldcomp_scan  # noqa: E402

DEFAULT_STAGING = str(Path.home() / "Videos" / "MarvelRivals" / "OldCompilationsStaging")
DEFAULT_ROOT = str(Path.home() / "Videos" / "MarvelRivals" / "OldCompilations")
DEFAULT_META = str(Path.home() / "Videos" / "MarvelRivals" / "OldCompilationsMeta")


def _run_all(a) -> int:
    version = ko_detect.SCANNER_VERSION
    scan = lambda dry: oldcomp_scan.scan_all(
        root=a.root, meta=a.meta, state_path=a.state, dry_run=dry, version=version,
        duration_fn=ko_detect.get_duration,
        scan_fn=lambda p, checkpoint_dir: ko_detect.scan_video(p, checkpoint_dir=checkpoint_dir), log=print)
    if a.dry_run:
        print(oldcomp_runall.format_dry_run(oldcomp_runall.stages(scan(True)["plan"], version)), end="")
        return 0
    cfg = config.load(Path(__file__).resolve().parent.parent / "config" / "config.json")
    stems = [v.stem for v in oldcomp_scan.list_videos(a.root)]
    out = oldcomp_runall.run_all(
        stems,
        rescan=lambda: scan(False),
        extract=lambda stem, ch: oldcomp_extract.extract_stem(
            Path(a.root) / (stem + ".mp4"), stem, ch,
            oldcomp_extract.plan_for_stem(a.meta, stem, ch)["plan"], a.staging,
            a.ffmpeg or cfg.ffmpeg, [a.root, a.meta, cfg.archive_path]),
        gate=lambda: oldcomp_gate.gate_all(a.root, a.meta, a.staging, version,
                                           archive=getattr(a, "archive", None) or cfg.archive_path))
    for s in out["skipped_no_character"]:
        print(f"skipped (no known hero in stem): {s}")
    print(oldcomp_gate.format_report(out["gate"]), end="")
    return 0


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sc = sub.add_parser("scan", help="scan videos with the NCC scanner")
    sc.add_argument("--root", default=DEFAULT_ROOT)
    sc.add_argument("--meta", default=DEFAULT_META)
    sc.add_argument("--state", required=True, help="path to the run state JSON")
    sc.add_argument("--only", help="substring of the video stem")
    sc.add_argument("--max-videos", type=int)
    sc.add_argument("--order", default="shortest-first", choices=["shortest-first"])
    sc.add_argument("--dry-run", action="store_true")
    pl = sub.add_parser("plan", help="print the extraction plan for one stem as JSON (read-only)")
    pl.add_argument("--stem", required=True)
    pl.add_argument("--character", required=True)
    pl.add_argument("--meta", default=DEFAULT_META)
    pl.add_argument("--matches", help="match JSON from the match subcommand (read-only)")
    mt = sub.add_parser("match", help="match local stems to descriptions and scan events (read-only inputs)")
    mt.add_argument("--root", default=DEFAULT_ROOT)
    mt.add_argument("--meta", default=DEFAULT_META)
    mt.add_argument("--out", required=True, help="folder for <stem>.match.json; must be outside the meta folder")
    mt.add_argument("--only", help="substring of the video stem")
    mt.add_argument("--cuts", help="folder of <stem>.cuts.json records from the cuts subcommand (optional)")
    cu = sub.add_parser("cuts", help="detect clip boundaries per video (ffmpeg, idle priority) and pair with the clip list")
    cu.add_argument("--root", default=DEFAULT_ROOT)
    cu.add_argument("--meta", default=DEFAULT_META)
    cu.add_argument("--out", required=True, help="folder for <stem>.cuts.json; refused inside OldCompilations or its Meta")
    cu.add_argument("--only", help="substring of the video stem")
    cu.add_argument("--timeout", type=int, default=oldcomp_cuts.DEFAULT_TIMEOUT_S, help="seconds per video")
    cu.add_argument("--ffmpeg", help="ffmpeg executable (default: from config)")
    cu.add_argument("--force", action="store_true", help="rescan even when a finished record is saved")
    cu.add_argument("--card-ref", help="reference end card crop (image); omit with --black for plain black fades")
    cu.add_argument("--black", action="store_true", help="clips end in a plain black fade (Squirrel Girl): segment by black gaps")
    ex = sub.add_parser("extract", help="cut planned QUAD+ clips for one stem into a staging folder")
    ex.add_argument("--stem", required=True)
    ex.add_argument("--character", required=True)
    ex.add_argument("--root", default=DEFAULT_ROOT)
    ex.add_argument("--meta", default=DEFAULT_META)
    ex.add_argument("--out", required=True, help="staging folder; refused inside OldCompilations, its Meta or the archive")
    ex.add_argument("--matches", help="match JSON from the match subcommand")
    ex.add_argument("--ffmpeg", help="ffmpeg executable (default: from config)")
    fp = sub.add_parser("fingerprint", help="save head/tail hash and mtime baseline for new local videos (never overwrites)")
    fp.add_argument("--root", default=DEFAULT_ROOT)
    fp.add_argument("--meta", default=DEFAULT_META)
    gt = sub.add_parser("gate", help="read-only delete-safety report for every local video; always exits 0")
    gt.add_argument("--root", default=DEFAULT_ROOT)
    gt.add_argument("--meta", default=DEFAULT_META)
    gt.add_argument("--staging", required=True, help="staging folder holding the extract manifests")
    gt.add_argument("--archive", help="ClipArchive folder, walked recursively (default: archive_path from config)")
    ra = sub.add_parser("run-all", help="rescan, whole-chain extract of every video, then gate (--dry-run prints the stages)")
    ra.add_argument("--root", default=DEFAULT_ROOT)
    ra.add_argument("--meta", default=DEFAULT_META)
    ra.add_argument("--state", required=True, help="path to the run state JSON")
    ra.add_argument("--staging", default=DEFAULT_STAGING, help="staging folder for clips; refused inside OldCompilations or its Meta")
    ra.add_argument("--ffmpeg", help="ffmpeg executable (default: from config)")
    ra.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "run-all":
        return _run_all(a)
    if a.cmd == "fingerprint":
        res = oldcomp_fingerprint.record_all(a.root, a.meta)
        for s in res["added"]:
            print(f"baseline added: {s}")
        print(f"fingerprint: {len(res['added'])} added, {len(res['kept'])} kept (existing entries never overwritten)")
        return 0
    if a.cmd == "gate":
        cfg = config.load(Path(__file__).resolve().parent.parent / "config" / "config.json")
        archive = a.archive or cfg.archive_path
        print(oldcomp_gate.format_report(oldcomp_gate.gate_all(a.root, a.meta, a.staging, ko_detect.SCANNER_VERSION,
                                                               archive=archive)), end="")
        return 0
    if a.cmd == "extract":
        cfg = config.load(Path(__file__).resolve().parent.parent / "config" / "config.json")
        matches = json.loads(Path(a.matches).read_text(encoding="utf-8")) if a.matches else None
        planned = oldcomp_extract.plan_for_stem(a.meta, a.stem, a.character, matches=matches)
        video = Path(a.root) / (a.stem + ".mp4")
        man = oldcomp_extract.extract_stem(video, a.stem, a.character, planned["plan"], a.out,
                                           a.ffmpeg or cfg.ffmpeg, [a.root, a.meta, cfg.archive_path])
        for c in man["clips"]:
            print(f"{c['staged_name']}  {c['bytes']} bytes  {c['clock']}  {c['sha256'][:12]}")
        print(f"extracted {len(man['clips'])} clips for {a.stem}")
        return 0
    if a.cmd == "plan":
        matches = json.loads(Path(a.matches).read_text(encoding="utf-8")) if a.matches else None
        print(json.dumps(oldcomp_extract.plan_for_stem(a.meta, a.stem, a.character, matches=matches),
                         indent=1, ensure_ascii=False))
        return 0
    if a.cmd == "cuts":
        cfg = config.load(Path(__file__).resolve().parent.parent / "config" / "config.json")
        oldcomp_cuts.check_out_dir(a.out, [a.root, a.meta])
        Path(a.out).mkdir(parents=True, exist_ok=True)
        index = oldcomp_match.load_channel_index(a.meta)
        stems = [s for s in oldcomp_match.local_stems(a.root) if not a.only or a.only in s]
        print(f"{'stem':60} {'cuts':>4} {'clips':>5} {'paired':>6} status")
        import cv2
        if a.black:
            detector = lambda v, f, timeout_s: oldcomp_cuts.cards_as_cuts(oldcomp_cuts.detect_black_gaps(v, f, timeout_s=timeout_s))
        else:
            ref = cv2.imread(a.card_ref, cv2.IMREAD_GRAYSCALE) if a.card_ref else None
            if ref is None:
                raise SystemExit("need a readable --card-ref, or --black")
            detector = lambda v, f, timeout_s: oldcomp_cuts.cards_as_cuts(oldcomp_cuts.detect_end_cards(v, f, ref, timeout_s=timeout_s))
        for stem in stems:
            yid = oldcomp_match.match_youtube_id(stem, index)["youtube_id"]
            video = Path(a.root) / (stem + ".mp4")
            rec = None if a.force else oldcomp_cuts.cached_record(a.out, stem, video)
            if rec is None:
                rec = oldcomp_cuts.build_record(a.meta, stem, yid, a.ffmpeg or cfg.ffmpeg, video, timeout_s=a.timeout, detector=detector)
                oldcomp_cuts.write_record(a.out, stem, rec)
            print(f"{stem[:60]:60} {str(rec['cut_count']):>4} {str(rec['clip_entries']):>5} "
                  f"{'y' if rec['paired'] else 'n':>6} {rec['status']}", flush=True)
        return 0
    if a.cmd == "match":
        stems = [s for s in oldcomp_match.local_stems(a.root) if not a.only or a.only in s]
        rows = oldcomp_match.match_all(a.meta, stems, oldcomp_match.load_channel_index(a.meta),
                                       oldcomp_match.load_source_ids(a.meta), a.out, cuts_dir=a.cuts)
        print(f"{'stem':60} {'id':4} {'matched':>7} {'unm_ev':>6} {'unm_desc':>8} status")
        for r in rows:
            print(f"{r['stem'][:60]:60} {'y' if r['youtube_id'] else 'n':4} {len(r['matched']):>7} "
                  f"{len(r['unmatched_events']):>6} {len(r['unmatched_description_entries']):>8} {r['status']}")
        return 0
    run_log = None
    if not a.dry_run:
        log_path = Path(a.meta) / "_scan_run.log"
        oldcomp_guard.assert_outside_oldcomp(log_path, a.root)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        run_log = open(log_path, "a", encoding="utf-8", buffering=1)  # append: runs never clobber each other

    def emit(m):
        print(m, flush=True)
        if run_log:
            run_log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {m}\n")

    try:  # run_log stays open until after the final emit (BL-158)
        try:
            res = oldcomp_scan.scan_all(
                root=a.root, meta=a.meta, state_path=a.state, only=a.only, max_videos=a.max_videos,
                dry_run=a.dry_run, version=ko_detect.SCANNER_VERSION, duration_fn=ko_detect.get_duration,
                scan_fn=lambda p, checkpoint_dir: ko_detect.scan_video(p, checkpoint_dir=checkpoint_dir),
                log=emit)
        except oldcomp_scan.ScanLocked as e:
            emit(str(e))
            return 2
        if a.dry_run:
            for r in res["plan"]:
                print(f"{r['duration'] / 60:8.1f} min  {r['stem']}")
        emit(f"done: scanned={res['scanned']} skipped={res['skipped']} failed={res['failed']}")
        return 1 if res["failed"] else 0
    finally:
        if run_log:
            run_log.close()


if __name__ == "__main__":
    sys.exit(main())
