"""
batcher.py - Group clips into ~N-minute batches.

Replaces C++: Batcher.cpp
"""

from dataclasses import dataclass, field

from clip_scanner import Clip

TARGET_SECONDS = 15 * 60  # 15 minutes


@dataclass
class Batch:
    number: int
    clips: list[Clip] = field(default_factory=list)

    @property
    def total_duration(self) -> float:
        return sum(c.playable_duration for c in self.clips)

    @property
    def duration_str(self) -> str:
        s = int(self.total_duration)
        return f"{s // 60}m {s % 60:02d}s"


TIER_RANK = {"TRIPLE": 1, "QUAD": 2, "PENTA": 3, "HEXA": 4}  # DOUBLE and KO are not ranked


def _tier_rank(clip: Clip) -> int:
    """Rank from the tier suffix RVM appends to a clip name (e.g. _QUAD); 0 if none."""
    tier = clip.path.stem.rsplit("_", 1)[-1].upper()
    return TIER_RANK.get(tier, 0)


def cold_open(clips: list[Clip]) -> list[Clip]:
    """Move the best clip to the front: highest tier, then longest. Others keep their order.

    With no tiered clip the order is unchanged.
    """
    if not clips:
        return []
    best = max(range(len(clips)), key=lambda i: (_tier_rank(clips[i]), clips[i].duration))
    if _tier_rank(clips[best]) == 0:
        return list(clips)
    return [clips[best]] + clips[:best] + clips[best + 1:]


def make_batches(clips: list[Clip], target: int = TARGET_SECONDS) -> list[Batch]:
    """
    Greedily pack clips into batches up to `target` seconds each.

    A clip is always added to the current batch before checking overflow -
    this matches the C++ behaviour where a clip is only sealed off when the
    *next* clip would exceed the limit, not the current one.

    Each batch is then ordered by cold_open, so every video opens on its best clip.
    """
    if not clips:
        return []

    batches: list[Batch] = []
    current = Batch(number=1)

    for clip in clips:
        # Seal the current batch if adding this clip would exceed the target
        # (but only if the batch already has at least one clip).
        if current.clips and (current.total_duration + clip.playable_duration) > target:
            batches.append(current)
            current = Batch(number=len(batches) + 1)
        current.clips.append(clip)

    if current.clips:
        batches.append(current)

    for batch in batches:
        batch.clips = cold_open(batch.clips)
    return batches
