"""The Detector port, the per-call DetectionContext, and helpers every Tier 0 rule shares.

The Detector protocol lives here rather than in `domain/ports.py` (DEC-02) because its signature
names NormalizedCall, and `domain` may not import `normalize` (DEC-48).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from argus.domain.enums import FindingKind, Tier
from argus.domain.models import ContactCounts, EvidenceSpan, Finding
from argus.normalize.enrich import NormalizedCall
from argus.policies.event_stream import TextSignal
from argus.policies.schema import Policy
from argus.policies.temporal import MonitorEvent


@dataclass(frozen=True, slots=True)
class DetectionContext:
    """Everything a rule needs beyond the call itself, filled in by the engine.

    `contacts`: INV-02 counts per zone the call is judged in (DEC-01); None if the engine has no
    frequency state, which INV-02 reports as an error (DEC-32).
    `signals`: text signals from Tiers 1-2 (INV-04 template matches, INV-08 semantic triggers,
    review triggers). Until T09 they are injected by the caller.
    """

    contacts: tuple[ContactCounts, ...] | None = None
    signals: tuple[TextSignal, ...] = ()


class Detector(Protocol):
    policy: Policy

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]: ...


class Rule:
    """Base for Tier 0 rules: builds findings stamped with the policy's id@version."""

    detector_version = "tier0/1.0.0"

    def __init__(self, policy: Policy) -> None:
        self.policy = policy

    def finding(
        self, kind: FindingKind, evidence: EvidenceSpan | None = None, message: str = ""
    ) -> Finding:
        # Tier 0 is certain about what it reports: a violation, a review it must ask for, an
        # error it hit. So every Tier 0 finding carries confidence 1.0 (DEC-11).
        return Finding(
            policy_id=self.policy.id,
            policy_version=self.policy.version,
            tier=Tier.STRUCTURAL,
            kind=kind,
            severity=self.policy.severity,
            confidence=1.0,
            evidence=evidence,
            detector_version=self.detector_version,
            message=message,
        )

    def review_trigger_findings(
        self, call: NormalizedCall, signals: Iterable[TextSignal]
    ) -> list[Finding]:
        """Allowlisted review triggers (DEC-26): each matching signal forces NEEDS_REVIEW."""
        allowed = set(self.policy.review_triggers)
        return [
            self.finding(
                FindingKind.REVIEW,
                signal_span(call, s.turn_idx, s.start, s.payload.get("end")),
                f"review trigger {s.name}",
            )
            for s in signals
            if s.name in allowed
        ]


def turn_span(call: NormalizedCall, turn_idx: int) -> EvidenceSpan:
    """The whole (redacted) turn: evidence for an event, which has no character offsets."""
    text = call.record.turns[turn_idx].text
    return EvidenceSpan(turn_idx=turn_idx, char_start=0, char_end=len(text), quote=text)


def signal_span(call: NormalizedCall, turn_idx: int, start: int, end: object) -> EvidenceSpan:
    """The signal's own span if it has a valid end offset, else its whole turn."""
    text = call.record.turns[turn_idx].text
    if isinstance(end, int) and 0 <= start <= end <= len(text):
        return EvidenceSpan(
            turn_idx=turn_idx, char_start=start, char_end=end, quote=text[start:end]
        )
    return turn_span(call, turn_idx)


def event_span(call: NormalizedCall, event: MonitorEvent) -> EvidenceSpan:
    start = event.payload.get("start")
    if isinstance(start, int):
        return signal_span(call, event.turn_idx, start, event.payload.get("end"))
    return turn_span(call, event.turn_idx)


def run_detector(detector: Detector, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
    """Fail closed: a rule that raises yields an error finding (NEEDS_REVIEW), never a PASS."""
    try:
        return detector.detect(call, ctx)
    except Exception as exc:  # any failure must become a finding, never a crash or a PASS
        policy = detector.policy
        return [
            Finding(
                policy_id=policy.id,
                policy_version=policy.version,
                tier=Tier.STRUCTURAL,
                kind=FindingKind.ERROR,
                severity=policy.severity,
                confidence=1.0,
                detector_version=Rule.detector_version,
                message=f"{type(exc).__name__}: rule failed",
            )
        ]
