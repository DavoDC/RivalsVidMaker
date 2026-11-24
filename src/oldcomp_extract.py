"""
oldcomp_extract.py - PLAN ONLY: which QUAD+ multikill windows an OldCompilations scan would cut.

Reads a saved scan summary (OldCompilationsMeta/scan/<stem>/summary.json) and returns rows for the
gate to act on later. Nothing here runs ffmpeg or writes a file. Saved events are {"tier", "ts"}
dicts, so the one stamp "ts" serves as both the event start and the peak stamp: the cut runs
PRE_S seconds before it and POST_S seconds after it.
"""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import clip_names

EXTRACT_TIERS = ("QUAD", "PENTA", "HEXA")
PRE_S = 4.0
POST_S = 3.0
_STEM_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_")


def plan_extraction(events, stem, capture_dt_fn: Callable[[str, float], datetime], character) -> list[dict]:
    """
    Rows {tier, start_s, end_s, clip_name, ffmpeg_args} for QUAD/PENTA/HEXA events, sorted by start_s.

    capture_dt_fn(stem, t_s) gives the archive datetime for source time t_s; it is called with the
    window start, so clip names follow the window. ffmpeg_args are input-seek args ("-ss", "-t") for
    the caller to place around its -i. Raises ValueError if two rows would share a clip name.
    """
    rows = []
    for ev in sorted(events, key=lambda e: float(e["ts"])):
        tier = str(ev["tier"]).upper()
        if tier not in EXTRACT_TIERS:
            continue
        ts = float(ev["ts"])
        start_s = max(0.0, ts - PRE_S)
        end_s = ts + POST_S
        clip_name = clip_names.standard_clip_name(character, capture_dt_fn(stem, start_s), tier)
        rows.append({"tier": tier, "start_s": round(start_s, 3), "end_s": round(end_s, 3),
                     "clip_name": clip_name,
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


def plan_for_stem(meta, stem, character) -> dict:
    """Read one saved scan summary under meta and return its plan. Read-only."""
    summary = Path(meta) / "scan" / stem / "summary.json"
    data = json.loads(summary.read_text(encoding="utf-8"))
    events = data.get("events", [])
    plan = plan_extraction(events, stem, stem_capture_dt(stem), character)
    return {"stem": stem, "character": character, "plan": plan,
            "manifest_only": manifest_only_events(events)}
