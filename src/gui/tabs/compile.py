"""Compile tab (DESIGN.md sections 7, 8, 9, 10, 11): the pickers, the plan for the next video, and its reel strip.

Every number and row comes from view_model.snapshot(source): the ready characters, the plan's batches with their
clips, and the possible duplicates. Each row carries its view_model testid. build() takes an optional actions dict
("plan", "compile", "keep", "recycle", "keep_both", "drop_one"); a button calls its action when one is given and
does nothing otherwise. The real wiring comes in a later task, so this module imports neither bridge nor jobs.
"""
from __future__ import annotations

import inspect
from html import escape

from nicegui import ui

from gui import avatars, timefmt, tokens, view_model
from gui.components import reel, tier_chip
from gui.tabs import heading

PAINTS_ROWS = True

STATUS_COL = 120        # the status text cell's fixed width, so every row's bar and text line up
PILL_COL = 90           # the status pill cell's fixed width
NAME_COL = 220          # the near-ready name cell's fixed width, so the time labels and bars line up across rows
READY_MINUTES = 10      # a character is ready with ten minutes of clip time (config min_batch_seconds, 600)
DEFAULT_MINUTES = 15    # the default video length, about fifteen minutes (DESIGN.md section 7)
NOTHING_TO_CHOOSE = "Choose a ready character to plan its video."
NO_CHARACTER_COPY = (f"Compile needs {READY_MINUTES} minutes of clips for one character. "
                     "Scan for KOs on the Clips tab to count them.")
DUPLICATE_HEADING = "Possible duplicates"
REENCODE_LABEL = "Re-encode even if it exists"
UPLOAD_LABEL = "Upload after compiling"
LEFT_OUT = ("drop", "recycle")  # decisions that keep a clip out of the video

_BODY = f"font-size:{tokens.SIZE_BODY}px;color:{tokens.TEXT_DIM};"
_UI = f"font-size:{tokens.SIZE_UI}px;"
_ROW = f"padding:{tokens.SPACE_8}px 0;border-bottom:1px solid {tokens.LINE};"
_FADED = "opacity:0.45;"
_NUM = "font-variant-numeric:tabular-nums;"


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _ready_names(state: dict) -> list[str]:
    return [c["name"] for c in state["clips"]["characters"] if c.get("ready")]


def closest(state: dict, n: int = 3) -> list[tuple[str, int]]:
    """The n characters not ready yet with the most clip seconds, most first, as (folder, seconds)."""
    rows = [c for c in state["clips"]["characters"] if not c.get("ready")]
    rows.sort(key=lambda c: int(c.get("seconds") or 0), reverse=True)
    return [(c["name"], int(c.get("seconds") or 0)) for c in rows[:n]]


def ready_fraction(seconds: int) -> float:
    """The share of the ready length a character has clip seconds for, from 0.0 to 1.0."""
    return min(max(seconds, 0) / (READY_MINUTES * 60), 1.0)


def progress_bar_html(seconds: int) -> str:
    """A thin gold bar: the track is LINE, the fill TIER_QUAD, sized to ready_fraction of the track."""
    pct = f"{round(ready_fraction(seconds) * 100, 1):.1f}"
    ready = READY_MINUTES * 60
    return (f'<div role="progressbar" aria-valuemin="0" aria-valuemax="{ready}" '
            f'aria-valuenow="{min(seconds, ready)}" '
            f'style="height:4px;width:240px;max-width:100%;flex:none;background:{tokens.LINE};border-radius:2px;">'
            f'<div style="height:100%;background:{tokens.TIER_QUAD};border-radius:2px;width:{pct}%;"></div>'
            f'</div>')


def _closest_row(folder: str, seconds: int) -> None:
    """One near-ready character: its avatar and name, then its progress as M:SS of the ready length."""
    tid = view_model.testid("compile-closest", folder)
    with ui.row().props(f"data-testid={tid}").style(_ROW + "gap:16px;align-items:center;width:100%;flex-wrap:wrap;"):
        ui.html(f'<div style="width:{NAME_COL}px;flex:none;">' + avatars.name_cell_html(folder) + '</div>')
        ui.html(progress_bar_html(seconds))
        ui.label(f"{timefmt.duration(seconds)} of {READY_MINUTES}:00").style(
            _UI + _NUM + f"color:{tokens.TEXT_DIM};width:{STATUS_COL}px;flex:none;")


def _status_pill(ready: bool) -> None:
    """The row's state as a word in a small outlined chip: Ready (gold) or Filling (dim). The word, not the colour, says which."""
    colour = tokens.TIER_QUAD if ready else tokens.TEXT_DIM
    ui.label("Ready" if ready else "Filling").style(
        _UI + f"display:inline-block;padding:2px {tokens.SPACE_8}px;border:1px solid {colour if ready else tokens.LINE};"
        f"border-radius:2px;color:{colour};").mark("roster-status")


def roster(state: dict) -> list[tuple[str, int, bool]]:
    """Every character with clips as (folder, seconds, ready), the fullest first."""
    rows = [(c["name"], int(c.get("seconds") or 0), bool(c.get("ready"))) for c in state["clips"]["characters"]]
    rows = [r for r in rows if r[1] > 0 or r[2]]
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows


def _roster_row(folder: str, seconds: int, ready: bool, on_plan, busy: bool) -> None:
    """One character's fill toward the ready length; a ready one also offers Plan video for that character."""
    tid = view_model.testid("compile-roster", folder)
    with ui.row().props(f"data-testid={tid}").style(_ROW + "gap:16px;align-items:center;width:100%;flex-wrap:wrap;"):
        ui.html(f'<div style="width:{NAME_COL}px;flex:none;">' + avatars.name_cell_html(folder) + '</div>')
        ui.html(progress_bar_html(seconds))
        ui.label(f"{timefmt.duration(seconds)} of {READY_MINUTES}:00").style(
            _UI + _NUM + f"color:{tokens.TEXT if ready else tokens.TEXT_DIM};width:{STATUS_COL}px;flex:none;")
        with ui.element("div").style(f"width:{PILL_COL}px;flex:none;"):
            _status_pill(ready)
        # Plan video is always here so the columns never shift; it is greyed until the character is ready.
        _button("Plan video", f"plan-{folder}", on_plan, busy or not ready)


def _decisions(plan: dict) -> dict:
    """Every planned clip's decision, keyed by clip name: the dict the compile action receives."""
    return {clip["name"]: clip.get("decision") or "keep"
            for batch in plan.get("batches") or [] for clip in batch.get("clips") or []}


def kept_clips(batch: dict) -> list[dict]:
    """The batch's clips that stay in the video: a missing decision counts as keep."""
    return [clip for clip in batch.get("clips") or [] if (clip.get("decision") or "keep") not in LEFT_OUT]


def _match_text(score) -> str:
    return f"Match {round(float(score or 0) * 100)}%"


def _call(actions: dict, key: str, *args) -> None:
    action = actions.get(key)
    if action is not None:
        action(*args)


_OUTLINED = "no-caps outline"
_FILLED = "no-caps unelevated"


def _button(label: str, marker: str, handler, busy: bool, props: str = _OUTLINED):
    button = ui.button(label, on_click=handler).props(props).classes("rvm-button").mark(marker)
    if busy:
        button.props("disable")
    return button.style(_FADED if busy else "")


def _signed_in(actions: dict) -> bool:
    """Whether a YouTube sign-in is saved: the actions' signed_in check, and False when there is none (a fixture)."""
    check = actions.get("signed_in")
    return bool(check()) if check is not None else False


def _choice_button(label: str, marker: str, handler, busy: bool, chosen: bool):
    """A Keep or Recycle button: the chosen one is filled and pressed, the other outlined and not pressed."""
    props = f'{_FILLED if chosen else _OUTLINED} aria-pressed="{str(chosen).lower()}"'
    return _button(label, marker, handler, busy, props)


def _clip_row(clip: dict, actions: dict, busy: bool) -> None:
    """One planned clip: name, start, length and tier word; Keep and Recycle (low-value clips) show the decision."""
    tier = clip.get("tier")
    name = str(clip.get("name") or "")
    decision = str(clip.get("decision") or "keep")
    with ui.row().props(f'data-testid={clip["testid"]}').style(
            _ROW + "gap:16px;align-items:center;width:100%;flex-wrap:wrap;"):
        ui.label(name).style(_UI + "font-weight:600;" + _NUM)
        ui.label(f"Starts {timefmt.duration(clip.get('start_s'))}").style(_UI + _NUM + f"color:{tokens.TEXT_DIM};")
        ui.label(f"Length {timefmt.duration(clip.get('duration_s'))}").style(_UI + _NUM + f"color:{tokens.TEXT_DIM};")
        ui.label(str(tier) if tier else "No kill").style(_UI + f"color:{tokens.TEXT};")
        if tier in tier_chip.FILL:
            ui.label(decision.capitalize()).style(_UI + f"color:{tokens.TEXT_DIM};")
        elif tier != "Not scanned":
            # Not-scanned clips get no choice: apply ignores it for them.
            _choice_button("Keep", f"keep-{clip['testid']}", lambda n=name: _call(actions, "keep", n),
                           busy, decision not in ("recycle", "drop"))
            _choice_button("Recycle", f"recycle-{clip['testid']}", lambda n=name: _call(actions, "recycle", n),
                           busy, decision == "recycle")
            if decision == "drop":
                ui.label("Left out").style(_UI + f"color:{tokens.TEXT_DIM};")


def _duplicate_row(dup: dict, actions: dict, busy: bool) -> None:
    a = str(dup.get("a") or "")
    b = str(dup.get("b") or "")
    tid = view_model.testid("plan-dup", f"{a}|{b}")
    with ui.row().props(f"data-testid={tid}").style(_ROW + "gap:16px;align-items:center;width:100%;flex-wrap:wrap;"):
        ui.label(a).style(_UI + _NUM + "font-weight:600;")
        ui.label(b).style(_UI + _NUM)
        ui.label(_match_text(dup.get("score"))).style(_UI + _NUM + f"color:{tokens.TEXT_DIM};")
        resolution = dup.get("resolution")
        _choice_button("Keep both", f"keep-both-{tid}", lambda: _call(actions, "keep_both", a, b), busy,
                       resolution == "keep_both")
        _choice_button("Drop one", f"drop-one-{tid}", lambda: _call(actions, "drop_one", a, b), busy,
                       resolution == "drop_one")


async def _call_plan(actions: dict, folder: str, seconds: int) -> None:
    """The plan action is a coroutine in the real wiring and a plain call in the fixture stand-in."""
    action = actions.get("plan")
    if action is None:
        return
    result = action(folder, seconds)
    if inspect.isawaitable(result):
        await result


def _roster_section(state: dict, actions: dict, busy: bool) -> None:
    """Every character's fill, ready ones included; a ready row's Plan video starts the flow for that character.
    While a plan runs (state["planning"]) every Plan video button is busy."""
    planning = state.get("planning") is not None

    playable = {c["name"]: int(c.get("seconds") or 0) for c in state["clips"]["characters"]}

    def plan_for(folder: str):
        # A short character plans its whole playable length; a longer one plans the default video length.
        target = min(DEFAULT_MINUTES * 60, playable.get(folder, 0))

        async def on_plan() -> None:
            await _call_plan(actions, folder, target)
        return on_plan

    ui.label("Characters").style(
        f"font-size:{tokens.SIZE_SECTION}px;font-weight:600;font-stretch:87.5%;margin-top:{tokens.SPACE_24}px;")
    for folder, seconds, ready in roster(state):
        _roster_row(folder, seconds, ready, plan_for(folder), busy or planning)


def build(source, actions=None) -> None:
    actions = actions or {}
    state = view_model.snapshot(source)
    plan = state["compile"]["plan"]
    job = state["job"]
    busy = job is not None
    heading("Compile")
    if busy:
        ui.label(f'Busy: "{job.get("title") or "a job"}"').style(_UI + f"color:{tokens.TEXT_DIM};")
    if not _ready_names(state):
        ui.label(NO_CHARACTER_COPY).style(_BODY)
        for folder, seconds in closest(state):
            _closest_row(folder, seconds)
        return

    # The roster is the way in; the video length is the fixed default and the options appear with the plan.
    if plan is None:
        ui.label(NOTHING_TO_CHOOSE).style(_BODY)
        _roster_section(state, actions, busy)
        return

    batches = plan.get("batches") or []
    clip_count = sum(len(kept_clips(batch)) for batch in batches)
    with ui.row().style("justify-content:space-between;align-items:center;width:100%;gap:16px;flex-wrap:wrap;"):
        note = " Compile builds video 1 only." if len(batches) > 1 else ""
        ui.label(f"Plan for {plan.get('character') or 'no character'}: {_plural(len(batches), 'video')}, "
                 f"{_plural(clip_count, 'clip')}.{note}").style(_BODY)
        with ui.row().style("align-items:center;gap:16px;flex-wrap:wrap;"):
            reencode = ui.checkbox(REENCODE_LABEL, value=False).mark("compile-reencode")
            upload = ui.checkbox(UPLOAD_LABEL, value=_signed_in(actions)).mark("compile-upload")
            if busy:
                for control in (reencode, upload):
                    control.props("disable").style(_FADED)
            _button("Compile video", "compile-video",
                    lambda: _call(actions, "compile", plan.get("nonce"), _decisions(plan), bool(upload.value),
                                          bool(reencode.value)),
                    busy, _FILLED)

    reel.motion()
    # shortcut: bar still draws left-out clips, dim them if it confuses
    for batch in batches:
        reel.render_bar(batch, sum(float(c.get("duration_s") or 0) for c in kept_clips(batch)))
        for clip in batch.get("clips") or []:
            _clip_row(clip, actions, busy)

    duplicates = plan.get("duplicates") or []
    if duplicates:
        ui.label(DUPLICATE_HEADING).style(
            f"font-size:{tokens.SIZE_SECTION}px;font-weight:600;font-stretch:87.5%;margin-top:{tokens.SPACE_24}px;")
        for dup in duplicates:
            _duplicate_row(dup, actions, busy)
    _roster_section(state, actions, busy)
