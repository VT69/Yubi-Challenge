"""Seed ranges for every dataset role (DEC-22). Disjoint by construction, checked by a test,
so calibration and held-out evaluation never reuse a training seed."""

from typing import Final

SEED_RANGES: Final[dict[str, range]] = {
    "train": range(1000, 2000),
    "calibration": range(2000, 3000),
    "evaluation": range(3000, 4000),
}
SAMPLE_SEED: Final = 7  # data/sample/
