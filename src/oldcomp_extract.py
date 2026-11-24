"""
oldcomp_extract.py - which QUAD+ multikill windows an OldCompilations scan would cut, and the cut itself.

plan_* functions read a saved scan summary (OldCompilationsMeta/scan/<stem>/summary.json) and are
read-only. extract_stem cuts the planned clips with ffmpeg into a STAGING folder only (never inside
OldCompilations, its Meta folder or the archive) and writes a per-video manifest with sha256s for
the gate. Nothing here deletes, moves or renames any file. Saved events are {"tier", "ts"}
dicts, so the one stamp "ts" serves as both the event start and the peak stamp: the cut runs
PRE_S seconds before it and POST_S seconds after it.
"""

import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import clip_names
import oldcomp_guard
import winproc

STANDIN_PREFIX = "STANDIN_"

EXTRACT_TIERS = ("QUAD", "PENTA", "HEXA")
PRE_S = 4.0
POST_S = 3.0
_STEM_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_")


def plan_extraction(events, stem, capture_dt_fn: Callable[[str, float], datetime], character,
                    matched_dt: dict | None = None) -> list[dict]:
    """
    Rows {tier, start_s, end_s, clip_name, ffmpeg_args, clock} for QUAD/PENTA/HEXA events, by start_s.

    matched_dt maps an event ts (rounded to 3 dp) to the capture datetime at that stamp, taken from
    a description match. Such rows get clock "description" and their window start is that datetime
    shifted by the window offset. Every other row uses capture_dt_fn(stem, start_s) and is tagged
    clock "standin". ffmpeg_args are input-seek args ("-ss", "-t") for the caller to place around its
    -i. Raises ValueError if two rows would share a clip name.
    """
    rows = []
    for ev in sorted(events, key=lambda e: float(e["ts"])):
        tier = str(ev["tier"]).upper()
        if tier not in EXTRACT_TIERS:
            continue
        ts = float(ev["ts"])
        start_s = max(0.0, ts - PRE_S)
        end_s = ts + POST_S
        stamp_dt = (matched_dt or {}).get(round(ts, 3))
        if stamp_dt is not None:
            start_dt, clock = stamp_dt + timedelta(seconds=start_s - ts), "description"
        else:
            start_dt, clock = capture_dt_fn(stem, start_s), "standin"
        clip_name = clip_names.standard_clip_name(character, start_dt, tier)
        rows.append({"tier": tier, "start_s": round(start_s, 3), "end_s": round(end_s, 3),
                     "event_ts": round(ts, 3), "clip_name": clip_name, "clock": clock,
                     "ffmpeg_args": ["-ss", f"{start_s:.3f}", "-t", f"{end_s - start_s:.3f}"]})
    names = [r["clip_name"] for r in rows]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(f"duplicate clip names in plan: {dupes}")
    return sorted(rows, key=lambda r: r["start_s"])


def manifest_only_events(events) -> list[dict]:
    """Every event not cut (TRIPLE, DOUBLE, KO, anything else), in time order, as saved."""
    return [{"tier": str(ev["tier"]).upper(), "ts": float(ev["ts"])}
            for ev in sorted(events, key=lambda e: float(e["ts"]))
            if str(ev["tier"]).upper() not in EXTRACT_TIERS]


def stem_capture_dt(stem) -> Callable[[str, float], datetime]:
    """
    Stand-in capture clock: the stem's leading date at 00:00:00 plus the source offset.

    The real in-game capture time of an old compilation is not in the saved scan, so names built
    from this are provisional until the gate decides the archive clock.
    """
    m = _STEM_DATE_RE.match(stem)
    if not m:
        raise ValueError(f"stem has no leading YYYY-MM-DD date: {stem!r}")
    base = datetime.strptime(m.group(1), "%Y-%m-%d")

    def capture_dt(_stem: str, t_s: float) -> datetime:
        return base + timedelta(seconds=int(t_s))

    return capture_dt


def matched_capture_dt(matches) -> dict:
    """{event ts rounded to 3 dp: datetime} for match rows that carry a capture datetime."""
    out = {}
    for m in (matches or {}).get("matched", []):
        if m.get("capture_dt"):
            out[round(float(m["event_ts"]), 3)] = datetime.fromisoformat(m["capture_dt"])
    return out


def plan_for_stem(meta, stem, character, matches=None) -> dict:
    """
    Read one saved scan summary under meta and return its plan. Read-only.

    matches is an optional oldcomp_match.match_stem_full record. Its capture datetimes name the
    rows they cover (clock "description"); every other row keeps the stand-in clock.
    """
    summary = Path(meta) / "scan" / stem / "summary.json"
    data = json.loads(summary.read_text(encoding="utf-8"))
    events = data.get("events", [])
    plan = plan_extraction(events, stem, stem_capture_dt(stem), character, matched_dt=matched_capture_dt(matches))
    return {"stem": stem, "character": character, "plan": plan,
            "manifest_only": manifest_only_events(events)}


def assert_staging_allowed(out, forbidden_roots) -> None:
    """Raise OldCompViolation if out is, or is inside, any forbidden root (source, meta, archive)."""
    for root in forbidden_roots:
        oldcomp_guard.assert_outside_oldcomp(out, root)


def staged_name(row) -> str:
    """File name in staging: stand-in clock rows carry STANDIN_ so they never look like archive names."""
    return (STANDIN_PREFIX if row["clock"] == "standin" else "") + row["clip_name"]


def cut_command(ffmpeg, video, row, out_path) -> list[str]:
    """
    ffmpeg argv for one clip: input seek, then a re-encode so the cut is frame accurate.

    shortcut: the live pipeline only stream-copies (encoder.py), so there are no encoder settings to
    mirror; libx264 crf 18 + aac is a high-quality stand-in, revisit if archive clips must match a
    specific encoder.
    """
    return [str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error", *row["ffmpeg_args"], "-i", str(video),
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path)]


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest_path(out, stem) -> Path:
    return Path(out) / f"{stem}.manifest.json"


def _run_ffmpeg(cmd) -> int:
    return subprocess.run(cmd, capture_output=True, creationflags=winproc.NO_WINDOW).returncode


def extract_stem(video, stem, character, plan, out, ffmpeg, forbidden_roots, run=_run_ffmpeg) -> dict:
    """
    Cut every plan row into out (a staging folder) and write <stem>.manifest.json there. Returns it.

    Refuses an out inside a forbidden root before any work. An existing staged file is reused only
    when the previous manifest recorded the same sha256; any other existing file raises
    FileExistsError (never overwritten). A failed cut raises RuntimeError and the manifest is not
    written for it, so the gate sees the clip as not extracted.
    """
    assert_staging_allowed(out, forbidden_roots)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    mpath = manifest_path(out, stem)
    prior = {}
    if mpath.exists():
        prior = {c["staged_name"]: c["sha256"] for c in json.loads(mpath.read_text(encoding="utf-8")).get("clips", [])}
    clips = []
    manifest = {"stem": stem, "character": character, "clips": clips}
    try:
        for row in plan:
            name = staged_name(row)
            dest = out / name
            if dest.exists():
                if prior.get(name) != sha256_file(dest):
                    raise FileExistsError(f"staged file exists and is not in the manifest: {dest}")
            else:
                if run(cut_command(ffmpeg, video, row, dest)) != 0 or not dest.exists() or dest.stat().st_size == 0:
                    raise RuntimeError(f"ffmpeg cut failed for {name} (partial file may remain in staging)")
            clips.append({"clip_name": row["clip_name"], "staged_name": name, "sha256": sha256_file(dest),
                          "bytes": dest.stat().st_size, "source_stem": stem, "start_s": row["start_s"],
                          "end_s": row["end_s"], "event_ts": row["event_ts"], "clock": row["clock"],
                          "tier": row["tier"]})
    finally:
        if clips or not plan:  # a partial manifest keeps finished clips resumable; the gate sees the rest missing
            mpath.write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    return manifest
