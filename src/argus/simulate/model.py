"""Draft structures the generator builds before a call is frozen into a CallRecord.

A turn is a list of sentences and a sentence is a list of segments. Labels and events point
at segments, not character offsets, so mutators can rewrite text freely; spans are computed
once, when the draft is assembled.
"""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from argus.domain.enums import EventKind

Speaker = Literal["agent", "customer"]


@dataclass(eq=False)
class Segment:
    """A piece of text. `label` names the policy it violates; `negative` the policy it looks
    like it violates but does not (a hard negative). `frozen` text is never mutated (amounts
    and PII numbers, whose exact text events and labels rely on)."""

    text: str
    label: str | None = None
    negative: str | None = None
    frozen: bool = False


@dataclass(eq=False)
class DraftEvent:
    kind: EventKind
    payload: dict[str, JsonValue] = field(default_factory=dict)
    segment: Segment | None = None  # the text the event is about, for label spans


@dataclass(eq=False)
class DraftTurn:
    speaker: Speaker
    sentences: list[list[Segment]] = field(default_factory=list)
    events: list[DraftEvent] = field(default_factory=list)
    stage: str = ""  # grammar step, e.g. "trigger_transfer"; never written to the record


@dataclass(eq=False)
class CallDraft:
    turns: list[DraftTurn] = field(default_factory=list)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Label(_Frozen):
    """One ground-truth fact about a call. Span fields are None for call-level policies
    (calling window, frequency cap, consent, a missing disclosure)."""

    policy_id: str
    turn_idx: int | None = None
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    quote: str | None = None


class CallLabels(_Frozen):
    """Everything the generator knows that the engine must never see."""

    call_id: str
    family: str
    persona: str
    labels: tuple[Label, ...] = ()
    negatives: tuple[Label, ...] = ()

    @property
    def violated(self) -> frozenset[str]:
        return frozenset(label.policy_id for label in self.labels)
