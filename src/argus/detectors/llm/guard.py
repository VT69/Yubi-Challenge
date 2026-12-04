"""The guard between an untrusted judge and the verdict (ARCHITECTURE §4.5).

1. Schema: the reply must be one JSON object that fits `JudgeResult` exactly.
2. Evidence: a quote survives only if it appears verbatim (after collapsing whitespace) in a
   turn of the redacted window; anything else is dropped as hallucinated.
3. Fail closed: a timeout, transport error, refusal or malformed reply becomes an ERROR finding,
   which decide() maps to NEEDS_REVIEW.
4. Escalate only: the guard adds findings and never removes any. decide() takes a maximum, so
   a judge that says "no violation" cannot lower a verdict, least of all a Tier 0 violation.
"""

import asyncio
import re
from collections.abc import Sequence

from pydantic import ValidationError

from argus.detectors.llm.port import JudgeRequest, JudgeResult, JudgeTurn, LLMJudge
from argus.domain.enums import FindingKind, Severity, Tier
from argus.domain.models import EvidenceSpan, Finding
from argus.errors import JudgeError

DETECTOR_VERSION = "tier3-llm-guard/1.0.0"
_SPACE = re.compile(r"\s+")


def parse_reply(text: str) -> JudgeResult:
    """Validate the reply against the schema. Raises JudgeError if it does not fit.

    JSON-mode strict validation: no type coercion ("yes" is not a bool), but JSON arrays are
    accepted where the schema has tuples."""
    try:
        return JudgeResult.model_validate_json(text, strict=True)
    except ValidationError as exc:
        raise JudgeError(f"reply does not fit the schema: {exc.error_count()} error(s)") from exc


def locate(quote: str, window: Sequence[JudgeTurn]) -> EvidenceSpan | None:
    """Find `quote` verbatim in a turn, whitespace runs compared as one space. Returns the span
    of the original characters, or None if the quote is not in the window."""
    needle = _SPACE.sub(" ", quote).strip()
    if not needle:
        return None
    for turn in window:
        collapsed, origin = _collapse(turn.text)
        at = collapsed.find(needle)
        if at >= 0:
            start, end = origin[at], origin[at + len(needle) - 1] + 1
            return EvidenceSpan(
                turn_idx=turn.idx, char_start=start, char_end=end, quote=turn.text[start:end]
            )
    return None


def _collapse(text: str) -> tuple[str, list[int]]:
    """`text` with each whitespace run as one space, and each kept char's original index."""
    chars: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        if char.isspace():
            if chars and chars[-1] == " ":
                continue
            char = " "
        chars.append(char)
        origin.append(index)
    return "".join(chars), origin


async def judge_findings(
    judge: LLMJudge, request: JudgeRequest, severity: Severity, timeout_s: float
) -> tuple[list[Finding], JudgeResult | None]:
    """Ask the judge and return only escalating findings, plus the validated result (if any)."""
    try:
        reply = await asyncio.wait_for(judge.judge(request), timeout=timeout_s)
        result = parse_reply(reply.text).model_copy(update={"model_id": reply.model_id})
    except TimeoutError:
        return [_error(request, severity, f"judge timed out after {timeout_s:g}s")], None
    except JudgeError as exc:
        return [_error(request, severity, f"judge failed: {exc}")], None
    if not result.violation:
        return [], result  # "no violation" adds nothing: the judge can never clear a call
    spans = [s for q in result.evidence_quotes if (s := locate(q, request.window)) is not None]
    dropped = len(result.evidence_quotes) - len(spans)
    version = f"{DETECTOR_VERSION}+{result.model_id}"
    if not spans:
        # A claim with no verifiable evidence is doubt, not proof: a human looks at it.
        message = f"judge claims a violation; no verifiable evidence ({dropped} quote(s) dropped)"
        return [_finding(request, severity, FindingKind.REVIEW, 1.0, message, version)], result
    # Scored like Tier 2: decide() places the judge's confidence on the policy's thresholds.
    message = f"judge: violation; {len(spans)} quote(s) verified, {dropped} dropped"
    finding = _finding(
        request, severity, FindingKind.VIOLATION, result.confidence, message, version, spans[0]
    )
    return [finding], result


def _error(request: JudgeRequest, severity: Severity, message: str) -> Finding:
    return _finding(request, severity, FindingKind.ERROR, 1.0, message, DETECTOR_VERSION)


def _finding(
    request: JudgeRequest,
    severity: Severity,
    kind: FindingKind,
    confidence: float,
    message: str,
    detector_version: str,
    evidence: EvidenceSpan | None = None,
) -> Finding:
    return Finding(
        policy_id=request.policy_id,
        policy_version=request.policy_version,
        tier=Tier.LLM_JUDGE,
        kind=kind,
        severity=severity,
        confidence=confidence,
        evidence=evidence,
        detector_version=detector_version,
        message=message,
    )
