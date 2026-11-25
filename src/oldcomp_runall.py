"""
oldcomp_runall.py - the three stages of the OldCompilations run in one place: rescan, whole-chain
extract of every video, gate. Pure planning and ordering; the caller passes the real actions in,
so this module never scans, cuts or touches OldCompilations itself.
"""

import re

import oldcomp_match

RESCAN_S_PER_VIDEO_MIN = 2.7  # measured 2026-11-24 for the long-scan-4 fast NCC profile
_HERO_RE = re.compile(r"(?<![A-Za-z])(SQUIRREL[ _]GIRL|THOR)(?![A-Za-z])")


def character_from_stem(stem: str):
    """Hero named in the stem's title (same roster as desc_parser), or None when none is recognised."""
    m = _HERO_RE.search(oldcomp_match.stem_title(stem).upper())
    return m.group(1).replace("_", " ") if m else None


def stages(plan, version) -> list[dict]:
    """The three stages with a time estimate. plan: [{"stem", "duration" (s)}]. Extract is unmeasured (None)."""
    minutes = sum(float(r["duration"]) for r in plan) / 60.0
    return [
        {"name": "rescan", "est_s": round(minutes * RESCAN_S_PER_VIDEO_MIN, 1),
         "desc": f"scan {len(plan)} videos ({minutes:.0f} video-min) with scanner {version}; current ones are skipped"},
        {"name": "extract", "est_s": None,
         "desc": f"cut one whole-chain clip per chain for {len(plan)} videos into staging (time unmeasured)"},
        {"name": "gate", "est_s": None, "desc": "read-only delete-safety report; deletes nothing"},
    ]


def _hms(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 3600}h{(s % 3600) // 60:02d}m{s % 60:02d}s"


def format_dry_run(stage_rows) -> str:
    lines = []
    for i, s in enumerate(stage_rows, 1):
        est = f"estimate {s['est_s']:.0f} s ({_hms(s['est_s'])})" if s["est_s"] is not None else "estimate unknown"
        lines.append(f"stage {i}/{len(stage_rows)} {s['name']}: {s['desc']}; {est}")
    known = sum(s["est_s"] for s in stage_rows if s["est_s"] is not None)
    lines.append(f"known time {known:.0f} s ({_hms(known)}), a lower bound: extract time is not included")
    return "\n".join(lines) + "\n"


def run_all(stems, rescan, extract, gate) -> dict:
    """Run rescan, then extract(stem, character) per stem, then gate(). Stems with no known hero are skipped and listed."""
    rescan()
    skipped = []
    for stem in stems:
        character = character_from_stem(stem)
        if character is None:
            skipped.append(stem)
            continue
        extract(stem, character)
    return {"skipped_no_character": skipped, "gate": gate()}
