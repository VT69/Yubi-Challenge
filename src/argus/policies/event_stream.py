"""Event extraction contract: a NormalizedCall (+ detector signals) -> one ordered stream.

Tie-break rule, inside one turn, in this order:

1. `turn.start`: one per turn, even a turn with no events, so deadline monitors see every
   turn go by.
2. Agent events (`event.<kind>`), in their recorded `seq` order (DEC-03). The platform knows
   the order it did things in, so "identity_verified then debt_disclosed" in one turn is
   exactly as recorded, never guessed.
3. Text signals (`signal.<name>`), by character offset in the turn, then by name.

Signals go after events because a text match has no clock of its own: it is evidence that
something was *said* in the turn, not when in the turn. No shipped policy pairs an event with
a signal in a precedence check, which is the only place this choice could change a verdict
(DEC-46). After the tie-break, each item's `seq` is renumbered 0, 1, 2... inside its turn, so
(turn_idx, seq) is strictly increasing. `t_ms` is the turn's `start_ms`, or the latest earlier
turn start if turns overlap, so time never runs backwards along a stream.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from pydantic import JsonValue

from argus.normalize.enrich import NormalizedCall
from argus.normalize.redact import PiiSignal
from argus.policies.temporal import TURN_START, MonitorEvent

AGENT_PII = "signal.agent_pii"  # INV-06's monitored signal


@dataclass(frozen=True, slots=True)
class TextSignal:
    """A detector's finding in one turn's (redacted) text, before it gets a stream position."""

    name: str
    turn_idx: int
    start: int
    payload: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name.startswith("signal."):
            raise ValueError(f"signal names start with 'signal.', got {self.name!r}")


def pii_text_signals(signals: Iterable[PiiSignal]) -> list[TextSignal]:
    """Normalization's PII findings as `signal.agent_pii`. Only the token, never the number."""
    return [
        TextSignal(
            AGENT_PII,
            s.turn_idx,
            s.start,
            {"kind": s.kind.value, "token": s.token, "end": s.end, "final": s.final},
        )
        for s in signals
    ]


def extract_events(call: NormalizedCall, signals: Iterable[TextSignal] = ()) -> list[MonitorEvent]:
    """The call's ordered event stream: turn markers, agent events, then normalization's PII
    signals plus any detector `signals`, with the tie-break above."""
    turns = call.record.turns
    by_turn: list[list[tuple[str, Mapping[str, JsonValue]]]] = [[(TURN_START, {})] for _ in turns]
    for event in call.record.events:  # already strictly ordered by (turn_idx, seq)
        by_turn[event.turn_idx].append((f"event.{event.kind.value}", event.payload))
    text = [*pii_text_signals(call.pii_signals), *signals]
    for signal in sorted(text, key=lambda s: (s.turn_idx, s.start, s.name)):
        if not 0 <= signal.turn_idx < len(turns):
            raise ValueError(f"{signal.name} points at turn {signal.turn_idx} of {len(turns)}")
        by_turn[signal.turn_idx].append((signal.name, {**signal.payload, "start": signal.start}))
    stream: list[MonitorEvent] = []
    clock = 0
    for turn, items in zip(turns, by_turn, strict=True):
        clock = max(clock, turn.start_ms)  # barge-in can overlap turns; the clock never rewinds
        stream += [MonitorEvent(n, turn.idx, seq, clock, p) for seq, (n, p) in enumerate(items)]
    return stream
