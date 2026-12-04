"""Shared statistics helpers (DEC-05): Wilson interval, ratio, nearest-rank percentile."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.stats import percentile, ratio, wilson

pytestmark = pytest.mark.unit


def test_wilson_matches_known_values() -> None:
    low, high = wilson(5, 10)  # type: ignore[misc]
    assert low == pytest.approx(0.2366, abs=1e-4) and high == pytest.approx(0.7634, abs=1e-4)
    low, high = wilson(0, 10)  # type: ignore[misc]
    assert low == 0.0 and high == pytest.approx(0.2775, abs=1e-4)
    low, high = wilson(10, 10)  # type: ignore[misc]
    assert high == 1.0 and low == pytest.approx(0.7225, abs=1e-4)


def test_wilson_without_trials_is_none_and_rejects_bad_counts() -> None:
    assert wilson(0, 0) is None
    with pytest.raises(ValueError, match="outside"):
        wilson(11, 10)


@given(n=st.integers(1, 5000), data=st.data())
def test_wilson_contains_the_point_estimate_and_stays_in_unit_interval(
    n: int, data: st.DataObject
) -> None:
    k = data.draw(st.integers(0, n))
    low, high = wilson(k, n)  # type: ignore[misc]
    assert 0.0 <= low <= k / n <= high <= 1.0


def test_ratio_and_percentile() -> None:
    assert ratio(1, 0) is None and ratio(1, 4) == 0.25
    values = [float(v) for v in range(1, 101)]
    assert percentile(values, 50) == 50.0
    assert percentile(values, 99) == 99.0
    assert percentile(values, 100) == 100.0
    assert percentile([3.0], 95) == 3.0
    assert percentile([], 50) is None
    with pytest.raises(ValueError, match="q must be"):
        percentile(values, 101)
