"""Failed jobs stay short and never wedge the runner; encoding only cleans up its own part file."""
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import encoder
from gui import jobs


def _batch(tmp_path):
    clip = MagicMock()
    clip.path = tmp_path / "a.mp4"
    clip.trim_end = 0
    batch = MagicMock()
    batch.clips = [clip]
    batch.number = 1
    batch.total_duration = 10.0
    batch.duration_str = "0:10"
    return batch


def test_ffmpeg_failure_message_has_no_command_line(tmp_path):
    failed = MagicMock(returncode=1, stdout="", stderr="boom")
    with patch.object(encoder.subprocess, "run", return_value=failed):
        with pytest.raises(subprocess.CalledProcessError) as caught:
            encoder.encode(_batch(tmp_path), "THOR", tmp_path / "out", Path("ffmpeg_marker.exe"))
    text = str(caught.value)
    assert "ffmpeg_marker" not in text
    assert "concat" not in text
    assert "1" in text
    assert len(text) < 120


def test_encode_leaves_another_videos_part_file_alone(tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    other = out_dir / "OTHER_batch1.part.mp4"
    other.write_bytes(b"busy")
    own = out_dir / "THOR_batch1.part.mp4"
    own.write_bytes(b"stale")

    def fake_run(cmd, **kwargs):
        assert not own.exists()
        Path(cmd[-1]).write_bytes(b"video")
        return MagicMock(returncode=0, stdout="", stderr="")

    with patch.object(encoder.subprocess, "run", side_effect=fake_run):
        encoder.encode(_batch(tmp_path), "THOR", out_dir, Path("ffmpeg"))

    assert other.read_bytes() == b"busy"


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
@pytest.mark.parametrize("error", [SystemExit, KeyboardInterrupt, GeneratorExit])
def test_a_base_exception_ends_the_job_as_failed(tmp_path, error):
    runner = jobs.JobRunner(tmp_path / "jobs.json")

    def die(ctx):
        raise error()

    runner.start("test", "dies", die)
    assert runner.wait(5.0)

    assert runner.busy is False
    assert runner.history()[0]["state"] == jobs.FAILED
    assert error.__name__ in runner.history()[0]["error"]
