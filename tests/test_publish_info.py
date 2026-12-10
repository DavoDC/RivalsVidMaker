"""publish_info: what the Videos tab shows for pasting into YouTube Studio, read back from the output folder."""
import json
from pathlib import Path

from batcher import Batch
from clip_scanner import Clip
from description_writer import write_description
from publish_info import read_publish_info


def _batch(names):
    clips = [Clip(path=Path(f"/v/{n}"), duration=60.0) for n in names]
    return Batch(number=1, clips=clips)


def _make(tmp_path, names, highlights):
    out = tmp_path / "THOR_vid1"
    batch = _batch(names)
    write_description(batch, "THOR", highlights, out, out_stem="THOR_vid1", title="THOR vid1",
                      date_range="Jan 2026", ko_tiers={"QUAD": 1}, clip_count=len(names))
    (out / "THOR_vid1.mp4").write_bytes(b"x")
    (out / "clips.json").write_text(json.dumps({"clips": [{"name": n} for n in names]}))
    return out


def test_sections_and_video_path(tmp_path):
    out = _make(tmp_path, ["b.mp4", "a.mp4"], [(0.0, 5.0, "QUAD", "b.mp4"), (60.0, 70.0, "PENTA", "a.mp4")])
    info = read_publish_info(out, "THOR_vid1")
    assert info["title"] == "THOR vid1"
    assert info["timestamps"] == "0:00 - 0:05 = Quad Kill\n1:00 - 1:10 = Penta Kill"
    assert info["video_path"] == str(out / "THOR_vid1.mp4")
    assert "0:00" in info["description"]


def test_clip_list_is_in_video_order(tmp_path):
    out = _make(tmp_path, ["b.mp4", "a.mp4"], [])
    assert read_publish_info(out, "THOR_vid1")["clips"] == ["b.mp4", "a.mp4"]


def test_missing_description_gives_none(tmp_path):
    assert read_publish_info(tmp_path / "nope", "nope") is None
