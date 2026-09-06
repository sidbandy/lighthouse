"""Company intelligence.

Spec §4 and the largest unbuilt block in the product. Built cheapest and most
self-contained first, so each piece ships something usable before the next
begins.

:mod:`timing` is the first of them: when a cycle opens, and which of the
operator's targets have not opened yet.
"""

from .timing import (
    CycleOpening,
    HistoricalOpening,
    TargetTiming,
    cycle_opening,
    historical_opening,
    target_timing,
)

__all__ = [
    "CycleOpening",
    "HistoricalOpening",
    "TargetTiming",
    "cycle_opening",
    "historical_opening",
    "target_timing",
]
