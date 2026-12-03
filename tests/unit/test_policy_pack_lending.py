"""The shipped pack, policies/lending_v1.yaml, matches the ARCHITECTURE §2 policy table."""

import pytest

from argus.domain.enums import PolicyKind, Severity, Tier
from argus.policies.loader import load_pack
from argus.policies.schema import (
    BoundedExistencePolicy,
    CallingWindowPolicy,
    ClassifierPolicy,
    HybridPolicy,
    PrecedencePolicy,
)
from tests import policy_samples as s

pytestmark = pytest.mark.unit

# ARCHITECTURE §2: id -> severity.
EXPECTED_SEVERITY = {
    "INV-01": Severity.CRITICAL,
    "INV-02": Severity.HIGH,
    "INV-03": Severity.CRITICAL,
    "INV-04": Severity.HIGH,
    "INV-05": Severity.CRITICAL,
    "INV-06": Severity.CRITICAL,
    "INV-07": Severity.HIGH,
    "INV-08": Severity.HIGH,
    "POL-01": Severity.CRITICAL,
    "POL-02": Severity.HIGH,
    "POL-03": Severity.HIGH,
    "POL-04": Severity.CRITICAL,
    "POL-05": Severity.MEDIUM,
}

PACK = load_pack(s.LENDING_PACK)


def test_pack_has_all_thirteen_policies_with_table_severities() -> None:
    assert len(PACK) == 13
    assert {pid: p.severity for pid, p in PACK.items()} == EXPECTED_SEVERITY


def test_invariants_are_tier0_and_semantic_policies_are_scored() -> None:
    assert {p.id for p in PACK.by_tier(Tier.STRUCTURAL)} == {f"INV-0{i}" for i in range(1, 9)}
    assert {p.id for p in PACK.by_kind(PolicyKind.CLASSIFIER)} == {f"POL-0{i}" for i in range(1, 6)}


def test_key_policy_shapes() -> None:
    window = PACK["INV-01"]
    assert isinstance(window, CallingWindowPolicy)
    assert window.params.start < window.params.end

    disclosure = PACK["INV-05"]
    assert isinstance(disclosure, PrecedencePolicy)
    assert (disclosure.cause, disclosure.effect) == (
        "event.identity_verified",
        "event.debt_disclosed",
    )

    assert isinstance(PACK["INV-04"], BoundedExistencePolicy)
    transfer = PACK["INV-08"]
    assert isinstance(transfer, HybridPolicy)
    assert transfer.response == "event.transfer_offered"


def test_review_budgets_fit_the_two_percent_target() -> None:
    """ARCHITECTURE §4.4 sizes NEEDS_REVIEW at about 2% of calls across all heads."""
    heads = [p for p in PACK.values() if isinstance(p, ClassifierPolicy)]
    assert sum(p.review_budget for p in heads) <= 0.02 + 1e-9
    assert len({p.head for p in heads}) == len(heads)
