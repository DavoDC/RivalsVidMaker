"""The clips that could not be set aside are the last thing a compile logs, even when it fails later."""
import logging
from unittest.mock import MagicMock

import pytest

import pipeline
from tests.test_pipeline import KO_CLIP, TARGET, fakes, no_real_io, tree  # noqa: F401


def _locked_archive(monkeypatch):
    monkeypatch.setattr(pipeline, "_archive_clips", MagicMock(side_effect=OSError("locked")))


def test_a_finished_compile_ends_by_naming_the_clips(tree, fakes, monkeypatch, caplog):  # noqa: F811
    cfg, char_dir = tree
    _locked_archive(monkeypatch)
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    caplog.set_level(logging.INFO)

    pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "archive"}})

    last = caplog.records[-1].getMessage()
    assert "Could not archive or recycle" in last and KO_CLIP in last


def test_a_compile_that_fails_after_set_aside_still_names_the_clips(tree, fakes, monkeypatch, caplog):  # noqa: F811
    cfg, char_dir = tree
    _locked_archive(monkeypatch)
    monkeypatch.setattr(pipeline, "write_description", MagicMock(side_effect=RuntimeError("disk")))
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    caplog.set_level(logging.INFO)

    with pytest.raises(RuntimeError):
        pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "archive"}})

    last = caplog.records[-1].getMessage()
    assert "Could not archive or recycle" in last and KO_CLIP in last


def test_a_clean_compile_logs_no_such_line(tree, fakes, caplog):  # noqa: F811
    cfg, char_dir = tree
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)
    caplog.set_level(logging.INFO)

    pipeline.apply_compile(cfg, plan, {"clips": {}})

    assert "Could not archive or recycle" not in caplog.text
