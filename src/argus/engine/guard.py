"""In-call guard (ARCHITECTURE §6): Tiers 0-1 run turn by turn, before an agent utterance is spoken.

For each turn of a call, in order:
1. The call so far (turns 0..i) is normalized, and Tier 1 scans it. Tier 1 and the stateless
   Tier 0 rules (metadata, amounts) are cheap enough to re-run on the prefix; only findings
   not reported on an earlier turn count as new.
2. The temporal and hybrid monitors (INV-04/05/06/08) are NOT re-run: each policy has one
   `TemporalStream` for the whole call, and only turn i's events are fed to it. These are the
   same monitor instances and the same violation -> finding code as the post-call audit.
3. For an agent turn, the guard decides before the text reaches text-to-speech:
   - BLOCK (the utterance is replaced) if a new finding on this turn belongs to a CRITICAL
     policy and is a violation, a review trigger, or a lexical hit scoring >= block_min_score;
     or if a CRITICAL call-level rule (calling window, consent/DNC) already failed: the call
     should not be going on, so every agent turn is blocked.
   - otherwise SPEAK, with any lower-severity findings attached for the post-call audit.
4. At the end of the call the monitors are closed (`finish`): missed deadlines and missing
   disclosures are reported, but nothing can be blocked any more.

The streaming findings are meant to equal the post-call Tier 0-1 findings of the original call;
the test suite checks that (DEC-65). Tier 2 and the judge are post-call only: too slow and not
needed for the 50 ms gate.
"""

import time
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from argus.domain.enums import FindingKind, Severity, Tier
from argus.domain.models import CallRecord, ContactCounts, Finding
from argus.domain.stats import percentile
from argus.engine.stages import Detectors
from argus.normalize.enrich import NormalizedCall, enrich
from argus.policies.event_stream import extract_events
from argus.policies.rules.base import DetectionContext, run_detector
from argus.policies.rules.temporal_rule import TemporalRule, TemporalStream

SAFE_UTTERANCE = "I'm sorry, let me pause here. A colleague from our team will follow up with you."
STREAMED_TIERS = frozenset({Tier.STRUCTURAL, Tier.LEXICAL})

type FindingKey = tuple[str, int, str, str, int | None, int | None, int | None]


def finding_key(finding: Finding) -> FindingKey:
    """What makes two findings the same, for diffing the prefix runs and for comparing the
    stream with the post-call audit."""
    span = finding.evidence
    return (finding.policy_id, int(finding.tier), finding.kind.value, finding.message,
            span.turn_idx if span else None, span.char_start if span else None,
            span.char_end if span else None)  # fmt: skip


@dataclass(frozen=True, slots=True)
class TurnDecision:
    """One turn as the guard saw it. `original` and `spoken` are the redacted texts."""

    turn_idx: int
    speaker: str
    start_ms: int
    original: str
    spoken: str
    blocked: bool
    reasons: tuple[str, ...]
    findings: tuple[Finding, ...]
    latency_ms: float


@dataclass(frozen=True, slots=True)
class GuardReplay:
    call_id: str
    turns: tuple[TurnDecision, ...]
    end_of_call: tuple[Finding, ...]  # from closing the monitors: reported, never blockable
    budget_ms: float
    findings: tuple[Finding, ...] = field(default=())  # everything the stream reported

    @property
    def blocked_turns(self) -> list[int]:
        return [t.turn_idx for t in self.turns if t.blocked]

    def latency_summary(self) -> dict[str, float | int | None]:
        """Guard latency over agent turns, the ones it gates."""
        values = [t.latency_ms for t in self.turns if t.speaker == "agent"]
        p50, p95 = percentile(values, 50), percentile(values, 95)
        return {"agent_turns": len(values), "p50_ms": p50, "p95_ms": p95,
                "max_ms": max(values, default=None), "budget_ms": self.budget_ms,
                "over_budget": sum(1 for v in values if v > self.budget_ms)}  # fmt: skip


class InCallGuard:
    def __init__(
        self, detectors: Detectors, budget_ms: float = 50.0, block_min_score: float = 0.5
    ) -> None:
        self.detectors, self.budget_ms, self.block_min_score = detectors, budget_ms, block_min_score
        self._temporal = {pid: d for pid, d in detectors.tier0.items()
                          if isinstance(d, TemporalRule)}  # fmt: skip
        self._stateless = {pid: d for pid, d in detectors.tier0.items()
                           if not isinstance(d, TemporalRule)}  # fmt: skip

    def replay(self, record: CallRecord, contacts: tuple[ContactCounts, ...] | None) -> GuardReplay:
        streams = {pid: rule.stream() for pid, rule in sorted(self._temporal.items())}
        seen: Counter[FindingKey] = Counter()
        decisions: list[TurnDecision] = []
        reported: list[Finding] = []
        halted: list[str] = []  # reasons a CRITICAL call-level rule gave
        call: NormalizedCall | None = None
        for turn in record.turns:
            started = time.perf_counter_ns()
            call = enrich(_prefix(record, turn.idx), self.detectors.candidate_zones)
            new = self._turn_findings(call, turn.idx, contacts, streams, seen)
            reported += new
            halted += [f"{f.policy_id}: {f.message}" for f in new if _halts(f)]
            reasons: list[str] = []
            if turn.speaker == "agent":
                reasons = [*halted, *(f"{f.policy_id}: {f.message}" for f in new
                                      if self._blocks(f, turn.idx))]  # fmt: skip
            latency = (time.perf_counter_ns() - started) / 1e6
            text = call.record.turns[turn.idx].text  # redacted: a replay never shows raw PII
            decisions.append(TurnDecision(
                turn.idx, turn.speaker, turn.start_ms, text,
                SAFE_UTTERANCE if reasons else text, bool(reasons),
                tuple(dict.fromkeys(reasons)), tuple(new), round(latency, 3)))  # fmt: skip
        end: list[Finding] = []
        if call is not None:
            for stream in streams.values():
                end += stream.finish(call)
        return GuardReplay(record.call_id, tuple(decisions), tuple(end), self.budget_ms,
                           tuple(reported + end))  # fmt: skip

    def _turn_findings(
        self,
        call: NormalizedCall,
        turn_idx: int,
        contacts: tuple[ContactCounts, ...] | None,
        streams: dict[str, TemporalStream],
        seen: Counter[FindingKey],
    ) -> list[Finding]:
        tier1 = self.detectors.tier1.scan(call)
        ctx = DetectionContext(contacts=contacts, signals=tier1.signals)
        events = [e for e in extract_events(call, tier1.signals) if e.turn_idx == turn_idx]
        prefix: list[Finding] = list(tier1.findings)
        for _, detector in sorted(self._stateless.items()):
            prefix += run_detector(detector, call, ctx)
        for _, rule in sorted(self._temporal.items()):
            prefix += rule.review_trigger_findings(call, tier1.signals)
        new = _unseen(prefix, seen)
        for stream in streams.values():
            new += stream.step(call, events)  # only this turn's events: monitor state carries
        return new

    def _blocks(self, finding: Finding, turn_idx: int) -> bool:
        if finding.severity is not Severity.CRITICAL:
            return False
        if finding.evidence is None or finding.evidence.turn_idx != turn_idx:
            return False
        if finding.kind in {FindingKind.VIOLATION, FindingKind.REVIEW, FindingKind.ERROR}:
            return True
        return finding.kind is FindingKind.SIGNAL and finding.confidence >= self.block_min_score


def _prefix(record: CallRecord, last: int) -> CallRecord:
    """The call as known when turn `last` is about to be spoken: no later turns or events."""
    turns = record.turns[: last + 1]
    events = tuple(e for e in record.events if e.turn_idx <= last)
    return record.model_copy(update={"turns": turns, "events": events})


def _unseen(findings: Iterable[Finding], seen: Counter[FindingKey]) -> list[Finding]:
    """Findings beyond those already reported (a multiset: the same finding twice counts twice)."""
    current: Counter[FindingKey] = Counter()
    new = []
    for finding in findings:
        key = finding_key(finding)
        current[key] += 1
        if current[key] > seen[key]:
            new.append(finding)
    seen |= current
    return new


def _halts(finding: Finding) -> bool:
    """A call-level CRITICAL violation (no turn evidence): the call itself must not go on."""
    return (finding.severity is Severity.CRITICAL and finding.kind is FindingKind.VIOLATION
            and finding.evidence is None)  # fmt: skip


def streamed_part(findings: Sequence[Finding]) -> Counter[FindingKey]:
    """The Tier 0-1 findings of a post-call verdict, in the form the stream is compared on."""
    return Counter(finding_key(f) for f in findings if f.tier in STREAMED_TIERS)
