"""A failed encode must leave low-value clips where they were (not recycled, not archived)."""
from types import SimpleNamespace

import pytest

import pipeline
from tests.test_pipeline import KO_CLIP, TARGET, fakes, no_real_io, tree  # noqa: F401  (fixtures)


@pytest.mark.parametrize("choice", ["recycle", "archive"])
def test_failed_encode_leaves_the_low_value_clip_in_place(tree, fakes, no_real_io, choice):
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    fakes["encode"].side_effect = OSError("disk full")

    with pytest.raises(OSError):
        pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: choice}})

    no_real_io.assert_not_called()
    assert (char_dir / KO_CLIP).exists()
    assert not (cfg.archive_path / "THOR" / KO_CLIP).exists()


def test_successful_encode_still_recycles_the_clip(tree, fakes, no_real_io):
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)

    result = pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "recycle"}})

    assert result.compiled is True
    no_real_io.assert_called_once_with(str(char_dir / KO_CLIP))


def test_nothing_left_to_compile_still_applies_the_choices(tree, fakes, no_real_io):
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    choices = {pc.name: "recycle" for pc in plan.batches[0].clips}

    result = pipeline.apply_compile(cfg, plan, {"clips": choices})

    assert result.compiled is False
    assert no_real_io.call_count == len(choices)


def test_too_little_free_disk_stops_before_encode_and_keeps_clips(tree, fakes, no_real_io, monkeypatch):
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    monkeypatch.setattr("shutil.disk_usage", lambda path: SimpleNamespace(total=1, used=1, free=0))

    with pytest.raises(OSError, match="disk space"):
        pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "recycle"}})

    fakes["encode"].assert_not_called()
    no_real_io.assert_not_called()


def test_a_clip_that_cannot_be_recycled_does_not_abort_the_compile(tree, fakes, no_real_io):
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    no_real_io.side_effect = OSError("in use")

    result = pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "recycle"}})

    assert result.compiled is True
    no_real_io.assert_called_once()


def test_a_second_drive_needs_room_for_the_video_and_the_moved_clips(tree, fakes, no_real_io, monkeypatch):
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    names = [pc.name for pc in plan.batches[0].clips]
    for name in names:
        (char_dir / name).write_bytes(b"x" * 100)
    free = 150 * (len(names) - 1)
    monkeypatch.setattr("shutil.disk_usage", lambda path: SimpleNamespace(total=free, used=0, free=free))
    monkeypatch.setattr(pipeline, "_same_drive", lambda a, b: False, raising=False)

    with pytest.raises(OSError, match="disk space"):
        pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "recycle"}})

    fakes["encode"].assert_not_called()
