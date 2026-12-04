"""Ports: the typing.Protocol interfaces that adapters implement (DEC-02).

Protocols are added here by the task that first needs each one (CallSource, FrequencyStore,
repositories, the LLM provider), so no interface is fixed before something uses it.
"""

from datetime import datetime
from typing import Protocol


class FrequencyStore(Protocol):
    """Every call placed to each borrower, for the INV-02 contact cap (DEC-01, DEC-29, DEC-39).

    The store keeps instants only; the caller turns a customer-local day or week into a UTC
    interval, so one store serves every timezone.
    """

    def register(self, borrower_id: str, call_id: str, started_at: datetime) -> bool:
        """Record a call. Idempotent by call_id: a replay returns False and changes nothing.
        The same call_id with a different borrower or start raises FrequencyConflictError."""
        ...

    def count_before(
        self, borrower_id: str, start: datetime, end: datetime, call_id: str, started_at: datetime
    ) -> int:
        """Calls to `borrower_id` starting in [start, end) that come before (started_at,
        call_id) in (started_at, call_id) order. The call itself is never counted."""
        ...
