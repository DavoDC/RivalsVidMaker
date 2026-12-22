"""A later video's clips are not scanned, and apply ignores their choice, so no choice is offered."""
from unittest.mock import MagicMock

import pytest

from gui.tabs import compile as compile_tab


@pytest.mark.parametrize("tier, offered", [(None, 2), ("KO", 2), ("Not scanned", 0)])
def test_keep_and_recycle_are_offered_only_for_scanned_clips(monkeypatch, tier, offered):
    button = MagicMock()
    monkeypatch.setattr(compile_tab, "ui", MagicMock())
    monkeypatch.setattr(compile_tab, "_choice_button", button)

    compile_tab._clip_row({"testid": "c1", "name": "c.mp4", "tier": tier, "decision": "keep",
                           "start_s": 0.0, "duration_s": 5.0}, {}, False)

    assert button.call_count == offered
