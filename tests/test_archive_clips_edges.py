"""Archiving keeps an older archived clip, and a stuck cache file does not count as a failed archive."""
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import pipeline


def _file(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_an_archived_clip_with_the_same_name_is_not_overwritten(tmp_path):
    src = _file(tmp_path / "in" / "clip.mp4", b"new")
    old = _file(tmp_path / "archive" / "THOR" / "clip.mp4", b"old")

    with pytest.raises(OSError):
        pipeline._archive_clips([SimpleNamespace(path=src, name=src.name)], "THOR",
                                SimpleNamespace(archive_path=tmp_path / "archive"))

    assert old.read_bytes() == b"old"
    assert src.read_bytes() == b"new"


def test_a_stuck_cache_file_does_not_fail_the_archive(tmp_path, monkeypatch):
    src = _file(tmp_path / "in" / "clip.mp4", b"new")
    cache = _file(tmp_path / "cache" / "clip.ko.json", b"{}")
    monkeypatch.setattr(pipeline.ko_detect, "cache_path", lambda clip: str(cache))
    real_move = shutil.move

    def move(source, dest):
        if source.endswith(".json"):
            raise OSError("locked")
        return real_move(source, dest)

    monkeypatch.setattr(shutil, "move", move)

    pipeline._archive_clips([SimpleNamespace(path=src, name=src.name)], "THOR",
                            SimpleNamespace(archive_path=tmp_path / "archive"))

    assert (tmp_path / "archive" / "THOR" / "clip.mp4").read_bytes() == b"new"
    assert cache.exists()


def test_an_archived_clip_gets_its_own_cache_and_the_older_one_is_kept(tmp_path, monkeypatch):
    src = _file(tmp_path / "in" / "clip.mp4", b"new")
    cache = _file(tmp_path / "cache" / "clip.ko.json", b"new scan")
    dest_dir = tmp_path / "archive" / "THOR"
    _file(dest_dir / "clip.ko.json", b"old scan")
    monkeypatch.setattr(pipeline.ko_detect, "cache_path", lambda clip: str(cache))

    pipeline._archive_clips([SimpleNamespace(path=src, name=src.name)], "THOR",
                            SimpleNamespace(archive_path=tmp_path / "archive"))

    assert (dest_dir / "clip.ko.json").read_bytes() == b"new scan"
    assert b"old scan" in [p.read_bytes() for p in dest_dir.iterdir()]
    assert not cache.exists()
