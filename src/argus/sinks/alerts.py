"""Alerts for CRITICAL violations: one JSON line per policy that convicted a call.

An alert fires for a finding that by itself forces VIOLATION (the same `finding_verdict` the
decision function uses) on a CRITICAL policy. A CRITICAL score that only reached the review
band is not an alert; it is in the review queue.

Alerts hang off the repository's commit (RepositoryObserver), so a replay, which inserts
nothing, raises nothing (DEC-30). Crash recovery can re-announce a verdict: delivery is
at-least-once, and `alert_id` lets a consumer drop the repeat.

No PII: an alert carries ids, the policy and the evidence location, never the quote.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from argus.domain.decision import finding_verdict
from argus.domain.enums import Severity, Verdict
from argus.domain.models import CallVerdict, DeadLetter, Finding, Thresholds


def critical_violations(
    verdict: CallVerdict, thresholds: Mapping[str, Thresholds]
) -> list[Finding]:
    return [
        f
        for f in verdict.findings
        if f.severity is Severity.CRITICAL and finding_verdict(f, thresholds) is Verdict.VIOLATION
    ]


class JsonlAlertSink:
    def __init__(self, path: Path, thresholds: Mapping[str, Thresholds]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = path.open("a", encoding="utf-8")
        self._thresholds = thresholds
        self.raised = 0

    def committed(self, verdict: CallVerdict, chain_seq: int) -> None:
        for finding in critical_violations(verdict, self._thresholds):
            self._write(_alert(verdict, finding, chain_seq))

    def dead_lettered(self, letter: DeadLetter) -> None:
        """Dead letters are operational, not policy alerts: they are counted in the metrics."""

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.close()

    def _write(self, alert: dict[str, Any]) -> None:
        line = json.dumps(alert, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self._handle.write(line + "\n")
        self._handle.flush()
        self.raised += 1


def _alert(verdict: CallVerdict, finding: Finding, chain_seq: int) -> dict[str, Any]:
    span = finding.evidence
    return {
        "alert_id": f"{verdict.call_id}:{verdict.input_hash[:16]}:{finding.policy_id}",
        "call_id": verdict.call_id,
        "input_hash": verdict.input_hash,
        "engine_version": verdict.engine_version,
        "chain_seq": chain_seq,
        "policy_id": finding.policy_id,
        "severity": finding.severity.value,
        "tier": int(finding.tier),
        "confidence": finding.confidence,
        "turn_idx": span.turn_idx if span else None,
        "char_start": span.char_start if span else None,
        "char_end": span.char_end if span else None,
    }
