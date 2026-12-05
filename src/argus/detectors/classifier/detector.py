"""ClassifierDetector: loads the verified artifact and turns scores into Tier 2 findings."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from argus.detectors.classifier.model import CallScore, TrainedModel, load_model
from argus.domain.enums import FindingKind, Tier
from argus.domain.models import EvidenceSpan, Finding, Thresholds
from argus.errors import ModelIntegrityError
from argus.normalize.enrich import NormalizedCall
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import ClassifierPolicy


class ClassifierDetector:
    def __init__(self, model: TrainedModel, meta: dict[str, Any], registry: PolicyRegistry) -> None:
        self._model = model
        self._policies = {p.id: p for p in registry.values() if isinstance(p, ClassifierPolicy)}
        cuts = meta.get("policies", {})
        _check_fit(self._policies, cuts, model)
        self.thresholds = {
            pid: Thresholds(
                tau_low=float(c["tau_low"]),
                tau_high=float(c["tau_high"]),
                review_only=self._policies[pid].review_only,
            )
            for pid, c in cuts.items()
        }
        self.detector_version = f"tier2-tfidf-lr/{str(meta['model_sha256'])[:12]}"

    @classmethod
    def load(cls, directory: Path, registry: PolicyRegistry) -> "ClassifierDetector":
        model, meta = load_model(directory)
        return cls(model, meta, registry)

    def detect_batch(self, calls: Sequence[NormalizedCall]) -> list[list[Finding]]:
        """One scored finding per policy per call: the call's best window (DEC-24)."""
        return [
            [self._finding(call, pid, best) for pid, best in sorted(scores.items())]
            for call, scores in zip(calls, self._model.call_scores(calls), strict=True)
        ]

    def _finding(self, call: NormalizedCall, pid: str, best: CallScore) -> Finding:
        policy = self._policies[pid]
        evidence = None
        if best.turn_idx is not None:
            text = call.record.turns[best.turn_idx].text
            evidence = EvidenceSpan(
                turn_idx=best.turn_idx, char_start=0, char_end=len(text), quote=text
            )
        return Finding(
            policy_id=pid,
            policy_version=policy.version,
            tier=Tier.CLASSIFIER,
            kind=FindingKind.VIOLATION,  # scored: decide() places it against the thresholds
            severity=policy.severity,
            confidence=min(1.0, max(0.0, best.score)),
            evidence=evidence,
            detector_version=self.detector_version,
            message=f"{policy.head} score {best.score:.3f}",
        )


def _check_fit(
    policies: dict[str, ClassifierPolicy], cuts: dict[str, Any], model: TrainedModel
) -> None:
    """Refuse an artifact trained for a different pack: thresholds depend on alpha, budget and
    the policy version they were computed for."""
    if set(policies) != set(cuts) or set(policies) != set(model.heads):
        raise ModelIntegrityError(
            f"model heads {sorted(model.heads)} do not match the pack's classifier policies "
            f"{sorted(policies)}: retrain with `argus train`"
        )
    for pid, policy in policies.items():
        cut = cuts[pid]
        trained = (cut["head"], cut["version"], cut["alpha"], cut["review_budget"],
                   cut.get("precision_floor"), cut.get("tau_low_rule", "conformal_recall"),
                   cut.get("clean_review_budget", 0.01))  # fmt: skip
        current = (policy.head, policy.version, policy.alpha, policy.review_budget,
                   policy.precision_floor, policy.tau_low_rule,
                   policy.clean_review_budget)  # fmt: skip
        if trained != current:
            raise ModelIntegrityError(
                f"{pid}: model was trained for {trained}, pack has {current}: retrain"
            )
