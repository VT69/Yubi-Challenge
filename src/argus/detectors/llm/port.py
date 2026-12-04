"""The judge port: what Argus sends to a judge and what it accepts back.

A judge returns raw text (`JudgeReply`). Turning that into a `JudgeResult` is the guard's job,
so a mock and a real provider go through exactly the same validation.
"""

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class JudgeTurn(_Frozen):
    idx: int = Field(ge=0)
    speaker: Literal["agent", "customer"]
    text: str  # redacted: PII is already a token, so no PII ever leaves the process


class JudgeHints(_Frozen):
    """What Tiers 1-2 found. Only the mock reads these: a real judge is asked blind, so it is an
    independent opinion rather than an echo of the classifier."""

    score: float = Field(ge=0.0, le=1.0)
    lexical_quotes: tuple[str, ...] = ()


class JudgeRequest(_Frozen):
    call_id: str
    policy_id: str
    policy_version: str
    question: str = Field(min_length=1)
    window: tuple[JudgeTurn, ...] = Field(min_length=1)
    hints: JudgeHints


class JudgeReply(_Frozen):
    text: str
    model_id: str
    tokens: int = Field(default=0, ge=0)


class JudgeResult(_Frozen):
    """The schema a reply must fit; `extra="forbid"` rejects any field we did not ask for."""

    violation: bool
    confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    evidence_quotes: tuple[str, ...] = Field(default=(), max_length=5)
    rationale: str = Field(default="", max_length=2000)
    model_id: str = ""


class LLMJudge(Protocol):
    """Answer one request. Raise JudgeError (or time out) on failure; the guard fails closed."""

    async def judge(self, request: JudgeRequest) -> JudgeReply: ...
