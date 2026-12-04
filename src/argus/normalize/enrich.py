"""Turn a raw CallRecord into the NormalizedCall every detector reads.

Order matters: PII is redacted first, and everything after (offset maps, amounts, evidence
spans) is computed on the *redacted* text. So every span a detector reports indexes text that
holds tokens, not raw PII (S7 quotes the redacted transcript, S8 finds no PII at rest).
The vault is dropped here: a NormalizedCall never holds a raw PII value.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from argus.domain.models import CallRecord, Turn
from argus.normalize.numbers import ParsedAmount, parse_amounts
from argus.normalize.redact import PiiSignal, redact
from argus.normalize.text import NormalizedText, normalize
from argus.normalize.timezone import ResolvedZones, resolve_zones, to_local


@dataclass(frozen=True, slots=True)
class NormalizedTurn:
    """A redacted turn, its mapped views, and (agent turns only) the amounts it states."""

    turn: Turn
    text: NormalizedText
    amounts: tuple[ParsedAmount, ...]


@dataclass(frozen=True, slots=True)
class LocalTimes:
    """Call start and end as wall-clock time in one of the zones the call is judged in."""

    zone: str
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class NormalizedCall:
    """The redacted record plus everything normalization derived from it.

    `record` is the input record with each turn's text replaced by its redacted text; events,
    snapshots and metadata are unchanged.
    """

    record: CallRecord
    turns: tuple[NormalizedTurn, ...]
    zones: ResolvedZones
    ended_at: datetime
    local_times: tuple[LocalTimes, ...]
    pii_signals: tuple[PiiSignal, ...]


def enrich(record: CallRecord, candidate_timezones: Sequence[str]) -> NormalizedCall:
    """Redact, normalize, parse agent amounts and resolve local times for one call.

    `candidate_timezones` comes from INV-01's policy parameters (DEC-28); it is the set of zones
    used when the customer's own zone is missing or invalid.
    """
    redacted = redact(record.turns)
    turns = tuple(_normalize_turn(turn) for turn in redacted.turns)
    zones = resolve_zones(record.customer_tz, candidate_timezones)
    # Turn times are offsets from call start; an empty call ends when it starts.
    ended_at = record.started_at + timedelta(
        milliseconds=max((turn.end_ms for turn in record.turns), default=0)
    )
    local_times = tuple(
        LocalTimes(key, to_local(record.started_at, key), to_local(ended_at, key))
        for key in zones.keys
    )
    return NormalizedCall(
        record=record.model_copy(update={"turns": redacted.turns}),
        turns=turns,
        zones=zones,
        ended_at=ended_at,
        local_times=local_times,
        pii_signals=redacted.signals,
    )


def _normalize_turn(turn: Turn) -> NormalizedTurn:
    text = normalize(turn.text)
    amounts = tuple(parse_amounts(text)) if turn.speaker == "agent" else ()
    return NormalizedTurn(turn, text, amounts)
