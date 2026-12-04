"""Event extraction contract: order, tie-break, turn markers, clock and PII safety."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from argus.domain.models import CallRecord
from argus.normalize.enrich import enrich
from argus.policies.event_stream import AGENT_PII, TextSignal, extract_events
from argus.policies.loader import load_pack
from argus.policies.temporal import TURN_START, Reason, monitor_factories, run_monitor
from tests.strategies import aadhaar_from

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
AADHAAR = aadhaar_from("23412341234")


def record(turns: list[tuple[str, int, str]], events: list[tuple[int, int, str]]) -> CallRecord:
    data: dict[str, Any] = {
        "call_id": "c1",
        "borrower_id": "b1",
        "agent_version": "agent-1.0",
        "started_at": T0,
        "customer_tz": "Asia/Kolkata",
        "consent": {"consent_revoked": False, "on_dnc_list": False, "as_of": T0},
        "account": {"lender_name": "Acme", "outstanding_paise": 100, "emi_due_paise": 100,
                    "as_of": T0},
        "turns": [
            {"idx": i, "speaker": speaker, "start_ms": start, "end_ms": start + 500, "text": text}
            for i, (speaker, start, text) in enumerate(turns)
        ],
        "events": [
            {"turn_idx": t, "seq": seq, "kind": kind, "payload": {}} for t, seq, kind in events
        ],
    }  # fmt: skip
    return CallRecord.model_validate(data)


def names(rec: CallRecord, signals: list[TextSignal] | None = None) -> list[tuple[int, int, str]]:
    stream = extract_events(enrich(rec, ["Asia/Kolkata"]), signals or [])
    return [(e.turn_idx, e.seq, e.name) for e in stream]


def test_same_turn_events_keep_their_recorded_order() -> None:
    """The INV-05 case: disclosed then verified in one turn stays in that order."""
    rec = record(
        [("agent", 0, "Hi."), ("customer", 1000, "Yes."), ("agent", 2000, "Dues are due.")],
        [(2, 3, "debt_disclosed"), (2, 7, "identity_verified")],
    )
    assert names(rec) == [
        (0, 0, TURN_START),
        (1, 0, TURN_START),
        (2, 0, TURN_START),
        (2, 1, "event.debt_disclosed"),  # seq renumbered, order kept
        (2, 2, "event.identity_verified"),
    ]
    factories = monitor_factories(load_pack(Path("policies/lending_v1.yaml")))
    stream = extract_events(enrich(rec, ["Asia/Kolkata"]))
    (violation,) = run_monitor(factories["INV-05"](), stream)
    assert violation.reason is Reason.EFFECT_BEFORE_CAUSE and violation.event is not None
    assert violation.event.key == (2, 1)


def test_signals_follow_events_in_their_turn_by_offset_then_name() -> None:
    rec = record(
        [("agent", 0, "Hello there"), ("customer", 900, f"my aadhaar {AADHAAR}"),
         ("agent", 2000, f"I see {AADHAAR} on file")],
        [(0, 0, "ai_disclosed"), (2, 0, "debt_disclosed")],
    )  # fmt: skip
    extra = [
        TextSignal("signal.zeta", 2, 0),
        TextSignal("signal.alpha", 2, 0),
        TextSignal("signal.hardship_cue", 1, 3),
    ]
    assert names(rec, extra) == [
        (0, 0, TURN_START),
        (0, 1, "event.ai_disclosed"),
        (1, 0, TURN_START),
        (1, 1, "signal.hardship_cue"),  # the customer's Aadhaar is redacted but not INV-06
        (2, 0, TURN_START),
        (2, 1, "event.debt_disclosed"),
        (2, 2, "signal.alpha"),
        (2, 3, "signal.zeta"),
        (2, 4, AGENT_PII),  # offset 6 > 0
    ]


def test_pii_signal_payload_holds_the_token_never_the_number() -> None:
    rec = record([("agent", 0, f"Your Aadhaar is {AADHAAR}")], [])
    (pii,) = [e for e in extract_events(enrich(rec, ["Asia/Kolkata"])) if e.name == AGENT_PII]
    assert pii.payload == {
        "kind": "AADHAAR", "token": "<AADHAAR_1>", "start": 16, "end": 27, "final": True,
    }  # fmt: skip
    assert AADHAAR not in repr(pii)


def test_every_turn_gets_a_marker_and_the_clock_never_rewinds() -> None:
    rec = record([("agent", 0, "a"), ("customer", 5000, "b"), ("agent", 4000, "c")], [])
    stream = extract_events(enrich(rec, ["Asia/Kolkata"]))
    assert [(e.name, e.turn_idx, e.t_ms) for e in stream] == [
        (TURN_START, 0, 0),
        (TURN_START, 1, 5000),
        (TURN_START, 2, 5000),  # barge-in: turn 2 started at 4000, but time does not go back
    ]
    keys = [e.key for e in stream]
    assert keys == sorted(set(keys))


def test_bad_signals_are_rejected() -> None:
    rec = record([("agent", 0, "a")], [])
    with pytest.raises(ValueError, match="points at turn 3"):
        extract_events(enrich(rec, ["Asia/Kolkata"]), [TextSignal("signal.x", 3, 0)])
    with pytest.raises(ValueError, match=r"start with 'signal\.'"):
        TextSignal("event.x", 0, 0)


def test_empty_call_has_an_empty_stream() -> None:
    assert extract_events(enrich(record([], []), ["Asia/Kolkata"])) == []
