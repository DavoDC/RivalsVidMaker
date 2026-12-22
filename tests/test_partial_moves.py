"""A failed archive or restore leaves no partial file, and never removes a file that was already there."""
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import cleanup
import pipeline
import state


@pytest.fixture
def half_copy(monkeypatch):
    def move(source, dest):
        Path(dest).write_bytes(b"x" * 10)
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "move", move)


def _video(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"v" * 100)
    return path


def test_failed_compile_archive_leaves_no_partial(tmp_path, half_copy):
    src = _video(tmp_path / "in" / "clip.mp4")
    config = SimpleNamespace(archive_path=tmp_path / "archive")

    with pytest.raises(OSError):
        pipeline._archive_clips([SimpleNamespace(path=src, name=src.name)], "THOR", config)

    assert src.read_bytes() == b"v" * 100
    assert not (tmp_path / "archive" / "THOR" / "clip.mp4").exists()


def test_failed_cleanup_archive_leaves_no_partial(tmp_path, half_copy):
    folder = tmp_path / "out"
    src = _video(folder / "clips" / "clip.mp4")
    dest = tmp_path / "archive" / "clip.mp4"
    state.save(state.mark_youtube_confirmed({}, "out"), tmp_path / "state.json")
    action = cleanup.PlannedAction(cleanup.FATE_ARCHIVE, src, "clips", dest)
    plan = cleanup.CleanupPlan("out", folder, tmp_path / "archive", False, (action,), (), cleanup._snapshot(folder))

    result = cleanup.apply_cleanup(plan, tmp_path / "state.json")

    assert len(result.errors) == 1
    assert src.read_bytes() == b"v" * 100
    assert not dest.exists()


def test_failed_restore_leaves_no_partial(tmp_path, half_copy):
    folder = tmp_path / "out"
    src = _video(folder / "clips" / "clip.mp4")
    dest = tmp_path / "highlights" / "clip.mp4"
    action = cleanup.PlannedAction(cleanup.FATE_RESTORE, src, "clips", dest)
    plan = cleanup.UncompilePlan("out", folder, tmp_path / "highlights", "THOR", (action,), (),
                                 cleanup._snapshot(folder))

    result = cleanup.apply_uncompile(plan)

    assert len(result.errors) == 1
    assert src.read_bytes() == b"v" * 100
    assert not dest.exists()


def test_a_file_already_at_the_destination_survives_a_failed_archive(tmp_path, monkeypatch):
    src = _video(tmp_path / "in" / "clip.mp4")
    old = _video(tmp_path / "archive" / "THOR" / "clip.mp4")

    def refuse(source, dest):
        raise OSError("locked")

    monkeypatch.setattr(shutil, "move", refuse)

    with pytest.raises(OSError):
        pipeline._archive_clips([SimpleNamespace(path=src, name=src.name)], "THOR",
                                SimpleNamespace(archive_path=tmp_path / "archive"))

    assert old.read_bytes() == b"v" * 100
