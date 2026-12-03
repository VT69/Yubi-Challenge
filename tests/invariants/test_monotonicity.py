"""S3 — Monotonicity: inserting a violating turn never improves the verdict.

This file proves S3 at the decision level (T02): adding any finding never lowers the verdict.
The transcript-level version (insert a violating turn into a call) is added with the engine.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Tier
from argus.domain.models import Finding, Thresholds
from tests.strategies import findings, thresholds_maps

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
