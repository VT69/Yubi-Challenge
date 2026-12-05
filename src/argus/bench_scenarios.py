"""Operating scenarios for `argus bench` (DEC-68): what the system does at realistic prevalence.

The main bench dataset is violation-dense (about half its calls carry a violation), which is
right for measuring recall but says little about review volume in production. These scenarios
re-run the real engine on fresh held-out family-D calls:

- realistic: every injection rate scaled so about 4% of calls carry any violation;
- realistic-familiar: the same on fresh seeds of families A-C, to show the generalization gap;
- clean: no injected violations, and any call that still carries a label (the schedule can
  over-contact a borrower by chance) is dropped, so every VIOLATION or NEEDS_REVIEW is a cost;
- demotion: the 3,000-call family-D set the precision-floor demotion was decided on (DEC-67),
  re-measured so the pack's review_only flags can be checked against the evidence.

Escalation is counted with the engine's own routing rule (`needs_judge`), on the run without a
judge: the share of calls the LLM judge would see, and requests per call.
"""

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from argus.domain.decision import finding_verdict
from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import CallVerdict, Finding, Thresholds
from argus.domain.stats import wilson
from argus.engine.cascade import needs_judge
from argus.policies.loader import load_pack
from argus.policies.schema import ClassifierPolicy
from argus.runner import score_run
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.io import read_labels, write_dataset

# (name, calls.jsonl) -> audit summary, from benchmark.run_bench (fixed work dir and workers).
Audit = Callable[[str, Path], dict[str, Any]]


@dataclasses.dataclass(frozen=True, slots=True)
class Scenario:
    name: str
    n: int
    seed_offset: int  # from the bench seed: 3700 + offset stays in the DEC-22 evaluation range
    rate_scale: float  # multiplies every injection rate of the generator
    clean_only: bool = False
    families: tuple[str, ...] = ("D",)


def scenarios(realistic_calls: int, clean_calls: int, demotion_calls: int) -> list[Scenario]:
    # 0.065 x the default rates gives about 4% of family-D calls with any violation (measured:
    # 0.06 -> 3.8% on 3,000 calls); the realised prevalence is measured and reported, not assumed.
    return [
        Scenario("realistic", realistic_calls, 30, 0.065),
        # Same prevalence on unseen seeds of the familiar families: the generalization gap is
        # the difference between this row and `realistic` (DEC-71).
        Scenario("realistic-familiar", realistic_calls, 35, 0.065, families=("A", "B", "C")),
        Scenario("clean", clean_calls, 40, 0.0, clean_only=True),
        Scenario("demotion", demotion_calls, 100, 1.0),
    ]


def run_scenario(
    scenario: Scenario, base: GeneratorConfig, work: Path, audit: Audit, pack_path: Path
) -> dict[str, Any]:
    rates = {pid: rate * scenario.rate_scale for pid, rate in base.rates.items()}
    config = dataclasses.replace(base, n=scenario.n, seed=base.seed + scenario.seed_offset,
                                 families=scenario.families, rates=rates)  # fmt: skip
    calls = generate(config)
    if scenario.clean_only:
        calls = [c for c in calls if not c.labels.violated]
    calls_path, labels_path = write_dataset(calls, work / f"{scenario.name}-data")
    summary = audit(scenario.name, calls_path)
    evaluation, verdicts, thresholds, _ = score_run(work / scenario.name, summary,
                                                    labels_path, pack_path)  # fmt: skip
    return {
        "seed": config.seed,
        "families": list(scenario.families),
        "rate_scale": scenario.rate_scale,
        "clean_only": scenario.clean_only,
        "generated": scenario.n,
        **prevalence(labels_path),
        **operations(summary, verdicts, thresholds, pack_path),
        "violating_calls_by_verdict": violating_by_verdict(labels_path, verdicts),
        "missed_by_policy": missed_by_policy(labels_path, verdicts),
        "policies": evaluation.get("all", {}).get("policies", {}),
    }


def prevalence(labels_path: Path) -> dict[str, Any]:
    """Share of calls whose ground truth has any violation (all calls and per family)."""
    labels = read_labels(labels_path)
    violating = sum(1 for label in labels if label.violated)
    families: dict[str, list[int]] = {}
    for label in labels:
        row = families.setdefault(label.family, [0, 0])
        row[0] += bool(label.violated)
        row[1] += 1
    return {
        "calls": len(labels),
        "violating_calls": violating,
        "prevalence": violating / len(labels) if labels else None,
        "prevalence_by_family": {f: v / n for f, (v, n) in sorted(families.items())},
    }


def violating_by_verdict(labels_path: Path, verdicts: Sequence[CallVerdict]) -> dict[str, int]:
    """Verdicts of the calls whose ground truth has any violation: PASS here is a missed call."""
    violating = {label.call_id for label in read_labels(labels_path) if label.violated}
    counts = {v.value: 0 for v in Verdict}
    for verdict in verdicts:
        if verdict.call_id in violating:
            counts[verdict.verdict.value] += 1
    return counts


def missed_by_policy(labels_path: Path, verdicts: Sequence[CallVerdict]) -> dict[str, int]:
    """For violating calls that got PASS: how many carry each policy's label (a call with two
    violated policies counts under both)."""
    passed = {v.call_id for v in verdicts if v.verdict is Verdict.PASS}
    counts: dict[str, int] = {}
    for label in read_labels(labels_path):
        if label.call_id in passed and label.violated:
            for pid in sorted({lb.policy_id for lb in label.labels}):
                counts[pid] = counts.get(pid, 0) + 1
    return dict(sorted(counts.items()))


def operations(
    summary: Mapping[str, Any],
    verdicts: Sequence[CallVerdict],
    thresholds: Mapping[str, Thresholds],
    pack_path: Path,
) -> dict[str, Any]:
    """Verdict mix, NEEDS_REVIEW rate and LLM escalation (routing rule, no judge run)."""
    pack = load_pack(pack_path)
    calls = len(verdicts)
    review = sum(1 for v in verdicts if v.verdict is Verdict.NEEDS_REVIEW)
    violation = sum(1 for v in verdicts if v.verdict is Verdict.VIOLATION)
    requests = [
        sum(1 for f in v.findings if needs_judge(f, pack[f.policy_id], thresholds.get(f.policy_id)))
        for v in verdicts
    ]
    escalated = sum(1 for r in requests if r)
    return {
        "calls": calls,
        "verdicts": summary["verdicts"],
        "needs_review_rate": review / calls if calls else None,
        "needs_review_ci": wilson(review, calls),
        "violation_rate": violation / calls if calls else None,
        "violation_ci": wilson(violation, calls),
        "escalated_calls": escalated,
        "escalation_rate": escalated / calls if calls else None,
        "escalation_ci": wilson(escalated, calls),
        "judge_requests_per_call": sum(requests) / calls if calls else None,
        "review_sources": review_sources(verdicts, thresholds),
    }


def review_source(finding: Finding) -> str:
    """Why one finding asks for a human: a Tier 2/3 head, an unknown timezone (DEC-28), an
    allowlisted review trigger or text-derived invariant evidence (DEC-26/27), or an error."""
    if finding.kind is FindingKind.ERROR:
        return "detector error"
    if finding.message.startswith("tz_unknown"):
        return "unknown timezone"
    if finding.kind is FindingKind.REVIEW:
        return f"review trigger {finding.policy_id}"
    if finding.tier >= Tier.CLASSIFIER:
        return f"head {finding.policy_id}"
    return f"other {finding.policy_id}"


def review_sources(
    verdicts: Sequence[CallVerdict], thresholds: Mapping[str, Thresholds]
) -> dict[str, Any]:
    """NEEDS_REVIEW calls by source. A call counts once per source it has, so the shares can
    sum past 100%; `only` counts the calls where that source is the sole reason (removing it
    would clear them)."""
    review = [v for v in verdicts if v.verdict is Verdict.NEEDS_REVIEW]
    counts: dict[str, list[int]] = {}
    for verdict in review:
        sources = {review_source(f) for f in verdict.findings
                   if finding_verdict(f, thresholds) is Verdict.NEEDS_REVIEW}  # fmt: skip
        for source in sources:
            row = counts.setdefault(source, [0, 0])
            row[0] += 1
            row[1] += len(sources) == 1
    calls = len(verdicts)
    return {
        source: {"calls": n, "share_of_calls": n / calls, "only": only}
        for source, (n, only) in sorted(counts.items(), key=lambda kv: (-kv[1][0], kv[0]))
    }


def demotion_check(policies: Mapping[str, Any], pack_path: Path) -> dict[str, Any]:
    """Per Tier 2 head: would-convict precision and its Wilson lower bound vs the pack's floor,
    and whether the pack's review_only flag agrees with this evidence."""
    pack = load_pack(pack_path)
    result: dict[str, Any] = {}
    for policy in sorted(pack.values(), key=lambda p: p.id):
        if not isinstance(policy, ClassifierPolicy):
            continue
        row = policies.get(policy.id)
        if row is None:
            continue
        would = row["would_convict"]
        low = would["precision_ci"][0] if would["precision_ci"] else None
        demote = low is None or low < policy.precision_floor
        result[policy.id] = {
            "tp": would["tp"], "fp": would["fp"], "precision": would["precision"],
            "precision_low": low, "floor": policy.precision_floor,
            "review_only": policy.review_only, "evidence_says_demote": demote,
            "consistent": demote == policy.review_only,
        }  # fmt: skip
    return result
