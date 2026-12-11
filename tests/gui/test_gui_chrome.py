"""Page head and chrome (docs/DESIGN.md): theme.py and chrome.py."""
import re
from pathlib import Path

from gui import build_info, chrome, security, theme, timefmt, tokens

ROOT = Path(__file__).resolve().parents[2]
GUI_FILES = [ROOT / "src" / "gui" / "theme.py", ROOT / "src" / "gui" / "chrome.py"]
HEX_LITERAL = re.compile(r"#[0-9a-fA-F]{6}\b")
DASHES = (chr(0x2014), chr(0x2013))
MIDDLE_DOT = chr(0x00B7)
STARTED = "2026-11-17T14:14:00+00:00"


def test_head_html_has_reduced_motion_rule():
    assert "prefers-reduced-motion" in theme.HEAD_HTML


def test_head_html_has_tabular_figures():
    assert "font-variant-numeric: tabular-nums" in theme.HEAD_HTML


def test_head_html_uses_bahnschrift_stack():
    assert "Bahnschrift" in theme.HEAD_HTML
    assert 'Bahnschrift, "Segoe UI Variable", "Segoe UI", sans-serif' in theme.HEAD_HTML


def test_head_html_dims_disabled_buttons_past_quasar_opacity():
    # NiceGUI imports Quasar's .q-btn.disabled{opacity:.7 !important} into the quasar_importants layer. A layered
    # !important beats any unlayered one whatever its specificity, and for !important the EARLIEST declared layer
    # wins, so the rule lives in the first layer, theme (live probe: computed 0.7 when unlayered).
    assert "@layer theme{.q-btn.disabled,.q-btn[disabled]{opacity:0.6 !important;}}" in theme.HEAD_HTML
    assert "opacity:0.45" not in theme.HEAD_HTML


def test_head_html_app_title_is_32px_at_line_height_1_1_and_tabs_22px():
    assert ".rvm-title{font-size:32px;font-weight:600;font-stretch:87.5%;margin:0;line-height:1.1;}" in theme.HEAD_HTML
    assert ".rvm-tab{font:inherit;font-size:22px;" in theme.HEAD_HTML
    assert "padding:8px 0;cursor:pointer;}" in theme.HEAD_HTML


def test_head_html_header_title_sits_12px_from_the_top():
    assert ".rvm-header{display:flex;align-items:center;justify-content:space-between;gap:16px;" in theme.HEAD_HTML
    assert "padding:12px 24px 8px;border-bottom:1px solid #2A3247;" in theme.HEAD_HTML


def test_head_html_tab_focus_ring_is_keyboard_only():
    # a mouse click must not leave a box; keyboard focus (focus-visible) keeps the ring
    assert ".rvm-tab:focus:not(:focus-visible){outline:none;}" in theme.HEAD_HTML


def test_head_html_has_visible_focus_ring():
    assert ":focus-visible" in theme.HEAD_HTML
    assert "outline" in theme.HEAD_HTML


def test_head_html_has_no_unfilled_placeholders():
    assert not re.search(r"@@[A-Z0-9_]+@@", theme.HEAD_HTML)


def test_head_html_takes_colours_from_tokens():
    assert tokens.GROUND in theme.HEAD_HTML
    assert tokens.TEXT in theme.HEAD_HTML


def test_error_js_reports_with_app_error_tag():
    assert "[app-error]" in chrome.ERROR_JS


def test_error_js_posts_to_log_route():
    assert "/__log" in chrome.ERROR_JS


def test_head_html_fills_token_into_error_js_as_json_string():
    head = chrome.head_html()
    assert "__TOKEN__" not in head
    assert '"' + security.TOKEN + '"' in head


def test_quit_js_posts_to_quit_route_with_the_token_header():
    assert "/__quit" in chrome.QUIT_JS
    assert "X-RVM-Token" in chrome.QUIT_JS


def test_quit_js_uses_document_delegation_not_an_inline_handler():
    assert "closest('#rvm-quit')" in chrome.QUIT_JS
    assert "onclick" not in chrome.head_html()


def test_head_html_carries_quit_script_with_the_token_filled():
    head = chrome.head_html()
    assert "/__quit" in head
    assert "closest('#rvm-quit')" in head
    assert "__TOKEN__" not in head
    assert '"' + security.TOKEN + '"' in head


def test_quit_js_states_the_three_outcomes():
    js = chrome.QUIT_JS
    assert "RivalsVidMaker stopped. You can close this tab." in js
    assert "'Busy: '" in js and "'. Quit when it finishes.'" in js
    assert "Quit failed. Try again." in js


def test_quit_js_escapes_the_job_title_with_textcontent():
    assert "textContent" in chrome.QUIT_JS
    assert "innerHTML" not in chrome.QUIT_JS


def test_theme_has_toast_rule():
    assert "#rvm-toast" in theme.HEAD_HTML


def test_error_js_sends_rvm_token_header():
    assert "X-RVM-Token" in chrome.ERROR_JS
    assert "X-AM-Token" not in chrome.ERROR_JS


def test_debug_script_exposes_the_named_surface():
    js = chrome.DEBUG_JS
    assert "window.__debug" in js
    for name in ("version", "state", "setTab", "forceStatus", "help"):
        assert re.search(rf"\b{name}\s*:", js), name


def test_debug_forcestatus_writes_the_header_state():
    assert "rvm-state" in chrome.DEBUG_JS
    assert "rvm-dot" in chrome.DEBUG_JS


SHORT = "5e92be3 9:36am"
FULL = "RivalsVidMaker 5e92be3 17/11/2026"


def _visible_text(html):
    return re.sub(r'title="[^"]*"', "", html)


def test_footer_shows_only_the_short_sha_and_time():
    html = chrome.footer_html(SHORT, FULL, STARTED)
    assert '<span data-testid="build-line">5e92be3 9:36am</span>' in html


def test_footer_visible_text_has_no_start_time_or_update_age():
    visible = _visible_text(chrome.footer_html(SHORT, FULL, STARTED))
    assert "Started" not in visible
    assert "updated-ago" not in visible
    assert "started-at" not in visible


def test_footer_title_carries_the_full_line_and_the_start_time():
    title = re.search(r'title="([^"]*)"', chrome.footer_html(SHORT, FULL, STARTED)).group(1)
    assert FULL in title
    assert f"Started {timefmt.stamp(STARTED)}" in title


def test_footer_keeps_its_test_ids_and_is_a_footer():
    html = chrome.footer_html(SHORT, FULL, STARTED)
    assert html.startswith('<footer class="rvm-footer" data-testid="build-footer"')
    assert 'data-testid="build-line"' in html


def test_footer_escapes_the_line_in_its_title():
    html = chrome.footer_html("x", "<b>x</b>", STARTED)
    assert "<b>x</b>" not in html
    assert "&lt;b&gt;" in html


def test_footer_css_is_fixed_bottom_left_above_every_tab():
    assert ".rvm-footer{position:fixed;left:24px;bottom:8px;z-index:8000;" in theme.HEAD_HTML


def test_body_reserves_room_under_the_fixed_footer():
    # The reserve moved from body to .q-page (border-box, inside the 100vh box) so tabs do not overflow.
    assert re.search(r"\.q-page\{[^}]*box-sizing:border-box[^}]*padding-bottom:32px", theme.HEAD_HTML)


def test_fixture_banner_absent_outside_fixture_mode():
    assert chrome.fixture_banner_html(None) == ""


def test_fixture_banner_names_the_scenario():
    html = chrome.fixture_banner_html("plan")
    assert "FIXTURE plan" in html
    assert 'data-testid="fixture-banner"' in html


def test_header_has_title_live_state_and_quit():
    html = chrome.header_html("Idle", "idle")
    assert "RivalsVidMaker" in html
    assert 'aria-live="polite"' in html
    assert "Idle" in html
    assert ">Quit<" in html


def test_header_puts_the_app_mark_beside_the_title():
    html = chrome.header_html("Idle", "idle")
    assert 'class="rvm-brand"' in html
    assert "rvm-mark" in html
    assert "data:image/png" in html
    assert html.index("rvm-mark") < html.index("<h1")


def test_brand_row_is_a_flex_row_with_12px_gap():
    assert ".rvm-brand{display:flex;align-items:center;gap:12px;}" in theme.HEAD_HTML


def test_header_state_word_is_escaped():
    html = chrome.header_html("<img src=x>", "error")
    assert "<img src=x>" not in html
    assert "&lt;img" in html


def test_header_state_kind_is_carried_as_data_attribute():
    assert 'data-kind="working"' in chrome.header_html("Scanning THOR 12 of 40", "working")


def test_body_html_has_error_banner_and_footer():
    html = chrome.body_html("Idle", "idle", None, STARTED)
    assert 'id="error-banner"' in html
    assert 'data-testid="build-footer"' in html
    assert "updated" not in _visible_text(html)


def test_chrome_and_theme_have_no_hex_colour_literal():
    hits = []
    for path in GUI_FILES:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if HEX_LITERAL.search(line):
                hits.append(f"{path.name}:{n}")
    assert not hits, hits


def test_chrome_and_theme_have_no_em_or_en_dash():
    hits = [path.name for path in GUI_FILES
            if any(dash in path.read_text(encoding="utf-8") for dash in DASHES)]
    assert not hits, hits


def test_copied_files_carry_the_sibling_kit_marker_only():
    for path in GUI_FILES:
        first = path.read_text(encoding="utf-8").splitlines()[0]
        assert first.startswith("# copied from a sibling local GUI kit (") and first.endswith(")")
        assert "/" not in first and "\\" not in first
