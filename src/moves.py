"""moves.py - Move a file without leaving a partial copy behind when the move fails.

shutil.move falls back to copy-then-delete across drives, so a failure can leave a truncated file
at the destination. safe_move removes that partial file, but only when it was created by this call.
"""
import logging
import os
import shutil
import uuid
from pathlib import Path


def safe_move(src: Path, dest: Path) -> None:
    """Move src to dest through a temporary name, so dest only ever holds a complete file.

    An existing dest is never touched: it raises FileExistsError before anything moves. On any failure
    or interrupt the temporary copy is removed while src still exists, or moved back to src when it
    is the only copy left. The final os.rename refuses to replace a file that appeared meanwhile.
    """
    if dest.exists():
        raise FileExistsError(f"destination already exists: {dest.name}")
    tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.part")
    try:
        shutil.move(str(src), str(tmp))
        os.rename(tmp, dest)
    except BaseException:
        _unwind(src, tmp)
        raise


def _unwind(src: Path, tmp: Path) -> None:
    """Clear the temporary copy after a failed move without ever deleting the only copy of a clip."""
    if src.exists():
        try:
            tmp.unlink(missing_ok=True)
        except OSError as cleanup_error:
            logging.error("Could not remove partial %s: %s", tmp.name, cleanup_error)
    elif tmp.exists():
        try:
            shutil.move(str(tmp), str(src))
        except OSError as restore_error:
            logging.error("Could not move %s back to %s; the only copy is at %s: %s",
                          tmp.name, src.name, tmp, restore_error)
