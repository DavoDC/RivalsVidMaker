"""Tests that OldCompilations paths derive from the home folder, not a hard-coded per-user folder."""

import re
import subprocess
from pathlib import Path

import channel_fetch

REPO_ROOT = Path(__file__).resolve().parents[1]
USER_PATH = re.compile(r"Users[\\/]+(?!YourName\b)\w+", re.IGNORECASE)


def _tracked_text_files():
    listed = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    for rel in listed:
        if rel == "config/config.json" or rel.startswith(("assets/", "dependencies/")):
            continue
        try:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        yield rel, text


def test_sources_have_no_hardcoded_users_folder():
    hits = []
    for rel, text in _tracked_text_files():
        for lineno, line in enumerate(text.splitlines(), 1):
            if USER_PATH.search(line):
                hits.append(f"{rel}:{lineno}")
    assert not hits, "hard-coded user folder in:\n" + "\n".join(hits)


def test_oldcomp_root_defaults_to_home_videos():
    assert channel_fetch.OLDCOMP_ROOT == Path.home() / "Videos" / "MarvelRivals" / "OldCompilations"


def test_oldcomp_meta_defaults_to_home_videos():
    assert channel_fetch.OLDCOMP_META_DEFAULT == Path.home() / "Videos" / "MarvelRivals" / "OldCompilationsMeta"
