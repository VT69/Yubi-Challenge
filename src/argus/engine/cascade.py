"""The per-call cascade: rules stage -> classifier stage -> judge (if uncertain) -> decide.

The two CPU stages run in the process pool, each under its own timeout. A stage that times out
becomes ERROR findings for the policies it covers, so the call goes to NEEDS_REVIEW (fail
closed). A worker process cannot be pre-empted mid-stage: the timeout frees the call, and the
stuck process finishes in the background. Infrastructure failures (a broken pool) propagate to
the partition worker, which retries and finally dead-letters the call.

`on_latency(stage, seconds)` is told how long each stage took (rules, classifier, judge, and
the whole call). It feeds metrics only: a timing never reaches a verdict, so verdicts stay
deterministic (S5).
"""

import asyncio
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Executor
from dataclasses import dataclass
from typing import TypeVar

from argus.detectors.llm.tier3 import JudgeSettings, build_request, escalate
from argus.domain.canonical import input_hash
from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Tier
from argus.domain.models import CallRecord, CallVerdict, ContactCounts, Finding, Thresholds
from argus.engine.stages import Detectors, RulesOutput, errors, run_classifier, run_rules
from argus.policies.schema import ClassifierPolicy, Policy

T = TypeVar("T")
LatencyObserver = Callable[[str, float], None]


def ignore_latency(stage: str, seconds: float) -> None:
    """The default latency observer."""


@dataclass(frozen=True, slots=True)
class Timeouts:
    rules_s: float = 30.0
    classifier_s: float = 30.0


def finding_order(finding: Finding) -> tuple[object, ...]:
    """A total order on findings, so a verdict's findings do not depend on scheduling."""
    span = finding.evidence
    where = (span.turn_idx, span.char_start, span.char_end) if span else (-1, -1, -1)
    return (finding.policy_id, int(finding.tier), finding.kind.value, where, finding.message,
            finding.confidence, finding.detector_version)  # fmt: skip


class Cascade:
    def __init__(
        self,
        detectors: Detectors,
        thresholds: Mapping[str, Thresholds],
        engine_version: str,
        *,
        executor: Executor | None = None,
        judge: JudgeSettings | None = None,
        timeouts: Timeouts = Timeouts(),  # frozen, so one shared default is safe
        on_latency: LatencyObserver = ignore_latency,
    ) -> None:
        self.detectors, self.thresholds = detectors, thresholds
        self.engine_version = engine_version
        self._executor, self._judge, self._timeouts = executor, judge, timeouts
        self.on_latency = on_latency

    async def evaluate(
        self, record: CallRecord, contacts: tuple[ContactCounts, ...]
    ) -> CallVerdict:
        started = time.perf_counter_ns()
        registry = self.detectors.registry
        rules = await self._stage("rules", run_rules, (record, contacts), self._timeouts.rules_s)
        if rules is None:
            message = f"rules stage timed out after {self._timeouts.rules_s:g}s"
            rules = RulesOutput(None, tuple(errors(registry, self.detectors.rules_ids,
                                                   Tier.STRUCTURAL, message)), {})  # fmt: skip
        findings = list(rules.findings)
        if rules.call is None:
            message = "tier 2 skipped: the call could not be normalized"
            findings += errors(registry, self.detectors.classifier_ids, Tier.CLASSIFIER, message)
        else:
            scored = await self._stage(
                "classifier", run_classifier, (rules.call,), self._timeouts.classifier_s
            )
            if scored is None:
                message = f"classifier stage timed out after {self._timeouts.classifier_s:g}s"
                scored = tuple(errors(registry, self.detectors.classifier_ids, Tier.CLASSIFIER,
                                      message))  # fmt: skip
            findings += scored
            findings += await self._judge_uncertain(rules, scored)
        findings.sort(key=finding_order)
        self.on_latency("call", (time.perf_counter_ns() - started) / 1e9)
        return CallVerdict(
            call_id=record.call_id,
            verdict=decide(findings, self.thresholds),
            findings=tuple(findings),
            input_hash=input_hash(record),
            engine_version=self.engine_version,
        )

    async def _stage(
        self, name: str, fn: Callable[..., T], args: tuple[object, ...], timeout_s: float
    ) -> T | None:
        """Run a stage in the pool (or inline without one). None means it timed out."""
        started = time.perf_counter_ns()
        try:
            if self._executor is None:
                return fn(*args)
            future = asyncio.get_running_loop().run_in_executor(self._executor, fn, *args)
            try:
                return await asyncio.wait_for(future, timeout=timeout_s)
            except TimeoutError:
                return None
        finally:
            self.on_latency(name, (time.perf_counter_ns() - started) / 1e9)

    async def _judge_uncertain(
        self, rules: RulesOutput, scored: tuple[Finding, ...]
    ) -> list[Finding]:
        """Tier 3 sees only scores in [tau_low, tau_high) of policies that allow a judge."""
        if self._judge is None or rules.call is None:
            return []
        added: list[Finding] = []
        for finding in scored:
            policy = self.detectors.registry[finding.policy_id]
            if not needs_judge(finding, policy, self.thresholds.get(finding.policy_id)):
                continue
            if not isinstance(policy, ClassifierPolicy) or finding.evidence is None:
                continue  # unreachable after needs_judge; narrows the types for mypy
            quotes = rules.quotes.get(policy.id, ())
            turn = finding.evidence.turn_idx
            request = build_request(rules.call, policy, turn, finding.confidence, quotes)
            started = time.perf_counter_ns()
            added += await escalate(self._judge, request, policy)
            self.on_latency("judge", (time.perf_counter_ns() - started) / 1e9)
        return added


def needs_judge(finding: Finding, policy: Policy, cut: Thresholds | None) -> bool:
    """The Tier 3 routing rule: a scored finding in [tau_low, tau_high) of a policy that allows
    a judge, with a turn to quote. `argus bench` counts escalations with this same function."""
    return (
        isinstance(policy, ClassifierPolicy)
        and policy.llm_judge
        and cut is not None
        and finding.kind is FindingKind.VIOLATION
        and cut.tau_low <= finding.confidence < cut.tau_high
        and finding.evidence is not None
    )
