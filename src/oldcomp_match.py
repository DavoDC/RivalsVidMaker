"""
oldcomp_match.py - READ-ONLY match of OldCompilations local stems to YouTube descriptions and scan events.

For each local video stem: find its YouTube id by title (channel_index.json), read that video's
description.txt, parse it with desc_parser, and pair each QUAD/PENTA/HEXA scan event with a
description timestamp line within TIMESTAMP_TOL_S seconds.

Capture datetimes are NOT filled in here. A description timestamp line gives a position in the
compilation and a clip-list line gives a capture time, and nothing in the description pairs the two.
Matched rows therefore carry capture_dt None until the gate decides a pairing rule. Only the
match JSON is written, and only outside OldCompilationsMeta and OldCompilations. Inputs are read only.
"""

import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import desc_parser

QUAD_PLUS = ("QUAD", "PENTA", "HEXA")
TIMESTAMP_TOL_S = 3.0
TITLE_MIN_RATIO = 0.85
AMBIGUITY_MARGIN = 0.01
_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}_")
_LABEL_TIERS = (("HEXA", re.compile(r"hexa", re.I)), ("PENTA", re.compile(r"penta", re.I)),
                ("QUAD", re.compile(r"quad", re.I)), ("TRIPLE", re.compile(r"triple", re.I)),
                ("DOUBLE", re.compile(r"double", re.I)), ("KO", re.compile(r"\bko\b", re.I)))


def stem_title(stem: str) -> str:
    """The stem without its leading YYYY-MM-DD_ date."""
    return _DATE_PREFIX.sub("", stem, count=1)


def _norm(text: str) -> str:
    """Case, accents and punctuation (emoji included) removed: only letters and digits compared."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in folded if ch.isalnum())


def match_youtube_id(stem: str, index_rows) -> dict:
    """
    Pick the channel-index row whose title matches the stem's title.

    method "exact" when normalised titles are equal and only one row is; "fuzzy" when the best
    similarity is at least TITLE_MIN_RATIO and clearly ahead of the runner-up; "ambiguous" or
    "none" otherwise, with youtube_id None. Nothing is guessed.
    """
    want = _norm(stem_title(stem))
    exact = [r for r in index_rows if _norm(r.get("title", "")) == want]
    if len(exact) == 1:
        return {"youtube_id": exact[0]["id"], "title": exact[0]["title"], "method": "exact", "confidence": 1.0}
    if len(exact) > 1:
        return {"youtube_id": None, "title": None, "method": "ambiguous", "confidence": 0.0}
    scored = sorted(((SequenceMatcher(None, want, _norm(r.get("title", ""))).ratio(), r) for r in index_rows),
                    key=lambda p: p[0], reverse=True)
    if not scored or scored[0][0] < TITLE_MIN_RATIO:
        return {"youtube_id": None, "title": None, "method": "none", "confidence": 0.0}
    best, runner = scored[0], (scored[1][0] if len(scored) > 1 else 0.0)
    if best[0] - runner < AMBIGUITY_MARGIN:
        return {"youtube_id": None, "title": None, "method": "ambiguous", "confidence": round(best[0], 4)}
    return {"youtube_id": best[1]["id"], "title": best[1]["title"], "method": "fuzzy",
            "confidence": round(best[0], 4)}


def tier_from_label(label: str):
    """
    Tier named in a description timestamp label ("Quadra!", "Penta!!!"), or None.

    When a label names two tiers ("Penta!!! (almost a Hexa)") the leftmost one is the tier of the
    moment; the rest is commentary.
    """
    hits = []
    for tier, pattern in _LABEL_TIERS:
        m = pattern.search(label or "")
        if m:
            hits.append((m.start(), tier))
    return min(hits)[1] if hits else None


def match_stem_events(events, parsed, tol: float = TIMESTAMP_TOL_S) -> dict:
    """
    Pair QUAD/PENTA/HEXA events with description timestamp lines within tol seconds.

    Closest pairs are taken first and each side is used once. Returns matched rows (capture_dt and
    clip_name None, see module docstring), unmatched_events as {tier, ts}, and the unmatched
    timestamp entries exactly as desc_parser returned them.
    """
    cands = sorted((e for e in events if str(e["tier"]).upper() in QUAD_PLUS),
                   key=lambda e: float(e["ts"]))
    stamps = [t for t in parsed.get("timestamps", []) if t.get("timestamp_s") is not None]
    pairs = sorted(((abs(float(t["timestamp_s"]) - float(e["ts"])), i, j)
                    for i, e in enumerate(cands) for j, t in enumerate(stamps)
                    if abs(float(t["timestamp_s"]) - float(e["ts"])) <= tol),
                   key=lambda p: (p[0], p[1], p[2]))
    used_e, used_t, matched = set(), set(), []
    for _, i, j in pairs:
        if i in used_e or j in used_t:
            continue
        used_e.add(i)
        used_t.add(j)
        e, t = cands[i], stamps[j]
        label = t.get("label", "")
        matched.append({"event_ts": round(float(e["ts"]), 3), "tier": str(e["tier"]).upper(),
                        "desc_timestamp_s": t["timestamp_s"], "desc_label": label,
                        "label_tier": tier_from_label(label),
                        "delta_s": round(float(t["timestamp_s"]) - float(e["ts"]), 3),
                        "capture_dt": None, "clip_name": None})
    matched.sort(key=lambda m: m["event_ts"])
    return {"matched": matched,
            "unmatched_events": [{"tier": str(e["tier"]).upper(), "ts": float(e["ts"])}
                                 for i, e in enumerate(cands) if i not in used_e],
            "unmatched_description_entries": [t for j, t in enumerate(stamps) if j not in used_t]}


def _scan_events(meta, stem):
    """Saved scan events for a stem, or None when the stem has no summary."""
    path = Path(meta) / "scan" / stem / "summary.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("events", [])


def _quad_plus_as_unmatched(events):
    return [{"tier": str(e["tier"]).upper(), "ts": float(e["ts"])}
            for e in sorted(events or [], key=lambda e: float(e["ts"])) if str(e["tier"]).upper() in QUAD_PLUS]


def match_stem_full(meta, stem, index_rows, source_id) -> dict:
    """Full match record for one stem. Reads META only. status says which step could not run."""
    yt = match_youtube_id(stem, index_rows)
    yid = yt["youtube_id"]
    events = _scan_events(meta, stem)
    out = {"stem": stem, "youtube_id": yid, "id_method": yt["method"], "confidence": yt["confidence"],
           "id_source": "title" if yid else None,
           "source_agrees": (source_id == yid) if (yid and source_id) else None,
           "description_format": None, "clip_entries": 0, "matched": [],
           "unmatched_events": _quad_plus_as_unmatched(events), "unmatched_description_entries": []}
    if not yid:
        out["status"] = "no_youtube_id"
        return out
    desc = Path(meta) / "channel" / yid / "description.txt"
    if events is None:
        out["status"] = "no_scan"
        return out
    if not desc.exists():
        out["status"] = "no_description"
        return out
    parsed = desc_parser.parse_description(desc.read_text(encoding="utf-8-sig"))
    res = match_stem_events(events, parsed)
    out.update(status="ok", description_format=parsed["format"], clip_entries=len(parsed["clips"]),
               matched=res["matched"], unmatched_events=res["unmatched_events"],
               unmatched_description_entries=res["unmatched_description_entries"])
    return out


def load_channel_index(meta) -> list:
    """Rows {id, title, duration} from channel_index.json. Read-only."""
    return json.loads((Path(meta) / "channel_index.json").read_text(encoding="utf-8"))["rows"]


def load_source_ids(meta) -> dict:
    """stem -> youtube_id as recorded in source.json, used only as a cross-check."""
    path = Path(meta) / "source.json"
    if not path.exists():
        return {}
    return {v["stem"]: v.get("youtube_id") for v in json.loads(path.read_text(encoding="utf-8")).get("videos", [])}


def local_stems(root) -> list:
    """Stems of the .mp4 files directly in root, sorted. Read-only."""
    return sorted(p.stem for p in Path(root).iterdir() if p.is_file() and p.suffix.lower() == ".mp4")


def match_all(meta, stems, index_rows, source_ids, out_dir) -> list:
    """Match every stem and write one <stem>.match.json per stem into out_dir (never into meta)."""
    out_dir = Path(out_dir)
    if Path(meta).resolve() in [out_dir.resolve(), *out_dir.resolve().parents]:
        raise ValueError(f"refusing to write inside OldCompilationsMeta: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for stem in stems:
        row = match_stem_full(meta, stem, index_rows, source_ids.get(stem))
        (out_dir / (stem + ".match.json")).write_text(json.dumps(row, indent=1, ensure_ascii=False, default=str),
                                                      encoding="utf-8")
        rows.append(row)
    return rows
