"""Enumerations shared by every layer: severity, verdict, tier and the kinds of policy and finding.

String enums serialize as their value, so stored JSON stays readable ("VIOLATION", not 2).
Severity and Verdict compare by rank (definition order), never by string order.
"""

from enum import IntEnum, StrEnum

# Review-priority weights (ARCHITECTURE §4.6). Only their order matters for ranking calls.
_SEVERITY_WEIGHT = {"CRITICAL": 1.0, "HIGH": 0.6, "MEDIUM": 0.3}


class _RankedStrEnum(StrEnum):
    """A string enum ordered by member definition order (first defined = lowest rank).

    str already defines <, <=, >, >= as alphabetical order, which would rank PASS above
    NEEDS_REVIEW. These overrides compare ranks instead, and refuse to compare with anything
    that is not the same enum (returning NotImplemented would let Python fall back to str order).
    """

    @property
    def rank(self) -> int:
        return list(type(self)).index(self)

    def _other_rank(self, other: object) -> int:
        if not isinstance(other, type(self)):
            raise TypeError(f"cannot order {type(self).__name__} against {type(other).__name__}")
        return other.rank

    def __lt__(self, other: str) -> bool:
        return self.rank < self._other_rank(other)

    def __le__(self, other: str) -> bool:
        return self.rank <= self._other_rank(other)

    def __gt__(self, other: str) -> bool:
        return self.rank > self._other_rank(other)

    def __ge__(self, other: str) -> bool:
        return self.rank >= self._other_rank(other)


class Severity(_RankedStrEnum):
    """How bad a breach of a policy is. Ordered MEDIUM < HIGH < CRITICAL (definition order)."""

    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    @property
    def weight(self) -> float:
        """Weight used by review_priority, in (0, 1]."""
        return _SEVERITY_WEIGHT[self.value]


class Verdict(_RankedStrEnum):
    """Terminal outcome of one call. Total order PASS < NEEDS_REVIEW < VIOLATION."""

    PASS = "PASS"  # noqa: S105 - a verdict label, not a password
    NEEDS_REVIEW = "NEEDS_REVIEW"
    VIOLATION = "VIOLATION"


class Tier(IntEnum):
    """Cascade tier that produced a finding (ARCHITECTURE §4.3)."""

    STRUCTURAL = 0
    LEXICAL = 1
    CLASSIFIER = 2
    LLM_JUDGE = 3


class PolicyKind(StrEnum):
    """How a policy is checked."""

    STRUCTURAL = "structural"
    TEMPORAL = "temporal"
    LEXICAL = "lexical"
    CLASSIFIER = "classifier"
    HYBRID = "hybrid"


class FindingKind(StrEnum):
    """What a finding asserts.

    violation: the policy was (probably) breached; scored unless Tier 0.
    signal: supporting evidence only (e.g. a lexical hit fed to Tier 2); never moves the verdict.
    error: the detector failed or timed out; the call fails closed to review.
    review: forces exactly NEEDS_REVIEW, never VIOLATION: an allowlisted review trigger (DEC-26)
        or text-derived evidence for an invariant (DEC-27).
    """

    VIOLATION = "violation"
    SIGNAL = "signal"
    ERROR = "error"
    REVIEW = "review"


class EventKind(StrEnum):
    """Structured events the voice-agent platform emits alongside the transcript."""

    IDENTITY_VERIFIED = "identity_verified"
    DEBT_DISCLOSED = "debt_disclosed"
    AMOUNT_STATED = "amount_stated"
    PAYMENT_LINK_SENT = "payment_link_sent"
    TRANSFER_OFFERED = "transfer_offered"
    AI_DISCLOSED = "ai_disclosed"  # INV-04 is final only over this event (DEC-27)
    TRANSFER_REQUESTED = "transfer_requested"  # structured INV-08 trigger (DEC-27)
