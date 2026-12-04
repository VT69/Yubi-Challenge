"""A daily cap on judge calls and tokens (ARCHITECTURE §6: at scale the limit is LLM spend).

The day is the UTC calendar day of an injected clock, so tests control it and restarts within
a day start from zero (the counter is in memory; a shared store is a production follow-up).
"""

from collections.abc import Callable
from datetime import UTC, date, datetime

from argus.errors import JudgeError


class DailyBudget:
    def __init__(
        self,
        max_calls: int,
        max_tokens: int,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if max_calls < 0 or max_tokens < 0:
            raise ValueError("budgets must be >= 0")
        self.max_calls, self.max_tokens = max_calls, max_tokens
        self._now = now
        self._day: date | None = None
        self.calls = 0
        self.tokens = 0

    def reserve(self) -> None:
        """Count one call, or raise JudgeError if today's calls or tokens are used up."""
        self._roll()
        if self.calls >= self.max_calls or self.tokens >= self.max_tokens:
            raise JudgeError(
                f"daily LLM budget exhausted ({self.calls} calls, {self.tokens} tokens)"
            )
        self.calls += 1

    def spend(self, tokens: int) -> None:
        self._roll()
        self.tokens += max(0, tokens)

    def _roll(self) -> None:
        today = self._now().astimezone(UTC).date()
        if today != self._day:
            self._day, self.calls, self.tokens = today, 0, 0
