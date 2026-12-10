"""publish_info.py - What to paste into YouTube Studio for one compiled video, read back from its output folder.

Everything comes from files the compile already wrote (the description file and clips.json), so the Videos tab can
show it after a reload or a restart. The description file stays the source of truth; nothing new is written.
"""
from __future__ import annotations

import json
from pathlib import Path

from uploader import parse_description_file

_AI_NOTE = "--- Replace description prompt above with AI output before uploading"


def _sections(text: str) -> dict[str, str]:
    """Split a description file body on its '=== NAME ===' headers."""
    out: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("=== ") and stripped.endswith(" ==="):
            current = stripped[4:-4]
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def _clip_names(folder: Path, highlights_text: str) -> list[str]:
    try:
        data = json.loads((folder / "clips.json").read_text(encoding="utf-8"))
        names = [c["name"] for c in data.get("clips", [])]
        if names:
            return names
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return [ln.split(". ", 1)[1] for ln in highlights_text.splitlines() if ". " in ln]


def read_publish_info(folder: Path, slug: str) -> dict | None:
    """{title, description, timestamps, clips, video_path} for the folder, or None with no description file."""
    desc_file = folder / f"{slug}_description.txt"
    if not desc_file.is_file():
        return None
    title, body = parse_description_file(desc_file)
    sections = _sections(body)
    timestamps = sections.get("TIMESTAMPS", "")
    description = sections.get("DESCRIPTION", "")
    description = "\n".join(ln for ln in description.splitlines() if not ln.startswith(_AI_NOTE)).strip()
    if timestamps:
        description = f"{description}\n\n{timestamps}".strip()
    video = folder / f"{slug}.mp4"
    return {
        "title": title,
        "description": description,
        "timestamps": timestamps,
        "clips": _clip_names(folder, sections.get("HIGHLIGHTS", "")),
        "video_path": str(video) if video.is_file() else "",
    }
