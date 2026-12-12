"""Data-source seam (design plan section 6 and 11): src/gui/sources.py and src/gui/fixtures.py.

RealSource is read-only: these tests prove it by fingerprinting a tmp tree
(relative path, kind, size and mtime of every entry) before and after a read.
"""
import ast
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

import clip_cache
import config
from gui import fixtures, sources
from gui.sources import FixtureSource, RealSource, Source

SRC_FILE = Path(sources.__file__).resolve()

# Section 11 scenario names, in the order the design lists them, then near_ready (the Compile closest-list fixture).
SECTION_11 = [
    "empty", "fresh_intake", "needs_decision", "ready", "plan", "scanning",
    "encoding", "upload_failed", "awaiting_live", "cleanup_plan", "huge_archive",
    "long_names", "stale", "config_broken", "busy_refused", "interrupted", "near_ready",
    "held_five", "held_thirty",
]

REQUIRED_KEYS = {
    "fixture", "generated_at", "stale", "config_problems", "job", "unsorted",
    "characters", "low_value", "compile_plan", "output_folders", "cleanup_plan",
    "archive", "activity", "notices",
}

TIER_KEYS = {"KO", "DOUBLE", "TRIPLE", "QUAD", "PENTA", "HEXA"}

FORBIDDEN_IMPORTS = {
    "pipeline", "cleanup", "preprocess", "uploader", "encoder",
    "clip_sorter", "dedup", "ko_detect", "bridge",
}
WRITE_NAMES = {
    "save", "cache_save", "mkdir", "makedirs", "write_text", "write_bytes",
    "unlink", "rename", "replace", "remove", "rmtree", "move", "copy",
    "copy2", "copyfile", "touch",
}


def _make_config(root: Path, **over) -> config.Config:
    """A Config whose tool paths exist, built directly (no config/config.json read)."""
    tools = root / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    for name in ("ffmpeg.exe", "ffprobe.exe", "tesseract.exe"):
        (tools / name).write_bytes(b"x")
    values = dict(
        clips_path=root / "Highlights",
        output_path=root / "Output",
        archive_path=root / "ClipArchive",
        ffmpeg=tools / "ffmpeg.exe",
        ffprobe=tools / "ffprobe.exe",
        cache_dir=root / "cache",
        tesseract=tools / "tesseract.exe",
        min_batch_seconds=600,
        target_batch_seconds=900,
        protect_recent_clips=1,
        state_path=root / "state.json",
        force_rescan_cache=False,
        use_pass2_scanner=False,
        youtube_channel_id="UC_TEST_CHANNEL",
        vlc_path=None,
    )
    values.update(over)
    return config.Config(**values)


def _clip(path: Path, size: int = 32) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"c" * size)
    return path


def _build_tree(root: Path) -> config.Config:
    cfg = _make_config(root)
    hl = cfg.clips_path
    thor_a = _clip(hl / "THOR" / "THOR_2026-07-01_10-00-00.mp4")
    _clip(hl / "THOR" / "THOR_2026-07-01_10-05-00.mp4")
    _clip(hl / "THOR" / "vid1_uploaded" / "THOR_2026-06-01_09-00-00.mp4")
    squirrel = _clip(hl / "SQUIRREL_GIRL" / "SQUIRREL_GIRL_2026-07-02_11-00-00.mp4")
    _clip(hl / "IRON_MAN_2026-07-03_12-00-00.mp4")
    _clip(hl / "THOR_2026-07-04_12-00-00.mp4")
    _clip(cfg.output_path / "thor_vid1" / "thor_vid1.mp4")
    (cfg.output_path / "thor_vid2").mkdir(parents=True)
    arch = _clip(cfg.archive_path / "THOR" / "THOR_2026-05-01_08-00-00.mp4")

    # The scan pipeline keys the cache by character folder: <cache_dir>/<CHARACTER>/.
    clip_cache.cache_save(str(thor_a), str(clip_cache.character_cache_dir(cfg.cache_dir, "THOR")), duration=700.0, ko_result={"tier": "KO"})
    clip_cache.cache_save(str(squirrel), str(clip_cache.character_cache_dir(cfg.cache_dir, "SQUIRREL_GIRL")), duration=100.0, ko_result=None)
    clip_cache.cache_save(str(arch), str(clip_cache.character_cache_dir(cfg.cache_dir, "THOR")), duration=50.0, ko_result={"tier": "QUAD"})

    cfg.state_path.write_text(json.dumps({
        "output_folders": {
            "thor_vid1": {"youtube_confirmed": True, "confirmed_at": "2026-07-05T10:00:00+00:00"},
        },
    }), encoding="utf-8")
    return cfg


def _fingerprint(root: Path) -> list:
    rows = []
    for p in sorted(root.rglob("*")):
        st = p.stat()
        rows.append((p.relative_to(root).as_posix(), p.is_dir(), st.st_size, st.st_mtime_ns))
    return rows


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


# ── Scenarios (section 11) ────────────────────────────────────────────────────

def test_fixture_catalogue_matches_section_11():
    assert set(fixtures.SCENARIOS) == set(SECTION_11)
    assert len(SECTION_11) == 19


@pytest.mark.parametrize("name", SECTION_11)
def test_every_section_11_scenario_loads(name):
    data = FixtureSource(name).read()
    assert REQUIRED_KEYS <= set(data)
    assert data["fixture"] == name
    assert data["config_problems"] is not None
    assert isinstance(data["characters"], list)
    for ch in data["characters"]:
        assert set(ch["tiers"]) == TIER_KEYS


def test_unknown_scenario_is_rejected():
    with pytest.raises(ValueError):
        FixtureSource("no_such_scenario")


def test_fixture_read_returns_a_copy():
    first = FixtureSource("ready").read()
    first["characters"].clear()
    assert FixtureSource("ready").read()["characters"] != []


def test_fixture_data_is_plain_and_invented():
    for name in SECTION_11:
        for text in _strings(FixtureSource(name).read()):
            assert "\\" not in text, text
            assert not re.search(r"[A-Za-z]:[\\/]", text), text
            assert "Users" not in text, text
            assert not re.search(r"UC[A-Za-z0-9_-]{20,}", text), text


def test_config_broken_reports_missing_tools_and_stale_has_old_timestamp():
    broken = FixtureSource("config_broken").read()
    assert broken["config_problems"]
    stale = FixtureSource("stale").read()
    assert stale["stale"] is True
    assert datetime.fromisoformat(stale["generated_at"]) < datetime.fromisoformat(fixtures.GENERATED_AT)


def test_protocol_is_satisfied_by_both_sources(tmp_path):
    assert isinstance(FixtureSource("empty"), Source)
    assert isinstance(RealSource(_make_config(tmp_path)), Source)


def test_ready_counts_total_clip_time_not_one_batch():
    """Batches seal at the target, so with min == target no single batch reaches it: total time must decide."""
    from clip_scanner import Clip
    clips = [Clip(path=Path("a.mp4"), duration=500.0), Clip(path=Path("b.mp4"), duration=400.0)]
    assert sources._is_ready(clips, 900, 900) is True
    assert sources._is_ready(clips[:1], 900, 900) is False


def test_ready_counts_playable_time_after_the_end_card_trim():
    """A trimmed end card is not video the compile will contain, so it must not count toward ready."""
    from clip_scanner import Clip
    clips = [Clip(path=Path("a.mp4"), duration=500.0, trim_end=10.0),
             Clip(path=Path("b.mp4"), duration=400.0)]
    assert sources._is_ready(clips, 900, 900) is False
    clips[0].trim_end = 0.0
    assert sources._is_ready(clips, 900, 900) is True


def test_real_source_reads_card_seconds_from_cache_into_minutes(tmp_path):
    from clip_scanner import Clip
    clip = Clip(path=Path("a.mp4"), duration=100.0, trim_end=20.0)
    assert sources._playable_total([clip]) == 80.0


# ── RealSource on a tmp Highlights tree ───────────────────────────────────────

def test_real_source_lists_characters_unsorted_and_output_folders(tmp_path):
    cfg = _build_tree(tmp_path)
    data = RealSource(cfg).read()

    assert data["fixture"] is None
    assert data["stale"] is False
    assert data["config_problems"] == []
    assert REQUIRED_KEYS <= set(data)

    assert data["unsorted"] == [
        {"name": "IRON_MAN_2026-07-03_12-00-00.mp4", "protected": False, "recognised": True},
        {"name": "THOR_2026-07-04_12-00-00.mp4", "protected": True, "recognised": True},
    ]

    chars = {c["name"]: c for c in data["characters"]}
    assert sorted(chars) == ["SQUIRREL_GIRL", "THOR"]
    thor = chars["THOR"]
    assert thor["clips"] == 2            # nested vid1_uploaded clip is not counted
    assert thor["scanned"] == 1
    assert thor["unscanned"] == 1
    assert thor["minutes"] == 11.7
    assert thor["tiers"]["KO"] == 1
    assert thor["ready"] is True         # one 700 s batch clears min_batch_seconds (600)
    assert chars["SQUIRREL_GIRL"]["ready"] is False   # 100 s is below 600 s
    assert chars["SQUIRREL_GIRL"]["tiers"] == {t: 0 for t in TIER_KEYS}

    folders = {f["slug"]: f for f in data["output_folders"]}
    assert folders["thor_vid1"]["video_count"] == 1
    assert folders["thor_vid1"]["youtube_confirmed"] is True
    assert folders["thor_vid1"]["confirmed_at"] == "2026-07-05T10:00:00+00:00"
    assert folders["thor_vid2"]["video_count"] == 0
    assert folders["thor_vid2"]["youtube_confirmed"] is False
    assert folders["thor_vid2"]["confirmed_at"] is None

    assert data["archive"]["total"] == 1
    arch = data["archive"]["by_character"]
    assert [(a["name"], a["count"]) for a in arch] == [("THOR", 1)]
    assert arch[0]["tiers"]["QUAD"] == 1

    assert data["job"] is None
    assert data["compile_plan"] is None
    assert data["cleanup_plan"] is None
    assert data["activity"] == []
    assert data["low_value"] == []
    assert data["notices"] == []


def _archive_tiers(root: Path, name: str, cache_tier: str | None = None) -> dict:
    cfg = _make_config(root)
    clip = _clip(cfg.archive_path / "THOR" / name)
    if cache_tier is not None:
        clip_cache.cache_save(str(clip), str(clip_cache.character_cache_dir(cfg.cache_dir, "THOR")),
                              duration=50.0, ko_result={"tier": cache_tier})
    return RealSource(cfg).read()["archive"]["by_character"][0]["tiers"]


def test_archive_clip_without_cache_entry_counts_the_tier_in_its_file_name(tmp_path):
    tiers = _archive_tiers(tmp_path, "THOR_2026-05-01_08-00-00_QUAD.mp4")
    assert tiers["QUAD"] == 1
    assert sum(tiers.values()) == 1


def test_archive_cache_tier_wins_over_the_file_name(tmp_path):
    tiers = _archive_tiers(tmp_path, "THOR_2026-05-01_08-00-00_QUAD.mp4", cache_tier="KO")
    assert tiers["KO"] == 1
    assert tiers["QUAD"] == 0


def test_archive_clip_with_no_cache_and_no_name_suffix_counts_nothing(tmp_path):
    tiers = _archive_tiers(tmp_path, "THOR_2026-05-01_08-00-00.mp4")
    assert sum(tiers.values()) == 0


def test_character_carries_exact_seconds_beside_minutes(tmp_path):
    cfg = _make_config(tmp_path)
    folder = cfg.clips_path / "THOR"
    first = _clip(folder / "THOR_2026-07-01_10-00-00.mp4")
    second = _clip(folder / "THOR_2026-07-01_10-05-00.mp4")
    cache = str(clip_cache.character_cache_dir(cfg.cache_dir, "THOR"))
    clip_cache.cache_save(str(first), cache, duration=45.0, ko_result=None)
    clip_cache.cache_save(str(second), cache, duration=35.0, ko_result=None)

    thor = {c["name"]: c for c in RealSource(cfg).read()["characters"]}["THOR"]
    assert thor["seconds"] == 80         # 45 s + 35 s, exact
    assert thor["minutes"] == 1.3        # kept for existing readers


def test_fixture_character_seconds_come_from_minutes_unless_given():
    assert fixtures.character("THOR", 3, 2.5)["seconds"] == 150
    assert fixtures.character("THOR", 3, 2.5, seconds=99)["seconds"] == 99


def test_real_source_writes_nothing(tmp_path):
    cfg = _build_tree(tmp_path)
    before = _fingerprint(tmp_path)
    RealSource(cfg).read()
    RealSource(cfg).read()
    assert _fingerprint(tmp_path) == before


def test_real_source_creates_nothing_when_folders_are_missing(tmp_path):
    cfg = _make_config(tmp_path)
    before = _fingerprint(tmp_path)
    data = RealSource(cfg).read()
    assert data["unsorted"] == []
    assert data["characters"] == []
    assert data["output_folders"] == []
    assert data["archive"] == {"total": 0, "by_character": []}
    assert not cfg.clips_path.exists()
    assert not cfg.cache_dir.exists()
    assert not cfg.state_path.exists()
    assert _fingerprint(tmp_path) == before


def test_real_source_reports_missing_tools(tmp_path):
    cfg = _make_config(tmp_path, ffmpeg=tmp_path / "nope" / "ffmpeg.exe")
    problems = RealSource(cfg).read()["config_problems"]
    assert any("ffmpeg" in p for p in problems)


# -- Output-folder rows -----------------------------------------------

FOLDER_KEYS = {
    "slug", "character", "months", "video_count", "has_video", "has_desc", "clips",
    "quad_plus", "has_clips_dir", "video_url", "youtube_confirmed", "confirmed_at",
}
JOB_KINDS = ("sort", "scan", "compile", "upload", "cleanup", "uncompile", "recycle_clip")


def _build_folder_tree(root: Path) -> config.Config:
    cfg = _make_config(root)
    out = cfg.output_path
    _clip(out / "thor_enc" / "thor_enc.mp4")
    (out / "thor_enc" / "thor_enc_description.txt").write_text("text", encoding="utf-8")
    (out / "thor_enc" / "clips.json").write_text(json.dumps({
        "slug": "thor_enc",
        "char": "THOR",
        "clips": [
            {"name": "THOR_a.mp4", "tier": "QUAD"},
            {"name": "THOR_b.mp4", "tier": "PENTA"},
            {"name": "THOR_c.mp4", "tier": "KO"},
        ],
    }), encoding="utf-8")
    _clip(out / "thor_enc" / "clips" / "THOR_a.mp4")
    _clip(out / "iron_bad" / "clips" / "IRON_a.mp4")
    _clip(out / "iron_bad" / "clips" / "IRON_b.mp4")
    (out / "iron_bad" / "clips.json").write_text("{not json", encoding="utf-8")
    _clip(out / "thor_up" / "thor_up.mp4")
    (out / "squirrel_odd").mkdir(parents=True)
    (out / "squirrel_odd" / "clips.json").write_text(
        json.dumps({"char": 3, "clips": "none"}), encoding="utf-8")
    cfg.state_path.write_text(json.dumps({
        "videos": {
            "thor_up": {"url": "https://example.test/watch?v=up1"},
            "squirrel_odd": {"url": 7},
        },
    }), encoding="utf-8")
    return cfg


def test_real_source_folder_rows_carry_the_full_shape(tmp_path):
    cfg = _build_folder_tree(tmp_path)
    rows = {r["slug"]: r for r in RealSource(cfg).read()["output_folders"]}
    assert set(rows) == {"thor_enc", "iron_bad", "thor_up", "squirrel_odd"}
    for row in rows.values():
        assert set(row) == FOLDER_KEYS
    assert rows["thor_enc"] == {
        "slug": "thor_enc", "character": "THOR", "months": None,
        "video_count": 1, "has_video": True, "has_desc": True, "clips": 3,
        "quad_plus": 2, "has_clips_dir": True, "video_url": None,
        "youtube_confirmed": False, "confirmed_at": None,
    }
    assert rows["iron_bad"] == {
        "slug": "iron_bad", "character": "IRON", "months": None,
        "video_count": 0, "has_video": False, "has_desc": False, "clips": 2,
        "quad_plus": 0, "has_clips_dir": True, "video_url": None,
        "youtube_confirmed": False, "confirmed_at": None,
    }
    assert rows["thor_up"] == {
        "slug": "thor_up", "character": "THOR", "months": None,
        "video_count": 1, "has_video": True, "has_desc": False, "clips": 0,
        "quad_plus": 0, "has_clips_dir": False,
        "video_url": "https://example.test/watch?v=up1",
        "youtube_confirmed": False, "confirmed_at": None,
    }
    assert rows["squirrel_odd"] == {
        "slug": "squirrel_odd", "character": "SQUIRREL", "months": None,
        "video_count": 0, "has_video": False, "has_desc": False, "clips": 0,
        "quad_plus": 0, "has_clips_dir": False, "video_url": None,
        "youtube_confirmed": False, "confirmed_at": None,
    }


def test_fixture_folder_defaults_match_an_empty_real_folder(tmp_path):
    cfg = _make_config(tmp_path)
    (cfg.output_path / "thor_vid9").mkdir(parents=True)
    real = RealSource(cfg).read()["output_folders"]
    assert real == [fixtures.folder("thor_vid9", 0)]


def test_every_folder_row_in_every_scenario_has_the_real_source_keys():
    for name in SECTION_11:
        for row in FixtureSource(name).read()["output_folders"]:
            assert set(row) == FOLDER_KEYS, (name, row)


def test_every_job_kind_is_a_job_and_an_activity_somewhere():
    jobs, acts = set(), set()
    for name in SECTION_11:
        data = FixtureSource(name).read()
        if data["job"] is not None:
            jobs.add(data["job"]["kind"])
        acts.update(a["kind"] for a in data["activity"])
    assert set(JOB_KINDS) <= jobs
    assert set(JOB_KINDS) <= acts


def _stage_flags(row: dict) -> set:
    flags = set()
    if (row["has_video"] and row["has_desc"] and row["has_clips_dir"]
            and row["video_url"] is None and not row["youtube_confirmed"]):
        flags.add("encoded")
    if isinstance(row["video_url"], str) and not row["youtube_confirmed"]:
        flags.add("uploaded")
    if row["youtube_confirmed"] is True:
        flags.add("live")
    if not row["has_video"] and row["has_clips_dir"]:
        flags.add("cleaned")
    return flags


def test_the_four_stage_spread_exists_in_some_scenario():
    seen = set()
    for name in SECTION_11:
        for row in FixtureSource(name).read()["output_folders"]:
            seen |= _stage_flags(row)
    assert seen == {"encoded", "uploaded", "live", "cleaned"}


# -- Read-only import boundary ─────────────────────────────────────────────────

def _parsed_sources():
    return ast.parse(SRC_FILE.read_text(encoding="utf-8"), filename=str(SRC_FILE))


def _imported_modules(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_sources_imports_no_mutating_engine_module():
    tree = _parsed_sources()
    assert _imported_modules(tree) & FORBIDDEN_IMPORTS == set()


def test_sources_only_uses_read_only_helpers():
    tree = _parsed_sources()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "state":
            assert {a.name for a in node.names} <= {"load"}
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "state":
                assert node.attr in {"load", "is_youtube_confirmed"}  # both pure reads
            if node.value.id == "clip_cache":
                assert node.attr in {"cache_load", "character_cache_dir"}  # pure path/read helpers
        if isinstance(node, ast.Attribute):
            assert node.attr not in WRITE_NAMES, node.attr
        if isinstance(node, ast.Name):
            assert node.id not in WRITE_NAMES, node.id


# -- Loose clips: recognised flag ──────────────────────────────────────────────

def test_unsorted_rows_flag_names_clip_sorter_can_read(tmp_path):
    cfg = _make_config(tmp_path)
    _clip(cfg.clips_path / "THOR_2026-11-01_10-00-00.mp4")
    _clip(cfg.clips_path / "random.mp4")
    rows = {r["name"]: r for r in sources._unsorted(cfg)}
    assert rows["THOR_2026-11-01_10-00-00.mp4"]["recognised"] is True
    assert rows["random.mp4"]["recognised"] is False


def test_every_fixture_scenario_has_a_one_line_description():
    assert set(fixtures.DESCRIPTIONS) == set(fixtures.SCENARIOS)
    for name, text in fixtures.DESCRIPTIONS.items():
        assert text.strip() and "\n" not in text, name


def test_videos_tab_does_not_count_part_files_from_an_encode_in_progress(tmp_path):
    cfg = _make_config(tmp_path)
    folder = cfg.output_path / "thor_vid1"
    folder.mkdir(parents=True)
    (folder / "thor_vid1.part.mp4").write_bytes(b"partial")

    row = {f["slug"]: f for f in RealSource(cfg).read()["output_folders"]}["thor_vid1"]
    assert row["video_count"] == 0
    assert row["has_video"] is False
