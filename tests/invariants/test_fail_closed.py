"""S2 — Fail closed: a detector exception or timeout never produces PASS.

This file proves S2 at the decision level (T02). Engine-level fault injection into every
detector is added here when the engine exists.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Verdict
from argus.domain.models import Finding, Thresholds
from tests.strategies import findings, thresholds_maps

pytestmark = pytest.mark.invariant


@given(
    others=st.lists(findings(), max_size=8),
    error=findings(kind=FindingKind.ERROR),
    position=st.integers(min_value=0, max_value=8),
    bands=thresholds_maps(),
)
def test_any_error_finding_means_never_pass(
    others: list[Finding], error: Finding, position: int, bands: dict[str, Thresholds]
) -> None:
    """S2: wherever an error finding sits, and whatever else was found, the verdict is not PASS."""
    combined = [*others[:position], error, *others[position:]]
    assert decide(combined, bands) >= Verdict.NEEDS_REVIEW


@given(errors=st.lists(findings(kind=FindingKind.ERROR), min_size=1, max_size=5))
def test_errors_alone_go_to_review_not_violation(errors: list[Finding]) -> None:
    """S2: errors are doubt, not guilt: on their own they route to a human, never to VIOLATION."""
    assert decide(errors, {}) is Verdict.NEEDS_REVIEW
