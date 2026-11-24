"""
oldcomp_match.py - READ-ONLY match of OldCompilations local stems to YouTube descriptions and scan events.

For each local video stem: find its YouTube id by title (channel_index.json), read that video's
description.txt, parse it with desc_parser, and pair each QUAD/PENTA/HEXA scan event with a
description timestamp line.

Two passes. First, pairs within TIMESTAMP_TOL_S seconds. Then, for events and stamps still unpaired,
a linear clock offset (event_ts = a * desc_ts + b) is least-squares fitted over unambiguous anchors
and the leftovers are paired within TIMESTAMP_TOL_S of that fit. Fit rows say method "fit" and the
stem reports the fit residuals.

Capture datetimes come from the clip list. When the description has exactly as many clip entries as
timestamp lines, the Nth clip entry is taken as the capture of the Nth timestamp line. When the counts
differ, no row gets a capture datetime and pairing status says so. Nothing is guessed. Only the match
JSON is written, and only outside OldCompilationsMeta and OldCompilations. Inputs are read only.
"""

import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import desc_parser
import oldcomp_cuts

QUAD_PLUS = ("QUAD", "PENTA", "HEXA")
TIMESTAMP_TOL_S = 3.0
FIT_WINDOW_S = 30.0
FIT_MIN_ANCHORS = 3
FIT_ROUNDS = 5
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


def _least_squares(points):
    """(a, b) of y = a*x + b over (x, y) points, or None when x has no spread."""
    n = len(points)
    if n < 2:
        return None
    sx = sum(x for x, _ in points)
    sy = sum(y for _, y in points)
    sxx = sum(x * x for x, _ in points)
    sxy = sum(x * y for x, y in points)
    den = n * sxx - sx * sx
    if abs(den) < 1e-9:
        return None
    a = (n * sxy - sx * sy) / den
    return a, (sy - a * sx) / n


def _unique_anchors(ev_ts, st_ts, window):
    """Index pairs (i, j) within window where event i and stamp j have each other as their only neighbour."""
    near_e = {i: [j for j, s in enumerate(st_ts) if abs(s - e) <= window] for i, e in enumerate(ev_ts)}
    near_s = {j: [i for i, e in enumerate(ev_ts) if abs(s - e) <= window] for j, s in enumerate(st_ts)}
    return [(i, js[0]) for i, js in near_e.items() if len(js) == 1 and near_s[js[0]] == [i]]


def _greedy_within(ev_ts, st_ts, left_e, left_t, fit, tol):
    """One-to-one nearest pairs (i, j, residual) of left events and stamps within tol of the fitted line."""
    a, b = fit
    cands = sorted((abs(ev_ts[i] - (a * st_ts[j] + b)), i, j) for i in left_e for j in left_t
                   if abs(ev_ts[i] - (a * st_ts[j] + b)) <= tol)
    used_e, used_t, out = set(), set(), []
    for _, i, j in cands:
        if i in used_e or j in used_t:
            continue
        used_e.add(i)
        used_t.add(j)
        out.append((i, j, ev_ts[i] - (a * st_ts[j] + b)))
    return out


def _fit_leftovers(ev_ts, st_ts, left_e, left_t, tol):
    """Fit event_ts = a * desc_ts + b over unambiguous anchors among leftovers, then pair within tol."""
    anchors = [(left_e[i], left_t[j]) for i, j in
               _unique_anchors([ev_ts[i] for i in left_e], [st_ts[j] for j in left_t], FIT_WINDOW_S)]
    fit = _least_squares([(st_ts[j], ev_ts[i]) for i, j in anchors]) if len(anchors) >= FIT_MIN_ANCHORS else None
    if fit is None:
        return None, [], len(anchors)
    for _ in range(FIT_ROUNDS):
        pairs = _greedy_within(ev_ts, st_ts, left_e, left_t, fit, tol)
        refit = _least_squares([(st_ts[j], ev_ts[i]) for i, j, _ in pairs]) if len(pairs) >= FIT_MIN_ANCHORS else None
        if refit is None or refit == fit:
            break
        fit = refit
    return fit, _greedy_within(ev_ts, st_ts, left_e, left_t, fit, tol), len(anchors)


def _match_row(e, t, label, delta, method, desc_index):
    return {"event_ts": round(float(e["ts"]), 3), "tier": str(e["tier"]).upper(),
            "desc_timestamp_s": t["timestamp_s"], "desc_label": label,
            "label_tier": tier_from_label(label), "desc_index": desc_index,
            "delta_s": round(delta, 3), "method": method, "capture_dt": None, "clip_name": None}


def match_stem_events(events, parsed, tol: float = TIMESTAMP_TOL_S) -> dict:
    """
    Pair QUAD/PENTA/HEXA events with description timestamp lines (see module docstring for the two passes).

    Each matched row carries desc_index, the position of its timestamp line in parsed timestamps,
    and method "fixed" or "fit". capture_dt and clip_name are set later by pair_clips. Returns
    matched rows, unmatched_events as {tier, ts}, the unmatched timestamp entries exactly as
    desc_parser returned them, and fit (None, or {a, b, anchors, matched, residual_max_s}).
    """
    cands = sorted((e for e in events if str(e["tier"]).upper() in QUAD_PLUS), key=lambda e: float(e["ts"]))
    stamps = [t for t in parsed.get("timestamps", []) if t.get("timestamp_s") is not None]
    ev_ts = [float(e["ts"]) for e in cands]
    st_ts = [float(t["timestamp_s"]) for t in stamps]
    pairs = sorted(((abs(st_ts[j] - ev_ts[i]), i, j) for i in range(len(cands)) for j in range(len(stamps))
                    if abs(st_ts[j] - ev_ts[i]) <= tol), key=lambda p: (p[0], p[1], p[2]))
    used_e, used_t, matched = set(), set(), []
    for _, i, j in pairs:
        if i in used_e or j in used_t:
            continue
        used_e.add(i)
        used_t.add(j)
        matched.append(_match_row(cands[i], stamps[j], stamps[j].get("label", ""),
                                  st_ts[j] - ev_ts[i], "fixed", j))
    fit, fit_pairs, n_anchors = _fit_leftovers(ev_ts, st_ts, [i for i in range(len(cands)) if i not in used_e],
                                               [j for j in range(len(stamps)) if j not in used_t], tol)
    for i, j, resid in fit_pairs:
        used_e.add(i)
        used_t.add(j)
        row = _match_row(cands[i], stamps[j], stamps[j].get("label", ""), st_ts[j] - ev_ts[i], "fit", j)
        row["fit_residual_s"] = round(resid, 3)
        matched.append(row)
    matched.sort(key=lambda m: m["event_ts"])
    fit_info = None
    if fit is not None:
        fit_info = {"a": round(fit[0], 6), "b": round(fit[1], 4), "anchors": n_anchors,
                    "matched": len(fit_pairs),
                    "residual_max_s": round(max((abs(r) for _, _, r in fit_pairs), default=0.0), 3)}
    return {"matched": matched,
            "unmatched_events": [{"tier": str(e["tier"]).upper(), "ts": float(e["ts"])}
                                 for i, e in enumerate(cands) if i not in used_e],
            "unmatched_description_entries": [t for j, t in enumerate(stamps) if j not in used_t],
            "fit": fit_info}


def pair_clips(parsed, res) -> dict:
    """
    Set capture_dt and clip_name on matched rows from the clip list, when the counts agree.

    The Nth clip entry is the capture of the Nth timestamp line. Returns the pairing status:
    "paired", "no_clips", "count_mismatch" or "unparsed_clip_name", with the two counts. Rows are
    left with capture_dt None unless the status is "paired".
    """
    clips = parsed.get("clips", [])
    stamps = [t for t in parsed.get("timestamps", []) if t.get("timestamp_s") is not None]
    info = {"clips": len(clips), "stamps": len(stamps)}
    if not clips:
        status = "no_clips"
    elif len(clips) != len(stamps):
        status = "count_mismatch"
    elif any(c["capture_dt"] is None for c in clips):
        status = "unparsed_clip_name"
    else:
        status = "paired"
        for m in res["matched"]:
            clip = clips[m["desc_index"]]
            m["capture_dt"] = clip["capture_dt"].isoformat()
            m["clip_name"] = clip["raw_name"]
    return {"status": status, **info}


def _scan_events(meta, stem):
    """Saved scan events for a stem, or None when the stem has no summary."""
    path = Path(meta) / "scan" / stem / "summary.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8")).get("events", [])


def _quad_plus_as_unmatched(events):
    return [{"tier": str(e["tier"]).upper(), "ts": float(e["ts"])}
            for e in sorted(events or [], key=lambda e: float(e["ts"])) if str(e["tier"]).upper() in QUAD_PLUS]


def _apply_cuts(out, events, cuts) -> None:
    """
    Give QUAD+ events the capture datetime from a cuts record (oldcomp_cuts.build_record).

    An existing description row with no capture datetime is filled in place; an event with no row at
    all gets a new row with method "cuts". Events that gained a capture leave unmatched_events.
    """
    pairing = cuts.get("pairing")
    out["cut_pairing"] = {"status": (pairing or {}).get("status") or cuts.get("status"),
                          "paired": bool(cuts.get("paired")), "cut_count": cuts.get("cut_count"),
                          "segments": cuts.get("segments"), "clip_entries": cuts.get("clip_entries")}
    covered = set()
    for row in oldcomp_cuts.event_capture_rows(events, pairing):
        covered.add(row["event_ts"])
        have = next((m for m in out["matched"] if m["event_ts"] == row["event_ts"]), None)
        if have is None:
            out["matched"].append({"event_ts": row["event_ts"], "tier": row["tier"], "desc_timestamp_s": None,
                                   "desc_label": None, "label_tier": None, "desc_index": None,
                                   "delta_s": None, "method": "cuts", "capture_dt": row["capture_dt"],
                                   "clip_name": row["clip_name"]})
        elif have["capture_dt"] is None:
            have.update(capture_dt=row["capture_dt"], clip_name=row["clip_name"], capture_source="cuts")
    out["matched"].sort(key=lambda m: m["event_ts"])
    out["unmatched_events"] = [u for u in out["unmatched_events"] if round(float(u["ts"]), 3) not in covered]


def match_stem_full(meta, stem, index_rows, source_id, cuts=None) -> dict:
    """
    Full match record for one stem. Reads META only. status says which step could not run.

    cuts is an optional oldcomp_cuts.build_record result for this stem. When its clip pairing is
    paired, QUAD+ events get capture datetimes from it (see _apply_cuts).
    """
    yt = match_youtube_id(stem, index_rows)
    yid = yt["youtube_id"]
    events = _scan_events(meta, stem)
    out = {"stem": stem, "youtube_id": yid, "id_method": yt["method"], "confidence": yt["confidence"],
           "id_source": "title" if yid else None,
           "source_agrees": (source_id == yid) if (yid and source_id) else None,
           "description_format": None, "clip_entries": 0, "matched": [], "pairing": None, "fit": None,
           "cut_pairing": None,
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
    pairing = pair_clips(parsed, res)
    out.update(status="ok", description_format=parsed["format"], clip_entries=len(parsed["clips"]),
               matched=res["matched"], pairing=pairing, fit=res["fit"],
               unmatched_events=res["unmatched_events"],
               unmatched_description_entries=res["unmatched_description_entries"])
    if cuts is not None:
        _apply_cuts(out, events, cuts)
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


def match_all(meta, stems, index_rows, source_ids, out_dir, cuts_dir=None) -> list:
    """
    Match every stem and write one <stem>.match.json per stem into out_dir (never into meta).

    cuts_dir, when given, holds <stem>.cuts.json records from oldcomp_cuts; a stem without one gets no cut rows.
    """
    out_dir = Path(out_dir)
    if Path(meta).resolve() in [out_dir.resolve(), *out_dir.resolve().parents]:
        raise ValueError(f"refusing to write inside OldCompilationsMeta: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for stem in stems:
        cpath = oldcomp_cuts.cuts_path(cuts_dir, stem) if cuts_dir else None
        cuts = json.loads(cpath.read_text(encoding="utf-8")) if cpath and cpath.exists() else None
        row = match_stem_full(meta, stem, index_rows, source_ids.get(stem), cuts=cuts)
        (out_dir / (stem + ".match.json")).write_text(json.dumps(row, indent=1, ensure_ascii=False, default=str),
                                                      encoding="utf-8")
        rows.append(row)
    return rows
