"""Threshold and calibration maths, kept free of scikit-learn so it can be tested exactly.

- `conformal_tau_low` (DEC-23): the k-th smallest calibration-positive score,
  k = floor(alpha * (n + 1)). For a new positive exchangeable with the calibration set,
  P(score < tau_low) <= k / (n + 1) <= alpha, so recall (score >= tau_low) is >= 1 - alpha.
- `precision_tau_high` (DEC-55, amending DEC-25): the lowest score at which automatic conviction
  is still precise enough. Scanning calibration scores from the top down, every band
  {score >= t} must have precision >= the floor; tau_high is the lowest t reached before the
  first band that falls short. The review budget is then a reported target, not a cap.
- `reliability` / `expected_calibration_error`: 15 equal-width bins, weighted
  |accuracy - confidence|.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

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


def budget_tau_low(clean_scores: Sequence[float], budget: float) -> tuple[float, float]:
    """(tau_low, achieved clean flag rate) for a review budget on clean calls (DEC-70).

    tau_low sits just above the (floor(budget * n) + 1)-th highest clean score, so at most
    floor(budget * n) clean calls reach it; ties at that score are all left below. If that score
    is already 1.0 the budget cannot be met and tau_low is 1.0 (the achieved rate says so).
    """
    n = len(clean_scores)
    if n == 0:
        raise TrainingError("a review-budget threshold needs clean calibration calls, got none")
    allowed = math.floor(budget * n)
    ranked = sorted(clean_scores, reverse=True)
    tau_low = 0.0 if allowed >= n else min(1.0, math.nextafter(ranked[allowed], math.inf))
    return tau_low, sum(1 for s in clean_scores if s >= tau_low) / n


def precision_tau_high(
    scores: Sequence[float], labels: Sequence[int], tau_low: float, floor: float
) -> float:
    """Lowest t >= tau_low such that every band {score >= t'} with t' >= t has precision >= floor.

    Bands are cut only between distinct scores, so tied calls are convicted or reviewed together.
    If even the top band is below the floor, returns 1.0: only a perfect score convicts.
    """
    if len(scores) != len(labels):
        raise ValueError("scores and labels differ in length")
    ranked = sorted(((s, y) for s, y in zip(scores, labels, strict=True) if s >= tau_low),
                    reverse=True)  # fmt: skip
    tau_high, flagged, positives, i = 1.0, 0, 0, 0
    while i < len(ranked):
        value = ranked[i][0]
        while i < len(ranked) and ranked[i][0] == value:  # take the whole tie at once
            flagged += 1
            positives += ranked[i][1]
            i += 1
        if positives < floor * flagged:
            break
        tau_high = value
    return tau_high


@dataclass(frozen=True, slots=True)
class ReliabilityBin:
    """One equal-width confidence bin: what the scores claimed vs how often they were right."""

    low: float
    high: float
    count: int
    mean_confidence: float
    positive_rate: float


def reliability(
    probabilities: Sequence[float], labels: Sequence[int], bins: int = 15
) -> list[ReliabilityBin]:
    """Non-empty bins of a reliability diagram (the last bin includes 1.0)."""
    if len(probabilities) != len(labels):
        raise ValueError("probabilities and labels differ in length")
    totals = [[0, 0.0, 0] for _ in range(bins)]  # count, sum of confidence, positives
    for p, y in zip(probabilities, labels, strict=True):
        index = min(int(p * bins), bins - 1)
        totals[index][0] += 1
        totals[index][1] += p
        totals[index][2] += y
    return [ReliabilityBin(i / bins, (i + 1) / bins, int(count), conf / count, pos / count)
            for i, (count, conf, pos) in enumerate(totals) if count]  # fmt: skip


def expected_calibration_error(
    probabilities: Sequence[float], labels: Sequence[int], bins: int = 15
) -> float:
    n = len(probabilities)
    return sum(abs(b.positive_rate - b.mean_confidence) * b.count / n
               for b in reliability(probabilities, labels, bins))  # fmt: skip
