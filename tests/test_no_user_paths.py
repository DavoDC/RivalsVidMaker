"""Tests that OldCompilations paths derive from the home folder, not a hard-coded per-user folder."""

import re
from pathlib import Path

import channel_fetch

REPO_ROOT = Path(__file__).resolve().parents[1]
USER_PATH = re.compile(r"Users[\\/]+(?!YourName\b)\w+", re.IGNORECASE)
FILES = [
    REPO_ROOT / "src" / "channel_fetch.py",
    REPO_ROOT / "scripts" / "oldcomp.py",
    REPO_ROOT / "scripts" / "once_off" / "download_playlist.py",
    REPO_ROOT / "tests" / "test_ko_ncc.py",
]


def test_sources_have_no_hardcoded_users_folder():
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        assert not USER_PATH.search(text), f"hard-coded user folder in {path.name}"


def test_oldcomp_root_defaults_to_home_videos():
    assert channel_fetch.OLDCOMP_ROOT == Path.home() / "Videos" / "MarvelRivals" / "OldCompilations"


def test_oldcomp_meta_defaults_to_home_videos():
    assert channel_fetch.OLDCOMP_META_DEFAULT == Path.home() / "Videos" / "MarvelRivals" / "OldCompilationsMeta"
