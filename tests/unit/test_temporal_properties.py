"""Properties of the temporal monitors.

1. Incremental == batch: feeding events one by one and calling finish() gives exactly the
   violations of a batch definition written independently over the whole list. This is the
   in-call / post-call reuse claim of ARCHITECTURE §4.2.
2. No look-ahead: what a monitor reports at step i depends only on events 0..i.
"""

from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import JsonValue

from argus.policies.temporal import (
    TURN_START,
    AbsenceMonitor,
    BoundedExistenceMonitor,
    Monitor,
    MonitorEvent,
    MonitorViolation,
    PrecedenceMonitor,
    Reason,
    ResponseMonitor,
    run_monitor,
)

pytestmark = pytest.mark.unit

NAMES = ("event.a", "event.b", "event.c", "signal.s")
Batch = Callable[[list[MonitorEvent]], list[MonitorViolation]]


@st.composite
def streams(draw: st.DrawFn) -> list[MonitorEvent]:
    """A well-formed stream: a marker per turn, then 0-4 items; time never decreases."""
    events: list[MonitorEvent] = []
    clock = 0
    for turn in range(draw(st.integers(0, 8))):
        clock += draw(st.integers(0, 2500))
        events.append(MonitorEvent(TURN_START, turn, 0, clock))
        for seq in range(1, draw(st.integers(0, 4)) + 1):
            payload: dict[str, JsonValue] = {"ok": draw(st.booleans())}
            events.append(MonitorEvent(draw(st.sampled_from(NAMES)), turn, seq, clock, payload))
    return events


# ------------------------------------------------------------------ batch definitions


def absence_batch(name: str) -> Batch:
    return lambda ev: [MonitorViolation("P", Reason.OCCURRED, e) for e in ev if e.name == name]


def precedence_batch(cause: str, effect: str) -> Batch:
    def run(ev: list[MonitorEvent]) -> list[MonitorViolation]:
        first = next((i for i, e in enumerate(ev) if e.name == cause), len(ev))
        return [
            MonitorViolation("P", Reason.EFFECT_BEFORE_CAUSE, e)
            for e in ev[:first]
            if e.name == effect
        ]

    return run


def response_batch(triggers: frozenset[str], response: str, k: int) -> Batch:
    """Trigger i is answered iff a response comes later in the stream, by turn t_i + K.
    Unanswered triggers of one name in one turn with no response between them are one miss."""

    def run(ev: list[MonitorEvent]) -> list[MonitorViolation]:
        found = []
        for i, e in enumerate(ev):
            if e.name not in triggers:
                continue
            later = ev[i + 1 :]
            if any(r.name == response and r.turn_idx <= e.turn_idx + k for r in later):
                continue
            earlier = ev[:i]
            last_response = max(
                (j for j, r in enumerate(earlier) if r.name == response), default=-1
            )
            merged = any(
                (w.name, w.turn_idx) == (e.name, e.turn_idx) for w in earlier[last_response + 1 :]
            )
            if not merged:
                found.append(MonitorViolation("P", Reason.NO_RESPONSE, e))
        return found

    return run


def bounded_batch(
    name: str, fallback: str, turns: int | None, ms: int | None, need_ok: bool
) -> Batch:
    def in_bound(e: MonitorEvent) -> bool:
        return (turns is None or e.turn_idx < turns) and (ms is None or e.t_ms < ms)

    def complete(e: MonitorEvent) -> bool:
        return e.name == name and (not need_ok or e.payload.get("ok") is True)

    def run(ev: list[MonitorEvent]) -> list[MonitorViolation]:
        if any(in_bound(e) and (complete(e) or e.name == fallback) for e in ev):
            return []
        late = next((e for e in ev if complete(e)), None)
        if late is not None:
            return [MonitorViolation("P", Reason.LATE, late)]
        partial = next((e for e in ev if e.name == name), None)
        if partial is not None:
            return [MonitorViolation("P", Reason.INCOMPLETE, partial)]
        return [MonitorViolation("P", Reason.MISSING, None)]

    return run


@st.composite
def monitor_and_batch(draw: st.DrawFn) -> tuple[Callable[[], Monitor], Batch]:
    a, b = draw(st.lists(st.sampled_from(NAMES), min_size=2, max_size=2, unique=True))
    pattern = draw(st.sampled_from(["absence", "precedence", "response", "bounded"]))
    if pattern == "absence":
        return (lambda: AbsenceMonitor("P", a)), absence_batch(a)
    if pattern == "precedence":
        return (lambda: PrecedenceMonitor("P", a, b)), precedence_batch(a, b)
    if pattern == "response":
        others = [n for n in NAMES if n != b]
        triggers = frozenset(draw(st.lists(st.sampled_from(others), min_size=1, unique=True)))
        k = draw(st.integers(1, 3))
        return (lambda: ResponseMonitor("P", triggers, b, k)), response_batch(triggers, b, k)
    turns = draw(st.none() | st.integers(1, 6))
    ms = draw(st.integers(1, 12_000)) if turns is None else draw(st.none() | st.integers(1, 12_000))
    need_ok = draw(st.booleans())
    required: dict[str, JsonValue] = {"ok": True} if need_ok else {}

    def make() -> Monitor:
        return BoundedExistenceMonitor(
            "P", a, within_turns=turns, within_ms=ms, fallback=b, required=required
        )

    return make, bounded_batch(a, b, turns, ms, need_ok)


def _key(v: MonitorViolation) -> tuple[str, tuple[int, int]]:
    return (v.reason.value, v.event.key if v.event else (-1, -1))


@given(monitor_and_batch(), streams())
def test_incremental_equals_batch(
    case: tuple[Callable[[], Monitor], Batch], events: list[MonitorEvent]
) -> None:
    make, batch = case
    monitor = make()
    incremental = [v for e in events for v in monitor.step(e)] + monitor.finish()
    assert sorted(incremental, key=_key) == sorted(batch(events), key=_key)
    assert run_monitor(make(), events) == incremental


@given(monitor_and_batch(), streams())
def test_no_look_ahead(
    case: tuple[Callable[[], Monitor], Batch], events: list[MonitorEvent]
) -> None:
    """Running on any prefix reports, step by step, exactly what the full run reported for
    those steps: no output can depend on an event that has not arrived yet."""
    make, _ = case
    full = make()
    per_step = [full.step(e) for e in events]
    for cut in range(len(events) + 1):
        prefix_monitor = make()
        assert [prefix_monitor.step(e) for e in events[:cut]] == per_step[:cut]


@given(monitor_and_batch(), streams())
def test_every_violation_points_at_an_event_of_the_stream(
    case: tuple[Callable[[], Monitor], Batch], events: list[MonitorEvent]
) -> None:
    make, _ = case
    for violation in run_monitor(make(), events):
        assert violation.event is None or violation.event in events
        assert (violation.event is None) == (violation.reason is Reason.MISSING)
