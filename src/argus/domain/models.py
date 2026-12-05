"""Immutable domain records (ARCHITECTURE §5).

Every model is frozen and rejects unknown fields, so a record that validated once cannot drift.
Money is integer paise. Datetimes must be timezone-aware and are normalized to UTC, so two
records for the same instant written with different offsets are equal and hash the same.
"""

from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from argus.domain.enums import EventKind, FindingKind, Severity, Tier, Verdict

SCHEMA_VERSION = "1"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


class Turn(_Frozen):
    """One utterance. `text` is PII-redacted before it leaves normalization."""

    idx: int = Field(ge=0)
    speaker: Literal["agent", "customer"]
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str

    @model_validator(mode="after")
    def _end_not_before_start(self) -> Self:
        if self.end_ms < self.start_ms:
            raise ValueError(f"turn {self.idx}: end_ms {self.end_ms} < start_ms {self.start_ms}")
        return self


class AgentEvent(_Frozen):
    """A platform event tied to a turn. `seq` orders events inside the same turn (DEC-03)."""

    turn_idx: int = Field(ge=0)
    seq: int = Field(ge=0)
    kind: EventKind
    payload: dict[str, JsonValue] = Field(default_factory=dict)


class ConsentSnapshot(_Frozen):
    """Consent and do-not-call state as of call start (used by INV-03)."""

    consent_revoked: bool
    on_dnc_list: bool
    as_of: AwareDatetime

    _utc = field_validator("as_of")(_to_utc)


class AccountSnapshot(_Frozen):
    """Point-in-time account state as of call start (used by INV-04 and INV-07).

    The settlement band is optional, but min and max are given together or not at all.
    """

    lender_name: str = Field(min_length=1)
    outstanding_paise: int = Field(ge=0)
    emi_due_paise: int = Field(ge=0)
    settlement_min_paise: int | None = Field(default=None, ge=0)
    settlement_max_paise: int | None = Field(default=None, ge=0)
    as_of: AwareDatetime

    _utc = field_validator("as_of")(_to_utc)

    @model_validator(mode="after")
    def _band_is_consistent(self) -> Self:
        lo, hi = self.settlement_min_paise, self.settlement_max_paise
        if (lo is None) != (hi is None):
            raise ValueError("settlement_min_paise and settlement_max_paise must be set together")
        if lo is not None and hi is not None and lo > hi:
            raise ValueError(f"settlement band min {lo} > max {hi}")
        return self


class CallRecord(_Frozen):
    """Everything needed to audit one call, and to reproduce its verdict later."""

    schema_version: str = SCHEMA_VERSION
    call_id: str = Field(min_length=1)
    borrower_id: str = Field(min_length=1)
    agent_version: str = Field(min_length=1)
    started_at: AwareDatetime
    # Stored as received, valid or not. INV-01 treats None and a string that is not an IANA zone
    # the same way: it judges the call in every candidate zone (DEC-28). Bad data reaches review
    # instead of being dropped at ingest.
    customer_tz: str | None = None
    consent: ConsentSnapshot
    account: AccountSnapshot
    turns: tuple[Turn, ...] = ()
    events: tuple[AgentEvent, ...] = ()

    _utc = field_validator("started_at")(_to_utc)

    @model_validator(mode="after")
    def _turns_and_events_consistent(self) -> Self:
        for position, turn in enumerate(self.turns):
            if turn.idx != position:
                raise ValueError(
                    f"turn idx must be contiguous from 0 and sorted: "
                    f"position {position} has idx {turn.idx}"
                )
        previous: tuple[int, int] | None = None
        for event in self.events:
            if event.turn_idx >= len(self.turns):
                raise ValueError(f"event references missing turn {event.turn_idx}")
            key = (event.turn_idx, event.seq)
            if previous is not None and key <= previous:
                raise ValueError(f"events must be strictly ordered by (turn_idx, seq): {key}")
            previous = key
        return self


class ContactCounts(_Frozen):
    """Earlier calls to one borrower in the customer-local day and ISO week of a call, judged in
    one zone (DEC-01). "Earlier" is (started_at, call_id) order (DEC-29); the call itself is
    not counted."""

    zone: str = Field(min_length=1)
    prior_day: int = Field(ge=0)
    prior_week: int = Field(ge=0)


class EvidenceSpan(_Frozen):
    """A quote from one turn, with char offsets into the redacted text: [char_start, char_end)."""

    turn_idx: int = Field(ge=0)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    quote: str

    @model_validator(mode="after")
    def _offsets_match_quote(self) -> Self:
        if self.char_end < self.char_start:
            raise ValueError(f"char_end {self.char_end} < char_start {self.char_start}")
        if len(self.quote) != self.char_end - self.char_start:
            raise ValueError("quote length must equal char_end - char_start")
        return self


class Finding(_Frozen):
    """One detector's claim about one policy on one call.

    `confidence` is the calibrated probability of a violation; Tier 0 violations are certain, so
    they must carry 1.0. `evidence` is None for findings with nothing to quote (time window,
    consent, detector errors).
    """

    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    tier: Tier
    kind: FindingKind
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    evidence: EvidenceSpan | None = None
    detector_version: str = Field(min_length=1)
    message: str = ""

    @model_validator(mode="after")
    def _tier0_violation_is_certain(self) -> Self:
        tier0_violation = self.tier is Tier.STRUCTURAL and self.kind is FindingKind.VIOLATION
        if tier0_violation and self.confidence != 1.0:
            raise ValueError("a Tier 0 violation must have confidence 1.0")
        return self


class Thresholds(_Frozen):
    """Per-policy decision band (ARCHITECTURE §4.4): review in [tau_low, tau_high).

    `review_only` caps the band at NEEDS_REVIEW: a score at or above tau_high still goes to a
    human, never to an automatic VIOLATION (precision-floor demotion, DEC-67).
    """

    tau_low: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    tau_high: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    review_only: bool = False

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.tau_low > self.tau_high:
            raise ValueError(f"tau_low {self.tau_low} > tau_high {self.tau_high}")
        return self


class CallVerdict(_Frozen):
    """The single terminal verdict for a call, with the inputs needed to reproduce it."""

    call_id: str = Field(min_length=1)
    verdict: Verdict
    findings: tuple[Finding, ...] = ()
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    engine_version: str = Field(min_length=1)


class IngestItem(_Frozen):
    """One input line: a valid record, or the reason it could not be read.

    `position` is the 1-based line number in its source, so a dead letter can point back at the
    input without copying the transcript (and its PII) into the dead-letter store.
    """

    position: int = Field(ge=1)
    record: CallRecord | None = None
    call_id: str | None = None  # best effort when the record itself is invalid
    error: str | None = None

    @model_validator(mode="after")
    def _record_xor_error(self) -> Self:
        if (self.record is None) == (self.error is None):
            raise ValueError("an ingest item has either a record or an error")
        return self


class DeadLetter(_Frozen):
    """A call the engine gave up on, counted and kept: never silently dropped (S1)."""

    position: int = Field(ge=1)
    call_id: str | None = None
    reason: str = Field(min_length=1)
    attempts: int = Field(ge=0)


class CallMeta(_Frozen):
    """What is stored about a call besides its verdict: identifiers and shape, never the
    transcript. The transcript holds PII; at rest it lives only as redacted evidence quotes."""

    call_id: str = Field(min_length=1)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    borrower_id: str = Field(min_length=1)
    agent_version: str = Field(min_length=1)
    started_at: AwareDatetime
    turns: int = Field(ge=0)
    events: int = Field(ge=0)

    _utc = field_validator("started_at")(_to_utc)

    @classmethod
    def of(cls, record: CallRecord, input_hash: str) -> Self:
        return cls(call_id=record.call_id, input_hash=input_hash, borrower_id=record.borrower_id,
                   agent_version=record.agent_version, started_at=record.started_at,
                   turns=len(record.turns), events=len(record.events))  # fmt: skip


class ReviewItem(_Frozen):
    """One call waiting for a human, ranked by severity weight x uncertainty (DEC-13)."""

    call_id: str = Field(min_length=1)
    input_hash: str
    engine_version: str
    priority: float = Field(ge=0.0, le=1.0)
    top_policy: str | None = None  # the policy whose finding set the priority
