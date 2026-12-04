"""Real judges over HTTP (the optional `llm` extra: httpx).

Only `httpx_post` touches the network, and it imports httpx when first called: with ARGUS_LLM
unset nothing here runs, and the default install does not even have httpx. Everything else
(request shapes, retries with backoff, the concurrency semaphore, the budget) is plain code
that tests drive with a fake `post`.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from argus.detectors.llm.budget import DailyBudget
from argus.detectors.llm.port import JudgeReply, JudgeRequest
from argus.detectors.llm.prompt import render
from argus.errors import JudgeError

# (url, headers, json body, timeout seconds) -> (status code, parsed JSON body)
Post = Callable[[str, Mapping[str, str], Mapping[str, Any], float], Awaitable[tuple[int, Any]]]
Sleep = Callable[[float], Awaitable[None]]

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
ANTHROPIC_DEFAULT_MODEL = "claude-opus-5-5"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
_RETRYABLE = {408, 409, 429, 500, 502, 503, 504, 529}


class TransportError(JudgeError):
    """The request never got an HTTP answer (connection refused, reset, timed out)."""


async def httpx_post(
    url: str, headers: Mapping[str, str], body: Mapping[str, Any], timeout_s: float
) -> tuple[int, Any]:
    try:
        import httpx
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise JudgeError("the real LLM judge needs the `llm` extra: uv sync --extra llm") from exc
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            response = await client.post(url, headers=dict(headers), json=dict(body))
    except httpx.HTTPError as exc:
        raise TransportError(f"{type(exc).__name__}") from exc
    try:
        return response.status_code, response.json()
    except ValueError:
        return response.status_code, None


@dataclass(frozen=True, slots=True)
class Provider:
    name: str
    url: str
    headers: Mapping[str, str]
    build: Callable[[str, str], dict[str, Any]]  # (model, prompt) -> body
    parse: Callable[[Any], tuple[str, int]]  # body -> (text, tokens)


def anthropic_provider(api_key: str) -> Provider:
    def build(model: str, prompt: str) -> dict[str, Any]:
        # Thinking is always on for this model and counts against max_tokens: leave room.
        return {"model": model, "max_tokens": 8000,
                "messages": [{"role": "user", "content": prompt}]}  # fmt: skip

    def parse(body: Any) -> tuple[str, int]:
        if not isinstance(body, dict):
            raise JudgeError("provider returned a non-object body")
        if body.get("stop_reason") == "refusal":
            raise JudgeError("provider refused the request")
        text = "".join(
            b.get("text", "") for b in body.get("content", []) if isinstance(b, dict)
            and b.get("type") == "text"
        )  # fmt: skip
        usage = body.get("usage") or {}
        return text, int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))

    headers = {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION,
               "content-type": "application/json"}  # fmt: skip
    return Provider("anthropic", ANTHROPIC_URL, headers, build, parse)


def openai_provider(api_key: str) -> Provider:
    def build(model: str, prompt: str) -> dict[str, Any]:
        return {"model": model, "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"}}  # fmt: skip

    def parse(body: Any) -> tuple[str, int]:
        try:
            text = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise JudgeError("provider reply has no message content") from exc
        usage = body.get("usage") or {}
        return str(text or ""), int(usage.get("total_tokens", 0))

    headers = {"authorization": f"Bearer {api_key}", "content-type": "application/json"}
    return Provider("openai", OPENAI_URL, headers, build, parse)


class HttpJudge:
    """A provider judge with bounded retries, exponential backoff, a concurrency cap and a
    daily budget. Every attempt is counted against the budget, retries included."""

    def __init__(
        self,
        provider: Provider,
        model: str,
        budget: DailyBudget,
        *,
        timeout_s: float = 30.0,
        max_retries: int = 2,
        backoff_s: float = 0.5,
        max_concurrency: int = 4,
        post: Post = httpx_post,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._provider, self._model, self._budget = provider, model, budget
        self._timeout_s, self._max_retries, self._backoff_s = timeout_s, max_retries, backoff_s
        self._post, self._sleep = post, sleep
        self._slots = asyncio.Semaphore(max_concurrency)

    @property
    def model_id(self) -> str:
        return f"{self._provider.name}:{self._model}"

    async def judge(self, request: JudgeRequest) -> JudgeReply:
        body = self._provider.build(self._model, render(request))
        async with self._slots:
            for attempt in range(self._max_retries + 1):
                self._budget.reserve()
                try:
                    status, payload = await self._post(
                        self._provider.url, self._provider.headers, body, self._timeout_s
                    )
                except TransportError:
                    status, payload = None, None
                last = attempt == self._max_retries
                if status == 200:
                    text, tokens = self._provider.parse(payload)
                    self._budget.spend(tokens)
                    return JudgeReply(text=text, model_id=self.model_id, tokens=tokens)
                if status is not None and status not in _RETRYABLE:
                    raise JudgeError(f"{self._provider.name} returned HTTP {status}")
                if last:
                    break
                await self._sleep(self._backoff_s * 2**attempt)
        raise JudgeError(f"{self._provider.name}: no answer after {self._max_retries + 1} tries")
