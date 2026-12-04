"""Incremental temporal runtime monitors (ARCHITECTURE §4.2).

Four specification patterns (Dwyer et al.), each a tiny state machine fed one event at a time:

- Absence(E): E never happens.
- Precedence(C, E): E only after C.
- Response(T, R, K): after a trigger in turn t, a response by turn t + K.
- BoundedExistence(E, N turns and/or M ms): E within the bound.

A monitor never sees a future event: `step` gets one event and may report violations about it
or about deadlines it has passed; `finish` reports what only the end of the call can settle.
Feeding a call event by event (in-call) or all at once (post-call) gives the same answer,
because post-call evaluation is just the same loop.

State is O(1) in the length of the call: flags and, for Response, at most one waiting
obligation per (turn, trigger name) inside the K-turn window, a bound set by the policy.
"""

import enum
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Protocol

from pydantic import JsonValue

from argus.errors import MonitorOrderError
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import (
    AbsencePolicy,
    BoundedExistencePolicy,
    HybridPolicy,
    Policy,
    PrecedencePolicy,
    ResponsePolicy,
)

TURN_START = "turn.start"  # one per turn, first in the turn: the monitors' clock


@dataclass(frozen=True, slots=True)
class MonitorEvent:
    """One item of a call's event stream.

    `name` is a policy reference (`event.<kind>`, `signal.<name>`) or `turn.start`. `seq` is the
    position inside the turn after the tie-break of `event_stream.extract_events`, so
    (turn_idx, seq) is strictly increasing along a stream. `t_ms` is the turn's start offset.
    """

    name: str
    turn_idx: int
    seq: int
    t_ms: int
    payload: Mapping[str, JsonValue] = field(default_factory=dict)

    @property
    def key(self) -> tuple[int, int]:
        return (self.turn_idx, self.seq)


class Reason(enum.StrEnum):
    OCCURRED = "occurred"  # absence: the event happened
    EFFECT_BEFORE_CAUSE = "effect_before_cause"  # precedence
    NO_RESPONSE = "no_response"  # response: the deadline passed, or the call ended
    LATE = "late"  # bounded existence: the event came after the bound
    INCOMPLETE = "incomplete"  # bounded existence: the event lacked a required payload value
    MISSING = "missing"  # bounded existence: no event and no fallback signal at all


@dataclass(frozen=True, slots=True)
class MonitorViolation:
    """What went wrong, and the event that proves it (None only for MISSING)."""

    policy_id: str
    reason: Reason
    event: MonitorEvent | None


class Monitor(Protocol):
    policy_id: str

    def step(self, event: MonitorEvent) -> list[MonitorViolation]: ...

    def finish(self) -> list[MonitorViolation]: ...


class _Ordered:
    """Shared guard: events strictly in (turn_idx, seq) order, and nothing after finish()."""

    def __init__(self, policy_id: str) -> None:
        self.policy_id = policy_id
        self._last: tuple[int, int] | None = None
        self._finished = False

    def _accept(self, event: MonitorEvent) -> None:
        if self._finished:
            raise MonitorOrderError(f"{self.policy_id}: event after finish()")
        if self._last is not None and event.key <= self._last:
            raise MonitorOrderError(f"{self.policy_id}: {event.key} after {self._last}")
        self._last = event.key

    def _close(self) -> None:
        if self._finished:
            raise MonitorOrderError(f"{self.policy_id}: finish() called twice")
        self._finished = True

    def _violation(self, reason: Reason, event: MonitorEvent | None) -> MonitorViolation:
        return MonitorViolation(self.policy_id, reason, event)


class AbsenceMonitor(_Ordered):
    """Every occurrence of `event` is a violation. No state beyond the order guard."""

    def __init__(self, policy_id: str, event: str) -> None:
        super().__init__(policy_id)
        self.event = event

    def step(self, event: MonitorEvent) -> list[MonitorViolation]:
        self._accept(event)
        return [self._violation(Reason.OCCURRED, event)] if event.name == self.event else []

    def finish(self) -> list[MonitorViolation]:
        self._close()
        return []


class PrecedenceMonitor(_Ordered):
    """Every `effect` before the first `cause` is a violation. State: one flag."""

    def __init__(self, policy_id: str, cause: str, effect: str) -> None:
        super().__init__(policy_id)
        self.cause, self.effect = cause, effect
        self._cause_seen = False

    def step(self, event: MonitorEvent) -> list[MonitorViolation]:
        self._accept(event)
        if event.name == self.cause:
            self._cause_seen = True
        elif event.name == self.effect and not self._cause_seen:
            return [self._violation(Reason.EFFECT_BEFORE_CAUSE, event)]
        return []

    def finish(self) -> list[MonitorViolation]:
        self._close()
        return []


class ResponseMonitor(_Ordered):
    """A trigger in turn t must be followed (later in the stream) by `response` by turn t + K.

    A response answers every waiting trigger. Triggers of one name in one turn that are waiting
    together share one obligation, so at most K + 1 turns x |triggers| obligations wait at once.
    The deadline is checked on every event, and `turn.start` makes sure one arrives each turn.
    """

    def __init__(
        self, policy_id: str, triggers: Iterable[str], response: str, within_turns: int
    ) -> None:
        super().__init__(policy_id)
        self.triggers, self.response, self.within_turns = (
            frozenset(triggers),
            response,
            within_turns,
        )
        self._waiting: list[MonitorEvent] = []  # in stream order, so deadlines are sorted

    def step(self, event: MonitorEvent) -> list[MonitorViolation]:
        self._accept(event)
        expired = [w for w in self._waiting if w.turn_idx + self.within_turns < event.turn_idx]
        self._waiting = self._waiting[len(expired) :]
        found = [self._violation(Reason.NO_RESPONSE, w) for w in expired]
        if event.name == self.response:
            self._waiting.clear()
        elif event.name in self.triggers and not any(
            (w.turn_idx, w.name) == (event.turn_idx, event.name) for w in self._waiting
        ):
            self._waiting.append(event)
        return found

    def finish(self) -> list[MonitorViolation]:
        self._close()
        found = [self._violation(Reason.NO_RESPONSE, w) for w in self._waiting]
        self._waiting.clear()
        return found


class BoundedExistenceMonitor(_Ordered):
    """`event` (or the `fallback` signal) inside the bound: turn_idx < N and/or t_ms < M.

    Both bounds are half-open, like the calling window. With both set, both must hold.
    `required` payload values (e.g. lender_named: true) must be present for the event to count.
    DEC-35 outcomes: LATE (final) as soon as a complete event arrives after the bound;
    INCOMPLETE or MISSING (review-level) at finish().
    """

    def __init__(
        self,
        policy_id: str,
        event: str,
        *,
        within_turns: int | None = None,
        within_ms: int | None = None,
        fallback: str | None = None,
        required: Mapping[str, JsonValue] | None = None,
    ) -> None:
        super().__init__(policy_id)
        if within_turns is None and within_ms is None:
            raise ValueError("bounded existence needs within_turns, within_ms or both")
        self.event, self.fallback = event, fallback
        self.within_turns, self.within_ms = within_turns, within_ms
        self.required = dict(required or {})
        self._satisfied = False
        self._late = False
        self._incomplete: MonitorEvent | None = None

    def _in_bound(self, event: MonitorEvent) -> bool:
        turns_ok = self.within_turns is None or event.turn_idx < self.within_turns
        return turns_ok and (self.within_ms is None or event.t_ms < self.within_ms)

    def step(self, event: MonitorEvent) -> list[MonitorViolation]:
        self._accept(event)
        if self._satisfied or self._late:
            return []
        if event.name == self.event:
            if any(event.payload.get(k) != v for k, v in self.required.items()):
                self._incomplete = self._incomplete or event
            elif self._in_bound(event):
                self._satisfied = True
            else:
                self._late = True
                return [self._violation(Reason.LATE, event)]
        elif event.name == self.fallback and self._in_bound(event):
            self._satisfied = True
        return []

    def finish(self) -> list[MonitorViolation]:
        self._close()
        if self._satisfied or self._late:
            return []
        if self._incomplete is not None:
            return [self._violation(Reason.INCOMPLETE, self._incomplete)]
        return [self._violation(Reason.MISSING, None)]


def run_monitor(monitor: Monitor, events: Iterable[MonitorEvent]) -> list[MonitorViolation]:
    """Post-call evaluation: the in-call loop run to the end."""
    found = [v for event in events for v in monitor.step(event)]
    return found + monitor.finish()


# ------------------------------------------------------------------ factory

MonitorFactory = Callable[[], Monitor]

# Policy params that translate into payload requirements on the monitored event.
_PAYLOAD_REQUIREMENTS: Mapping[str, tuple[str, JsonValue]] = {
    "require_lender_name": ("lender_named", True),  # INV-04, DEC-35
}


def monitor_factory(policy: Policy) -> MonitorFactory | None:
    """A fresh-monitor factory for a temporal or hybrid policy; None for any other kind.

    Monitors hold per-call state, so the engine compiles factories once per pack and calls one
    per call.
    """
    if isinstance(policy, AbsencePolicy):
        return partial(AbsenceMonitor, policy.id, policy.event)
    if isinstance(policy, PrecedencePolicy):
        return partial(PrecedenceMonitor, policy.id, policy.cause, policy.effect)
    if isinstance(policy, ResponsePolicy):
        return partial(
            ResponseMonitor, policy.id, (policy.trigger,), policy.response, policy.within_turns
        )
    if isinstance(policy, HybridPolicy):
        return partial(
            ResponseMonitor, policy.id, policy.triggers, policy.response, policy.within_turns
        )
    if isinstance(policy, BoundedExistencePolicy):
        required = {
            key: value
            for param, (key, value) in _PAYLOAD_REQUIREMENTS.items()
            if policy.params.get(param) is True
        }
        return partial(
            BoundedExistenceMonitor,
            policy.id,
            policy.event,
            within_turns=policy.within_turns,
            within_ms=policy.within_ms,
            fallback=policy.text_fallback,
            required=required,
        )
    return None


def monitor_factories(registry: PolicyRegistry) -> dict[str, MonitorFactory]:
    """Factories for every temporal and hybrid policy in the pack, keyed by policy id."""
    factories = {pid: monitor_factory(policy) for pid, policy in registry.items()}
    return {pid: factory for pid, factory in factories.items() if factory is not None}
