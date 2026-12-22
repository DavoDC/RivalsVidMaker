"""Only batch 1 is KO scanned, so later batches must not be shown as having no kill."""
from types import SimpleNamespace

from gui import wiring


def _clip(name):
    return SimpleNamespace(name=name, start_s=0.0, duration_s=5.0, tier=None)


def test_later_batches_read_not_scanned_and_batch_one_keeps_its_result():
    plan = SimpleNamespace(
        character="THOR", target_s=900, duplicates=[],
        batches=[SimpleNamespace(number=n, duration_s=5.0, clips=[_clip(f"c{n}.mp4")]) for n in (1, 2, 3)],
    )

    held = wiring._held_compile("t", plan, False)

    assert [b["clips"][0]["tier"] for b in held["batches"]] == [None, "Not scanned", "Not scanned"]
