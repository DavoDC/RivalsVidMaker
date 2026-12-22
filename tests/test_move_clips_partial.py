"""A move that fails partway must not leave a truncated clip at the destination."""
from types import SimpleNamespace

import pipeline


def test_a_failed_move_leaves_no_partial_file(tmp_path, monkeypatch):
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"x" * 100)
    clips_dir = tmp_path / "out" / "clips"

    def half_copy(source, dest):
        with open(dest, "wb") as handle:
            handle.write(b"x" * 10)
        raise OSError("disk full")

    monkeypatch.setattr("shutil.move", half_copy)

    pipeline._move_clips(SimpleNamespace(clips=[SimpleNamespace(path=src, name=src.name)]), clips_dir)

    assert src.read_bytes() == b"x" * 100
    assert not (clips_dir / src.name).exists()
