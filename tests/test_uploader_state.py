"""
Tests for uploader.upload_and_save_state - the step that records each upload
in state["videos"][slug]. upload_video is patched out so no network is used.
"""

from pathlib import Path

import pytest

import uploader
from state import load as load_state, save as save_state


def _seed_state(state_path: Path, state: dict) -> None:
    save_state(state, state_path)


def test_upload_and_save_state_writes_video_entry_and_keeps_others(tmp_path, monkeypatch):
    monkeypatch.setattr(uploader, "upload_video", lambda *a, **k: "abc123")
    state_path = tmp_path / "state.json"
    _seed_state(state_path, {
        "output_folders": {},
        "videos": {"OLD": {"video_id": "old1", "url": "u", "title": "t"}},
    })

    result = uploader.upload_and_save_state(
        None, tmp_path / "x.mp4", "My Title", "desc", "SLUG_1", state_path,
    )

    assert result == "abc123"
    state = load_state(state_path)
    assert state["videos"]["SLUG_1"] == {
        "video_id": "abc123",
        "url": "https://www.youtube.com/watch?v=abc123",
        "title": "My Title",
    }
    assert state["videos"]["OLD"] == {"video_id": "old1", "url": "u", "title": "t"}


def test_upload_and_save_state_creates_videos_key_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(uploader, "upload_video", lambda *a, **k: "abc123")
    state_path = tmp_path / "state.json"
    _seed_state(state_path, {"output_folders": {}})
    assert "videos" not in load_state(state_path)

    uploader.upload_and_save_state(
        None, tmp_path / "x.mp4", "My Title", "desc", "SLUG_1", state_path,
    )

    state = load_state(state_path)
    assert "videos" in state
    assert state["videos"]["SLUG_1"]["video_id"] == "abc123"


def test_upload_failure_propagates_and_leaves_state_file_unchanged(tmp_path, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("upload exploded")

    monkeypatch.setattr(uploader, "upload_video", _boom)
    state_path = tmp_path / "state.json"
    _seed_state(state_path, {
        "output_folders": {},
        "videos": {"OLD": {"video_id": "old1", "url": "u", "title": "t"}},
    })
    before = state_path.read_bytes()

    with pytest.raises(RuntimeError, match="upload exploded"):
        uploader.upload_and_save_state(
            None, tmp_path / "x.mp4", "My Title", "desc", "SLUG_1", state_path,
        )

    assert state_path.read_bytes() == before
