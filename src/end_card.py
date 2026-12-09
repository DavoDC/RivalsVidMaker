"""
end_card.py - Find the dark end card at the tail of a game clip.

2026 Marvel Rivals clips end with a short dark card (a dim hammer logo, mean
luma about 16-25, near-silent audio). Compiles stream copy, so the trim is an
outpoint in the concat list, never a re-encode.

card_seconds is pure and unit-tested. detect_card_seconds runs ffmpeg on the
last 10 s and fails open: any error returns 0.0, so a clip is never trimmed
when detection goes wrong.
"""

import logging
import re
import subprocess
from pathlib import Path

import winproc

TAIL_WINDOW_S = 10.0   # seconds at the end of a clip that are sampled
SAMPLE_STEP_S = 0.25   # fps=4 sampling
LUMA_THRESHOLD = 30.0  # mean luma at or above this is gameplay
BREATH_S = 0.3         # kept after the card starts, so the cut is not abrupt
MIN_CARD_S = 1.0       # shorter cards are left alone


def card_seconds(
    lumas: list[float],
    step: float,
    tail_len: float,
    threshold: float = LUMA_THRESHOLD,
    breath: float = BREATH_S,
    min_card: float = MIN_CARD_S,
) -> float:
    """Seconds of dead end card at the tail of a clip, or 0.0 if none to trim.

    lumas are mean-luma samples taken every `step` seconds across the final
    `tail_len` seconds. The card starts after the last gameplay sample (luma at
    or above threshold). With no gameplay sample at all the gameplay end is
    unknown, so nothing is trimmed.
    """
    last_bright = None
    for i, y in enumerate(lumas):
        if y >= threshold:
            last_bright = i
    if last_bright is None:
        return 0.0
    card = tail_len - (last_bright + 1) * step
    if card < min_card:
        return 0.0
    return max(0.0, card - breath)


def detect_card_seconds(path: Path, duration: float, ffmpeg: Path) -> float:
    """Measure the dark end card of a clip with ffmpeg. Returns 0.0 on any failure."""
    try:
        if duration <= 0:
            return 0.0
        start = max(0.0, duration - TAIL_WINDOW_S)
        tail_len = duration - start
        cmd = [
            str(ffmpeg), "-hide_banner", "-nostats",
            "-ss", f"{start}", "-i", str(path),
            "-vf", "fps=4,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
            "-an", "-f", "null", "-",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True, text=True, errors="replace",
            creationflags=winproc.NO_WINDOW,
            timeout=120,
        )
        lumas = [float(x) for x in re.findall(r"YAVG=([0-9.]+)", proc.stderr or "")]
        return card_seconds(lumas, SAMPLE_STEP_S, tail_len)
    except Exception as e:  # fail open: never trim on error
        logging.debug("end_card: detection failed for %s: %s", path, e)
        return 0.0
