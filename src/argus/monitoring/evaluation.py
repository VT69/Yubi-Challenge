"""Detection quality against ground truth: per policy, per group of calls.

Pure and label-source agnostic: it takes plain truth sets, never generator objects, so
production code does not depend on `simulate/`.

Two operating points per policy (consistent with the Tier 2 training report, DEC-23):
- caught:    a finding for the policy forces at least NEEDS_REVIEW (a human will see it);
- convicted: a finding for the policy forces VIOLATION on its own (no human needed).
- would_convict: as convicted, but ignoring precision-floor demotion (DEC-67): what a demoted
  head would convict. It is the evidence the demotion is judged on.
A call is a positive for a policy when the ground truth says the call violates it.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from argus.domain.decision import finding_verdict
from argus.domain.enums import Verdict
from argus.domain.models import CallVerdict, Thresholds
from argus.domain.stats import ratio, wilson


@dataclass(frozen=True, slots=True)
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def summary(self) -> dict[str, Any]:
        precision = ratio(self.tp, self.tp + self.fp)
        recall = ratio(self.tp, self.tp + self.fn)
        f1: float | None = None
        if precision is not None and recall is not None:
            total = precision + recall
            f1 = 2 * precision * recall / total if total else 0.0
        return {
            "tp": self.tp, "fp": self.fp, "fn": self.fn,
            "precision": precision, "precision_ci": wilson(self.tp, self.tp + self.fp),
            "recall": recall, "recall_ci": wilson(self.tp, self.tp + self.fn),
            "f1": f1,
        }  # fmt: skip


OPERATING_POINTS = ("caught", "convicted", "would_convict")


def flagged(verdict: CallVerdict, thresholds: Mapping[str, Thresholds], floor: Verdict) -> set[str]:
    """Policies with a finding that by itself forces at least `floor` on this call."""
    return {f.policy_id for f in verdict.findings if finding_verdict(f, thresholds) >= floor}


def evaluate(
    verdicts: Iterable[CallVerdict],
    truth: Mapping[str, frozenset[str]],
    groups: Mapping[str, str],
    policies: Sequence[str],
    thresholds: Mapping[str, Thresholds],
) -> dict[str, Any]:
    """{group: {"calls", "verdicts", "policies": {pid: {"positives", "caught", "convicted"}}}}.

    Only calls present in `truth` are scored; each call belongs to one group (plus "all").
    """
    uncapped = {pid: t.model_copy(update={"review_only": False}) for pid, t in thresholds.items()}
    tallies: dict[str, dict[str, dict[str, list[int]]]] = {}
    verdict_counts: dict[str, dict[str, int]] = {}
    for verdict in verdicts:
        if verdict.call_id not in truth:
            continue
        positives = truth[verdict.call_id]
        caught = flagged(verdict, thresholds, Verdict.NEEDS_REVIEW)
        convicted = flagged(verdict, thresholds, Verdict.VIOLATION)
        would = flagged(verdict, uncapped, Verdict.VIOLATION)
        for group in ("all", groups[verdict.call_id]):
            counts = verdict_counts.setdefault(group, {v.value: 0 for v in Verdict})
            counts[verdict.verdict.value] += 1
            per_policy = tallies.setdefault(group, {})
            for pid in policies:
                row = per_policy.setdefault(pid, {name: [0, 0, 0] for name in OPERATING_POINTS})
                for name, hits in zip(OPERATING_POINTS, (caught, convicted, would), strict=True):
                    _tally(row[name], pid in positives, pid in hits)
    result: dict[str, Any] = {}
    for group in sorted(tallies):
        result[group] = {
            "calls": sum(verdict_counts[group].values()),
            "verdicts": verdict_counts[group],
            "policies": {
                pid: {
                    "positives": row["caught"][0] + row["caught"][2],
                    "caught": Counts(*row["caught"]).summary(),
                    "convicted": Counts(*row["convicted"]).summary(),
                    "would_convict": Counts(*row["would_convict"]).summary(),
                }
                for pid, row in sorted(tallies[group].items())
            },
        }
    return result


def _tally(row: list[int], positive: bool, hit: bool) -> None:
    if positive and hit:
        row[0] += 1
    elif hit:
        row[1] += 1
    elif positive:
        row[2] += 1
