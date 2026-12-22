"""A move lands under a temporary name first, so an interrupted or competing run cannot spoil the destination."""
import shutil
from pathlib import Path

import pytest

from moves import safe_move


def _source(tmp_path: Path) -> Path:
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"v" * 100)
    (tmp_path / "out").mkdir()
    return src


def test_a_killed_copy_leaves_nothing_under_the_final_name(tmp_path, monkeypatch):
    src = _source(tmp_path)
    dest = tmp_path / "out" / "clip.mp4"

    def killed(source, target):
        Path(target).write_bytes(b"v" * 10)
        raise KeyboardInterrupt

    monkeypatch.setattr(shutil, "move", killed)

    with pytest.raises(KeyboardInterrupt):
        safe_move(src, dest)

    assert not dest.exists()
    assert src.read_bytes() == b"v" * 100


def test_a_file_another_run_finished_survives_this_runs_failure(tmp_path, monkeypatch):
    src = _source(tmp_path)
    dest = tmp_path / "out" / "clip.mp4"

    def raced(source, target):
        dest.write_bytes(b"v" * 100)
        raise OSError("source busy")

    monkeypatch.setattr(shutil, "move", raced)

    with pytest.raises(OSError):
        safe_move(src, dest)

    assert dest.read_bytes() == b"v" * 100


def test_a_move_ends_under_the_final_name_with_nothing_left_over(tmp_path):
    src = _source(tmp_path)
    dest = tmp_path / "out" / "clip.mp4"

    safe_move(src, dest)

    assert [p.name for p in dest.parent.iterdir()] == ["clip.mp4"]
    assert not src.exists()


def test_a_failed_final_rename_puts_the_source_back(tmp_path):
    src = _source(tmp_path)
    dest = tmp_path / "out" / "clip.mp4"
    dest.mkdir()

    with pytest.raises(OSError):
        safe_move(src, dest)

    assert src.read_bytes() == b"v" * 100
    assert [p.name for p in dest.parent.iterdir()] == ["clip.mp4"]
    assert list(dest.iterdir()) == []
