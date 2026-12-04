"""Example tests for decide() and review_priority(): one test per branch of finding_verdict.

Branch map of argus.domain.decision (for the coverage claim in the T02 report):
  B1 kind == signal                 -> test_signal_never_moves_the_verdict
  B2 kind == error                  -> test_error_finding_needs_review
  B2b kind == review                -> test_review_finding_is_exactly_needs_review
  B3 tier 0 violation               -> test_tier0_violation_is_final
  B4 no thresholds for the policy   -> test_unknown_policy_threshold_fails_closed_to_review
  B5 score >= tau_high              -> test_score_bands (0.8, 0.95, 1.0)
  B6 tau_low <= score < tau_high    -> test_score_bands (0.3, 0.5, 0.79)
  B7 score < tau_low                -> test_score_bands (0.0, 0.29)
  decide() with no findings         -> test_no_findings_is_pass
"""

from typing import Any

import pytest

from argus.domain.decision import decide, finding_verdict, review_priority, uncertainty
from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import Finding, Thresholds

pytestmark = pytest.mark.unit

BANDS = {"POL-01": Thresholds(tau_low=0.3, tau_high=0.8)}


def make(**overrides: Any) -> Finding:
    base: dict[str, Any] = {
        "policy_id": "POL-01",
        "policy_version": "1",
        "tier": Tier.CLASSIFIER,
        "kind": FindingKind.VIOLATION,
        "severity": Severity.HIGH,
        "confidence": 0.5,
        "detector_version": "model:abc",
    }
    base.update(overrides)
    return Finding.model_validate(base)


def test_no_findings_is_pass() -> None:
    assert decide([], BANDS) is Verdict.PASS


def test_signal_never_moves_the_verdict() -> None:
    signal = make(kind=FindingKind.SIGNAL, confidence=1.0, tier=Tier.LEXICAL)
    assert finding_verdict(signal, BANDS) is Verdict.PASS
    assert decide([signal], BANDS) is Verdict.PASS


@pytest.mark.parametrize("tier", list(Tier))
def test_error_finding_needs_review(tier: Tier) -> None:
    error = make(kind=FindingKind.ERROR, tier=tier, confidence=0.0)
    assert decide([error], BANDS) is Verdict.NEEDS_REVIEW


@pytest.mark.parametrize("tier", list(Tier))
@pytest.mark.parametrize("confidence", [0.0, 0.5, 1.0])
def test_review_finding_is_exactly_needs_review(tier: Tier, confidence: float) -> None:
    """DEC-26/27: a review finding forces NEEDS_REVIEW, never VIOLATION, whatever its tier, its
    confidence or the policy's band (here a 1.0 score would cross tau_high if it were scored)."""
    review = make(kind=FindingKind.REVIEW, tier=tier, confidence=confidence)
    assert finding_verdict(review, BANDS) is Verdict.NEEDS_REVIEW
    assert decide([review, review], BANDS) is Verdict.NEEDS_REVIEW


def test_review_finding_does_not_downgrade_a_violation() -> None:
    tier0 = make(tier=Tier.STRUCTURAL, confidence=1.0, policy_id="INV-05")
    review = make(kind=FindingKind.REVIEW, tier=Tier.STRUCTURAL, policy_id="INV-05")
    assert decide([review, tier0], {}) is Verdict.VIOLATION
    assert decide([tier0, review], {}) is Verdict.VIOLATION


def test_tier0_violation_is_final() -> None:
    tier0 = make(tier=Tier.STRUCTURAL, confidence=1.0, policy_id="INV-05")
    assert decide([tier0], {}) is Verdict.VIOLATION
    clear = make(confidence=0.0)  # an ML head that says "definitely fine"
    assert decide([clear, tier0, clear], BANDS) is Verdict.VIOLATION


def test_unknown_policy_threshold_fails_closed_to_review() -> None:
    assert decide([make(policy_id="POL-99", confidence=0.01)], BANDS) is Verdict.NEEDS_REVIEW


@pytest.mark.parametrize(
    "score,expected",
    [
        (0.0, Verdict.PASS),
        (0.29, Verdict.PASS),
        (0.3, Verdict.NEEDS_REVIEW),  # tau_low is inclusive
        (0.5, Verdict.NEEDS_REVIEW),
        (0.79, Verdict.NEEDS_REVIEW),
        (0.8, Verdict.VIOLATION),  # tau_high is inclusive
        (0.95, Verdict.VIOLATION),
        (1.0, Verdict.VIOLATION),
    ],
)
@pytest.mark.parametrize("tier", [Tier.LEXICAL, Tier.CLASSIFIER, Tier.LLM_JUDGE])
def test_score_bands(score: float, expected: Verdict, tier: Tier) -> None:
    assert decide([make(confidence=score, tier=tier)], BANDS) is expected


def test_degenerate_band_has_no_review_zone() -> None:
    bands = {"POL-01": Thresholds(tau_low=0.5, tau_high=0.5)}
    assert decide([make(confidence=0.49)], bands) is Verdict.PASS
    assert decide([make(confidence=0.5)], bands) is Verdict.VIOLATION


def test_verdict_is_the_worst_finding() -> None:
    findings = [make(confidence=0.1), make(confidence=0.5), make(confidence=0.1)]
    assert decide(findings, BANDS) is Verdict.NEEDS_REVIEW


def test_decide_accepts_a_one_shot_iterator() -> None:
    assert decide(iter([make(confidence=0.9)]), BANDS) is Verdict.VIOLATION


# ---------------------------------------------------------------- review priority


@pytest.mark.parametrize(
    "confidence,expected", [(0.5, 1.0), (0.0, 0.0), (1.0, 0.0), (0.25, 0.5), (0.75, 0.5)]
)
def test_uncertainty_peaks_at_one_half(confidence: float, expected: float) -> None:
    assert uncertainty(make(confidence=confidence)) == pytest.approx(expected)


@pytest.mark.parametrize("kind", [FindingKind.ERROR, FindingKind.REVIEW])
def test_error_and_review_are_maximally_uncertain(kind: FindingKind) -> None:
    assert uncertainty(make(kind=kind, confidence=0.0)) == 1.0


def test_review_priority_empty_and_signals_only_is_zero() -> None:
    assert review_priority([]) == 0.0
    assert review_priority([make(kind=FindingKind.SIGNAL, confidence=0.5)]) == 0.0


def test_review_priority_is_max_of_weight_times_uncertainty() -> None:
    critical_sure = make(severity=Severity.CRITICAL, confidence=0.95)
    high_unsure = make(severity=Severity.HIGH, confidence=0.5)
    # uncertainty(0.95) = 0.1, uncertainty(0.5) = 1.0
    expected = max(Severity.CRITICAL.weight * 0.1, Severity.HIGH.weight * 1.0)
    assert review_priority([critical_sure, high_unsure]) == pytest.approx(expected)


def test_review_priority_ranks_critical_doubt_above_medium_doubt() -> None:
    critical = make(severity=Severity.CRITICAL, confidence=0.5)
    medium = make(severity=Severity.MEDIUM, confidence=0.5)
    assert review_priority([critical]) > review_priority([medium])


def test_tier0_violation_adds_no_review_priority() -> None:
    tier0 = make(tier=Tier.STRUCTURAL, confidence=1.0, severity=Severity.CRITICAL)
    assert review_priority([tier0]) == 0.0
