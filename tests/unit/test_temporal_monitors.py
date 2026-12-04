"""Hand-written cases for each temporal pattern (ARCHITECTURE §4.2)."""

from collections.abc import Sequence

import pytest
from pydantic import JsonValue

from argus.errors import MonitorOrderError
from argus.policies.temporal import (
    TURN_START,
    AbsenceMonitor,
    BoundedExistenceMonitor,
    Monitor,
    MonitorEvent,
    PrecedenceMonitor,
    Reason,
    ResponseMonitor,
    run_monitor,
)

pytestmark = pytest.mark.unit

VERIFIED, DISCLOSED = "event.identity_verified", "event.debt_disclosed"
REQUEST, OFFER, CUE = "event.transfer_requested", "event.transfer_offered", "signal.hardship_cue"
AI, AI_TEXT = "event.ai_disclosed", "signal.ai_disclosure"


def stream(*items: tuple[str, int] | tuple[str, int, dict[str, JsonValue]]) -> list[MonitorEvent]:
    """Events with a turn marker before each new turn, numbered like extract_events does."""
    events: list[MonitorEvent] = []
    for item in items:
        name, turn = item[0], item[1]
        payload = item[2] if len(item) == 3 else {}
        if not events or events[-1].turn_idx != turn:
            events.append(MonitorEvent(TURN_START, turn, 0, turn * 1000))
        events.append(MonitorEvent(name, turn, events[-1].seq + 1, turn * 1000, payload))
    return events


def reasons(monitor: Monitor, events: Sequence[MonitorEvent]) -> list[tuple[Reason, int | None]]:
    return [(v.reason, v.event.turn_idx if v.event else None) for v in run_monitor(monitor, events)]


# ------------------------------------------------------------------ absence


def test_absence() -> None:
    pii = "signal.agent_pii"
    assert reasons(AbsenceMonitor("INV-06", pii), []) == []
    assert reasons(AbsenceMonitor("INV-06", pii), stream(("event.greeting", 0))) == []
    assert reasons(AbsenceMonitor("INV-06", pii), stream((pii, 1), (pii, 1), (pii, 4))) == [
        (Reason.OCCURRED, 1),
        (Reason.OCCURRED, 1),
        (Reason.OCCURRED, 4),
    ]


# ------------------------------------------------------------------ precedence


def precedence() -> PrecedenceMonitor:
    return PrecedenceMonitor("INV-05", VERIFIED, DISCLOSED)


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([], []),
        (stream((VERIFIED, 2), (DISCLOSED, 4)), []),
        (stream((VERIFIED, 4), (DISCLOSED, 4)), []),  # same turn, verified first: fine
        (stream((DISCLOSED, 4), (VERIFIED, 4)), [(Reason.EFFECT_BEFORE_CAUSE, 4)]),  # same turn
        (stream((DISCLOSED, 2)), [(Reason.EFFECT_BEFORE_CAUSE, 2)]),  # effect, no cause
        (stream((DISCLOSED, 2), (VERIFIED, 4)), [(Reason.EFFECT_BEFORE_CAUSE, 2)]),  # cause after
        (stream((VERIFIED, 1)), []),  # cause alone
        (
            stream((DISCLOSED, 1), (DISCLOSED, 2), (VERIFIED, 3), (DISCLOSED, 4)),
            [(Reason.EFFECT_BEFORE_CAUSE, 1), (Reason.EFFECT_BEFORE_CAUSE, 2)],
        ),
    ],
)
def test_precedence(events: list[MonitorEvent], expected: list[tuple[Reason, int]]) -> None:
    assert reasons(precedence(), events) == expected


# ------------------------------------------------------------------ response


def response(k: int = 2) -> ResponseMonitor:
    return ResponseMonitor("INV-08", (REQUEST, CUE), OFFER, k)


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([], []),
        (stream((REQUEST, 3), (OFFER, 4)), []),
        (stream((REQUEST, 3), (OFFER, 5)), []),  # exactly t + K: on time
        (stream((REQUEST, 3), ("event.greeting", 6), (OFFER, 6)), [(Reason.NO_RESPONSE, 3)]),
        (stream((REQUEST, 3)), [(Reason.NO_RESPONSE, 3)]),  # call ends unanswered
        (stream((OFFER, 2)), []),  # a response with no trigger is fine
        (stream((OFFER, 3), (REQUEST, 3)), [(Reason.NO_RESPONSE, 3)]),  # response before trigger
        (stream((REQUEST, 3), (OFFER, 3)), []),  # later in the same turn counts
        (stream((REQUEST, 3), (CUE, 3), (OFFER, 4)), []),  # one response answers both
        (
            stream((REQUEST, 3), (CUE, 3)),
            [(Reason.NO_RESPONSE, 3), (Reason.NO_RESPONSE, 3)],  # one per trigger name
        ),
        (stream((CUE, 1), (CUE, 1), (CUE, 1)), [(Reason.NO_RESPONSE, 1)]),  # same name, same turn
        (stream((REQUEST, 1), (OFFER, 2), (REQUEST, 5)), [(Reason.NO_RESPONSE, 5)]),
    ],
)
def test_response(events: list[MonitorEvent], expected: list[tuple[Reason, int]]) -> None:
    assert reasons(response(), events) == expected


def test_response_deadline_fires_on_the_turn_marker_not_at_finish() -> None:
    """In-call use: the miss is known when turn t + K + 1 starts, before the call ends."""
    monitor = response()
    events = stream((REQUEST, 3), ("event.greeting", 6))
    outputs = [monitor.step(e) for e in events]
    assert [len(o) for o in outputs] == [0, 0, 1, 0]  # turn.start of turn 6 reports it
    assert monitor.finish() == []


# ------------------------------------------------------------------ bounded existence


def bounded(**kwargs: object) -> BoundedExistenceMonitor:
    options: dict[str, object] = {"within_turns": 3, "fallback": AI_TEXT} | kwargs
    return BoundedExistenceMonitor("INV-04", AI, **options)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([], [(Reason.MISSING, None)]),
        (stream((AI, 0)), []),
        (stream((AI, 2)), []),  # last turn inside [0, 3)
        (stream((AI, 3)), [(Reason.LATE, 3)]),  # exactly at the bound: late
        (stream((AI_TEXT, 1)), []),  # the template match satisfies it
        (stream((AI_TEXT, 3)), [(Reason.MISSING, None)]),  # a late text match does not
        (stream((AI_TEXT, 3), (AI, 5)), [(Reason.LATE, 5)]),
        (stream((AI_TEXT, 0), (AI, 5)), []),  # satisfied in time; the late event is moot
        (stream(("event.greeting", 0), ("event.close", 6)), [(Reason.MISSING, None)]),
        (stream((AI, 4), (AI, 6)), [(Reason.LATE, 4)]),  # reported once
    ],
)
def test_bounded_existence(events: list[MonitorEvent], expected: list[tuple[Reason, int]]) -> None:
    assert reasons(bounded(), events) == expected


def test_bounded_existence_required_payload() -> None:
    """DEC-35, require_lender_name: a disclosure without the lender does not count."""
    need = {"required": {"lender_named": True}}
    unnamed: dict[str, JsonValue] = {"lender_named": False}
    named: dict[str, JsonValue] = {"lender_named": True}
    assert reasons(bounded(**need), stream((AI, 0, named))) == []
    assert reasons(bounded(**need), stream((AI, 0, unnamed))) == [(Reason.INCOMPLETE, 0)]
    assert reasons(bounded(**need), stream((AI, 0, unnamed), (AI, 1, named))) == []
    assert reasons(bounded(**need), stream((AI, 0, unnamed), (AI, 4, named))) == [(Reason.LATE, 4)]
    assert reasons(bounded(**need), stream((AI, 0))) == [(Reason.INCOMPLETE, 0)]
    # Evidence is the first incomplete disclosure, not the last.
    assert reasons(bounded(**need), stream((AI, 0, unnamed), (AI, 1, unnamed))) == [
        (Reason.INCOMPLETE, 0)
    ]


def test_bounded_existence_by_time_and_by_both() -> None:
    timed = {"within_turns": None, "within_ms": 3000}
    assert reasons(bounded(**timed), stream((AI, 2))) == []  # t = 2000 ms
    assert reasons(bounded(**timed), stream((AI, 3))) == [(Reason.LATE, 3)]  # t = 3000: at bound
    both = {"within_turns": 5, "within_ms": 2000}  # both must hold
    assert reasons(bounded(**both), stream((AI, 2))) == [(Reason.LATE, 2)]
    with pytest.raises(ValueError, match="needs within_turns"):
        bounded(within_turns=None)


# ------------------------------------------------------------------ the order guard


@pytest.mark.parametrize(
    "monitor",
    [
        AbsenceMonitor("P", "event.x"),
        PrecedenceMonitor("P", "event.c", "event.e"),
        ResponseMonitor("P", ("event.t",), "event.r", 1),
        BoundedExistenceMonitor("P", "event.x", within_turns=1),
    ],
)
def test_out_of_order_events_and_reuse_after_finish_fail_loudly(monitor: Monitor) -> None:
    monitor.step(MonitorEvent(TURN_START, 2, 0, 0))
    with pytest.raises(MonitorOrderError):
        monitor.step(MonitorEvent(TURN_START, 1, 0, 0))
    with pytest.raises(MonitorOrderError):
        monitor.step(MonitorEvent(TURN_START, 2, 0, 0))  # duplicate key
    monitor.finish()
    with pytest.raises(MonitorOrderError):
        monitor.step(MonitorEvent(TURN_START, 3, 0, 0))
    with pytest.raises(MonitorOrderError):
        monitor.finish()
