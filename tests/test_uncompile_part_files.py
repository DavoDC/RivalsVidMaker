"""A clip left as a .part file by an interrupted move is never recycled along with its folder."""
from pathlib import Path

import cleanup

PART = "clip_b.mp4." + "0" * 32 + ".part"


def _file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return path


def test_the_folder_is_not_recycled_while_it_holds_a_part_file(tmp_path):
    out = tmp_path / "out" / "THOR_1"
    _file(out / "clips" / "THOR_clip_a.mp4")
    part = _file(out / "clips" / PART)

    plan = cleanup.plan_uncompile(out, tmp_path / "clips")

    assert cleanup.FATE_RECYCLE_FOLDER not in [a.fate for a in plan.actions]
    assert part.name in plan.skipped
    assert part not in [a.path for a in plan.actions]
