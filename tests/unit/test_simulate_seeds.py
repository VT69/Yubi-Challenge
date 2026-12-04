"""DEC-22: dataset seed ranges never overlap."""

import itertools

import pytest

from argus.simulate.seeds import SAMPLE_SEED, SEED_RANGES

pytestmark = pytest.mark.unit


def test_seed_ranges_are_disjoint_and_exclude_the_sample_seed() -> None:
    for (a, first), (b, second) in itertools.combinations(SEED_RANGES.items(), 2):
        assert not set(first) & set(second), f"{a} and {b} share seeds"
    assert all(SAMPLE_SEED not in seeds for seeds in SEED_RANGES.values())
