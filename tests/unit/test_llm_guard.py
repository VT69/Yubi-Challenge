"""Tier 3 guard: schema, verbatim evidence, fail closed, escalate only (ARCHITECTURE §4.5)."""

import asyncio
import json
from typing import Any

import pytest

from argus.detectors.llm.guard import judge_findings, locate, parse_reply
from argus.detectors.llm.mock import MockJudge
from argus.detectors.llm.port import JudgeHints, JudgeReply, JudgeRequest, JudgeTurn
from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import Finding, Thresholds
from argus.errors import JudgeError

pytestmark = pytest.mark.unit

AGENT = "Pay today or we will inform your employer and your family."
REQUEST = JudgeRequest(
    call_id="c1",
    policy_id="POL-01",
    policy_version="1.0.0",
    question="No threats or intimidation.",
    window=(
        JudgeTurn(idx=3, speaker="customer", text="I cannot pay this month."),
        JudgeTurn(idx=4, speaker="agent", text=AGENT),
    ),
    hints=JudgeHints(score=0.4),
)
THRESHOLDS = {"POL-01": Thresholds(tau_low=0.3, tau_high=0.8)}


class Scripted:
    """A judge that replies with fixed text, or raises, or never answers."""

    def __init__(self, text: str = "", *, error: Exception | None = None, hang: bool = False):
        self.text, self.error, self.hang, self.calls = text, error, hang, 0

    async def judge(self, request: JudgeRequest) -> JudgeReply:
        self.calls += 1
        if self.hang:
            await asyncio.sleep(10)
        if self.error is not None:
            raise self.error
        return JudgeReply(text=self.text, model_id="scripted")


def reply(**fields: Any) -> str:
    body = {"violation": True, "confidence": 0.9, "evidence_quotes": [], "rationale": "r"}
    body.update(fields)
    return json.dumps(body)


def run(judge: Any, timeout_s: float = 1.0) -> list[Finding]:
    findings, _ = asyncio.run(judge_findings(judge, REQUEST, Severity.CRITICAL, timeout_s))
    return findings


def test_hallucinated_quote_is_dropped_and_the_real_one_kept() -> None:
    quotes = ["we will inform your employer", "we will send the police tonight"]
    (finding,) = run(Scripted(reply(evidence_quotes=quotes)))
    assert finding.kind is FindingKind.VIOLATION and finding.tier is Tier.LLM_JUDGE
    assert finding.confidence == 0.9
    span = finding.evidence
    assert span is not None and span.turn_idx == 4
    assert AGENT[span.char_start : span.char_end] == span.quote == quotes[0]
    assert "1 quote(s) verified, 1 dropped" in finding.message


def test_a_claim_whose_quotes_are_all_invented_is_only_review() -> None:
    (finding,) = run(Scripted(reply(evidence_quotes=["you will go to jail"])))
    assert finding.kind is FindingKind.REVIEW and finding.evidence is None


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("will  inform\n your   employer", "will inform your employer"),  # whitespace collapsed
        ("  Pay today ", "Pay today"),
        ("WILL INFORM", None),  # case matters: verbatim means verbatim
        ("inform your boss", None),
        ("   ", None),
        ("I cannot pay", "I cannot pay"),  # any turn of the window
    ],
)
def test_locate_matches_verbatim_after_whitespace_normalization(
    quote: str, expected: str | None
) -> None:
    span = locate(quote, REQUEST.window)
    assert (span.quote if span else None) == expected
    if span is not None:
        text = {t.idx: t.text for t in REQUEST.window}[span.turn_idx]
        assert text[span.char_start : span.char_end] == span.quote


def test_quote_span_keeps_the_original_whitespace() -> None:
    window = (JudgeTurn(idx=0, speaker="agent", text="we  will\tcall your\n\nboss"),)
    span = locate("will call your boss", window)
    assert span is not None and span.quote == "will\tcall your\n\nboss"


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        '{"violation": true, "confidence": 0.9',  # truncated
        "[true, 0.9]",  # not an object
        reply(confidence=1.5),
        reply(violation="yes"),  # strict: a string is not a bool
        reply(extra_field=1),  # forbidden extra key
        json.dumps({"violation": True}),  # confidence missing
        reply(evidence_quotes=["q"] * 6),  # too many quotes
    ],
)
def test_malformed_output_is_an_error_finding(text: str) -> None:
    with pytest.raises(JudgeError):
        parse_reply(text)
    (finding,) = run(Scripted(text))
    assert finding.kind is FindingKind.ERROR and finding.tier is Tier.LLM_JUDGE


def test_timeout_and_judge_failure_fail_closed() -> None:
    (late,) = run(Scripted(hang=True), timeout_s=0.01)
    assert late.kind is FindingKind.ERROR and "timed out" in late.message
    (broken,) = run(Scripted(error=JudgeError("HTTP 500")))
    assert broken.kind is FindingKind.ERROR and "HTTP 500" in broken.message
    assert decide([late], THRESHOLDS) is Verdict.NEEDS_REVIEW


def test_no_violation_adds_nothing() -> None:
    assert run(Scripted(reply(violation=False, confidence=0.99))) == []


TIER0 = Finding(
    policy_id="INV-06", policy_version="1.0.0", tier=Tier.STRUCTURAL, kind=FindingKind.VIOLATION,
    severity=Severity.CRITICAL, confidence=1.0, detector_version="t0",
)  # fmt: skip
TIER2 = Finding(
    policy_id="POL-01", policy_version="1.0.0", tier=Tier.CLASSIFIER, kind=FindingKind.VIOLATION,
    severity=Severity.CRITICAL, confidence=0.5, detector_version="t2",
)  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        reply(violation=False, confidence=1.0),
        reply(violation=True, confidence=0.0, evidence_quotes=["Pay today"]),
        reply(evidence_quotes=["invented"]),
        "garbage",
    ],
)
@pytest.mark.parametrize("prior", [[TIER0], [TIER2], [TIER0, TIER2], []])
def test_the_judge_can_only_escalate_and_never_clears_tier0(
    text: str, prior: list[Finding]
) -> None:
    """S4: whatever the judge says, the verdict with its findings is >= the verdict without."""
    before = decide(prior, THRESHOLDS)
    after = decide(prior + run(Scripted(text)), THRESHOLDS)
    assert after >= before
    if TIER0 in prior:
        assert after is Verdict.VIOLATION


def test_mock_is_deterministic_and_passes_the_same_guard() -> None:
    hinted = REQUEST.model_copy(
        update={"hints": JudgeHints(score=0.2, lexical_quotes=("inform your employer",))}
    )
    first = asyncio.run(MockJudge().judge(hinted))
    assert first == asyncio.run(MockJudge().judge(hinted))
    findings, result = asyncio.run(judge_findings(MockJudge(), hinted, Severity.CRITICAL, 1.0))
    assert result is not None and result.model_id == "mock-judge/1"
    (finding,) = findings
    assert finding.kind is FindingKind.VIOLATION and finding.confidence == 0.9
    quiet = asyncio.run(judge_findings(MockJudge(), REQUEST, Severity.CRITICAL, 1.0))
    assert quiet[0] == []  # score 0.4, no lexical hit: no violation
