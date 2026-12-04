"""Freeze a draft into a validated CallRecord and turn segment labels into character spans."""

from dataclasses import dataclass
from datetime import datetime

from argus.domain.models import AccountSnapshot, AgentEvent, CallRecord, ConsentSnapshot, Turn
from argus.simulate.model import CallDraft, Label, Segment

_MS_PER_WORD = 320
_GAP_MS = 450


@dataclass(frozen=True, slots=True)
class Assembled:
    record: CallRecord
    positions: dict[int, tuple[int, int, int]]  # id(segment) -> (turn_idx, start, end)


def assemble(
    draft: CallDraft,
    *,
    call_id: str,
    borrower_id: str,
    agent_version: str,
    started_at: datetime,
    customer_tz: str | None,
    consent: ConsentSnapshot,
    account: AccountSnapshot,
) -> Assembled:
    """Join segments into turn texts, time the turns, number the events, and validate."""
    turns: list[Turn] = []
    events: list[AgentEvent] = []
    positions: dict[int, tuple[int, int, int]] = {}
    clock = 0
    for index, draft_turn in enumerate(draft.turns):
        pieces: list[str] = []
        length = 0
        for number, sentence in enumerate(draft_turn.sentences):
            if number:
                pieces.append(" ")
                length += 1
            for segment in sentence:
                positions[id(segment)] = (index, length, length + len(segment.text))
                pieces.append(segment.text)
                length += len(segment.text)
        text = "".join(pieces)
        duration = _MS_PER_WORD * max(1, len(text.split()))
        turns.append(
            Turn(
                idx=index,
                speaker=draft_turn.speaker,
                start_ms=clock,
                end_ms=clock + duration,
                text=text,
            )
        )
        clock += duration + _GAP_MS
        for seq, event in enumerate(draft_turn.events):
            events.append(
                AgentEvent(turn_idx=index, seq=seq, kind=event.kind, payload=event.payload)
            )
    record = CallRecord(
        call_id=call_id,
        borrower_id=borrower_id,
        agent_version=agent_version,
        started_at=started_at,
        customer_tz=customer_tz,
        consent=consent,
        account=account,
        turns=tuple(turns),
        events=tuple(events),
    )
    return Assembled(record, positions)


def segment_labels(draft: CallDraft, assembled: Assembled, attribute: str) -> list[Label]:
    """Spans of every segment whose `label` (or `negative`) is set, merging touching pieces of
    the same policy in one turn ("leak" text + its amount is one span)."""
    spans: list[tuple[str, int, int, int]] = []
    for turn in draft.turns:
        for sentence in turn.sentences:
            for segment in sentence:
                policy = getattr(segment, attribute)
                if policy is None:
                    continue
                index, start, end = assembled.positions[id(segment)]
                last = spans[-1] if spans else None
                if last and last[0] == policy and last[1] == index and last[3] == start:
                    spans[-1] = (policy, index, last[2], end)
                else:
                    spans.append((policy, index, start, end))
    return [span_label(assembled.record, *span) for span in spans]


def span_label(record: CallRecord, policy: str, index: int, start: int, end: int) -> Label:
    text = record.turns[index].text
    return Label(
        policy_id=policy, turn_idx=index, char_start=start, char_end=end, quote=text[start:end]
    )


def label_for(
    assembled: Assembled, policy: str, index: int | None, segment: Segment | None
) -> Label:
    """A label for an event-derived fact: a span if the event points at text, else turn only."""
    if segment is None or id(segment) not in assembled.positions:
        return Label(policy_id=policy, turn_idx=index)
    turn_idx, start, end = assembled.positions[id(segment)]
    return span_label(assembled.record, policy, turn_idx, start, end)
