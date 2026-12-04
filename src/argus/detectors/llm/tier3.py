"""Wiring for Tier 3: pick a judge from the environment, build requests, escalate.

ARGUS_LLM unset (the default), empty or "off": no judge. Uncertain calls simply stay
NEEDS_REVIEW, and no network code is imported or run.

    ARGUS_LLM               off | mock | anthropic | openai
    ARGUS_LLM_MODEL         model id (anthropic default: claude-opus-5-5; required for openai)
    ARGUS_LLM_TIMEOUT_S     per-request timeout, default 30
    ARGUS_LLM_CONCURRENCY   concurrent requests, default 4
    ARGUS_LLM_DAILY_CALLS   default 5000;  ARGUS_LLM_DAILY_TOKENS  default 5000000
    ANTHROPIC_API_KEY / OPENAI_API_KEY   the provider key, from the environment only
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from argus.detectors.llm.budget import DailyBudget
from argus.detectors.llm.guard import judge_findings
from argus.detectors.llm.mock import MockJudge
from argus.detectors.llm.port import JudgeHints, JudgeRequest, JudgeTurn, LLMJudge
from argus.domain.models import Finding
from argus.errors import JudgeConfigError
from argus.normalize.enrich import NormalizedCall
from argus.policies.schema import ClassifierPolicy


@dataclass(frozen=True, slots=True)
class JudgeSettings:
    judge: LLMJudge
    timeout_s: float


def judge_from_env(env: Mapping[str, str]) -> JudgeSettings | None:
    choice = env.get("ARGUS_LLM", "").strip().lower()
    if choice in {"", "off", "none", "0"}:
        return None
    timeout_s = _number(env, "ARGUS_LLM_TIMEOUT_S", 30.0)
    if choice == "mock":
        return JudgeSettings(MockJudge(), timeout_s)
    if choice not in {"anthropic", "openai"}:
        raise JudgeConfigError(f"ARGUS_LLM={choice!r}: use off, mock, anthropic or openai")
    from argus.detectors.llm.http_judge import (  # only when a real judge is asked for
        ANTHROPIC_DEFAULT_MODEL,
        HttpJudge,
        anthropic_provider,
        openai_provider,
    )

    key_name = "ANTHROPIC_API_KEY" if choice == "anthropic" else "OPENAI_API_KEY"
    key = env.get(key_name, "").strip()
    if not key:
        raise JudgeConfigError(f"ARGUS_LLM={choice} needs {key_name} in the environment")
    model = env.get("ARGUS_LLM_MODEL", "").strip()
    if choice == "anthropic":
        provider, model = anthropic_provider(key), model or ANTHROPIC_DEFAULT_MODEL
    elif model:
        provider = openai_provider(key)
    else:
        raise JudgeConfigError("ARGUS_LLM=openai needs ARGUS_LLM_MODEL")
    budget = DailyBudget(
        int(_number(env, "ARGUS_LLM_DAILY_CALLS", 5000)),
        int(_number(env, "ARGUS_LLM_DAILY_TOKENS", 5_000_000)),
    )
    concurrency = int(_number(env, "ARGUS_LLM_CONCURRENCY", 4))
    judge = HttpJudge(provider, model, budget, timeout_s=timeout_s, max_concurrency=concurrency)
    # The guard's own timeout covers every retry; each HTTP attempt has timeout_s.
    return JudgeSettings(judge, timeout_s * 3 + 5)


def _number(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise JudgeConfigError(f"{name}={raw!r} is not a number") from exc
    if value <= 0:
        raise JudgeConfigError(f"{name} must be > 0")
    return value


def build_request(
    call: NormalizedCall,
    policy: ClassifierPolicy,
    turn_idx: int,
    score: float,
    lexical_quotes: Sequence[str] = (),
    context_turns: int = 2,
) -> JudgeRequest:
    """The flagged turn with `context_turns` turns either side, all redacted."""
    turns = call.record.turns
    lo, hi = max(0, turn_idx - context_turns), min(len(turns), turn_idx + context_turns + 1)
    return JudgeRequest(
        call_id=call.record.call_id,
        policy_id=policy.id,
        policy_version=policy.version,
        question=policy.description,
        window=tuple(JudgeTurn(idx=t.idx, speaker=t.speaker, text=t.text) for t in turns[lo:hi]),
        hints=JudgeHints(score=min(1.0, max(0.0, score)), lexical_quotes=tuple(lexical_quotes)),
    )


async def escalate(
    settings: JudgeSettings | None, request: JudgeRequest, policy: ClassifierPolicy
) -> list[Finding]:
    """Findings the judge adds for one uncertain call, or none when the judge is disabled."""
    if settings is None:
        return []
    findings, _ = await judge_findings(settings.judge, request, policy.severity, settings.timeout_s)
    return findings
