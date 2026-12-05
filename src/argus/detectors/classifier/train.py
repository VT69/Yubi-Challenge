"""Training, calibration, thresholds and evaluation for the Tier 2 heads.

Data comes in as normalized calls plus ground-truth (policy, agent turn) pairs; this module never
sees the generator, its families or its label type (docs/CONTRIBUTING.md §1). The CLI builds
the datasets.

Steps, per semantic policy:
1. Fit TF-IDF on the training windows and a logistic-regression head (balanced classes, fixed
   random_state).
2. Calibrate it on the calibration windows with isotonic regression. The pinned scikit-learn
   (1.9) no longer accepts `cv="prefit"`; the head is wrapped in `FrozenEstimator` instead.
3. Set tau_low (conformal, DEC-23) and tau_high (precision floor, DEC-55) on call-level max scores
   of the calibration calls (DEC-24).

Why the conformal bound survives calibrating on the same data: isotonic calibration is a
monotone map of the raw score, which was fitted on training data only. A monotone map keeps the
rank order of scores (ties can only merge, which lowers the effective threshold), so the k-th
smallest positive and the recall bound are the same as for the raw score.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression

from argus.detectors.classifier.features import (
    FeatureParams,
    Window,
    all_windows,
    as_matrix,
    new_featurizer,
)
from argus.detectors.classifier.model import TrainedModel, best_per_call
from argus.detectors.classifier.thresholds import (
    budget_tau_low,
    conformal_tau_low,
    expected_calibration_error,
    precision_tau_high,
)
from argus.errors import TrainingError
from argus.normalize.enrich import NormalizedCall
from argus.policies.lexicons import Lexicon

_MIN_PER_CLASS = 5


@dataclass(frozen=True, slots=True)
class LabelledCall:
    call: NormalizedCall
    positives: frozenset[tuple[str, int]]  # (policy_id, turn_idx) with a violation
    # No violation of any policy (DEC-70); None when unknown: then "no Tier 2 positive".
    clean: bool | None = None

    @property
    def is_clean(self) -> bool:
        return not self.positives if self.clean is None else self.clean

    def is_positive(self, policy_id: str) -> bool:
        return any(pid == policy_id for pid, _ in self.positives)


@dataclass(frozen=True, slots=True)
class HeadSpec:
    """What the pack says about one head: the thresholds are only valid for these values."""

    policy_id: str
    version: str
    head: str
    alpha: float
    review_budget: float
    precision_floor: float
    tau_low_rule: str = "conformal_recall"
    clean_review_budget: float = 0.01


def window_labels(windows: Sequence[Window], data: Sequence[LabelledCall], pid: str) -> list[int]:
    return [int((pid, w.turn_idx) in data[w.call_index].positives) for w in windows]


# Inverse regularization strength of every head. The C-only sweep picked 3.0 together with
# lexicon features; that candidate was rejected on the S10 gate (DEC-71), so 1.0 stays.
LOGISTIC_C = 1.0


DEFAULT_PARAMS = FeatureParams()


def fit(train: Sequence[LabelledCall], calibration: Sequence[LabelledCall],
        specs: Sequence[HeadSpec], seed: int, params: FeatureParams = DEFAULT_PARAMS,
        lexicons: Sequence[Lexicon] = (),
        logistic_c: float = LOGISTIC_C) -> TrainedModel:  # fmt: skip
    """Fit the featurizer and the heads on `train`, calibrate each head on `calibration`."""
    train_windows = all_windows(c.call for c in train)
    cal_windows = all_windows(c.call for c in calibration)
    featurizer = new_featurizer(params, lexicons)
    x_train = featurizer.fit_transform(as_matrix(train_windows))
    x_cal = featurizer.transform(as_matrix(cal_windows))
    heads: dict[str, Any] = {}
    for spec in specs:
        y_train = window_labels(train_windows, train, spec.policy_id)
        y_cal = window_labels(cal_windows, calibration, spec.policy_id)
        for name, labels in (("training", y_train), ("calibration", y_cal)):
            # CalibratedClassifierCV still splits its data 5-fold (with a frozen head each fold
            # just predicts), so it needs 5 windows of each class.
            if min(sum(labels), len(labels) - sum(labels)) < _MIN_PER_CLASS:
                raise TrainingError(
                    f"{spec.policy_id}: {name} windows need at least {_MIN_PER_CLASS} of each class"
                )
        head = LogisticRegression(class_weight="balanced", C=logistic_c, random_state=seed,
                                  max_iter=2000)  # fmt: skip
        head.fit(x_train, y_train)
        calibrated = CalibratedClassifierCV(FrozenEstimator(head), method="isotonic")
        heads[spec.policy_id] = calibrated.fit(x_cal, y_cal)
    return TrainedModel(featurizer, heads)


def thresholds(model: TrainedModel, calibration: Sequence[LabelledCall],
               specs: Sequence[HeadSpec]) -> dict[str, dict[str, Any]]:  # fmt: skip
    """tau_low / tau_high per head from call-level calibration scores."""
    scores = model.call_scores([c.call for c in calibration])
    result: dict[str, dict[str, Any]] = {}
    for spec in specs:
        per_call = [s[spec.policy_id].score for s in scores]
        positives = [v for v, c in zip(per_call, calibration, strict=True)
                     if c.is_positive(spec.policy_id)]  # fmt: skip
        clean = [v for v, c in zip(per_call, calibration, strict=True) if c.is_clean]
        k: int | None = None
        try:
            if spec.tau_low_rule == "clean_review_budget":
                tau_low, _ = budget_tau_low(clean, spec.clean_review_budget)
            else:
                tau_low, k = conformal_tau_low(positives, spec.alpha)
        except TrainingError as exc:
            raise TrainingError(f"{spec.policy_id}: {exc}") from exc
        clean_flag_rate = sum(1 for v in clean if v >= tau_low) / len(clean) if clean else None
        labels = [int(c.is_positive(spec.policy_id)) for c in calibration]
        tau_high = precision_tau_high(per_call, labels, tau_low, spec.precision_floor)
        result[spec.policy_id] = {
            "head": spec.head, "version": spec.version, "alpha": spec.alpha,
            "review_budget": spec.review_budget, "precision_floor": spec.precision_floor,
            "tau_low_rule": spec.tau_low_rule, "clean_review_budget": spec.clean_review_budget,
            "tau_low": tau_low, "tau_high": tau_high,
            "calibration_positives": len(positives), "k": k,
            "calibration_clean_calls": len(clean), "calibration_clean_flag_rate": clean_flag_rate,
        }  # fmt: skip
    return result


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def evaluate(model: TrainedModel, data: Sequence[LabelledCall],
             cuts: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:  # fmt: skip
    """Call-level metrics per head. "Flagged" = score >= tau_low (verdict is not PASS)."""
    windows, probabilities = model.window_probabilities([c.call for c in data])
    scores = best_per_call(len(data), windows, probabilities)
    report: dict[str, dict[str, Any]] = {}
    for pid, cut in sorted(cuts.items()):
        low, high = float(cut["tau_low"]), float(cut["tau_high"])
        rows = [(s[pid].score, c.is_positive(pid)) for s, c in zip(scores, data, strict=True)]
        pos = sum(y for _, y in rows)
        flagged_tp = sum(1 for v, y in rows if v >= low and y)
        flagged = sum(1 for v, _ in rows if v >= low)
        violation_tp = sum(1 for v, y in rows if v >= high and y)
        violations = sum(1 for v, _ in rows if v >= high)
        precision, recall = _ratio(flagged_tp, flagged), _ratio(flagged_tp, pos)
        f1 = (2 * precision * recall / (precision + recall)
              if precision and recall else 0.0)  # fmt: skip
        labels = window_labels(windows, data, pid)
        report[pid] = {
            "calls": len(rows), "positives": pos,
            "precision": precision, "recall": recall, "f1": f1,
            "review_rate": _ratio(sum(1 for v, _ in rows if low <= v < high), len(rows)),
            "violation_precision": _ratio(violation_tp, violations),
            "violation_recall": _ratio(violation_tp, pos),
            "ece_windows": expected_calibration_error(probabilities[pid].tolist(), labels),
        }  # fmt: skip
    return report


def predictions(model: TrainedModel, calls: Sequence[NormalizedCall]) -> np.ndarray[Any, Any]:
    """All window probabilities as one matrix (heads in id order): for reproducibility checks."""
    _, probabilities = model.window_probabilities(calls)
    return np.vstack([probabilities[pid] for pid in sorted(probabilities)])
