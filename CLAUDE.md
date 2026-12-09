# RivalsVidMaker: Project Context for Claude

## What this project does
Python pipeline that batches short Marvel Rivals gameplay clips into ~15-min YouTube compilations using FFmpeg. Detects multi-kill banners via OCR (Tesseract) and generates timestamped YouTube descriptions automatically.

## Repo structure
```
src/
  main.py               : entry point (run from repo root); supports --force flag
  config.py             : load config/config.json
  pipeline.py           : main orchestrator: sort → scan → batch → detect → encode → describe
  clip_sorter.py        : auto-sort unsorted clips from Highlights/ root into character subfolders
  clip_scanner.py       : scan folder for clips, probe durations in parallel
  batcher.py            : group clips into ~15-min batches
  encoder.py            : FFmpeg concat encode (NVENC GPU / libx264 CPU fallback); skip-if-exists
  description_writer.py : write YouTube description .txt files
  ko_detect.py          : KO banner detection (OCR via Tesseract; scan_video uses ko_ncc by default), standalone and imported
  ko_ncc.py             : NCC edge-template tier-word detector for long videos (bank in assets/ko_templates/; needs numpy + opencv-python)
  ai_prompt.py          : generate pre-filled AI prompts markdown file after each pipeline run
  cleanup.py            : interactive post-YouTube cleanup (move Quad+ to archive, delete rest)
  preprocess.py         : pre-process mode: warm KO cache for all clips without encoding
  gui/                  PLANNED local NiceGUI app (port 8476); only gui/bridge.py may import modules that change files; see docs/GUI.md
scripts/
  run.bat               : double-click launcher (opens Git Bash terminal)
  run.sh                : runs python src/main.py from repo root
tests/
  test_batcher.py
  test_clip_scanner.py
  test_clip_sorter.py
  test_encoder.py
  test_description_writer.py
  test_ko_cache.py
  test_ai_prompt.py
  test_cleanup.py
data/
  cache/                : *.clip.json per-clip scan cache (local, gitignored)
  logs/                 : runtime logs (gitignored)
  output/               : description.txt files per batch
  examples/             : ground_truth/ labelled frames, ko_frames/ reference screenshots
docs/                   MULTIKILL_DETECTION.md, YOUTUBE_API.md, YOUTUBE_TITLE_AND_DESC.md,
                        DESIGN.md (GUI design source of truth), GUI.md (GUI architecture, built)
dependencies/
  ffmpeg/               ffmpeg.exe + ffprobe.exe + ffplay.exe (gitignored, user provides)
  yt-dlp.exe            used by scripts/download_playlist.py (gitignored)
config/
  config.json           : your local config (tracked for now; meant to be gitignored)
  config.example.json   : template (tracked)
pytest.ini              : test config (testpaths=tests, pythonpath=src)
```

## How to run

**GUI: double-click `scripts/gui.bat`** (runs `pythonw -m gui --launch` and opens the browser at 127.0.0.1:8476).

Run from the repo root with `PYTHONPATH=src`, as gui.bat does:

```
PYTHONPATH=src python -m gui --launch          # start detached and open the browser
PYTHONPATH=src python -m gui --stop            # stop the listener on the port
PYTHONPATH=src python -m gui --check           # print the running build and boot id
PYTHONPATH=src python -m gui --status          # say whether something listens on the port
PYTHONPATH=src python -m gui --preflight       # run the start-up checks and print them
PYTHONPATH=src python -m gui --fixture NAME    # serve a canned fixture instead of the real library
PYTHONPATH=src python -m gui --list-fixtures   # print each fixture name and what it shows
PYTHONPATH=src python -m gui verify            # tests, painted-state check, captures of every tab
PYTHONPATH=src python -m gui capture           # screenshots of every tab (data/captures, gitignored)
PYTHONPATH=src python -m gui shot compile --fixture plan click:Compile   # one tab, one state: PNG path and page text
PYTHONPATH=src python -m gui shot clips "eval:getComputedStyle(document.querySelector('td')).fontWeight"   # read any computed value
PYTHONPATH=src python -m gui shot clips --fixture fresh_intake --no-settle "click:Sort clips"   # capture a running job (header shows Sorting)
```

`scripts/run.bat` still works and stays until the GUI passes a parity run.

**Terminal entry point: double-click `scripts/run.bat`**
All normal workflow goes through this. No need to run scripts with different args. The interactive menu handles everything: compile, pre-process, cleanup, etc.

```
# Developer/debug only (not normal usage):
python src/main.py --force               # re-encode even if output already exists
python src/main.py --cleanup --dry-run   # preview cleanup without moving files

# KO detection standalone:
python src/ko_detect.py                  # ground truth test
python src/ko_detect.py <clip_path>      # single clip debug

# OldCompilations archive (whole-chain clips, QUAD+ only):
python scripts/oldcomp.py run-all --dry-run   # print rescan, extract, gate stages with time estimates
python scripts/oldcomp.py run-all             # rescan, extract every video's chains, then the read-only gate

# Tests:
pytest
```

Chains are clipped as a whole chain: from the first kill through every tier to the peak, never just the top tier (plan_extraction cuts first event minus 4 s to last event plus 3 s).

Note: `--cleanup` as a standalone flag is being phased into the interactive menu. Eventually all actions will be accessible from within run.bat with no extra flags needed.

## Development principles
- **Single language rule**: Python only. No mixed languages.
- **TDD**: write tests first for every feature.
- **One clip first**: get a single clip working perfectly before scaling to batch.

## Logging architecture
- **FileHandler (DEBUG)**: full timestamped log of everything, including internal details (per-clip probe results, ffmpeg commands, ffmpeg stderr, KO scan details per clip).
- **StreamHandler (INFO)**: terminal shows the same user-facing messages, plain format (no timestamps, no level prefix for INFO; `[WARNING]`/`[ERROR]` prefix for those).
- Rule: **everything shown in the terminal also appears in the log; the log has more.**
- Log files are created lazily (`delay=True`), so if the user exits before any work starts, no empty log file is left behind.
- Log location: `data/logs/run_YYYYMMDD_HHMMSS.log`

## Detail
Clip naming, the auto-sorter, folder layout, the clip lifecycle, KO detection, YouTube description workflow and detection status: [docs/References/DevContext.md](docs/References/DevContext.md).

## Pending work

Project planning (ideas and next actions) is kept privately by the maintainer; this repo carries no backlog files.

## Launcher scripts

`scripts/run.bat` -> `scripts/run.sh` -> `python src/main.py` (normal run) `scripts/run_dry.bat` -> `scripts/run_dry.sh` -> `python src/main.py --dry-run`

Each bat points to its own .sh file. Dry-run is explicit in run_dry.sh - no env var coupling. If adding a new run mode, add a new `run_<mode>.sh` + `run_<mode>.bat` pair.

## Dependencies
- Python 3.10+
- `pip install pytesseract Pillow`
- Tesseract OCR binary: `winget install UB-Mannheim.TesseractOCR` → installs to `C:\Program Files\Tesseract-OCR\tesseract.exe` (matches config.json default)
- FFmpeg: place `ffmpeg.exe` + `ffprobe.exe` in `dependencies/ffmpeg/` - OR clone ffkit as a sibling repo; config.py overrides `ffmpeg_path` from config.json with `../ffkit/dependencies/ffmpeg/` when that folder exists
