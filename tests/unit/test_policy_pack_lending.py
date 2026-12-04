"""The shipped pack, policies/lending_v1.yaml, matches the ARCHITECTURE §2 policy table."""

import math

import pytest

from argus.domain.enums import PolicyKind, Severity, Tier
from argus.policies.loader import load_pack
from argus.policies.schema import (
    AbsencePolicy,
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


def test_review_budget_is_two_percent_split_equally() -> None:
    """DEC-25: 2% of calls in total, split equally across the classifier heads to start."""
    heads = [p for p in PACK.values() if isinstance(p, ClassifierPolicy)]
    assert len({p.head for p in heads}) == len(heads)
    assert math.isclose(sum(p.review_budget for p in heads), 0.02)
    assert {p.review_budget for p in heads} == {0.02 / len(heads)}


def test_calling_window_judges_start_with_candidate_zones() -> None:
    """DEC-28: end overrun off by default; unknown zones judged in IST plus non-IST candidates."""
    window = PACK["INV-01"]
    assert isinstance(window, CallingWindowPolicy)
    assert window.params.enforce_end is False
    zones = window.params.candidate_timezones
    assert zones[0] == "Asia/Kolkata"
    assert len(zones) > 1  # without a non-IST zone, "outside in some" could never happen


def test_structured_inputs_are_final_with_the_recorded_exemption() -> None:
    """DEC-27: INV-04 is final only over event.ai_disclosed (template = fallback); INV-08 has a
    structured trigger; INV-06 is the only text signal marked final (the exemption list)."""
    disclosure = PACK["INV-04"]
    assert isinstance(disclosure, BoundedExistencePolicy)
    assert disclosure.event == "event.ai_disclosed"
    assert disclosure.text_fallback == "signal.ai_disclosure"

    transfer = PACK["INV-08"]
    assert isinstance(transfer, HybridPolicy)
    assert "event.transfer_requested" in transfer.triggers

    exempt = {pid for pid, p in PACK.items() if isinstance(p, AbsencePolicy) and p.final_on_text}
    assert exempt == {"INV-06"}


def test_review_trigger_allowlist_is_exactly_the_decided_three() -> None:
    """DEC-26: only these text-derived signals may raise a call to NEEDS_REVIEW on their own."""
    allowlist = {pid: p.review_triggers for pid, p in PACK.items() if p.review_triggers}
    assert allowlist == {
        "INV-05": ("signal.debt_spoken_before_verification",),
        "INV-07": ("signal.text_amount_mismatch",),
        "POL-04": ("signal.leak_match",),
    }
