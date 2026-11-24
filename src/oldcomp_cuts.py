"""
oldcomp_cuts.py - find clip boundaries inside an OldCompilations video and pair them with its clip list.

A compilation is clips joined end to end, and every clip ends with a black Thor-hammer end card.
detect_end_cards finds those cards (one ffmpeg pass per video, 2 fps, a fixed crop correlated against a
reference crop, idle priority, timeout); cards_as_cuts turns the card ends into cut times. detect_cuts is
the older scene-change pass, kept for comparison. pair_segments pairs the Nth segment with the Nth
clip-list entry, and only when the counts agree:
when they differ nothing is paired and the counts are reported. event_capture_rows then gives each
QUAD/PENTA/HEXA scan event the clip's capture datetime plus its offset inside the segment.

Read-only for every input. The only file written is the record JSON that the caller places in its
own output folder (see scripts/oldcomp.py cuts).
"""

import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import desc_parser
import numpy as np
import winproc

QUAD_PLUS = ("QUAD", "PENTA", "HEXA")
# Every clip in an old compilation ends with a black Thor-hammer end card (David, 2026-11-24). The card is
# the segmentation landmark: a fixed 400x400 crop at full 1920x1080 (x 760, y 340), correlated against a
# reference crop taken from the same video. Sampled at 2 fps, gray.
CARD_CROP = "crop=400:400:760:340"
CARD_SIZE = 400
CARD_FPS = 2
# shortcut: swept on 3 test compilations only (Sep 2025 Part 2, Oct 2025 Part 1, Jan 2026 Peak Power), one value for all, no per-video tuning; upgrade when more videos are scanned and a count disagrees
CARD_THRESHOLD = 0.6
SCENE_THRESHOLD = 0.4
SAMPLE_FPS = 2
SCALE_WIDTH = 160
DEFAULT_TIMEOUT_S = 900
SCENE_FILTER = f"fps={SAMPLE_FPS},scale={SCALE_WIDTH}:-2,select='gt(scene,{SCENE_THRESHOLD})',showinfo"
_DURATION = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_PTS_TIME = re.compile(r"pts_time:([\d.]+)")
_IDLE_PRIORITY_CLASS = getattr(subprocess, "IDLE_PRIORITY_CLASS", 0x40)


def parse_ffmpeg_output(stderr: str) -> dict:
    """Duration in seconds (or None) and the sorted scene-cut times, dropping any at 0 s."""
    dm = _DURATION.search(stderr or "")
    duration = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3)) if dm else None
    cuts = sorted({float(t) for t in _PTS_TIME.findall(stderr or "")} - {0.0})
    return {"duration_s": duration, "cut_times": cuts}


def detect_cuts(video, ffmpeg, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """
    Scene-change cut times for one video. status is "ok", "timeout" or "ffmpeg_failed".

    Runs at idle priority with no console window. Writes nothing: the output is the null muxer.
    """
    cmd = [str(ffmpeg), "-hide_banner", "-nostdin", "-i", str(video), "-map", "0:v:0",
           "-vf", SCENE_FILTER, "-an", "-f", "null", "-"]
    flags = (winproc.NO_WINDOW | _IDLE_PRIORITY_CLASS) if os.name == "nt" else 0
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout_s, creationflags=flags)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "cut_times": [], "duration_s": None}
    stderr = r.stderr.decode("utf-8", errors="replace")
    if r.returncode != 0:
        return {"status": "ffmpeg_failed", "cut_times": [], "duration_s": None, "error": stderr[-500:]}
    return {"status": "ok", **parse_ffmpeg_output(stderr)}


def pair_segments(cut_times, duration_s, clips) -> dict:
    """
    Pair segments (cut points plus both ends) with clip-list entries, in order, when the counts agree.

    status is "paired", "no_duration", "no_clips", "count_mismatch" or "unparsed_clip_name". pairs is
    filled only when paired: {segment, start_s, end_s, clip_name, capture_dt} per segment.
    """
    cuts = sorted(t for t in cut_times if duration_s is not None and 0.0 < t < duration_s)
    n_seg = len(cuts) + 1
    out = {"cut_count": len(cuts), "segments": n_seg if duration_s is not None else None,
           "clips": len(clips), "pairs": [], "duration_s": duration_s}
    if duration_s is None:
        return {**out, "status": "no_duration"}
    if not clips:
        return {**out, "status": "no_clips"}
    if n_seg != len(clips):
        return {**out, "status": "count_mismatch"}
    if any(c["capture_dt"] is None for c in clips):
        return {**out, "status": "unparsed_clip_name"}
    bounds = [0.0, *cuts, float(duration_s)]
    pairs = [{"segment": i, "start_s": bounds[i], "end_s": bounds[i + 1], "clip_name": c["raw_name"],
              "capture_dt": c["capture_dt"].isoformat()} for i, c in enumerate(clips)]
    return {**out, "status": "paired", "pairs": pairs}


def event_capture_rows(events, pairing) -> list:
    """
    One row per QUAD/PENTA/HEXA event inside a paired segment: capture = segment clip's capture + offset.

    Returns [] unless pairing status is "paired". Method is always "cuts".
    """
    if not pairing or pairing.get("status") != "paired":
        return []
    rows = []
    for e in sorted(events or [], key=lambda e: float(e["ts"])):
        tier = str(e["tier"]).upper()
        ts = float(e["ts"])
        if tier not in QUAD_PLUS:
            continue
        seg = next((p for p in pairing["pairs"] if p["start_s"] <= ts < p["end_s"]), None)
        if seg is None and pairing["pairs"] and ts == pairing["pairs"][-1]["end_s"]:
            seg = pairing["pairs"][-1]
        if seg is None:
            continue
        offset = ts - seg["start_s"]
        capture = datetime.fromisoformat(seg["capture_dt"]) + timedelta(seconds=offset)
        rows.append({"event_ts": round(ts, 3), "tier": tier, "capture_dt": capture.isoformat(),
                     "clip_name": seg["clip_name"], "segment": seg["segment"],
                     "offset_s": round(offset, 3), "method": "cuts"})
    return rows


def build_record(meta, stem, youtube_id, ffmpeg, video, timeout_s: float = DEFAULT_TIMEOUT_S,
                 detector=detect_cuts) -> dict:
    """
    Detect cuts in one video and pair them with its description clip list. Reads META and the video.

    status is "ok" when detection ran, otherwise "no_youtube_id", "no_description", or the detector's
    failure status. paired is True only when pairing status is "paired". Scan events are not needed
    here: match_stem_full applies them via event_capture_rows.
    """
    rec = {"stem": stem, "youtube_id": youtube_id, "video": str(video), "status": None,
           "cut_count": None, "segments": None, "clip_entries": None, "paired": False, "pairing": None,
           "cut_times": None, "video_size": Path(video).stat().st_size if Path(video).exists() else None}
    if not youtube_id:
        return {**rec, "status": "no_youtube_id"}
    desc = Path(meta) / "channel" / youtube_id / "description.txt"
    if not desc.exists():
        return {**rec, "status": "no_description"}
    parsed = desc_parser.parse_description(desc.read_text(encoding="utf-8-sig"))
    det = detector(video, ffmpeg, timeout_s=timeout_s)
    if det["status"] != "ok":
        return {**rec, "status": det["status"]}
    pairing = pair_segments(det["cut_times"], det["duration_s"], parsed["clips"])
    return {**rec, "status": "ok", "cut_count": pairing["cut_count"], "segments": pairing["segments"],
            "clip_entries": pairing["clips"], "paired": pairing["status"] == "paired", "pairing": pairing,
            "cut_times": det["cut_times"]}


def standardize(a):
    """Flatten to float64 and scale to zero mean, unit spread. None for a flat (constant) array."""
    a = np.asarray(a, dtype=np.float64).ravel()
    sd = a.std()
    return None if sd == 0 else (a - a.mean()) / sd


def card_correlation(frame, ref_std) -> float:
    """Correlation of one frame crop with the standardized reference crop. Intensity-invariant; 0 if flat."""
    f = standardize(frame)
    if f is None or ref_std is None or f.shape != ref_std.shape:
        return 0.0
    return float((f * ref_std).mean())


def card_runs(series, thr: float) -> list:
    """Contiguous (start_s, end_s) spans of samples whose score is above thr."""
    found, start, last = [], None, None
    for t, score in series:
        if score > thr:
            start = t if start is None else start
            last = t
        elif start is not None:
            found.append((start, last))
            start = None
    if start is not None:
        found.append((start, last))
    return found


def pair_cards(runs, clips) -> dict:
    """
    Pair end-card runs with the clip list. Each card's end is a join; the video's last card closes the
    last segment, so the cut points are every card end but the last. Same count rule as pair_segments.
    """
    ends = [e for _, e in runs]
    if not ends:
        return {"status": "no_cards", "card_count": 0, "cut_count": 0, "segments": None,
                "clips": len(clips), "pairs": [], "duration_s": None}
    return {**pair_segments(ends[:-1], ends[-1], clips), "card_count": len(ends)}


def detect_end_cards(video, ffmpeg, ref, timeout_s: float = DEFAULT_TIMEOUT_S, thr: float = CARD_THRESHOLD,
                     fps: float = CARD_FPS) -> dict:
    """
    End-card runs for one video, scored against the reference crop ref (a 400x400 gray array).

    status is "ok", "no_reference", "timeout" or "ffmpeg_failed". Samples are streamed, not stored, and
    the series (time, score) is returned so a threshold can be re-checked without decoding again.
    """
    if ref is None:
        return {"status": "no_reference", "duration_s": None, "series": [], "card_runs": []}
    ref_std = standardize(ref)
    cmd = [str(ffmpeg), "-hide_banner", "-nostdin", "-i", str(video), "-map", "0:v:0",
           "-vf", f"{CARD_CROP},fps={fps},format=gray", "-an", "-f", "rawvideo", "-"]
    flags = (winproc.NO_WINDOW | _IDLE_PRIORITY_CLASS) if os.name == "nt" else 0
    frame_bytes = CARD_SIZE * CARD_SIZE
    series = []
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, creationflags=flags)
        deadline = time.monotonic() + timeout_s
        try:
            i = 0
            while True:
                if time.monotonic() > deadline:
                    proc.kill()
                    proc.wait()
                    return {"status": "timeout", "duration_s": None, "series": [], "card_runs": []}
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                score = card_correlation(np.frombuffer(buf, dtype=np.uint8), ref_std)
                series.append((round(i / fps, 3), round(score, 3)))
                i += 1
        finally:
            if proc.poll() is None:
                proc.kill()
        rc = proc.wait()
        err.seek(0)
        stderr = err.read().decode("utf-8", errors="replace")
    if rc != 0:
        return {"status": "ffmpeg_failed", "duration_s": None, "series": [], "card_runs": [],
                "error": stderr[-500:]}
    duration = parse_ffmpeg_output(stderr)["duration_s"]
    return {"status": "ok", "duration_s": duration, "series": series, "card_runs": card_runs(series, thr)}


def cards_as_cuts(det) -> dict:
    """
    Adapt an end-card detection to the cut shape build_record pairs: each card end but the last is a cut,
    and the last card end is the duration. Failed detections pass through unchanged.
    """
    if det.get("status") != "ok":
        return {"status": det.get("status"), "cut_times": [], "duration_s": None}
    ends = [e for _, e in det["card_runs"]]
    if not ends:
        return {"status": "ok", "cut_times": [], "duration_s": None}
    return {"status": "ok", "cut_times": ends[:-1], "duration_s": ends[-1]}


def cuts_path(out_dir, stem) -> Path:
    return Path(out_dir) / (stem + ".cuts.json")


def check_out_dir(out_dir, forbidden) -> None:
    """Raise ValueError when out_dir is, or sits inside, any forbidden folder (OldCompilations, its Meta)."""
    target = Path(out_dir).resolve()
    for root in forbidden:
        r = Path(root).resolve()
        if r == target or r in target.parents:
            raise ValueError(f"refusing to write inside {r}: {target}")


def write_record(out_dir, stem, rec) -> None:
    """Write a cuts record atomically so a stop mid-write never leaves a corrupt cache file."""
    path = cuts_path(out_dir, stem)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


def cached_record(out_dir, stem, video):
    """The saved record when it finished ok for a video of the same size, else None (rescan)."""
    try:
        rec = json.loads(cuts_path(out_dir, stem).read_text(encoding="utf-8"))
        if rec.get("status") == "ok" and rec.get("video_size") == Path(video).stat().st_size:
            return rec
    except (OSError, ValueError):
        pass
    return None


def parse_black_runs(stderr: str) -> list:
    """(start, end) of every blackdetect run in ffmpeg stderr, rounded to 3 dp."""
    return [(round(float(a), 3), round(float(b), 3))
            for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", stderr)]


def detect_black_gaps(video, ffmpeg, timeout_s: float = DEFAULT_TIMEOUT_S) -> dict:
    """
    End-card style detection for compilations whose clips end in a plain black fade (Squirrel Girl:
    no picture to match). Returns the cards_as_cuts input shape: status, duration_s, card_runs.
    shortcut: any 0.3 s black gap counts as a clip end, upgrade to a per-video count check if a
    compilation holds black frames inside a clip (the pairing already refuses count mismatches).
    """
    cmd = [str(ffmpeg), "-hide_banner", "-nostdin", "-i", str(video), "-vf", "blackdetect=d=0.3:pix_th=0.1",
           "-an", "-f", "null", "-"]
    flags = (winproc.NO_WINDOW | _IDLE_PRIORITY_CLASS) if os.name == "nt" else 0
    try:
        p = subprocess.run(cmd, capture_output=True, creationflags=flags, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "duration_s": None, "card_runs": []}
    stderr = p.stderr.decode("utf-8", errors="replace")
    if p.returncode != 0:
        return {"status": "ffmpeg_failed", "duration_s": None, "card_runs": [], "error": stderr[-500:]}
    return {"status": "ok", "duration_s": parse_ffmpeg_output(stderr)["duration_s"],
            "card_runs": parse_black_runs(stderr)}
