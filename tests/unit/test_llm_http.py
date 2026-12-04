"""HTTP judge with a fake transport: request shapes, retries, backoff, budget, concurrency."""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from argus.detectors.llm.budget import DailyBudget
from argus.detectors.llm.http_judge import (
    ANTHROPIC_URL,
    HttpJudge,
    TransportError,
    anthropic_provider,
    openai_provider,
)
from argus.detectors.llm.port import JudgeHints, JudgeRequest, JudgeTurn
from argus.errors import JudgeError

pytestmark = pytest.mark.unit

REQUEST = JudgeRequest(
    call_id="c1", policy_id="POL-01", policy_version="1.0.0", question="No threats.",
    window=(JudgeTurn(idx=0, speaker="agent", text="Pay or else."),), hints=JudgeHints(score=0.5),
)  # fmt: skip
OK = {"content": [{"type": "text", "text": '{"violation": false, "confidence": 0.8}'}],
      "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 20}}  # fmt: skip


class FakePost:
    def __init__(self, *responses: tuple[int, Any] | Exception) -> None:
        self.responses = list(responses)
        self.sent: list[tuple[str, dict[str, str], dict[str, Any], float]] = []

    async def __call__(
        self, url: str, headers: Mapping[str, str], body: Mapping[str, Any], timeout_s: float
    ) -> tuple[int, Any]:
        self.sent.append((url, dict(headers), dict(body), timeout_s))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def judge(
    post: FakePost, budget: DailyBudget | None = None, **kwargs: Any
) -> tuple[HttpJudge, Sleeps]:
    sleeps = Sleeps()
    budget = budget or DailyBudget(100, 1_000_000)
    return HttpJudge(anthropic_provider("k-test"), "claude-opus-5-5", budget, post=post,
                     sleep=sleeps, **kwargs), sleeps  # fmt: skip


def test_anthropic_request_shape_and_reply() -> None:
    post = FakePost((200, OK))
    budget = DailyBudget(100, 1_000_000)
    http, _ = judge(post, budget, timeout_s=12.0)
    reply = asyncio.run(http.judge(REQUEST))
    assert reply.text == '{"violation": false, "confidence": 0.8}'
    assert reply.model_id == "anthropic:claude-opus-5-5" and reply.tokens == 120
    ((url, headers, body, timeout_s),) = post.sent
    assert url == ANTHROPIC_URL and timeout_s == 12.0
    assert headers["x-api-key"] == "k-test" and headers["anthropic-version"] == "2026-10-21"
    assert body["model"] == "claude-opus-5-5"
    (message,) = body["messages"]
    assert "Pay or else." in message["content"] and "Policy POL-01" in message["content"]
    assert (budget.calls, budget.tokens) == (1, 120)


def test_transient_failures_are_retried_with_exponential_backoff() -> None:
    post = FakePost((503, None), TransportError("ConnectError"), (200, OK))
    http, sleeps = judge(post, max_retries=2, backoff_s=0.5)
    assert asyncio.run(http.judge(REQUEST)).tokens == 120
    assert sleeps.delays == [0.5, 1.0] and len(post.sent) == 3


def test_retries_are_bounded() -> None:
    post = FakePost((429, None), (429, None), (429, None), (200, OK))
    http, sleeps = judge(post, max_retries=2)
    with pytest.raises(JudgeError, match="no answer after 3 tries"):
        asyncio.run(http.judge(REQUEST))
    assert len(post.sent) == 3 and len(sleeps.delays) == 2


def test_client_errors_and_refusals_are_not_retried() -> None:
    http, _ = judge(post := FakePost((401, {"error": "auth"})))
    with pytest.raises(JudgeError, match="HTTP 401"):
        asyncio.run(http.judge(REQUEST))
    assert len(post.sent) == 1
    refusal = {**OK, "stop_reason": "refusal"}
    http, _ = judge(FakePost((200, refusal)))
    with pytest.raises(JudgeError, match="refused"):
        asyncio.run(http.judge(REQUEST))


def test_daily_budget_blocks_before_any_request_and_resets_next_day() -> None:
    clock = [datetime(2026, 12, 4, 23, 0, tzinfo=UTC)]
    budget = DailyBudget(max_calls=1, max_tokens=1_000_000, now=lambda: clock[0])
    post = FakePost((200, OK), (200, OK))
    http, _ = judge(post, budget)
    asyncio.run(http.judge(REQUEST))
    with pytest.raises(JudgeError, match="budget exhausted"):
        asyncio.run(http.judge(REQUEST))
    assert len(post.sent) == 1  # the second request never left the process
    clock[0] += timedelta(hours=2)  # next UTC day
    asyncio.run(http.judge(REQUEST))
    assert len(post.sent) == 2


def test_token_budget_counts_too() -> None:
    budget = DailyBudget(max_calls=100, max_tokens=100)
    http, _ = judge(FakePost((200, OK)), budget)
    asyncio.run(http.judge(REQUEST))  # spends 120 tokens
    with pytest.raises(JudgeError, match="budget exhausted"):
        budget.reserve()


def test_concurrency_is_capped_by_the_semaphore() -> None:
    in_flight, peak = 0, 0

    async def slow_post(*_: Any) -> tuple[int, Any]:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return 200, OK

    async def many() -> None:
        http = HttpJudge(anthropic_provider("k"), "m", DailyBudget(100, 10**9),
                         max_concurrency=2, post=slow_post)  # fmt: skip
        await asyncio.gather(*(http.judge(REQUEST) for _ in range(6)))

    asyncio.run(many())
    assert peak == 2


def test_openai_shape() -> None:
    provider = openai_provider("k-o")
    body = provider.build("some-model", "prompt")
    assert body["response_format"] == {"type": "json_object"}
    assert provider.headers["authorization"] == "Bearer k-o"
    reply = {"choices": [{"message": {"content": "{}"}}], "usage": {"total_tokens": 7}}
    assert provider.parse(reply) == ("{}", 7)
    with pytest.raises(JudgeError):
        provider.parse({"choices": []})
