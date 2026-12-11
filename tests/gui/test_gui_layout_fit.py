"""Page height at 1677x880: no page scroll on the fitting tabs, Activity keeps its end spacing.

The browser measurement is the real proof (python -m gui shot <tab> --width 1677 --height 880
with an eval step reading documentElement.scrollHeight and clientHeight). These checks are the
offline guard: the body rule must not add bottom padding that makes every tab overflow by 32px,
and the Activity panel keeps the same 32px of end spacing on its own panel.
"""
import re

from gui import theme


def _rule(css: str, selector: str) -> str:
    match = re.search(r"(?<![\w,-])" + re.escape(selector) + r"\{([^}]*)\}", css)
    assert match, "no rule for " + selector
    return match.group(1)


def test_body_adds_no_bottom_padding_so_short_tabs_do_not_scroll():
    body = _rule(theme.HEAD_CSS, "body")
    assert not re.search(r"padding-bottom:\s*[1-9]", body), body


def test_footer_reserve_sits_inside_the_viewport_high_page_box():
    # Quasar's .q-page is min-height 100vh (880px here). Padding inside it, border-box, keeps the
    # 32px reserve under the fixed footer without adding to the document height.
    page = _rule(theme.HEAD_CSS, ".q-page")
    assert "box-sizing:border-box" in page and re.search(r"padding-bottom:\s*32px", page), page
