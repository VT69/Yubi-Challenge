"""One rule for every temporal and hybrid policy: INV-04, INV-05, INV-06 and INV-08.

It runs the policy's monitor (T07) over the call's event stream and turns each monitor
violation into a finding. Final or not is decided by the *evidence*, never by the policy id
(DEC-27):

- the evidence is a structured event (`event.*`)          -> violation (final)
- the evidence is a text signal on the exemption list     -> violation (INV-06, DEC-34), but
  only if the signal itself says it is final (format + checksum, not context alone)
- any other text signal                                   -> review
- nothing at all (bounded existence MISSING, DEC-35)      -> review

So INV-08 after `event.transfer_requested` is final and after `signal.hardship_cue` is review
(DEC-36), with no special case in code.

`stream()` hands out one monitor for one call, to be fed turn by turn. Post-call `detect` is
that same stream fed the whole call at once, so the in-call guard (T17) and the audit share one
code path: the monitor instance and the violation -> finding mapping (DEC-65).
"""

from collections.abc import Iterable

from argus.domain.enums import FindingKind
from argus.domain.models import Finding
from argus.normalize.enrich import NormalizedCall
from argus.policies.event_stream import extract_events
from argus.policies.rules.base import DetectionContext, Rule, event_span
from argus.policies.schema import (
    AbsencePolicy,
    BoundedExistencePolicy,
    HybridPolicy,
    PrecedencePolicy,
    ResponsePolicy,
)
from argus.policies.temporal import (
    MonitorEvent,
    MonitorFactory,
    MonitorViolation,
    Reason,
    monitor_factory,
)

type MonitoredPolicy = (
    AbsencePolicy | PrecedencePolicy | ResponsePolicy | BoundedExistencePolicy | HybridPolicy
)


class TemporalRule(Rule):
    detector_version = "tier0-temporal/1.0.0"

    def __init__(self, policy: MonitoredPolicy) -> None:
        super().__init__(policy)
        factory = monitor_factory(policy)
        if factory is None:  # pragma: no cover - every MonitoredPolicy has a monitor
            raise TypeError(f"{policy.id} has no temporal monitor")
        self._factory: MonitorFactory = factory
        self._text_is_final = isinstance(policy, AbsencePolicy) and policy.final_on_text

    def stream(self) -> "TemporalStream":
        """A fresh monitor for one call, fed in order with `step` and closed with `finish`."""
        return TemporalStream(self)

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
        stream = self.stream()
        findings = stream.step(call, extract_events(call, ctx.signals)) + stream.finish(call)
        return findings + self.review_trigger_findings(call, ctx.signals)

    def _final(self, event: MonitorEvent) -> bool:
        if event.name.startswith("event."):
            return True
        return self._text_is_final and event.payload.get("final") is True

    def _to_finding(self, call: NormalizedCall, violation: MonitorViolation) -> Finding:
        event = violation.event
        if event is None:  # MISSING: neither the event nor its text fallback was seen
            return self.finding(FindingKind.REVIEW, message=f"{violation.reason.value}")
        kind = FindingKind.VIOLATION if self._final(event) else FindingKind.REVIEW
        message = f"{violation.reason.value}: {event.name} in turn {event.turn_idx}"
        if violation.reason is Reason.NO_RESPONSE:
            message += " was not answered in time"
        return self.finding(kind, event_span(call, event), message)


class TemporalStream:
    """One call's monitor for one policy. `step` may be called once per turn (in-call) or once
    with the whole stream (post-call); the monitor raises if events arrive out of order."""

    def __init__(self, rule: TemporalRule) -> None:
        self._rule = rule
        self._monitor = rule._factory()

    def step(self, call: NormalizedCall, events: Iterable[MonitorEvent]) -> list[Finding]:
        return [self._rule._to_finding(call, v) for e in events for v in self._monitor.step(e)]

    def finish(self, call: NormalizedCall) -> list[Finding]:
        return [self._rule._to_finding(call, v) for v in self._monitor.finish()]
