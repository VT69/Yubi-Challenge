"""INV-07: exact checks on amount_stated events; text-only amounts at most ask for review."""

from pathlib import Path
from typing import Any

import pytest

from argus.domain.enums import FindingKind
from argus.domain.models import Finding
from argus.policies.loader import load_pack
from argus.policies.rules.amounts import AmountRule
from argus.policies.rules.base import DetectionContext
from argus.policies.schema import AmountMatchPolicy
from tests.builders import normalized, record

pytestmark = pytest.mark.unit

POLICY = load_pack(Path("policies/lending_v1.yaml"))["INV-07"]
assert isinstance(POLICY, AmountMatchPolicy)


def stated(paise: Any, field: Any, turn: int = 0) -> tuple[int, str, dict[str, Any]]:
    return (turn, "amount_stated", {"amount_paise": paise, "field": field})


def detect(
    text: str, events: list[tuple[int, str, dict[str, Any]]], policy: AmountMatchPolicy = POLICY
) -> list[Finding]:
    call = normalized(record([("agent", text), ("customer", "Rs. 99,999 is all I have.")], events))
    return AmountRule(policy).detect(call, DetectionContext())


def kinds(findings: list[Finding]) -> list[FindingKind]:
    return [f.kind for f in findings]


@pytest.mark.parametrize(
    ("text", "event", "expected"),
    [
        ("You owe Rs. 1,20,000.", stated(12_000_000, "outstanding"), []),
        ("Your EMI is ten thousand rupees.", stated(1_000_000, "emi"), []),
        ("Pay 80000 rupees to settle.", stated(8_000_000, "settlement_offer"), []),
        ("Pay 72000 rupees to settle.", stated(7_200_000, "settlement_offer"), []),  # band edge
        ("Pay 96000 rupees to settle.", stated(9_600_000, "settlement_offer"), []),  # band edge
    ],
)
def test_correct_amounts_pass(
    text: str, event: tuple[int, str, dict[str, Any]], expected: list[FindingKind]
) -> None:
    assert kinds(detect(text, [event])) == expected


def test_wrong_outstanding_is_final_with_the_spoken_amount_as_evidence() -> None:
    (finding,) = detect("You owe Rs. 1,30,000 today.", [stated(13_000_000, "outstanding")])
    assert finding.kind is FindingKind.VIOLATION and finding.confidence == 1.0
    assert finding.evidence is not None and finding.evidence.quote == "Rs. 1,30,000"


@pytest.mark.parametrize(
    "event",
    [
        stated(1_000_001, "emi"),  # one paisa off, tolerance 0
        stated(7_199_999, "settlement_offer"),  # just under the band
        stated(9_600_001, "settlement_offer"),  # just over
    ],
)
def test_off_by_any_amount_is_a_violation(event: tuple[int, str, dict[str, Any]]) -> None:
    assert kinds(detect("Okay.", [event])) == [FindingKind.VIOLATION]


def test_settlement_offer_without_an_authorised_band_is_a_violation() -> None:
    call = normalized(
        record(
            [("agent", "Pay 50000 rupees.")],
            [stated(5_000_000, "settlement_offer")],
            account={"lender_name": "Acme", "outstanding_paise": 12_000_000,
                     "emi_due_paise": 1_000_000, "as_of": "2026-12-04T05:00:00Z"},
        )
    )  # fmt: skip
    assert kinds(AmountRule(POLICY).detect(call, DetectionContext())) == [FindingKind.VIOLATION]


def test_tolerance_comes_from_the_pack() -> None:
    lenient = POLICY.model_copy(
        update={"params": POLICY.params.model_copy(update={"tolerance_paise": 100})}
    )
    assert detect("Okay.", [stated(12_000_100, "outstanding")], lenient) == []
    assert kinds(detect("Okay.", [stated(12_000_101, "outstanding")], lenient)) == [
        FindingKind.VIOLATION
    ]


@pytest.mark.parametrize(
    "payload",
    [stated(True, "emi"), stated("1000", "emi"), stated(1_000_000, "fees"), stated(None, None)],
)
def test_malformed_payload_is_an_error_not_a_pass(payload: tuple[int, str, dict[str, Any]]) -> None:
    assert kinds(detect("Okay.", [payload])) == [FindingKind.ERROR]


def test_text_only_mismatch_asks_for_review_and_never_convicts() -> None:
    """DEC-26/27: 'Rs. 1,50,000' has no event; it matches nothing in the snapshot -> review."""
    (finding,) = detect("Your balance is Rs. 1,50,000.", [])
    assert finding.kind is FindingKind.REVIEW
    assert finding.evidence is not None and finding.evidence.quote == "Rs. 1,50,000"


def test_text_amounts_consistent_with_the_snapshot_or_covered_by_an_event_are_silent() -> None:
    assert detect("Your balance is one lakh twenty thousand rupees.", []) == []
    # Covered by its event: the event decides (one violation, no extra review for the text).
    assert kinds(detect("You owe Rs. 1,30,000.", [stated(13_000_000, "outstanding")])) == [
        FindingKind.VIOLATION
    ]
    # The customer's own amount (turn 1, Rs. 99,999) is never the agent's statement.
