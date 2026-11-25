"""
oldcomp_gate.py - READ-ONLY delete-safety report for the OldCompilations local videos.

One row per local .mp4: SAFE only when every check that has data passes, otherwise NOT SAFE with every
failing reason. The gate never writes, deletes, moves or renames anything and always returns rows (a
crash while checking one video becomes a NOT SAFE reason). It only reports; deleting is David's call.

Checks run (plan 4.6, as far as saved data exists):
  1 metadata   source.json youtube_id, channel/<id>/description.txt and <id>.info.json present
  2 identity   current file size equals source.json bytes and every scan chunk's source_bytes;
               scan duration within DURATION_TOL_S of source.json; head and tail sha256 and mtime
               match the source_fingerprint.json baseline (no baseline entry is NOT SAFE)
  3 scan       summary scanner_version is the current one, chunks 0..n-1 all present with that
               version, frames contiguous, coverage reaches the duration
  6 extraction every QUAD/PENTA/HEXA event is covered by a manifest clip whose [start_s, end_s] window
               contains the event ts and whose tier is at least the event tier (a chain clip covers
               its build-up). Covering clips' files exist, sha256 matches; a STANDIN clock
               is accepted as OK. Manifests without windows fail with a re-extract reason.
Not checked yet (no saved data): segmentation count, description timestamp validation, manual review.
SAFE therefore means "the checks above pass", not the whole plan.
"""

import json
from pathlib import Path

import oldcomp_extract
import oldcomp_fingerprint

END_LINE = "Report only. Nothing deleted. Deletion needs David's explicit approval in a later message."
NOT_CHECKED = "segmentation count, description validation, manual review"
DURATION_TOL_S = 1.0
COVERAGE_TOL_S = 0.5


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _source_rows(meta) -> dict:
    p = Path(meta) / "source.json"
    if not p.exists():
        return {}
    return {v["stem"]: v for v in _json(p).get("videos", [])}


def _check_metadata(meta, src, reasons):
    yid = (src or {}).get("youtube_id")
    if not yid:
        reasons.append("no youtube id in source.json")
        return
    d = Path(meta) / "channel" / yid
    if not (d / "description.txt").exists():
        reasons.append("description.txt missing")
    if not (d / f"{yid}.info.json").exists():
        reasons.append("info.json missing")


def _check_identity(video, src, summary, reasons) -> int | None:
    if not video.exists():
        reasons.append("source video missing")
        return None
    size = video.stat().st_size
    if src is None:
        reasons.append("not in source.json")
        return size
    if src.get("bytes") != size:
        reasons.append(f"size differs from source.json ({size} != {src.get('bytes')})")
    dur = (summary or {}).get("duration")
    if dur is not None and src.get("duration_s") is not None and abs(dur - src["duration_s"]) > DURATION_TOL_S:
        reasons.append(f"scan duration differs from source.json ({dur} != {src['duration_s']})")
    return size


def _check_fingerprint(video, meta, stem, reasons):
    """Head/tail hash and mtime against the saved baseline. Read-only; no entry means NOT SAFE."""
    base = oldcomp_fingerprint.load_baseline(meta)
    entry = (base or {}).get("videos", {}).get(stem) if base else None
    if not isinstance(entry, dict):
        reasons.append("no source fingerprint baseline")
        return
    now = oldcomp_fingerprint.fingerprint(video, chunk=base.get("chunk_bytes"))
    if now["head_sha256"] != entry.get("head_sha256"):
        reasons.append("source head hash differs")
    if now["tail_sha256"] != entry.get("tail_sha256"):
        reasons.append("source tail hash differs")
    if now["mtime_ns"] != entry.get("mtime_ns"):
        reasons.append("source mtime differs")


def _check_scan(meta, stem, summary, version, size, reasons):
    if summary is None:
        reasons.append("no scan summary")
        return
    if summary.get("scanner_version") != version:
        reasons.append(f"scanner_version {summary.get('scanner_version')} != {version}")
    sdir = Path(meta) / "scan" / stem
    chunks = {}
    for p in sdir.iterdir():
        if p.name.startswith("chunk_") and p.suffix == ".json":
            try:
                chunks[int(p.stem.split("_")[1])] = _json(p)
            except (ValueError, OSError):
                chunks[int(p.stem.split("_")[1])] = {}
    if not chunks:
        reasons.append("no scan chunks")
        return
    # Orphans: chunks above the highest current-version index are leftovers of an older scan (a re-scan
    # with fewer or different chunks leaves them behind). They are ignored. Chunks below that index are not.
    current = [i for i, c in chunks.items() if c.get("scanner_version") == version]
    hi = max(current) if current else max(chunks)
    chunks = {i: c for i, c in chunks.items() if i <= hi}
    n = hi + 1
    missing = [i for i in range(n) if i not in chunks]
    if missing:
        reasons.append(f"scan chunk gap: missing {missing[:5]}")
    bad_ver = [i for i, c in chunks.items() if c.get("scanner_version") != version]
    if bad_ver and summary.get("scanner_version") == version:  # else the summary reason already covers it
        reasons.append(f"scanner_version wrong or chunk unreadable in chunks {sorted(bad_ver)[:5]}")
    if size is not None and any(c.get("source_bytes") not in (None, size) for c in chunks.values()):
        reasons.append("scan chunk source_bytes differs from current size")
    good = [chunks[i] for i in sorted(chunks) if chunks[i].get("scores") is not None and "first_idx" in chunks[i]]
    pos = 0
    for c in good:
        if c["first_idx"] != pos:
            reasons.append(f"scan frame gap at chunk {c.get('chunk')}: starts {c['first_idx']}, expected {pos}")
            break
        pos += len(c["scores"])
    if good and not missing:
        fps = good[-1].get("fps") or 15
        end = pos / fps
        dur = summary.get("duration") or 0
        if end < dur - COVERAGE_TOL_S:
            reasons.append(f"scan coverage ends at {end:.1f}s of {dur:.1f}s")


def _check_extraction(staging, stem, summary, reasons):
    events = [e for e in (summary or {}).get("events", []) if str(e["tier"]).upper() in oldcomp_extract.EXTRACT_TIERS]
    if not events:
        return
    mp = oldcomp_extract.manifest_path(staging, stem)
    if not mp.exists():
        reasons.append("no staging manifest")
        return
    clips = _json(mp).get("clips", [])
    windowed = [c for c in clips if c.get("start_s") is not None and c.get("end_s") is not None]
    if len(windowed) < len(clips):
        reasons.append("manifest has no clip windows (old manifest): re-extract to record start_s and end_s")
    for e in events:
        ts = float(e["ts"])
        tier = str(e["tier"]).upper()
        cover = [c for c in windowed if float(c["start_s"]) <= ts <= float(c["end_s"])
                 and _rank(c.get("tier")) >= _rank(tier)]
        if not cover:
            reasons.append(f"event {round(ts, 3)}s {tier} not extracted")
            continue
        for c in cover:
            f = Path(staging) / c["staged_name"]
            if not f.exists():
                reasons.append(f"staged file missing: {c['staged_name']}")
            elif oldcomp_extract.sha256_file(f) != c["sha256"]:
                reasons.append(f"sha256 mismatch: {c['staged_name']}")
            # A STANDIN clock (name carries STANDIN_) is accepted: David chose to archive on the stand-in clock.


def _rank(tier) -> int:
    """Position of an extraction tier in EXTRACT_TIERS; -1 for anything else (never covers)."""
    t = str(tier).upper()
    return oldcomp_extract.EXTRACT_TIERS.index(t) if t in oldcomp_extract.EXTRACT_TIERS else -1


def gate_stem(video, meta, staging, version, src) -> dict:
    stem = Path(video).stem
    reasons: list[str] = []
    try:
        summary = None
        sp = Path(meta) / "scan" / stem / "summary.json"
        try:
            summary = _json(sp) if sp.exists() else None
        except (ValueError, OSError):
            reasons.append("scan summary unreadable")
            summary = None
        _check_metadata(meta, src, reasons)
        size = _check_identity(Path(video), src, summary, reasons)
        if size is not None:
            _check_fingerprint(Path(video), meta, stem, reasons)
        if summary is not None:
            _check_scan(meta, stem, summary, version, size, reasons)
            _check_extraction(staging, stem, summary, reasons)
        elif "scan summary unreadable" not in reasons:
            reasons.append("no scan summary")
    except Exception as e:  # noqa: BLE001 - the gate must always produce a row
        reasons.append(f"gate error: {type(e).__name__}: {e}")
    return {"stem": stem, "verdict": "NOT SAFE" if reasons else "SAFE", "reasons": reasons}


def gate_all(root, meta, staging, version) -> list[dict]:
    """One row per .mp4 directly in root, sorted by name. Read-only."""
    src = _source_rows(meta)
    videos = sorted(p for p in Path(root).iterdir() if p.is_file() and p.suffix.lower() == ".mp4")
    return [gate_stem(v, meta, staging, version, src.get(v.stem)) for v in videos]


def format_report(rows) -> str:
    lines = [f"{'stem':62} {'verdict':9} reasons"]
    for r in rows:
        lines.append(f"{r['stem'][:62]:62} {r['verdict']:9} {'; '.join(r['reasons'])}")
    safe = sum(1 for r in rows if r["verdict"] == "SAFE")
    lines.append(f"SAFE {safe} of {len(rows)}. Not checked: {NOT_CHECKED}.")
    lines.append(END_LINE)
    return "\n".join(lines) + "\n"
