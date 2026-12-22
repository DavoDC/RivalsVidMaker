"""Tab actions: each key on a tab calls one bridge function and shows the result as a toast.

Actions(runner, config) is the real wiring. A key calls bridge.* and, on success, shows a positive
toast and goes back to its tab. A refused, busy or failed action shows its text as a negative toast
and changes nothing. A plan made on the compile or videos tab is held here under the nonce the
bridge issued; held_plans() returns it so WiredSource can add it to the snapshot.

FixtureActions is the stand-in for a --fixture run: every key toasts that nothing is written, except
that Sort clips and Scan for KOs start a short fake job on the runner when one is given.
This module must not import the engine (tests/gui/test_gui_seam.py), so the cleanup fates are
named by their string values, which cleanup.py defines.
"""
from __future__ import annotations

import asyncio
import copy
import functools
import inspect
import logging

from nicegui import ui

from gui import bridge, jobs

log = logging.getLogger("rvm.gui.wiring")
TAB_ACTIONS = {
    "clips": ("sort", "scan", "keep", "recycle"),
    "compile": ("plan", "compile", "keep", "recycle", "keep_both", "drop_one", "signed_in"),  # signed_in is a read
    "videos": ("upload", "mark_live", "plan_cleanup", "apply_cleanup", "sign_in", "restore", "publish_info"),
}
STALE = "This plan is no longer valid. Make the plan again."
NO_PLAN = "No plan is held. Make a plan first."
PLAN_FAILED = "Could not plan the video for {character}. The details are in the log."
FIXTURE_TEXT = "Fixture: nothing is written."
# cleanup.py FATE_ARCHIVE, by value
ARCHIVE_FATE = "archive"
# cleanup.py FATE_RECYCLE, FATE_RECYCLE_VIDEO, FATE_RECYCLE_FOLDER, by value
REMOVING_FATES = ("recycle", "recycle_video", "recycle_folder")
KEEP_FATE = "keep"
MB = 1024 * 1024
# dedup.py imagehash.phash default hash: 8x8 = 64 bits, by value
PHASH_BITS = 64


def match_score(distance) -> float:
    """Hamming distance (0 = identical) to the 0..1 similarity the compile tab shows."""
    return round(max(0.0, 1 - float(distance) / PHASH_BITS), 2)


def _toast(text: str, kind: str = "positive") -> None:
    ui.notify(text, type=kind)


def _client_repaint():
    """The repaint shell.build_page registered on this page's client, or None outside a page."""
    try:
        return getattr(ui.context.client, "rvm_repaint", None)
    except (RuntimeError, AttributeError):
        return None


def _refresh(path: str) -> None:
    """Repaint the open page in place, so the toast just shown survives. Falls back to a page load."""
    repaint = _client_repaint()
    if repaint is not None:
        repaint()
    else:
        ui.navigate.to(path)


def _report(e: Exception) -> None:
    if isinstance(e, jobs.Busy):
        _toast(f"{e.running_title} is still running. Wait for it to finish, then try again.", "negative")
    else:
        _toast(str(e) or "Something went wrong.", "negative")


def _guarded(fn):
    """Run one action. A Busy, Refused, FolderNotConfirmed or engine error becomes a negative toast.
    A coroutine action is awaited under the same rule."""
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def run_async(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except Exception as e:
                _report(e)
        return run_async

    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            _report(e)
    return run


def _size(path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _tier_shown(batch, clip):
    """Only batch 1 is KO scanned, so a later batch's clip reads "Not scanned", not "no kill"."""
    return clip.tier if batch.number == 1 else "Not scanned"


def _held_compile(token: str, plan, reencode: bool) -> dict:
    """The compile plan as view_model._compile reads it, with every clip's decision set to keep."""
    return {
        "nonce": token,
        "character": plan.character,
        "target_s": float(plan.target_s),
        "reencode": reencode,
        "batches": [{"number": b.number, "duration_s": b.duration_s,
                     "clips": [{"name": c.name, "start_s": c.start_s, "duration_s": c.duration_s,
                                "tier": _tier_shown(b, c), "decision": "keep"} for c in b.clips]}
                    for b in plan.batches],
        "duplicates": [{"a": d.a, "b": d.b, "score": match_score(d.score), "resolution": None}
                       for d in plan.duplicates],
    }


def _clips_by_name(held: dict) -> dict:
    return {c["name"]: c for b in held["batches"] for c in b["clips"]}


def _decisions(held: dict) -> dict:
    return {name: c["decision"] for name, c in _clips_by_name(held).items()}


def _held_cleanup(token: str, plan, slug: str) -> dict:
    """The cleanup plan as view_model._cleanup reads it. Skipped files are listed as keep."""
    items = [{"name": a.path.name, "fate": a.fate, "bytes": _size(a.path)} for a in plan.actions]
    items += [{"name": name, "fate": KEEP_FATE, "bytes": 0} for name in plan.skipped]
    archiving = [i for i in items if i["fate"] == ARCHIVE_FATE]
    removing = [i for i in items if i["fate"] in REMOVING_FATES]
    for i in items:
        i["size_mb"] = round(i.pop("bytes") / MB, 2)
    return {
        "nonce": token,
        "slug": slug,
        "include_video": plan.include_video,
        "items": items,
        "totals": {"archive_count": len(archiving),
                   "recycle_count": len(removing),
                   "move_mb": round(sum(i["size_mb"] for i in archiving + removing), 2)},
    }


class Actions:
    """The real tab actions. bridge.* does the work; this class shows the result and holds the plans."""

    def __init__(self, runner, config):
        self.runner = runner
        self.config = config
        self._held: dict = {}

    def held_plans(self) -> dict:
        return copy.deepcopy(self._held)

    def for_tab(self, tab: str) -> dict:
        table = {
            "clips": {"sort": self._sort, "scan": self._scan,
                      "keep": self._clip_keep, "recycle": self._clip_recycle},
            "compile": {"plan": self._plan, "compile": self._compile, "keep": self._keep,
                        "recycle": self._recycle, "keep_both": self._keep_both, "drop_one": self._drop_one,
                        "signed_in": self._signed_in},
            "videos": {"upload": self._upload, "mark_live": self._mark_live,
                       "plan_cleanup": self._plan_cleanup, "apply_cleanup": self._apply_cleanup,
                       "sign_in": self._sign_in, "restore": self._restore,
                       "publish_info": self._publish_info},
        }
        return {name: _guarded(fn) for name, fn in table[tab].items()}

    def _publish_info(self, slug: str):
        return bridge.publish_info(self.config, slug)

    def _signed_in(self) -> bool:
        """Read by the compile tab to tick Upload after compiling only when a sign-in is saved; not an action."""
        return bridge.signed_in(self.config)

    # clips tab

    def _sort(self) -> None:
        bridge.sort(self.runner, self.config)
        _toast("Sorting clips.", "info")
        _refresh("/tab/clips")

    def _scan(self) -> None:
        bridge.scan(self.runner, self.config)
        _toast("Scanning for KOs.", "info")
        _refresh("/tab/clips")

    def _clip_keep(self, name: str) -> None:
        _toast(f'Kept "{name}".')

    def _clip_recycle(self, name: str) -> None:
        matches = [p for p in self.config.clips_path.rglob("*") if p.is_file() and p.name == name]
        if not matches:
            _toast(f'No clip named "{name}" in the clips folder.', "negative")
            return
        if len(matches) > 1:
            _toast(f'"{name}" matches more than one file in the clips folder, so nothing was recycled.',
                   "negative")
            return
        bridge.recycle_clip(self.runner, self.config, matches[0])
        _toast(f'Recycling "{name}".', "info")
        _refresh("/tab/clips")

    # compile tab

    async def _plan(self, character: str, length_s, reencode=False) -> None:
        """The engine's plan runs in a worker thread so the page keeps answering. While it runs the
        held "planning" key marks the Plan video buttons busy; a second plan meanwhile is ignored."""
        if "planning" in self._held:
            return
        self._held["planning"] = {"character": character}
        try:
            _toast(f"Planning video for {character}...", "info")
            _refresh("/tab/compile")
            token, plan = await asyncio.to_thread(bridge.plan_compile, self.config, character, float(length_s))
            self._held["compile_plan"] = _held_compile(token, plan, bool(reencode))
            _toast(f"Planned video for {character}.")
        except Exception:
            log.exception("planning the video for %s failed", character)
            _toast(PLAN_FAILED.format(character=character), "negative")
        finally:
            self._held.pop("planning", None)
            _refresh("/tab/compile")

    def _compile(self, nonce: str, decisions: dict, upload: bool = True, reencode=None) -> None:
        held = self._held.get("compile_plan")
        if held is None or held["nonce"] != nonce:
            raise bridge.Refused(STALE)
        # The held decisions are the source of truth: the page shows them, so they win over the page's values.
        merged = dict(decisions or {})
        merged.update(_decisions(held))
        try:
            bridge.compile(self.runner, self.config, nonce, clips=merged, extra=0, force=held["reencode"] if reencode is None else bool(reencode),
                           upload=bool(upload))
        except bridge.PlanGone:
            # The plan is dead (expired or used), so drop it and show the refusal. Other refusals keep it.
            self._held.pop("compile_plan", None)
            _refresh("/tab/compile")
            raise
        self._held.pop("compile_plan", None)
        _toast("Compiling video." if upload else "Compiling video. It will not be uploaded.", "info")
        _refresh("/tab/compile")

    def _decide(self, changes: dict) -> None:
        held = self._held.get("compile_plan")
        if held is None:
            raise bridge.Refused(NO_PLAN)
        clips = _clips_by_name(held)
        for name in changes:
            if name not in clips:
                raise bridge.Refused(f'"{name}" is not in this plan.')
        for name, decision in changes.items():
            clips[name]["decision"] = decision

    def _keep(self, name: str) -> None:
        # shortcut: Keep does not clear the pair resolution, add if it confuses
        self._decide({name: "keep"})
        _toast(f'Will keep "{name}".')
        _refresh("/tab/compile")

    def _recycle(self, name: str) -> None:
        self._decide({name: "recycle"})
        _toast(f'Will recycle "{name}".')
        _refresh("/tab/compile")

    def _pair(self, a: str, b: str) -> dict:
        held = self._held.get("compile_plan")
        if held is None:
            raise bridge.Refused(NO_PLAN)
        for pair in held["duplicates"]:
            if (pair["a"], pair["b"]) == (a, b):
                return pair
        raise bridge.Refused("That pair is not in this plan.")

    def _keep_both(self, a: str, b: str) -> None:
        pair = self._pair(a, b)
        self._decide({a: "keep", b: "keep"})
        pair["resolution"] = "keep_both"
        _toast(f'Will keep both "{a}" and "{b}".')
        _refresh("/tab/compile")

    def _drop_one(self, a: str, b: str) -> None:
        # In a duplicate pair the second clip is the one dropped; the first is kept.
        pair = self._pair(a, b)
        self._decide({b: "drop"})
        pair["resolution"] = "drop_one"
        _toast(f'"{b}" stays in Highlights and is left out of this video.')
        _refresh("/tab/compile")

    # videos tab

    def _folder(self, slug: str):
        return self.config.output_path / slug

    def _upload(self, slug: str) -> None:
        bridge.upload(self.runner, self.config, self._folder(slug))
        _toast("Uploading to YouTube.", "info")
        _refresh("/tab/videos")

    def _mark_live(self, slug: str) -> None:
        bridge.mark_live(self.runner, self.config, slug)
        _toast("Marked as live.")
        _refresh("/tab/videos")

    def _sign_in(self) -> None:
        bridge.sign_in(self.runner, self.config)
        _toast("Signing in to YouTube.", "info")

    def _replan(self, slug: str, include_video: bool) -> None:
        token, plan = bridge.plan_cleanup(self.config, self._folder(slug), include_video=include_video)
        self._held["cleanup_plan"] = _held_cleanup(token, plan, slug)
        _refresh("/tab/videos")

    def _plan_cleanup(self, slug: str) -> None:
        self._replan(slug, False)
        _toast(f"Planned cleanup for {slug}. Review it, then apply.")

    def _apply_cleanup(self, token: str, recycle_video: bool) -> None:
        held = self._held.get("cleanup_plan")
        if held is None or held["nonce"] != token:
            raise bridge.Refused(STALE)
        if bool(recycle_video) != held["include_video"]:
            # The box and the plan disagree: plan again with the box's value, and apply nothing yet.
            self._replan(held["slug"], bool(recycle_video))
            _toast("The plan was updated for the box you set. Review it, then apply.")
            return
        bridge.cleanup(self.runner, self.config, token)
        self._held.pop("cleanup_plan", None)
        _toast(f"Cleaning up {held['slug']}.", "info")
        _refresh("/tab/videos")

    def _restore(self, slug: str) -> None:
        token, _plan = bridge.plan_uncompile(self.config, self._folder(slug))
        bridge.uncompile(self.runner, self.config, token)
        _toast(f"Restoring clips for {slug}.", "info")
        _refresh("/tab/videos")


FAKE_STEP_SECONDS = 1.0


def fake_job(ctx, unit: str, phase: str):
    """A fixture run's stand-in job: three paced steps, then a summary. It touches no clip, config or library file."""
    for i in range(1, 4):
        ctx.progress(i, 3, unit, phase)
        if ctx.wait_cancelled(FAKE_STEP_SECONDS):
            return
    ctx.summary("Fixture run: nothing was changed.")


class FixtureActions:
    """Stand-in for a --fixture run: every key toasts that nothing is written and never calls the bridge."""

    def __init__(self, runner=None):
        self.runner = runner

    def held_plans(self) -> dict:
        return {}

    def for_tab(self, tab: str) -> dict:
        table = {name: self._stand_in for name in TAB_ACTIONS[tab]}
        if tab == "videos":
            table["publish_info"] = lambda *_: None  # nothing is written, nothing to show
        if tab == "compile":
            table["signed_in"] = lambda *_: False  # a fixture run has no saved sign-in; a read, so no toast
        if tab == "clips" and self.runner is not None:
            table["sort"] = _guarded(self._fake_sort)
            table["scan"] = _guarded(self._fake_scan)
        return table

    def _fake_sort(self) -> None:
        self.runner.start("sort", "Sort clips", fake_job, unit="clips", phase="sorting")
        _toast("Sorting clips.", "info")

    def _fake_scan(self) -> None:
        self.runner.start("scan", "Scan clips", fake_job, unit="clips", phase="scanning")
        _toast("Scanning for KOs.", "info")

    def _stand_in(self, *_args, **_kwargs) -> None:
        _toast(FIXTURE_TEXT, "info")
