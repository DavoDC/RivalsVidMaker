"""Held compile state never gets stuck: a failing toast or refresh, and a refused stale plan."""
import contextlib

import pytest

from tests.gui.test_gui_wiring import actions, config, fake_bridge, fake_ui, run_plan  # noqa: F401  (fixtures)


@pytest.mark.parametrize("broken", ["notify", "to"])
def test_a_failing_toast_or_refresh_does_not_leave_planning_set(actions, fake_bridge, fake_ui, broken):
    def boom(*args, **kwargs):
        raise RuntimeError("page gone")

    if broken == "notify":
        fake_ui.notify = boom
    else:
        fake_ui.navigate.to = boom

    # The action guard reports the error as a toast; it only escapes when the toast itself is broken.
    with contextlib.suppress(RuntimeError):
        run_plan(actions.for_tab("compile"), "THOR", 900)

    assert "planning" not in actions.held_plans()


def test_an_expired_plan_is_dropped_and_the_tab_refreshed(actions, fake_bridge, fake_ui):
    compile_tab = actions.for_tab("compile")
    run_plan(compile_tab, "THOR", 900)
    token = actions.held_plans()["compile_plan"]["nonce"]
    fake_bridge.fail["compile"] = fake_bridge.Refused("expired")
    fake_ui.paths.clear()

    try:
        compile_tab["compile"](token, {})
    except fake_bridge.Refused:
        pass

    assert "compile_plan" not in actions.held_plans()
    assert "/tab/compile" in fake_ui.paths
