"""Threshold and calibration maths, kept free of scikit-learn so it can be tested exactly.

- `conformal_tau_low` (DEC-23): the k-th smallest calibration-positive score,
  k = floor(alpha * (n + 1)). For a new positive exchangeable with the calibration set,
  P(score < tau_low) <= k / (n + 1) <= alpha, so recall (score >= tau_low) is >= 1 - alpha.
- `budget_tau_high` (DEC-25): the highest threshold that keeps the share of calibration calls
  in [tau_low, tau_high) within the head's review budget, clamped to >= tau_low.
- `expected_calibration_error`: 15 equal-width bins, weighted |accuracy - confidence|.
"""

import math
from collections.abc import Sequence

from argus.errors import TrainingError


def conformal_tau_low(positive_scores: Sequence[float], alpha: float) -> tuple[float, int]:
    """(tau_low, k). Raises TrainingError if there are too few positives for `alpha`."""
    n = len(positive_scores)
    k = math.floor(alpha * (n + 1))
    if k < 1:
        need = math.ceil(1 / alpha) - 1
        raise TrainingError(
            f"conformal threshold needs at least {need} calibration positives for alpha={alpha}, "
            f"got {n}: generate more calibration data or raise alpha"
        )
    return sorted(positive_scores)[k - 1], k


def budget_tau_high(scores: Sequence[float], tau_low: float, budget: float) -> float:
    """Largest tau_high with #{tau_low <= s < tau_high} <= floor(budget * N), at least tau_low."""
    allowed = math.floor(budget * len(scores))
    above = sorted(s for s in scores if s >= tau_low)
    if len(above) <= allowed:
        return 1.0  # every flagged call fits in the band; only a perfect score is automatic
    return above[allowed]  # >= tau_low: `above` holds only scores >= tau_low (DEC-25 clamp)


def expected_calibration_error(
    probabilities: Sequence[float], labels: Sequence[int], bins: int = 15
) -> float:
    if len(probabilities) != len(labels):
        raise ValueError("probabilities and labels differ in length")
    if not probabilities:
        return 0.0
    totals = [[0, 0.0, 0] for _ in range(bins)]  # count, sum of confidence, positives
    for p, y in zip(probabilities, labels, strict=True):
        index = min(int(p * bins), bins - 1)
        totals[index][0] += 1
        totals[index][1] += p
        totals[index][2] += y
    n = len(probabilities)
    return sum(abs(pos / count - conf / count) * count / n for count, conf, pos in totals if count)
