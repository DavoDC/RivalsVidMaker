"""Clips tab (DESIGN.md sections 4, 5, 8, 9, 11): summary line, actions, character table, root list and the
needs-a-decision panel. Rows carry the view_model testids; Keep and Recycle call the injected actions.

Tab tests run the NiceGUI user simulator from sync tests with asyncio.run, as the archive and activity tests
do. Nothing here writes outside tmp_path and nothing imports bridge or jobs.
"""
import asyncio
import inspect
import re

import pytest
from nicegui import ui
from nicegui.element_filter import ElementFilter
from nicegui.testing.user_simulation import user_simulation

from gui import avatars, fixtures, tokens, view_model
from gui.sources import FixtureSource
from gui.tabs import clips

SCENARIOS = ("fresh_intake", "needs_decision", "scanning", "empty")
TESTID = re.compile(r'data-testid="([^"]+)"')
ROW_PREFIXES = ("clip-char-", "clip-root-", "lowvalue-")
BAD_CHARS = (chr(0x00B7), chr(0x2013), chr(0x2014))


class _Source(FixtureSource):
    """A fixture scenario with one change applied to its data (a fresh copy per read)."""

    def __init__(self, name, change):
        super().__init__(name)
        self._change = change

    def read(self):
        data = super().read()
        self._change(data)
        return data


def _render(builder, source, actions=None):
    """Run the tab inside a simulated page. Returns (html, testids, labels, buttons) for the page."""
    def root():
        builder(source, actions)

    async def run():
        async with user_simulation(root) as user:
            await user.open("/")
            with user.client:
                elements = list(ElementFilter(only_visible=False))
                html = "\n".join(e.content for e in elements if isinstance(e, ui.html))
                labels = [e.text for e in elements if isinstance(e, ui.label)]
                props = [e._props.get("data-testid") for e in elements]
                buttons = [e for e in elements if isinstance(e, ui.button)]
            return html, [p for p in props if p], labels, buttons

    return asyncio.run(run())


def _state_ids(source):
    snap = view_model.snapshot(source)["clips"]
    ids = set()
    for key in ("characters", "low_value"):
        ids |= {row["testid"] for row in snap[key]}
    return ids


def _click(marker, source, actions):
    """Click the button with marker inside a simulated page."""
    def root():
        clips.build(source, actions)

    async def run():
        async with user_simulation(root) as user:
            await user.open("/")
            user.find(marker=marker).click()

    asyncio.run(run())


def _with_job(title="Scan BLACK WIDOW clips", scenario="empty"):
    def change(data):
        data["job"] = fixtures.job("scan", title, "scanning", 3, 6, "clips")
    return _Source(scenario, change)


def _page_elements(builder, source, actions=None):
    """The live NiceGUI elements of the tab in a simulated page (the tree, for structure checks)."""
    def root():
        builder(source, actions)

    async def run():
        async with user_simulation(root) as user:
            await user.open("/")
            with user.client:
                return list(ElementFilter(only_visible=False))

    return asyncio.run(run())


# ---- painted rows match the view model ---------------------------------------------------------

@pytest.mark.parametrize("scenario", SCENARIOS)
def test_painted_clip_rows_equal_the_view_model_testids(scenario):
    html, props, _labels, _buttons = _render(clips.build, FixtureSource(scenario))
    painted = {t for t in props + TESTID.findall(html) if t.startswith(ROW_PREFIXES)}
    assert painted == _state_ids(FixtureSource(scenario))


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_no_middle_dot_or_dash_in_any_rendered_text(scenario):
    html, _props, labels, _buttons = _render(clips.build, FixtureSource(scenario))
    text = html + "\n".join(labels)
    for ch in BAD_CHARS:
        assert ch not in text


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_button_has_no_caps(scenario):
    _html, _props, _labels, buttons = _render(clips.build, FixtureSource(scenario))
    assert buttons, "the tab paints at least the two action buttons"
    for button in buttons:
        assert "no-caps" in button._props


# ---- summary line -----------------------------------------------------------------------------

def test_summary_names_new_protected_and_decision_counts_omitting_zeros():
    summary = {"new_clips": 2, "protected": 1, "low_value_pending": 0}
    assert clips.summary_text(summary) == "2 new in Highlights, 1 kept for the game's recent list."


def test_summary_singular_decision_and_all_zero_copy():
    assert clips.summary_text({"new_clips": 1, "protected": 0, "low_value_pending": 1}) == (
        "1 new in Highlights. 1 clip needs a decision.")
    assert clips.summary_text({"new_clips": 0, "protected": 0, "low_value_pending": 0}) == (
        "No new clips. Save highlights in game, then press Sort clips.")


def test_empty_scenario_shows_the_empty_copy():
    html, _props, labels, _buttons = _render(clips.build, FixtureSource("empty"))
    assert "No new clips. Save highlights in game, then press Sort clips." in labels


# ---- busy state -------------------------------------------------------------------------------

def test_busy_disables_both_buttons_and_names_the_job():
    _html, _props, labels, buttons = _render(clips.build, _with_job())
    assert buttons, "action buttons are painted"
    for button in buttons:
        assert button._props.get("disable"), f"{button._props} should be disabled while a job runs"
    assert 'Busy: "Scan BLACK WIDOW clips"' in labels


def test_busy_disables_all_four_buttons_and_fades_them():
    elements = _page_elements(clips.build, _with_job(scenario="needs_decision"))
    buttons = [e for e in elements if isinstance(e, ui.button)]
    assert {b.text for b in buttons} >= {"Sort clips", "Scan for KOs", "Keep", "Recycle"}
    for button in buttons:
        assert button._props.get("disable"), f"{button.text} should be disabled while a job runs"
        assert "0.45" in str(button._style), f"{button.text} should be faded while a job runs"


def test_idle_buttons_are_not_faded():
    def no_job(data):
        data["job"] = None
    elements = _page_elements(clips.build, _Source("needs_decision", no_job))
    buttons = [e for e in elements if isinstance(e, ui.button)]
    assert buttons
    for button in buttons:
        assert "0.45" not in str(button._style)


def test_decision_tier_and_buttons_share_one_row():
    row = view_model.snapshot(FixtureSource("needs_decision"))["clips"]["low_value"][0]
    elements = _page_elements(clips.build, FixtureSource("needs_decision"))
    keep = next(e for e in elements if isinstance(e, ui.button) and e.text == "Keep")
    line = keep.parent_slot.parent
    texts = {e.text for e in line.descendants() if isinstance(e, ui.label)}
    buttons = {e.text for e in line.descendants() if isinstance(e, ui.button)}
    assert buttons == {"Keep", "Recycle"}
    assert (row.get("tier_or_none") or "No kill") in texts
    assert f'"{row["name"]}"' not in texts


def test_decision_rows_have_no_quoted_file_name_label():
    _html, _props, labels, _buttons = _render(clips.build, FixtureSource("needs_decision"))
    assert not any(text.startswith('"') for text in labels)


def test_decision_first_line_shows_avatar_name_capture_time_and_file_name_on_hover():
    html, _props, _labels, _buttons = _render(clips.build, FixtureSource("needs_decision"))
    name = "SQUIRREL_GIRL_2026-07-02_11-00-00.mp4"
    assert avatars.name_cell_html("SQUIRREL GIRL") in html
    assert "02/07/2026 11:00am" in html
    assert f'title="{name}"' in html


def test_decision_button_row_does_not_wrap():
    elements = _page_elements(clips.build, FixtureSource("needs_decision"))
    keep = next(e for e in elements if isinstance(e, ui.button) and e.text == "Keep")
    line = keep.parent_slot.parent
    assert line._style.get("flex-wrap") == "nowrap"


def test_heading_and_buttons_share_one_space_between_row_above_the_summary():
    elements = _page_elements(clips.build, FixtureSource("needs_decision"))
    sort = next(e for e in elements if isinstance(e, ui.button) and e.text == "Sort clips")
    bar = sort.parent_slot.parent.parent_slot.parent
    assert "space-between" in str(bar._style)
    texts = {e.text for e in bar.descendants() if isinstance(e, ui.label)}
    assert "Clips" in texts
    assert summary_text_for("needs_decision") not in texts


def test_sort_clips_comes_before_the_summary_label_in_the_page_order():
    elements = _page_elements(clips.build, FixtureSource("needs_decision"))
    sort = next(e for e in elements if isinstance(e, ui.button) and e.text == "Sort clips")
    summary = next(e for e in elements if isinstance(e, ui.label) and e.text == summary_text_for("needs_decision"))
    assert elements.index(sort) < elements.index(summary)


def summary_text_for(scenario):
    return clips.summary_text(view_model.snapshot(FixtureSource(scenario))["summary"])


def test_idle_leaves_the_buttons_enabled_and_shows_no_busy_label():
    _html, _props, labels, buttons = _render(clips.build, FixtureSource("fresh_intake"))
    assert buttons
    for button in buttons:
        assert not button._props.get("disable")
    assert not any(text.startswith("Busy:") for text in labels)


# ---- character table --------------------------------------------------------------------------

def test_table_rows_carry_testids_and_the_six_columns():
    rows = view_model.snapshot(FixtureSource("needs_decision"))["clips"]["characters"]
    html = clips.table_html(rows)
    assert {t for t in TESTID.findall(html) if t.startswith("clip-char-")} == {r["testid"] for r in rows}
    for heading in ("Character", "Clips", "Length", "Scanned", "Best", "Held"):
        assert re.search(f">{heading}(<span[^>]*></span>|<span[^>]*>.</span>)?</th>", html)


def test_table_header_says_length_not_minutes():
    html = clips.table_html([])
    assert ">Length<" in html
    assert ">Minutes<" not in html


def test_table_minutes_scanned_and_best_cells():
    row = {"testid": "clip-char-thor-000001", "name": "THOR", "clips": 31, "minutes": 18.6667,
           "scanned": 31, "unscanned": 0, "tiers": {"KO": 20, "QUAD": 3, "PENTA": 1, "HEXA": 0}}
    html = clips.table_html([row])
    assert ">18:40</td>" in html
    assert ">31 of 31</td>" in html
    assert 'data-tier="PENTA"' in html
    assert 'data-tier="QUAD"' not in html  # the highest kept tier is the one shown
    assert ">None</span>" not in html


def test_minutes_cell_uses_exact_seconds_when_the_row_has_them():
    row = {"testid": "clip-char-thor-000006", "name": "THOR", "clips": 2, "minutes": 1.3,
           "seconds": 80, "scanned": 2, "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert ">1:20</td>" in html          # 80 s, not the 1:18 that 1.3 minutes would give


def test_minutes_cell_falls_back_to_minutes_without_seconds():
    row = {"testid": "clip-char-thor-000007", "name": "THOR", "clips": 2, "minutes": 1.5,
           "scanned": 2, "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert ">1:30</td>" in html


def test_minutes_past_an_hour_read_as_hours_minutes_seconds():
    row = {"testid": "clip-char-thor-000005", "name": "THOR", "clips": 90, "minutes": 150,
           "scanned": 90, "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert ">2:30:00</td>" in html
    assert ">150:00</td>" not in html


def test_best_cell_is_empty_without_a_tier():
    assert clips._best_cell({}) == ""


def test_table_best_is_empty_when_no_quad_or_better():
    row = {"testid": "clip-char-x-000002", "name": "SQUIRREL GIRL", "clips": 12, "minutes": 7.0833,
           "scanned": 10, "unscanned": 2, "tiers": {"KO": 9, "DOUBLE": 2}}
    html = clips.table_html([row])
    assert "7:05" in html and "2 unscanned" in html
    assert ">10 of 12</td>" in html
    assert "None" not in html and "data-tier" not in html
    assert ">-</span>" not in html
    assert f'<td style="{clips._TD}"></td></tr>' in html


def test_table_shows_display_names_not_folder_names(monkeypatch, tmp_path):
    monkeypatch.setattr(avatars, "ASSET_DIR", tmp_path)  # no local portraits: the initials badge shows
    row = {"testid": "clip-char-x-000010", "name": "DOCTOR_STRANGE", "clips": 3, "minutes": 1.0,
           "scanned": 3, "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert "Doctor Strange" in html
    assert "DOCTOR_STRANGE" not in html
    assert ">DS</span>" in html  # no portrait file in the repo, so the initials badge
    assert 'display:flex;align-items:center;gap:8px;' in html


def test_table_name_cell_is_the_shared_avatars_name_cell(monkeypatch, tmp_path):
    monkeypatch.setattr(avatars, "ASSET_DIR", tmp_path)
    row = {"testid": "clip-char-x-000011", "name": "SQUIRREL_GIRL", "clips": 1, "minutes": 0.5,
           "scanned": 1, "unscanned": 0, "tiers": {}}
    assert avatars.name_cell_html("SQUIRREL_GIRL") in clips.table_html([row])


def test_table_numeric_cells_are_right_aligned_with_12px_padding_and_regular_weight():
    row = {"testid": "clip-char-x-000003", "name": "IRON MAN", "clips": 8, "minutes": 1.0,
           "scanned": 8, "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert "text-align:right" in html
    assert "padding:8px 12px;" in html
    assert "font-weight:700" not in html and "font-weight:bold" not in html


def test_table_names_from_data_are_escaped():
    row = {"testid": "clip-char-x-000004", "name": "<i>x</i>", "clips": 1, "minutes": 0,
           "scanned": 1, "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert "&lt;i&gt;x&lt;/i&gt;" in html
    assert "<i>x</i>" not in html


# ---- root list and decision panel ------------------------------------------------------------

def test_decision_panel_is_absent_when_low_value_is_empty():
    html, props, labels, _buttons = _render(clips.build, FixtureSource("fresh_intake"))
    assert "Needs a decision" not in labels
    assert not any(t.startswith("lowvalue-") for t in props + TESTID.findall(html))


def test_decision_panel_rows_show_name_character_and_tier_or_none():
    html, _props, labels, _buttons = _render(clips.build, FixtureSource("needs_decision"))
    assert "Needs a decision" in labels
    assert "No kill" in html or "No kill" in labels
    assert "KO" in html or "KO" in labels


def test_keep_calls_the_injected_action_with_the_clip_name():
    source = FixtureSource("needs_decision")
    row = view_model.snapshot(source)["clips"]["low_value"][0]
    calls = []
    _click(f"keep-{row['testid']}", FixtureSource("needs_decision"),
           {"keep": lambda name: calls.append(("keep", name))})
    assert calls == [("keep", row["name"])]


def test_recycle_calls_the_injected_action_with_the_clip_name():
    source = FixtureSource("needs_decision")
    row = view_model.snapshot(source)["clips"]["low_value"][1]
    calls = []
    _click(f"recycle-{row['testid']}", FixtureSource("needs_decision"),
           {"recycle": lambda name: calls.append(("recycle", name))})
    assert calls == [("recycle", row["name"])]


def test_decision_buttons_do_nothing_without_actions():
    source = FixtureSource("needs_decision")
    row = view_model.snapshot(source)["clips"]["low_value"][0]
    _click(f"keep-{row['testid']}", FixtureSource("needs_decision"), None)


def test_sort_and_scan_call_their_actions_when_given():
    calls = []
    actions = {"sort": lambda: calls.append("sort"), "scan": lambda: calls.append("scan")}
    _click("sort-clips", FixtureSource("fresh_intake"), actions)
    _click("scan-kos", FixtureSource("fresh_intake"), actions)
    assert calls == ["sort", "scan"]


def test_action_buttons_without_actions_are_no_ops():
    _click("sort-clips", FixtureSource("fresh_intake"), None)
    _click("scan-kos", FixtureSource("fresh_intake"), None)


# ---- layout: side by side at 1440 and up, stacked below (flex wrap, no JS) ---------------------

def _styles_by_class(source):
    """Inline style dict of every element carrying an rvm-clips* class, keyed by that class."""
    def root():
        clips.build(source, None)

    async def run():
        async with user_simulation(root) as user:
            await user.open("/")
            with user.client:
                found = {}
                for e in ElementFilter(only_visible=False):
                    for cls in e._classes:
                        if cls.startswith("rvm-clips"):
                            found[cls] = dict(e._style)
                return found

    return asyncio.run(run())


def test_panel_sits_beside_the_table_at_1440_and_stacks_at_1024():
    # Inline styles, not a <style> tag in ui.html: NiceGUI never applied that tag, so the panel stacked.
    styles = _styles_by_class(FixtureSource("needs_decision"))
    assert styles["rvm-clips"].get("display") == "flex"
    assert styles["rvm-clips"].get("flex-wrap") == "wrap"
    assert styles["rvm-clips-main"].get("flex") == "2 1 640px"
    assert styles["rvm-clips-panel"].get("flex") == "1 1 320px"
    html, _props, _labels, _buttons = _render(clips.build, FixtureSource("needs_decision"))
    assert "<style" not in html.lower() and "<script" not in html.lower()


def test_no_max_width_1439_media_query_remains():
    source = inspect.getsource(clips)
    assert "max-width:1439px" not in source
    assert "1439" not in source


# ---- loose clips Sort cannot read -----------------------------------------------------------

def test_summary_names_unrecognised_clips_singular_and_plural():
    one = {"new_clips": 1, "protected": 0, "low_value_pending": 0, "unrecognised": 1}
    two = {"new_clips": 1, "protected": 0, "low_value_pending": 0, "unrecognised": 2}
    assert clips.summary_text(one) == "1 new in Highlights. 1 has a name Sort cannot read."
    assert clips.summary_text(two) == "1 new in Highlights. 2 have a name Sort cannot read."


def test_summary_with_only_unrecognised_clips_is_just_that_sentence():
    only = {"new_clips": 0, "protected": 0, "low_value_pending": 0, "unrecognised": 2}
    assert clips.summary_text(only) == "2 have a name Sort cannot read."


def test_length_cell_flags_unscanned_clips_only_when_some_remain():
    base = {"testid": "clip-char-x-000001", "name": "THOR", "clips": 19, "seconds": 559, "tiers": {}}
    assert "1 unscanned" in clips.table_html([dict(base, scanned=18)])
    assert "unscanned" not in clips.table_html([dict(base, scanned=19)])


# ---- sortable character table --------------------------------------------------------------------

def _rows(*specs):
    return [{"name": n, "testid": f"clip-char-{n}", "clips": c, "scanned": c, "seconds": sec,
             "tiers": {"QUAD": 1} if q else {}} for n, c, sec, q in specs]


def _order(html):
    return re.findall(r'data-testid="clip-char-(\w+)"', html)


def test_default_sort_is_length_most_first_like_compile():
    rows = _rows(("A", 5, 60, 0), ("B", 2, 600, 0), ("C", 9, 300, 0))
    assert _order(clips.table_html(rows)) == ["B", "C", "A"]


def test_sort_by_column_and_direction():
    rows = _rows(("A", 5, 60, 0), ("B", 2, 600, 1), ("C", 9, 300, 0))
    assert _order(clips.table_html(rows, ("Clips", True))) == ["C", "A", "B"]
    assert _order(clips.table_html(rows, ("Clips", False))) == ["B", "A", "C"]
    assert _order(clips.table_html(rows, ("Best", True)))[0] == "B"
    assert _order(clips.table_html(rows, ("Character", False))) == ["A", "B", "C"]


def test_headers_are_keyboard_buttons_and_mark_the_active_column():
    html = clips.table_html(_rows(("A", 1, 1, 0)))
    assert re.findall(r'data-sort="(\w+)"', html) == ["Character", "Clips", "Length", "Scanned", "Best"]
    # ui.html sanitizes inline on* attributes away (DOMPurify), so the header clicks are wired on the element
    assert "onclick" not in html and "onkeydown" not in html
    assert 'aria-sort="descending"' in html and html.count('aria-sort="none"') == 4
    assert html.count('tabindex="0"') == 5


def test_next_sort_flips_active_column_and_starts_numbers_descending():
    clips._sort.update(col="Length", desc=True)
    assert clips.next_sort("Length") == ("Length", False)
    assert clips.next_sort("Clips") == ("Clips", True)
    assert clips.next_sort("Character") == ("Character", False)


def _table_elements():
    return [e for e in ElementFilter(only_visible=False)
            if isinstance(e, ui.html) and 'data-sort="Clips"' in str(e.content)]


def test_clicking_a_header_resorts_the_live_table():
    clips._sort.update(col="Length", desc=True)

    async def run():
        async with user_simulation(lambda: clips.build(FixtureSource("needs_decision"), {})) as user:
            await user.open("/")
            with user.client:
                table = _table_elements()[-1]
                # The browser path: the click and Enter listeners live on the table element, whose JS reads
                # data-sort from the header that was clicked, and emits the column name.
                listeners = {l.type: l for l in table._event_listeners.values()}
                assert "th[data-sort]" in listeners["click"].js_handler
                assert "th[data-sort]" in listeners["keydown"].js_handler
                from nicegui.events import GenericEventArguments
                listeners["click"].handler(GenericEventArguments(sender=table, client=user.client, args="Clips"))
                return _table_elements()[-1].content

    html = asyncio.run(run())
    assert clips._sort == {"col": "Clips", "desc": True}
    assert 'aria-sort="descending"' in html
    clips._sort.update(col="Length", desc=True)


# ---- held clips: Held column, lock chip, expanded list ------------------------------------------

HELD_FIVE = "held_five"
HELD_THIRTY = "held_thirty"
THOR_TESTID = view_model.testid("clip-char", "THOR")


def _snap(name):
    return view_model.snapshot(FixtureSource(name))["clips"]


def _thor_row(html):
    return html.split(f'data-testid="{THOR_TESTID}"')[1].split("</tr>")[0]


def test_held_fixtures_hold_five_and_thirty_thor_clips():
    assert len([r for r in _snap(HELD_FIVE)["unsorted"] if r["protected"] and r["character"] == "THOR"]) == 5
    assert len([r for r in _snap(HELD_THIRTY)["unsorted"] if r["protected"] and r["character"] == "THOR"]) == 30


def test_held_five_shows_a_held_column_chip_and_no_root_section():
    html, _props, labels, _buttons = _render(clips.build, FixtureSource(HELD_FIVE))
    assert "In Highlights root" not in labels and "In Highlights root" not in html
    assert re.search(r'<th class="rvm-tip"[^>]*>Held</th>', html)
    assert re.search(r'data-held="THOR".*?<span class="rvm-held-count">5</span>', _thor_row(html), re.S)


def test_a_character_with_no_held_clips_shows_no_chip_and_an_empty_held_cell():
    row = {"testid": "clip-char-x-000001", "name": "THOR", "clips": 2, "minutes": 1.0, "scanned": 2,
           "unscanned": 0, "tiers": {}}
    html = clips.table_html([row])
    assert "data-held=" not in html
    assert html.count("<td ") == 6  # Character, Clips, Length, Scanned, Best, Held


def test_chip_tooltip_carries_the_locked_note_and_starts_collapsed():
    snap = _snap(HELD_FIVE)
    html = clips.table_html(snap["characters"], held=snap["unsorted"])
    tag = re.search(r'<span [^>]*data-held="THOR"[^>]*>', html).group(0)
    assert f'data-tip="{clips.ROOT_NOTE}"' in tag
    assert 'aria-expanded="false"' in tag


def test_collapsed_by_default_no_expanded_rows():
    snap = _snap(HELD_FIVE)
    assert 'data-testid="clip-held-' not in clips.table_html(snap["characters"], held=snap["unsorted"])


def test_expanded_row_lists_each_held_clip_with_date_and_time_in_the_old_formats():
    snap = _snap(HELD_FIVE)
    html = clips.table_html(snap["characters"], held=snap["unsorted"], open_held=("THOR",))
    assert 'data-testid="clip-held-' in html
    for row in snap["unsorted"]:
        assert re.fullmatch(r"\d{2}/\d{2}/\d{4}", row["date"])
        assert re.fullmatch(r"\d{1,2}:\d{2}(am|pm)", row["time"])
        assert f">{row['date']}</td>" in html and f">{row['time']}</td>" in html
        assert f'title="{row["name"]}"' in html


def test_expanded_list_has_a_capped_height_and_scrolls_inside_itself():
    snap = _snap(HELD_THIRTY)
    html = clips.table_html(snap["characters"], held=snap["unsorted"], open_held=("THOR",))
    box = re.search(r'<div style="([^"]*max-height:(\d+)px[^"]*)"', html)
    assert box, "the expanded list sits in a box with a max-height"
    assert int(box.group(2)) <= 240
    assert "overflow-y:auto" in box.group(1)
    assert html.count('title="THOR_') == 30  # all thirty are listed, the box scrolls them


def test_clicking_the_chip_expands_that_characters_row():
    clips._open_held.clear()
    emitted = {}

    async def run():
        async with user_simulation(lambda: clips.build(FixtureSource(HELD_FIVE), {})) as user:
            await user.open("/")
            with user.client:
                table = _table_elements()[-1]
                listeners = {l.type: l for l in table._event_listeners.values()}
                assert "[data-held]" in listeners["click"].js_handler
                assert "[data-held]" in listeners["keydown"].js_handler
                from nicegui.events import GenericEventArguments
                listeners["click"].handler(GenericEventArguments(sender=table, client=user.client, args="held:THOR"))
                emitted["html"] = _table_elements()[-1].content

    asyncio.run(run())
    assert clips._open_held == {"THOR"}
    assert 'data-testid="clip-held-' in emitted["html"]
    assert 'aria-expanded="true"' in emitted["html"]
    clips._open_held.clear()


def test_held_header_has_a_tip_and_is_not_a_sort_button():
    row = {"testid": "clip-char-x-000001", "name": "THOR", "clips": 19, "seconds": 559, "scanned": 18, "tiers": {}}
    html = clips.table_html([row])
    assert html.count("<th ") == html.count('data-tip="') == 6
    assert clips.COLUMN_TIPS["Held"] in html
    assert 'data-sort="Held"' not in html
    assert "scanned clips only" in html
