"""moves.py - Move a file without leaving a partial copy behind when the move fails.

shutil.move falls back to copy-then-delete across drives, so a failure can leave a truncated file
at the destination. safe_move removes that partial file, but only when it was created by this call.
"""
import logging
import shutil
from pathlib import Path


def safe_move(src: Path, dest: Path) -> None:
    """Move src to dest. On failure, remove a partial dest this call created, then re-raise."""
    dest_existed = dest.exists()
    try:
        shutil.move(str(src), str(dest))
    except OSError:
        if not dest_existed and src.exists():
            try:
                dest.unlink(missing_ok=True)
            except OSError as cleanup_error:
                logging.error("Could not remove partial %s: %s", dest.name, cleanup_error)
        raise
