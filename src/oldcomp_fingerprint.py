"""
oldcomp_fingerprint.py - Source identity baseline for the OldCompilations videos.

fingerprint(path) reads the first and last CHUNK_BYTES (64 MiB; the whole file when smaller) and
returns {bytes, mtime_ns, head_sha256, tail_sha256}. Inputs are opened 'rb' only.

record_all(root, meta) saves one entry per local .mp4 into <meta>/source_fingerprint.json. It never
overwrites an existing stem: a changed source must be reported by the gate, not re-baselined. The write
is atomic (.tmp then replace) and refused inside OldCompilations by oldcomp_guard.

The gate (oldcomp_gate) recomputes with the chunk size recorded in the file and compares head hash,
tail hash and mtime against the saved entry.
"""

import hashlib
import json
import os
from pathlib import Path

import oldcomp_guard

CHUNK_BYTES = 64 << 20
FILE_NAME = "source_fingerprint.json"
_BLOCK = 1 << 20


def _hash_range(f, start, length) -> str:
    h = hashlib.sha256()
    f.seek(start)
    left = length
    while left > 0:
        block = f.read(min(_BLOCK, left))
        if not block:
            break
        h.update(block)
        left -= len(block)
    return h.hexdigest()


def fingerprint(path, chunk=None) -> dict:
    """Read-only. Head and tail hashes cover min(chunk, size) bytes each; they overlap for small files."""
    n = CHUNK_BYTES if chunk is None else chunk
    p = Path(path)
    st = p.stat()
    size = st.st_size
    with open(p, "rb") as f:
        head = _hash_range(f, 0, min(n, size))
        tail = _hash_range(f, max(0, size - n), min(n, size))
    return {"bytes": size, "mtime_ns": st.st_mtime_ns, "head_sha256": head, "tail_sha256": tail}


def load_baseline(meta) -> dict | None:
    """The saved baseline, or None when the file is absent or unreadable."""
    p = Path(meta) / FILE_NAME
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("videos"), dict):
        return None
    return data


def record_all(root, meta, chunk_bytes=None) -> dict:
    """Add a baseline entry for every .mp4 in root whose stem has none yet. Returns added and kept stems."""
    n = CHUNK_BYTES if chunk_bytes is None else chunk_bytes
    out = Path(meta) / FILE_NAME
    oldcomp_guard.assert_outside_oldcomp(out, root)
    existing = load_baseline(meta) or {}
    videos = dict(existing.get("videos", {}))
    if existing and existing.get("chunk_bytes") not in (None, n):
        raise ValueError(f"baseline was recorded with chunk_bytes={existing.get('chunk_bytes')}, not {n}")
    added, kept = [], []
    for v in sorted(Path(root).iterdir(), key=lambda p: p.name):
        if not (v.is_file() and v.suffix.lower() == ".mp4"):
            continue
        if v.stem in videos:
            kept.append(v.stem)
            continue
        videos[v.stem] = fingerprint(v, chunk=n)
        added.append(v.stem)
    Path(meta).mkdir(parents=True, exist_ok=True)
    body = {"chunk_bytes": n, "videos": dict(sorted(videos.items()))}
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)
    return {"added": added, "kept": kept}
