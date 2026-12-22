"""A low-value clip that could not be archived or recycled is named in the result and the job summary."""
from unittest.mock import MagicMock

import pipeline
from gui import bridge
from tests.test_pipeline import KO_CLIP, TARGET, fakes, no_real_io, tree  # noqa: F401


def test_failed_archive_is_named_and_the_clip_stays(tree, fakes, monkeypatch):  # noqa: F811
    cfg, char_dir = tree
    monkeypatch.setattr(pipeline, "_archive_clips", MagicMock(side_effect=OSError("locked")))
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)

    result = pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "archive"}})

    assert result.compiled is True
    assert result.not_set_aside == [KO_CLIP]
    assert (char_dir / KO_CLIP).exists()


def test_failed_recycle_is_named(tree, fakes, no_real_io):  # noqa: F811
    cfg, char_dir = tree
    no_real_io.side_effect = OSError("no recycle bin")
    plan = pipeline.plan_compile(cfg, char_dir, TARGET)

    result = pipeline.apply_compile(cfg, plan, {"clips": {KO_CLIP: "recycle"}})

    assert result.not_set_aside == [KO_CLIP]


def test_the_job_summary_names_the_clip(monkeypatch):
    done = pipeline.CompileResult(compiled=True, not_set_aside=["a.mp4"])
    monkeypatch.setattr(bridge.engine_pipeline, "apply_compile", lambda *args, **kwargs: done)
    monkeypatch.setattr(bridge, "_require_idle", lambda runner: None)
    monkeypatch.setattr(bridge.PLANS, "take", lambda kind, token: object())
    runner = MagicMock()
    bridge.compile(runner, MagicMock(), "token", upload=False)
    ctx = MagicMock()

    runner.start.call_args.args[2](ctx)

    ctx.summary.assert_called_once()
    assert "a.mp4" in ctx.summary.call_args.args[0]
