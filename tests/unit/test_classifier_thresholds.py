"""Threshold maths: conformal tau_low (DEC-23), precision-floor tau_high (DEC-55), ECE."""

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.detectors.classifier.thresholds import (
    conformal_tau_low,
    expected_calibration_error,
    precision_tau_high,
    reliability,
)
from argus.errors import TrainingError

pytestmark = pytest.mark.unit

scores = st.lists(st.floats(0.0, 1.0), min_size=1, max_size=300)


def test_tau_low_is_the_kth_smallest_positive_without_interpolation() -> None:
    positives = [0.9, 0.1, 0.5, 0.3, 0.7, 0.2, 0.8, 0.4, 0.6]  # n = 9
    assert conformal_tau_low(positives, 0.2) == (0.2, 2)  # k = floor(0.2 * 10) = 2
    assert conformal_tau_low(positives, 0.1) == (0.1, 1)


def test_too_few_positives_for_alpha_is_an_error_not_a_silent_k_of_zero() -> None:
    with pytest.raises(TrainingError, match="at least 19 calibration positives"):
        conformal_tau_low([0.5] * 18, 0.05)  # floor(0.05 * 19) = 0
    assert conformal_tau_low([0.5] * 19, 0.05) == (0.5, 1)


@pytest.mark.parametrize(("alpha", "n"), [(0.05, 19), (0.05, 200), (0.1, 60), (0.2, 30)])
def test_conformal_recall_holds_on_average_across_calibration_draws(alpha: float, n: int) -> None:
    """S10: over many calibration sets drawn from one distribution, the expected miss rate of a
    fresh positive is k/(n+1) <= alpha. Three score shapes, 400 seeded draws each."""
    k = math.floor(alpha * (n + 1))
    shapes = {
        "beta": lambda g, m: g.beta(2.0, 5.0, m),
        "skewed": lambda g, m: g.beta(8.0, 1.5, m),
        "uniform": lambda g, m: g.uniform(0.0, 1.0, m),
    }
    for shape, draw in shapes.items():
        misses = []
        for seed in range(400):
            rng = np.random.default_rng(seed)
            tau, _ = conformal_tau_low(draw(rng, n).tolist(), alpha)
            misses.append(float(np.mean(draw(rng, 4000) < tau)))
        mean = float(np.mean(misses))
        assert mean <= alpha + 0.01, (shape, mean)
        assert mean == pytest.approx(k / (n + 1), abs=0.01), shape  # tight, not just loose


@given(
    st.lists(st.tuples(st.floats(0.0, 1.0), st.integers(0, 1)), min_size=1, max_size=300),
    st.floats(0.0, 1.0),
    st.floats(0.05, 1.0),
)
def test_tau_high_is_valid_and_every_conviction_band_meets_the_floor(
    rows: list[tuple[float, int]], tau_low: float, floor: float
) -> None:
    """DEC-55: below 1.0, every band at or above tau_high has calibration precision >= floor."""
    values, labels = [v for v, _ in rows], [y for _, y in rows]
    tau_high = precision_tau_high(values, labels, tau_low, floor)
    assert 0.0 <= tau_low <= tau_high <= 1.0
    if tau_high < 1.0:
        for cut in {v for v in values if v >= tau_high}:
            band = [y for v, y in rows if v >= cut]
            assert sum(band) >= floor * len(band)


def test_tau_high_examples() -> None:
    scores = [0.95, 0.9, 0.8, 0.7, 0.6, 0.5]
    labels = [1, 1, 1, 0, 1, 0]
    # Bands from the top: 1/1, 2/2, 3/3, 3/4 (0.75 < 0.9): stop, tau_high = 0.8.
    assert precision_tau_high(scores, labels, 0.5, 0.9) == 0.8
    # A looser floor reaches further: 3/4 = 0.75, 4/5 = 0.8, 4/6 = 0.67 < 0.75.
    assert precision_tau_high(scores, labels, 0.5, 0.75) == 0.6
    # The top band already fails: no automatic conviction below a perfect score.
    assert precision_tau_high([0.9, 0.8], [0, 1], 0.1, 0.9) == 1.0
    # A tie is one band: 0.9 holds one positive and one negative, so it is never split.
    assert precision_tau_high([0.95, 0.9, 0.9], [1, 1, 0], 0.0, 0.9) == 0.95
    # Never below tau_low, even if every call is a positive.
    assert precision_tau_high([0.9, 0.2], [1, 1], 0.5, 0.9) == 0.9
    with pytest.raises(ValueError, match="length"):
        precision_tau_high([0.5], [], 0.0, 0.9)


def test_ece_known_values() -> None:
    assert expected_calibration_error([], []) == 0.0
    assert expected_calibration_error([0.0, 1.0], [0, 1]) == 0.0
    assert expected_calibration_error([0.9] * 10, [1] * 9 + [0]) == pytest.approx(0.0)
    assert expected_calibration_error([0.9] * 10, [0] * 10) == pytest.approx(0.9)
    # Bin 0.1 has 2/5 positives (off by 0.3), bin 0.7 has 3/5 (off by 0.1): mean 0.2.
    probabilities = [0.1] * 5 + [0.7] * 5
    labels = [1, 0, 1, 0, 0, 1, 0, 1, 0, 1]
    assert expected_calibration_error(probabilities, labels) == pytest.approx(0.2)
    # 0.88 and 0.99 fall in the last two of 15 bins and must not be merged:
    # (5 * |1 - 0.88| + 5 * |0 - 0.99|) / 10 = 0.555.
    assert expected_calibration_error([0.88] * 5 + [0.99] * 5, [1] * 5 + [0] * 5) == (
        pytest.approx(0.555)
    )
    with pytest.raises(ValueError, match="length"):
        expected_calibration_error([0.5], [])


def test_reliability_bins_are_the_terms_of_the_ece() -> None:
    probabilities, labels = [0.05, 0.1, 0.95, 1.0, 0.5], [0, 1, 1, 1, 0]
    bins = reliability(probabilities, labels, bins=10)
    assert [(b.low, b.count) for b in bins] == [(0.0, 1), (0.1, 1), (0.5, 1), (0.9, 2)]
    assert bins[-1].mean_confidence == pytest.approx(0.975) and bins[-1].positive_rate == 1.0
    expected = sum(abs(b.positive_rate - b.mean_confidence) * b.count for b in bins) / 5
    assert expected_calibration_error(probabilities, labels, bins=10) == pytest.approx(expected)
    with pytest.raises(ValueError, match="differ in length"):
        reliability([0.1], [])
