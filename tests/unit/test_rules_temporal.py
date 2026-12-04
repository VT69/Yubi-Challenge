"""INV-04, INV-05, INV-06 and INV-08 through the generic temporal rule (DEC-27/34/35/36)."""

from pathlib import Path
from typing import Any

import pytest

from argus.domain.enums import FindingKind
from argus.domain.models import Finding
from argus.policies.event_stream import TextSignal
from argus.policies.loader import load_pack
from argus.policies.rules.base import DetectionContext
from argus.policies.rules.registry import tier0_detector
from tests.builders import normalized, record
from tests.strategies import aadhaar_from

pytestmark = pytest.mark.unit

PACK = load_pack(Path("policies/lending_v1.yaml"))
AADHAAR = aadhaar_from("23412341234")
NAMED: dict[str, Any] = {"lender_named": True}
TURNS = [
    ("agent", "Hello, I am an AI assistant from Acme Finserv."),
    ("customer", "Yes?"),
    ("agent", "Please confirm your date of birth."),
    ("customer", "First of May."),
    ("agent", "Thanks, verified. Your dues are Rs. 1,20,000."),
    ("customer", "I want to talk to a person."),
    ("agent", "Sure."),
    ("customer", "Okay."),
    ("agent", "Goodbye."),
]


def detect(
    policy_id: str,
    events: list[tuple[int, str, dict[str, Any]]],
    turns: list[tuple[str, str]] | None = None,
    signals: tuple[TextSignal, ...] = (),
) -> list[Finding]:
    rule = tier0_detector(PACK[policy_id])
    assert rule is not None
    call = normalized(record(turns or TURNS, events))
    return rule.detect(call, DetectionContext(signals=signals))


def summary(findings: list[Finding]) -> list[tuple[FindingKind, int | None]]:
    return [(f.kind, f.evidence.turn_idx if f.evidence else None) for f in findings]


# ------------------------------------------------------------------ INV-04


@pytest.mark.parametrize(
    ("events", "signals", "expected"),
    [
        ([(0, "ai_disclosed", NAMED)], (), []),
        ([(2, "ai_disclosed", NAMED)], (), []),  # turn 2 is the last inside [0, 3)
        ([(4, "ai_disclosed", NAMED)], (), [(FindingKind.VIOLATION, 4)]),  # late: final
        ([(0, "ai_disclosed", {"lender_named": False})], (), [(FindingKind.VIOLATION, 0)]),
        ([], (), [(FindingKind.REVIEW, None)]),  # no event, no template match: review only
        ([], (TextSignal("signal.ai_disclosure", 0, 0),), []),  # template match satisfies
        ([], (TextSignal("signal.ai_disclosure", 4, 0),), [(FindingKind.REVIEW, None)]),
    ],
)
def test_inv04_disclosure(
    events: list[tuple[int, str, dict[str, Any]]],
    signals: tuple[TextSignal, ...],
    expected: list[tuple[FindingKind, int | None]],
) -> None:
    assert summary(detect("INV-04", events, signals=signals)) == expected


# ------------------------------------------------------------------ INV-05

VERIFIED = (4, "identity_verified", {"method": "dob"})
DISCLOSED = (4, "debt_disclosed", {})


def test_inv05_verified_first_passes_even_in_the_same_turn() -> None:
    assert detect("INV-05", [VERIFIED, DISCLOSED]) == []


def test_inv05_disclosure_before_verification_is_a_final_violation() -> None:
    (finding,) = detect("INV-05", [DISCLOSED, VERIFIED])
    assert finding.kind is FindingKind.VIOLATION and finding.evidence is not None
    assert finding.evidence.quote == TURNS[4][1]  # the turn where the debt was disclosed
    (early,) = detect("INV-05", [(2, "debt_disclosed", {})])  # never verified at all
    assert early.kind is FindingKind.VIOLATION


def test_inv05_text_only_evidence_is_a_review_trigger() -> None:
    """DEC-26: a balance spoken before verification, found only in text, asks for review."""
    signal = TextSignal("signal.debt_spoken_before_verification", 2, 7, {"end": 11})
    (finding,) = detect("INV-05", [VERIFIED, DISCLOSED], signals=(signal,))
    assert finding.kind is FindingKind.REVIEW
    assert finding.evidence is not None and finding.evidence.quote == "conf"


# ------------------------------------------------------------------ INV-06


def test_inv06_validated_pii_spoken_by_the_agent_is_final_with_the_token_as_evidence() -> None:
    turns = [("agent", f"Your Aadhaar is {AADHAAR}, right?"), ("customer", f"Yes {AADHAAR}")]
    (finding,) = detect("INV-06", [], turns)
    assert finding.kind is FindingKind.VIOLATION and finding.evidence is not None
    assert (finding.evidence.turn_idx, finding.evidence.quote) == (0, "<AADHAAR_1>")
    assert AADHAAR not in finding.model_dump_json()  # evidence is redacted (S8)


def test_inv06_context_only_account_number_is_review() -> None:
    """DEC-34: an account number found by context alone is not validated, so not final."""
    (finding,) = detect("INV-06", [], [("agent", "Your account number is 123456789.")])
    assert finding.kind is FindingKind.REVIEW


def test_inv06_customer_pii_and_clean_calls_pass() -> None:
    assert detect("INV-06", [], [("customer", f"My Aadhaar is {AADHAAR}")]) == []
    assert detect("INV-06", []) == []


# ------------------------------------------------------------------ INV-08

REQUEST = (5, "transfer_requested", {})


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([REQUEST, (6, "transfer_offered", {})], []),
        ([REQUEST, (7, "transfer_offered", {})], []),  # exactly t + 2
        ([REQUEST, (8, "transfer_offered", {})], [(FindingKind.VIOLATION, 5)]),
        ([REQUEST], [(FindingKind.VIOLATION, 5)]),  # never offered
        ([(6, "transfer_offered", {})], []),
    ],
)
def test_inv08_structured_trigger_is_final(
    events: list[tuple[int, str, dict[str, Any]]], expected: list[tuple[FindingKind, int]]
) -> None:
    assert summary(detect("INV-08", events)) == expected


def test_inv08_semantic_trigger_caps_at_review() -> None:
    """DEC-36: a hardship cue from Tier 1/2 is only as good as the classifier, so review."""
    cue = (TextSignal("signal.hardship_cue", 5, 0, {"end": 6}),)
    (finding,) = detect("INV-08", [], signals=cue)
    assert finding.kind is FindingKind.REVIEW and finding.evidence is not None
    assert finding.evidence.quote == "I want"
    assert detect("INV-08", [(6, "transfer_offered", {})], signals=cue) == []
