"""Feature and regularization selection for the Tier 2 heads, on family C only (DEC-71).

The held-out family D must not influence any choice, or its numbers stop measuring
generalization. So the sweep never sees D (the CLI refuses a plan that contains it):

1. fit the heads on the training families (A, B, E, F);
2. set the thresholds (DEC-70 rules) on fresh calls of the *training* families;
3. score each candidate on fresh family-C calls: phrasing the heads and the thresholds have
   never seen, which is the same kind of shift D is.

Objective, lower is better: the share of clean C calls any head flags (the review cost) plus
(1 - mean caught recall over the heads). A candidate is feasible only if every recall-floor
head (CRITICAL) keeps caught recall >= 1 - 2 * alpha on C, the S10 floor.

Search: coordinate descent over a fixed grid, one setting at a time in a fixed order, keeping
the best value of each before moving on. Deterministic, and every trial is reported.
"""

import dataclasses
from collections.abc import Callable, Sequence
from typing import Any

from argus.detectors.classifier.features import FeatureParams
from argus.detectors.classifier.train import HeadSpec, LabelledCall, fit, thresholds
from argus.policies.lexicons import Lexicon


@dataclasses.dataclass(frozen=True, slots=True)
class Candidate:
    params: FeatureParams
    logistic_c: float = 1.0


Apply = Callable[[Candidate, Any], Candidate]


def _params(**changes: Any) -> Apply:
    def apply(candidate: Candidate, value: Any) -> Candidate:
        update = dict(zip(changes, value if isinstance(value, tuple) else (value,), strict=True))
        return dataclasses.replace(
            candidate, params=dataclasses.replace(candidate.params, **update)
        )

    return apply


def _logistic_c(candidate: Candidate, value: Any) -> Candidate:
    return dataclasses.replace(candidate, logistic_c=float(value))


# (name, values, how to apply a value). Ties keep the earlier value, so each stage lists the
# pre-DEC-71 setting first.
STAGES: tuple[tuple[str, tuple[Any, ...], Apply], ...] = (
    ("lexicon_weight", (0.0, 1.0, 3.0, 10.0), _params(lexicon_weight=0)),
    ("logistic_c", (1.0, 0.1, 0.3, 3.0), _logistic_c),
    ("min_df, max_df", ((2, 1.0), (5, 1.0), (2, 0.3)), _params(min_df=0, max_df=0)),
    ("max_features (word, char)", ((20_000, 40_000), (5_000, 10_000)),
     _params(word_max_features=0, char_max_features=0)),
    ("weights (word, char)", ((1.0, 1.0), (1.0, 0.5), (0.5, 1.0)),
     _params(word_weight=0, char_weight=0)),
)  # fmt: skip


def evaluate_candidate(
    candidate: Candidate,
    train: Sequence[LabelledCall],
    threshold_fit: Sequence[LabelledCall],
    selection: Sequence[LabelledCall],
    specs: Sequence[HeadSpec],
    lexicons: Sequence[Lexicon],
    seed: int,
) -> dict[str, Any]:
    model = fit(train, threshold_fit, specs, seed, candidate.params, lexicons, candidate.logistic_c)
    cuts = thresholds(model, threshold_fit, specs)
    scores = model.call_scores([c.call for c in selection])
    clean = [i for i, c in enumerate(selection) if c.is_clean]
    heads: dict[str, Any] = {}
    flagged_any = set()
    feasible = True
    for spec in specs:
        pid, tau = spec.policy_id, float(cuts[spec.policy_id]["tau_low"])
        flags = {i for i in range(len(selection)) if scores[i][pid].score >= tau}
        flagged_any |= flags & set(clean)
        positives = [i for i, c in enumerate(selection) if c.is_positive(pid)]
        recall = sum(1 for i in positives if i in flags) / len(positives) if positives else 0.0
        floor = 1.0 - 2.0 * spec.alpha if spec.tau_low_rule == "conformal_recall" else None
        feasible &= floor is None or recall >= floor
        heads[pid] = {
            "tau_low": tau,
            "recall": recall,
            "positives": len(positives),
            "clean_flag_rate": len(flags & set(clean)) / len(clean),
            "floor": floor,
        }
    union = len(flagged_any) / len(clean)
    mean_recall = sum(h["recall"] for h in heads.values()) / len(heads)
    return {"logistic_c": candidate.logistic_c, "params": dataclasses.asdict(candidate.params),
            "clean_flag_rate_any_head": union, "mean_recall": mean_recall,
            "objective": union + (1.0 - mean_recall), "feasible": feasible,
            "heads": heads}  # fmt: skip


def coordinate_descent(
    evaluate: Callable[[Candidate], dict[str, Any]], start: Candidate
) -> tuple[Candidate, list[dict[str, Any]]]:
    """Best candidate and every trial. Infeasible trials lose to any feasible one."""
    seen: dict[Candidate, dict[str, Any]] = {}

    def rank(c: Candidate) -> tuple[bool, float]:
        if c not in seen:
            seen[c] = evaluate(c)
        return (not seen[c]["feasible"], float(seen[c]["objective"]))

    best = start
    trials: list[dict[str, Any]] = []
    for name, values, apply in STAGES:
        options = [apply(best, value) for value in values]
        for option in options:
            rank(option)
        best = min(options, key=rank)  # ties keep the earlier (default-first) value
        trials += [
            {"stage": name, "value": repr(v), **seen[o]}
            for v, o in zip(values, options, strict=True)
        ]
    return best, trials
