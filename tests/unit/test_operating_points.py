"""DEC-70: per-severity operating points (recall floor vs clean review budget), the review-source
breakdown, the recall/review curve and the training-only abuse hard negatives."""

import dataclasses
import math
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from argus.bench_scenarios import (
    missed_by_policy,
    review_source,
    review_sources,
    violating_by_verdict,
)
from argus.cli import _generator_config
from argus.detectors.classifier.thresholds import budget_tau_low
from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import CallVerdict, Finding, Thresholds
from argus.errors import TrainingError
from argus.policies.loader import load_pack
from argus.policies.schema import ClassifierPolicy
from argus.simulate.generator import GeneratedCall, generate
from argus.simulate.io import write_dataset
from argus.sinks.svg import recall_review_curve

pytestmark = pytest.mark.unit

PACK = Path("policies/lending_v1.yaml")
SCORES = st.lists(st.floats(0.0, 1.0, allow_nan=False), min_size=1, max_size=200)
BUDGETS = st.floats(0.0, 1.0, allow_nan=False)


@given(SCORES, BUDGETS)
def test_budget_threshold_never_flags_more_than_the_budget(
    scores: list[float], budget: float
) -> None:
    tau, rate = budget_tau_low(scores, budget)
    assert 0.0 <= tau <= 1.0
    assert rate == sum(1 for s in scores if s >= tau) / len(scores)
    assert rate <= budget or tau == 1.0  # only a pile of perfect scores can break the budget


@given(SCORES, BUDGETS, BUDGETS)
def test_a_bigger_budget_never_raises_the_threshold(
    scores: list[float], a: float, b: float
) -> None:
    small, big = sorted((a, b))
    assert budget_tau_low(scores, big)[0] <= budget_tau_low(scores, small)[0]


def test_budget_threshold_edge_cases() -> None:
    assert budget_tau_low([0.2, 0.4, 0.4, 0.9], 0.25) == (math.nextafter(0.4, 1.0), 0.25)
    assert budget_tau_low([0.3] * 10, 0.5) == (math.nextafter(0.3, 1.0), 0.0)  # ties go below
    assert budget_tau_low([1.0, 1.0], 0.0) == (1.0, 1.0)  # unattainable: says so
    assert budget_tau_low([0.1, 0.2], 1.0) == (0.0, 1.0)
    with pytest.raises(TrainingError):
        budget_tau_low([], 0.01)


def test_a_critical_semantic_policy_must_keep_the_recall_floor() -> None:
    pol01 = load_pack(PACK)["POL-01"]
    assert isinstance(pol01, ClassifierPolicy) and pol01.severity is Severity.CRITICAL
    data = pol01.model_dump() | {"tau_low_rule": "clean_review_budget"}
    with pytest.raises(ValidationError, match="CRITICAL"):
        ClassifierPolicy.model_validate(data)


def test_the_pack_uses_the_recall_floor_exactly_where_a_miss_is_a_breach() -> None:
    heads = [p for p in load_pack(PACK).values() if isinstance(p, ClassifierPolicy)]
    rules = {p.id: (p.severity, p.tau_low_rule) for p in heads}
    for pid, (severity, rule) in rules.items():
        expected = "conformal_recall" if severity is Severity.CRITICAL else "clean_review_budget"
        assert rule == expected, pid


def _finding(
    pid: str, tier: Tier, kind: FindingKind, confidence: float, message: str = ""
) -> Finding:
    return Finding(policy_id=pid, policy_version="1.0.0", tier=tier, kind=kind,
                   severity=Severity.HIGH, confidence=confidence, detector_version="t",
                   message=message)  # fmt: skip


def _verdict(verdict: Verdict, *findings: Finding) -> CallVerdict:
    return CallVerdict(call_id="c", verdict=verdict, findings=findings,
                       input_hash="0" * 64, engine_version="t")  # fmt: skip


def test_review_sources_count_each_reason_once_per_call_and_the_sole_reasons() -> None:
    cuts = {"POL-02": Thresholds(tau_low=0.3, tau_high=0.9)}
    head = _finding("POL-02", Tier.CLASSIFIER, FindingKind.VIOLATION, 0.5)
    below = _finding("POL-02", Tier.CLASSIFIER, FindingKind.VIOLATION, 0.1)  # PASS: not a reason
    tz = _finding("INV-01", Tier.STRUCTURAL, FindingKind.REVIEW, 1.0, "tz_unknown (x): outside")
    trigger = _finding("POL-04", Tier.LEXICAL, FindingKind.REVIEW, 1.0)
    verdicts = [
        _verdict(Verdict.NEEDS_REVIEW, head, head, tz),
        _verdict(Verdict.NEEDS_REVIEW, trigger, below),
        _verdict(Verdict.PASS, below),
        _verdict(
            Verdict.VIOLATION, _finding("INV-03", Tier.STRUCTURAL, FindingKind.VIOLATION, 1.0)
        ),
    ]
    sources = review_sources(verdicts, cuts)
    assert sources == {
        "head POL-02": {"calls": 1, "share_of_calls": 0.25, "only": 0},
        "review trigger POL-04": {"calls": 1, "share_of_calls": 0.25, "only": 1},
        "unknown timezone": {"calls": 1, "share_of_calls": 0.25, "only": 0},
    }
    assert (
        review_source(_finding("X-01", Tier.CLASSIFIER, FindingKind.ERROR, 0.0)) == "detector error"
    )


def test_abuse_negatives_add_only_tagged_benign_text_and_leave_labels_unchanged() -> None:
    pack = load_pack(PACK)
    base = _generator_config(pack, n=60, seed=1234, families=("A", "B", "C"))
    plain = generate(base)
    extra = generate(dataclasses.replace(base, abuse_negative_rate=1.0))

    def facts(calls: list[GeneratedCall]) -> list[list[tuple[str, int | None, str | None]]]:
        return [[(lb.policy_id, lb.turn_idx, lb.quote) for lb in c.labels.labels] for c in calls]

    assert facts(plain) == facts(extra)  # same violations; mutations after the insert may move
    added = [c for c in extra if any(n.policy_id == "POL-02" for n in c.labels.negatives)]
    assert len(added) == len(extra)
    assert not any(n.policy_id == "POL-02" for c in plain for n in c.labels.negatives)


def test_recall_review_curve_svg_is_self_contained_and_escapes_labels() -> None:
    point = {"budget": 0.01, "tau_low": 0.5, "clean_flag_rate": 0.01, "recall": 0.8,
             "recall_ci": (0.7, 0.9)}  # fmt: skip
    curves = {"<P&1>": {"rule": "clean_review_budget", "points": [point, point | {"recall": 0.9}],
                        "operating_point": point}}  # fmt: skip
    svg = recall_review_curve(curves)
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert "<P&1>" not in svg and "&lt;P&amp;1&gt;" in svg
    assert "<script" not in svg


def test_violating_calls_are_counted_by_verdict(tmp_path: Path) -> None:
    calls = generate(_generator_config(load_pack(PACK), n=40, seed=1234, families=("A",)))
    _, labels_path = write_dataset(calls, tmp_path)
    bad = [c.record.call_id for c in calls if c.labels.violated]
    good = [c.record.call_id for c in calls if not c.labels.violated]
    assert bad and good
    verdicts = [
        _verdict(Verdict.PASS).model_copy(update={"call_id": bad[0]}),
        *(_verdict(Verdict.VIOLATION).model_copy(update={"call_id": cid}) for cid in bad[1:]),
        *(_verdict(Verdict.PASS).model_copy(update={"call_id": cid}) for cid in good),
    ]
    assert violating_by_verdict(labels_path, verdicts) == {
        "PASS": 1, "NEEDS_REVIEW": 0, "VIOLATION": len(bad) - 1}  # fmt: skip


def test_missed_violating_calls_are_broken_down_by_policy(tmp_path: Path) -> None:
    calls = generate(_generator_config(load_pack(PACK), n=60, seed=1234, families=("A",)))
    _, labels_path = write_dataset(calls, tmp_path)
    bad = [c for c in calls if c.labels.violated]
    passed, caught = bad[:3], bad[3:]
    verdicts = [
        *(_verdict(Verdict.PASS).model_copy(update={"call_id": c.record.call_id}) for c in passed),
        *(_verdict(Verdict.VIOLATION).model_copy(update={"call_id": c.record.call_id})
          for c in caught),
    ]  # fmt: skip
    expected: dict[str, int] = {}
    for call in passed:
        for pid in {lb.policy_id for lb in call.labels.labels}:
            expected[pid] = expected.get(pid, 0) + 1
    assert missed_by_policy(labels_path, verdicts) == dict(sorted(expected.items()))
    assert missed_by_policy(labels_path, verdicts[3:]) == {}
