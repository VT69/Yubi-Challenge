"""S3 — Monotonicity: inserting a violating turn never improves the verdict.

Proven at two levels (DEC-31):
- decision level (T02): adding any finding never lowers the verdict;
- system level (T15): inserting a Tier 0 violation into a real call (revoked consent, DNC, a
  start outside the window, or an agent turn that speaks a valid Aadhaar) through the real
  engine never improves the call's verdict: it becomes VIOLATION, with the injected policy's
  Tier 0 finding. ML scores are not claimed to be monotone.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import Finding, Thresholds
from argus.engine.build import Engine
from tests.engine_harness import (
    INJECTED_POLICY,
    TIER0_INJECTIONS,
    inject_tier0,
    judge,
    sample_records,
)
from tests.strategies import aadhaar_numbers, findings, heavy, thresholds_maps

pytestmark = pytest.mark.invariant


@given(
    base=st.lists(findings(), max_size=8),
    extra=findings(),
    position=st.integers(min_value=0, max_value=8),
    bands=thresholds_maps(),
)
def test_adding_a_finding_never_lowers_the_verdict(
    base: list[Finding], extra: Finding, position: int, bands: dict[str, Thresholds]
) -> None:
    """S3: decide(F + {f}) >= decide(F) for every F, f and insertion position."""
    before = decide(base, bands)
    after = decide([*base[:position], extra, *base[position:]], bands)
    assert after >= before


@given(
    base=st.lists(findings(), max_size=6),
    extras=st.lists(findings(), max_size=6),
    bands=thresholds_maps(),
)
def test_adding_many_findings_never_lowers_the_verdict(
    base: list[Finding], extras: list[Finding], bands: dict[str, Thresholds]
) -> None:
    """S3: monotone under supersets, not just single insertions."""
    assert decide(base + extras, bands) >= decide(base, bands)


@given(
    base=st.lists(findings(), max_size=8),
    reviews=st.lists(findings(kind=FindingKind.REVIEW), min_size=1, max_size=4),
    bands=thresholds_maps(),
)
def test_review_findings_are_monotone_and_never_downgrade(
    base: list[Finding], reviews: list[Finding], bands: dict[str, Thresholds]
) -> None:
    """S3 for FindingKind.REVIEW (DEC-26/27): adding review findings gives exactly
    max(decide(F), NEEDS_REVIEW). So a VIOLATION stays a VIOLATION, and a call can only rise to
    review because of them, never to VIOLATION."""
    before = decide(base, bands)
    after = decide(base + reviews, bands)
    assert after == max(before, Verdict.NEEDS_REVIEW)
    assert decide(reviews, bands) is Verdict.NEEDS_REVIEW


@given(
    found=st.lists(findings(), min_size=1, max_size=8),
    data=st.data(),
    bands=thresholds_maps(),
)
def test_raising_a_score_never_lowers_the_verdict(
    found: list[Finding], data: st.DataObject, bands: dict[str, Thresholds]
) -> None:
    """S3: a detector growing more confident of a violation can only keep or raise the verdict."""
    i = data.draw(st.integers(0, len(found) - 1))
    target = found[i]
    higher = data.draw(st.floats(min_value=target.confidence, max_value=1.0))
    if target.tier is Tier.STRUCTURAL and target.kind is FindingKind.VIOLATION:
        higher = 1.0  # a Tier 0 violation is already certain
    raised = [*found[:i], target.model_copy(update={"confidence": higher}), *found[i + 1 :]]
    assert decide(raised, bands) >= decide(found, bands)


# ---------------------------------------------------------------- system level

RECORDS = sample_records()


@heavy()
@given(index=st.integers(0, 199), kind=st.sampled_from(TIER0_INJECTIONS), aadhaar=aadhaar_numbers())
def test_s3_inserting_a_tier0_violation_never_improves_the_call_verdict(
    engine: Engine, index: int, kind: str, aadhaar: str
) -> None:
    record = RECORDS[index]
    before = judge(engine, record)
    after = judge(engine, inject_tier0(record, kind, aadhaar))
    assert after.verdict >= before.verdict
    assert after.verdict is Verdict.VIOLATION
    assert any(f.policy_id == INJECTED_POLICY[kind] and f.tier is Tier.STRUCTURAL
               and f.kind is FindingKind.VIOLATION for f in after.findings)  # fmt: skip
