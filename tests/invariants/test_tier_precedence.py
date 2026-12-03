"""S4 — Precedence of invariants: ML/LLM output can never clear a Tier 0 violation.

This file proves S4 at the decision level (T02). The engine-level version, with an adversarial
mock classifier that returns 0.0 for everything, is added with the engine.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import Finding, Thresholds
from tests.strategies import findings, non_tier0_violations, thresholds, thresholds_maps

pytestmark = pytest.mark.invariant


@given(
    tier0=findings(tier=Tier.STRUCTURAL, kind=FindingKind.VIOLATION),
    others=st.lists(non_tier0_violations(), max_size=10),
    position=st.integers(min_value=0, max_value=10),
    bands=thresholds_maps(),
)
def test_tier0_violation_cannot_be_outvoted(
    tier0: Finding,
    others: list[Finding],
    position: int,
    bands: dict[str, Thresholds],
) -> None:
    """S4: with a Tier 0 violation present, no combination of other findings yields less."""
    combined = [*others[:position], tier0, *others[position:]]
    assert decide(combined, bands) is Verdict.VIOLATION


@given(
    tier0=findings(tier=Tier.STRUCTURAL, kind=FindingKind.VIOLATION),
    clearing=st.lists(non_tier0_violations(), max_size=10),
    band=thresholds(),
)
def test_adversarial_all_clear_models_cannot_clear_tier0(
    tier0: Finding, clearing: list[Finding], band: Thresholds
) -> None:
    """S4: every ML/LLM head reports 0.0 under every policy's band; still VIOLATION."""
    all_clear = [f.model_copy(update={"confidence": 0.0}) for f in clearing]
    # Tier 0 policies have no score band, so only the Tier 0 rule itself can force VIOLATION here
    # (a band on the Tier 0 policy would let its 1.0 confidence win through the score path).
    bands = {f.policy_id: band for f in all_clear if f.policy_id != tier0.policy_id}
    assert decide([*all_clear, tier0], bands) is Verdict.VIOLATION
