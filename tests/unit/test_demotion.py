"""Precision-floor demotion (DEC-67): a review_only head can flag a call for review but can
never produce a VIOLATION, from Tier 2 or from the LLM judge placed on its thresholds.

Decision level, property-based. The engine-level check over real calls is in
tests/integration/test_demotion_engine.py.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import decide, finding_verdict, review_priority, uncertainty
from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import Finding, Thresholds
from tests.strategies import findings, non_tier0_violations, thresholds

pytestmark = pytest.mark.unit


@given(
    found=st.lists(non_tier0_violations(), max_size=8),
    band=thresholds(review_only=True),
    others=st.dictionaries(st.sampled_from(["POL-02", "POL-03"]), thresholds()),
)
def test_a_demoted_head_never_produces_a_violation(
    found: list[Finding], band: Thresholds, others: dict[str, Thresholds]
) -> None:
    """Every finding a demoted head (POL-01 here) or its judge could emit, any scores, any
    other policies' bands: no POL-01 finding forces VIOLATION, so the call's verdict can only be
    VIOLATION because of another policy."""
    demoted = [f.model_copy(update={"policy_id": "POL-01"}) for f in found]
    cuts = {**others, "POL-01": band}
    assert all(finding_verdict(f, cuts) <= Verdict.NEEDS_REVIEW for f in demoted)
    assert decide(demoted, cuts) <= Verdict.NEEDS_REVIEW


@given(finding=findings(), band=thresholds(review_only=False))
def test_demotion_caps_at_review_and_never_lowers_anything_else(
    finding: Finding, band: Thresholds
) -> None:
    """Demotion is exactly min(verdict, NEEDS_REVIEW) for everything but a Tier 0 violation,
    which stays final (S4). A demoted head's sure hit still reaches a human."""
    plain = finding_verdict(finding, {finding.policy_id: band})
    demoted = finding_verdict(
        finding, {finding.policy_id: band.model_copy(update={"review_only": True})}
    )
    if finding.tier is Tier.STRUCTURAL and finding.kind is FindingKind.VIOLATION:
        assert demoted is Verdict.VIOLATION
    else:
        assert demoted == min(plain, Verdict.NEEDS_REVIEW)


@pytest.mark.parametrize("tier", [Tier.CLASSIFIER, Tier.LLM_JUDGE])
def test_a_sure_score_from_a_demoted_head_goes_to_review(tier: Tier) -> None:
    finding = Finding(policy_id="POL-02", policy_version="1", tier=tier,
                      kind=FindingKind.VIOLATION, severity=Severity.HIGH, confidence=1.0,
                      detector_version="model:x")  # fmt: skip
    band = Thresholds(tau_low=0.2, tau_high=0.5, review_only=True)
    assert decide([finding], {"POL-02": band}) is Verdict.NEEDS_REVIEW
    assert decide([finding], {"POL-02": band.model_copy(update={"review_only": False})}) is (
        Verdict.VIOLATION
    )


def test_a_demoted_sure_hit_tops_the_review_queue() -> None:
    """A score the model would convict on ranks as fully uncertain, not as a sure PASS-like 0."""
    sure = Finding(policy_id="POL-01", policy_version="1", tier=Tier.CLASSIFIER,
                   kind=FindingKind.VIOLATION, severity=Severity.CRITICAL, confidence=1.0,
                   detector_version="model:x")  # fmt: skip
    cuts = {"POL-01": Thresholds(tau_low=0.1, tau_high=0.9, review_only=True)}
    assert uncertainty(sure) == 0.0 and uncertainty(sure, cuts) == 1.0
    assert review_priority([sure], cuts) == Severity.CRITICAL.weight
    undemoted = {"POL-01": cuts["POL-01"].model_copy(update={"review_only": False})}
    assert review_priority([sure], undemoted) == 0.0
