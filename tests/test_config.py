"""
Tests for config.py - configuration loading and validation.
"""

import json
import re
from pathlib import Path

import pytest

from config import Config, load


def write_config(directory: Path, data: dict) -> Path:
    """Write a config JSON to a temp directory and return its path."""
    p = directory / "config.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


MINIMAL_CONFIG = {
    "clips_path": "C:/Videos/MarvelRivals/Highlights",
    "output_path": "C:/Videos/MarvelRivals/Output",
    "ffmpeg_path": "tools",
    "youtube_channel_id": "UC4xPDj5h-MRmTaa8-xIBfaA",
}

FULL_CONFIG = {
    **MINIMAL_CONFIG,
    "archive_path": "C:/Videos/MarvelRivals/ClipArchive",
    "tesseract_path": r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    "cache_dir": "data/cache",
    "min_batch_seconds": 600,
    "target_batch_seconds": 900,
}


class TestLoad:

    def test_minimal_config_loads(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        assert isinstance(config, Config)

    def test_full_config_loads(self, tmp_path):
        cfg_path = write_config(tmp_path, FULL_CONFIG)
        config = load(cfg_path)
        assert config.min_batch_seconds == 600
        assert config.target_batch_seconds == 900

    def test_clips_path_is_path_object(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        assert isinstance(config.clips_path, Path)

    def test_ffmpeg_path_appends_exe(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        assert config.ffmpeg.name == "ffmpeg.exe"
        assert config.ffprobe.name == "ffprobe.exe"

    def test_archive_path_defaults_when_absent(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        # Default: clips_path.parent / "ClipArchive"
        assert config.archive_path.name == "ClipArchive"

    def test_cache_dir_defaults_when_absent(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        assert config.cache_dir == Path("data/cache")

    def test_target_batch_seconds_defaults_to_900(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        assert config.target_batch_seconds == 900

    def test_min_batch_seconds_defaults_to_900(self, tmp_path):
        cfg_path = write_config(tmp_path, MINIMAL_CONFIG)
        config = load(cfg_path)
        assert config.min_batch_seconds == 900

    def test_missing_file_raises_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError, match="config.json not found"):
            load(tmp_path / "nonexistent.json")

    def test_missing_clips_path_raises_value_error(self, tmp_path):
        data = {k: v for k, v in MINIMAL_CONFIG.items() if k != "clips_path"}
        cfg_path = write_config(tmp_path, data)
        with pytest.raises(ValueError, match="clips_path"):
            load(cfg_path)

    def test_missing_output_path_raises_value_error(self, tmp_path):
        data = {k: v for k, v in MINIMAL_CONFIG.items() if k != "output_path"}
        cfg_path = write_config(tmp_path, data)
        with pytest.raises(ValueError, match="output_path"):
            load(cfg_path)

    def test_missing_ffmpeg_path_raises_value_error(self, tmp_path):
        data = {k: v for k, v in MINIMAL_CONFIG.items() if k != "ffmpeg_path"}
        cfg_path = write_config(tmp_path, data)
        with pytest.raises(ValueError, match="ffmpeg_path"):
            load(cfg_path)

    def test_error_message_mentions_config_example(self, tmp_path):
        data = {k: v for k, v in MINIMAL_CONFIG.items() if k != "clips_path"}
        cfg_path = write_config(tmp_path, data)
        with pytest.raises(ValueError, match="config.example.json"):
            load(cfg_path)

    def test_token_path_absent_is_none(self, tmp_path):
        cfg = load(write_config(tmp_path, dict(MINIMAL_CONFIG)))
        assert cfg.token_path is None

    def test_token_path_empty_is_none(self, tmp_path):
        cfg = load(write_config(tmp_path, {**MINIMAL_CONFIG, "token_path": ""}))
        assert cfg.token_path is None

    def test_token_path_set_is_a_path(self, tmp_path):
        cfg = load(write_config(tmp_path, {**MINIMAL_CONFIG, "token_path": "scratch/token.json"}))
        assert isinstance(cfg.token_path, Path)
        assert cfg.token_path == Path("scratch/token.json")

    def test_trim_end_card_defaults_to_true(self, tmp_path):
        cfg = load(write_config(tmp_path, dict(MINIMAL_CONFIG)))
        assert cfg.trim_end_card is True

    def test_trim_end_card_false_is_respected(self, tmp_path):
        cfg = load(write_config(tmp_path, {**MINIMAL_CONFIG, "trim_end_card": False}))
        assert cfg.trim_end_card is False

    def test_example_config_sets_trim_end_card_true(self):
        example = Path(__file__).resolve().parent.parent / "config" / "config.example.json"
        data = json.loads(example.read_text(encoding="utf-8"))
        assert data["trim_end_card"] is True

    def test_custom_target_batch_seconds(self, tmp_path):
        data = {**FULL_CONFIG, "target_batch_seconds": 1200}
        cfg_path = write_config(tmp_path, data)
        config = load(cfg_path)
        assert config.target_batch_seconds == 1200

    def test_vlc_path_missing_on_disk_is_none(self, tmp_path):
        missing = tmp_path / "missing" / "vlc.exe"
        cfg = load(write_config(tmp_path, {**MINIMAL_CONFIG, "vlc_path": str(missing)}))
        assert cfg.vlc_path is None

    def test_vlc_path_existing_file_is_kept(self, tmp_path):
        vlc = tmp_path / "vlc.exe"
        vlc.write_bytes(b"")
        cfg = load(write_config(tmp_path, {**MINIMAL_CONFIG, "vlc_path": str(vlc)}))
        assert cfg.vlc_path == vlc

    def test_vlc_path_empty_is_none(self, tmp_path, monkeypatch):
        # Empty falls back to the default VLC location; pin that default to a
        # missing file so the test does not depend on VLC being installed.
        import config as config_module
        monkeypatch.setattr(config_module, "_DEFAULT_VLC", tmp_path / "no-vlc.exe")
        cfg = load(write_config(tmp_path, {**MINIMAL_CONFIG, "vlc_path": ""}))
        assert cfg.vlc_path is None


def test_example_config_covers_every_key_config_py_reads():
    root = Path(__file__).resolve().parents[1]
    text = (root / "src" / "config.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'raw(?:\.get\(|\[)"([a-z_0-9]+)"', text))
    example = json.loads((root / "config" / "config.example.json").read_text(encoding="utf-8"))
    missing = sorted(keys - set(example))
    assert not missing, f"config/config.example.json is missing keys config.py reads: {', '.join(missing)}"
