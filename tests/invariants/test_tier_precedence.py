"""S4 — Precedence of invariants: ML/LLM output can never clear a Tier 0 violation.

Proven at two levels:
- decision level (T02): a Tier 0 violation cannot be outvoted by any other findings;
- engine level (T15): with an adversarial classifier that reports 0.0 for every head and a
  Tier 1 that finds nothing, a real call with an injected Tier 0 violation is still VIOLATION.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.detectors.tier1 import Tier1Result
from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import Finding, Thresholds
from argus.engine import stages
from argus.engine.build import Engine
from tests.engine_harness import (
    INJECTED_POLICY,
    TIER0_INJECTIONS,
    inject_tier0,
    judge,
    sample_records,
)
from tests.strategies import findings, heavy, non_tier0_violations, thresholds, thresholds_maps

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


# ---------------------------------------------------------------- engine level

RECORDS = sample_records()


@heavy()
@given(index=st.integers(0, 199), kind=st.sampled_from(TIER0_INJECTIONS))
def test_s4_an_all_clear_classifier_cannot_clear_a_tier0_violation_in_the_engine(
    engine: Engine, index: int, kind: str
) -> None:
    loaded = stages._detectors()
    real_batch = loaded.classifier.detect_batch

    def all_clear(calls: list[object]) -> list[list[Finding]]:
        return [[f.model_copy(update={"confidence": 0.0}) for f in per_call]
                for per_call in real_batch(calls)]  # type: ignore[arg-type]  # fmt: skip

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(loaded.classifier, "detect_batch", all_clear)
        mp.setattr(loaded.tier1, "scan", lambda call: Tier1Result((), (), ()))
        verdict = judge(engine, inject_tier0(RECORDS[index], kind))
    scores = [f for f in verdict.findings if f.tier is Tier.CLASSIFIER]
    assert scores and all(f.confidence == 0.0 for f in scores)  # the adversary really ran
    assert verdict.verdict is Verdict.VIOLATION
    assert any(f.policy_id == INJECTED_POLICY[kind] and f.tier is Tier.STRUCTURAL
               for f in verdict.findings)  # fmt: skip
