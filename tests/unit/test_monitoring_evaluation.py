"""Evaluation against ground truth: caught vs convicted, groups, Wilson intervals."""

import hashlib

import pytest

from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import CallVerdict, Finding, Thresholds
from argus.monitoring.evaluation import evaluate

pytestmark = pytest.mark.unit

CUTS = {"POL-01": Thresholds(tau_low=0.3, tau_high=0.9)}


def score(p: float) -> Finding:
    return Finding(policy_id="POL-01", policy_version="1", tier=Tier.CLASSIFIER,
                   kind=FindingKind.VIOLATION, severity=Severity.HIGH, confidence=p,
                   detector_version="m/1")  # fmt: skip


def call(cid: str, verdict: Verdict, *findings: Finding) -> CallVerdict:
    return CallVerdict(call_id=cid, verdict=verdict, findings=findings,
                       input_hash=hashlib.sha256(cid.encode()).hexdigest(),
                       engine_version="e")  # fmt: skip


def test_caught_counts_review_and_convicted_counts_only_violation() -> None:
    verdicts = [
        call("tp_convicted", Verdict.VIOLATION, score(0.95)),
        call("tp_review", Verdict.NEEDS_REVIEW, score(0.5)),
        call("fn", Verdict.PASS, score(0.1)),
        call("fp_review", Verdict.NEEDS_REVIEW, score(0.4)),
        call("tn", Verdict.PASS),
        call("unlabelled", Verdict.VIOLATION, score(0.99)),  # not in truth: ignored
    ]
    truth = {"tp_convicted": frozenset({"POL-01"}), "tp_review": frozenset({"POL-01"}),
             "fn": frozenset({"POL-01"}), "fp_review": frozenset(), "tn": frozenset()}  # fmt: skip
    groups = {cid: "in-distribution" for cid in truth} | {"tn": "held-out"}
    result = evaluate(verdicts, truth, groups, ["POL-01"], CUTS)

    assert set(result) == {"all", "in-distribution", "held-out"}
    assert result["all"]["calls"] == 5
    assert result["all"]["verdicts"] == {"PASS": 2, "NEEDS_REVIEW": 2, "VIOLATION": 1}
    row = result["all"]["policies"]["POL-01"]
    assert row["positives"] == 3
    caught, convicted = row["caught"], row["convicted"]
    assert (caught["tp"], caught["fp"], caught["fn"]) == (2, 1, 1)
    assert caught["precision"] == pytest.approx(2 / 3) and caught["recall"] == pytest.approx(2 / 3)
    assert caught["f1"] == pytest.approx(2 / 3)
    assert (convicted["tp"], convicted["fp"], convicted["fn"]) == (1, 0, 2)
    assert convicted["precision"] == 1.0 and convicted["precision_ci"] is not None
    assert result["held-out"]["policies"]["POL-01"]["caught"]["recall"] is None  # no positives


def test_a_tier0_violation_is_convicted_without_thresholds() -> None:
    finding = Finding(policy_id="INV-03", policy_version="1", tier=Tier.STRUCTURAL,
                      kind=FindingKind.VIOLATION, severity=Severity.CRITICAL, confidence=1.0,
                      detector_version="r/1")  # fmt: skip
    result = evaluate([call("c", Verdict.VIOLATION, finding)], {"c": frozenset({"INV-03"})},
                      {"c": "held-out"}, ["INV-03"], {})  # fmt: skip
    assert result["held-out"]["policies"]["INV-03"]["convicted"]["recall"] == 1.0
