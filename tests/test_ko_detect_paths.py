"""Tests that ko_detect's default paths derive from the repo and the home folder, not a hard-coded user folder."""

import re
from pathlib import Path

import ko_detect

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCE = (REPO_ROOT / "src" / "ko_detect.py").read_text(encoding="utf-8")


def test_source_has_no_hardcoded_users_folder():
    assert not re.search(r"c:[\\/]users", SOURCE, re.IGNORECASE)


def test_ffmpeg_defaults_to_repo_dependencies():
    assert ko_detect.FFMPEG == str(REPO_ROOT / "dependencies" / "ffmpeg" / "ffmpeg.exe")


def test_ffprobe_defaults_to_repo_dependencies():
    assert ko_detect.FFPROBE == str(REPO_ROOT / "dependencies" / "ffmpeg" / "ffprobe.exe")


def test_output_dir_defaults_to_repo_data():
    assert ko_detect.OUTPUT_DIR == str(REPO_ROOT / "data")


def test_ground_truth_lives_under_clips_base():
    assert ko_detect.GROUND_TRUTH.startswith(ko_detect.CLIPS_BASE)
