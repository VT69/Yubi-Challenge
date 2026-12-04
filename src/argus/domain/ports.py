"""Ports: the typing.Protocol interfaces that adapters implement (DEC-02).

Protocols are added here by the task that first needs each one (CallSource, FrequencyStore,
repositories, the LLM provider), so no interface is fixed before something uses it.
"""

from collections.abc import Iterator
from datetime import datetime
from typing import Protocol

from argus.domain.models import CallMeta, CallVerdict, DeadLetter, IngestItem, ReviewItem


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


class CallSource(Protocol):
    """Where calls come from (ARCHITECTURE §6). A source yields batches in a fixed order; the
    engine sorts each batch by (started_at, call_id) before routing it (DEC-29), so batch
    boundaries must not depend on timing."""

    def batches(self) -> Iterator[list[IngestItem]]: ...


class VerdictSink(Protocol):
    """Verdict storage, idempotent on (call_id, input_hash, engine_version) (DEC-30)."""

    def put(self, verdict: CallVerdict, meta: CallMeta) -> bool:
        """Store the verdict and the call's metadata. Returns False, changing nothing, if the
        key is already stored. A stored verdict is final for its key: a replay never rewrites
        it (DEC-30)."""
        ...

    def get(self, call_id: str, input_hash: str, engine_version: str) -> CallVerdict | None: ...


class DeadLetterSink(Protocol):
    def put(self, letter: DeadLetter) -> None: ...


class Repository(VerdictSink, Protocol):
    """Durable storage for verdicts, findings, the review queue and dead letters (ARCHITECTURE
    §5). Writes are batched: `flush` commits and only then appends to the audit chain."""

    def put_dead(self, letter: DeadLetter) -> None:
        """Store a dead letter (committed at once: they are rare and must not be lost)."""
        ...

    def flush(self) -> None: ...

    def review_queue(self, limit: int = 50) -> list[ReviewItem]:
        """Open review items, highest priority first (ties by call_id)."""
        ...

    def close(self) -> None: ...


class RepositoryObserver(Protocol):
    """Told about writes once they are committed: alerts and metrics hang off this."""

    def committed(self, verdict: CallVerdict, chain_seq: int) -> None: ...

    def dead_lettered(self, letter: DeadLetter) -> None: ...
