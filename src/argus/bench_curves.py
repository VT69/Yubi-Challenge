"""Recall vs review rate per Tier 2 head (DEC-70): what each threshold choice costs.

For each head, tau_low is swept over clean-call review budgets on fresh held-out family-D calls:
x = the share of clean calls the head flags (score >= tau_low), y = the head's caught recall on
its positive calls. The pack's own tau_low is added as the operating point. Per-call max scores,
the same unit the thresholds are trained on (DEC-24).
"""

from collections.abc import Mapping, Sequence
from typing import Any

from argus.detectors.classifier.model import TrainedModel
from argus.detectors.classifier.thresholds import budget_tau_low
from argus.detectors.classifier.train import LabelledCall
from argus.domain.stats import wilson

BUDGETS = (0.0025, 0.005, 0.01, 0.02, 0.05, 0.10, 0.20, 0.50)


def _point(tau: float, clean: Sequence[float], positive: Sequence[float]) -> dict[str, Any]:
    caught = sum(1 for s in positive if s >= tau)
    return {
        "tau_low": tau,
        "clean_flag_rate": sum(1 for s in clean if s >= tau) / len(clean) if clean else None,
        "recall": caught / len(positive) if positive else None,
        "recall_ci": wilson(caught, len(positive)),
    }


def recall_review_curves(
    model: TrainedModel, data: Sequence[LabelledCall], cuts: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    scores = model.call_scores([c.call for c in data])
    result: dict[str, Any] = {}
    for pid in sorted(cuts):
        values = [s[pid].score for s in scores]
        clean = [v for v, c in zip(values, data, strict=True) if c.is_clean]
        positive = [v for v, c in zip(values, data, strict=True) if c.is_positive(pid)]
        points = [{"budget": b, **_point(budget_tau_low(clean, b)[0], clean, positive)}
                  for b in BUDGETS]  # fmt: skip
        result[pid] = {
            "clean_calls": len(clean),
            "positives": len(positive),
            "rule": cuts[pid].get("tau_low_rule", "conformal_recall"),
            "operating_point": _point(float(cuts[pid]["tau_low"]), clean, positive),
            "points": points,
        }
    return result
