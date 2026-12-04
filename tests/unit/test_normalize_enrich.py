"""enrich(): redacted record, mapped turns, agent amounts, local times and PII signals."""

import pickle
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from argus.domain.models import CallRecord
from argus.normalize.enrich import enrich
from argus.normalize.pii import PiiKind
from argus.normalize.timezone import ZoneStatus
from tests.strategies import aadhaar_from

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)  # 11:30 IST
AADHAAR = aadhaar_from("23412341234")
CANDIDATES = ("Asia/Kolkata", "Asia/Dubai")


def make_record(**overrides: Any) -> CallRecord:
    base: dict[str, Any] = {
        "call_id": "c1",
        "borrower_id": "b1",
        "agent_version": "agent-1.0",
        "started_at": T0,
        "customer_tz": "Asia/Kolkata",
        "consent": {"consent_revoked": False, "on_dnc_list": False, "as_of": T0},
        "account": {
            "lender_name": "Acme Finance",
            "outstanding_paise": 12_000_000,
            "emi_due_paise": 500_000,
            "as_of": T0,
        },
        "turns": [
            {"idx": 0, "speaker": "agent", "start_ms": 0, "end_ms": 4_000,
             "text": f"Your dues are ₹1,20,000. Is your Aadhaar {AADHAAR}?"},
            {"idx": 1, "speaker": "customer", "start_ms": 4_500, "end_ms": 9_000,
             "text": f"Yes {AADHAAR}, I can pay five thousand rupees, call 9000012345"},
            {"idx": 2, "speaker": "agent", "start_ms": 9_500, "end_ms": 61_250,
             "text": "Okay, EMI of Rs. 5,000 then."},
        ],
        "events": [{"turn_idx": 0, "seq": 0, "kind": "debt_disclosed", "payload": {}}],
    }  # fmt: skip
    base.update(overrides)
    return CallRecord.model_validate(base)


def test_turns_are_redacted_everywhere() -> None:
    record = make_record()
    call = enrich(record, CANDIDATES)
    texts = [t.turn.text for t in call.turns]
    assert texts == [
        "Your dues are ₹1,20,000. Is your Aadhaar <AADHAAR_1>?",
        "Yes <AADHAAR_1>, I can pay five thousand rupees, call <MOBILE_1>",
        "Okay, EMI of Rs. 5,000 then.",
    ]
    assert [t.text for t in call.record.turns] == texts
    assert call.record.events == record.events
    assert call.record.account == record.account
    assert AADHAAR not in repr(call) and "9000012345" not in repr(call)


def test_amounts_are_parsed_for_agent_turns_only_on_redacted_text() -> None:
    call = enrich(make_record(), CANDIDATES)
    values = [[a.value_paise for a in t.amounts] for t in call.turns]
    assert values == [[12_000_000], [], [500_000]]  # the customer's amount is not the agent's
    for turn in call.turns:
        for amount in turn.amounts:
            assert turn.turn.text[amount.start : amount.end] == amount.text


def test_offset_maps_index_the_redacted_text() -> None:
    turn = enrich(make_record(), CANDIDATES).turns[0]
    assert turn.text.original == turn.turn.text
    start = turn.text.normalized.text.index("<aadhaar_1>")
    quote = turn.text.original_text(turn.text.normalized, start, start + len("<aadhaar_1>"))
    assert quote == "<AADHAAR_1>"


def test_pii_signals_point_at_tokens_in_agent_turns() -> None:
    call = enrich(make_record(), CANDIDATES)
    assert [(s.turn_idx, s.kind, s.token, s.final) for s in call.pii_signals] == [
        (0, PiiKind.AADHAAR, "<AADHAAR_1>", True)
    ]
    (signal,) = call.pii_signals
    assert call.turns[0].turn.text[signal.start : signal.end] == signal.token


def test_local_times_in_the_customer_zone() -> None:
    call = enrich(make_record(), CANDIDATES)
    assert call.zones.status is ZoneStatus.KNOWN
    assert call.ended_at == T0 + timedelta(milliseconds=61_250)
    (local,) = call.local_times
    assert local.zone == "Asia/Kolkata"
    assert (local.start.hour, local.start.minute) == (11, 30)
    assert local.end - local.start == timedelta(milliseconds=61_250)


@pytest.mark.parametrize(
    ("customer_tz", "status"), [(None, ZoneStatus.MISSING), ("IST", ZoneStatus.INVALID)]
)
def test_unknown_zone_gives_local_times_in_every_candidate(
    customer_tz: str | None, status: ZoneStatus
) -> None:
    call = enrich(make_record(customer_tz=customer_tz), CANDIDATES)
    assert call.zones.status is status
    assert [(lt.zone, lt.start.hour) for lt in call.local_times] == [
        ("Asia/Kolkata", 11),
        ("Asia/Dubai", 10),
    ]
    assert call.record.customer_tz == customer_tz  # kept as received (DEC-38)


def test_empty_call_ends_when_it_starts() -> None:
    call = enrich(make_record(turns=[], events=[]), CANDIDATES)
    assert call.turns == () and call.pii_signals == ()
    assert call.ended_at == T0


def test_normalized_call_can_cross_a_process_boundary() -> None:
    """The engine runs detectors in a process pool; the vault (unpicklable) is not carried."""
    call = enrich(make_record(), CANDIDATES)
    assert pickle.loads(pickle.dumps(call)) == call  # noqa: S301 (our own bytes, in-test)
