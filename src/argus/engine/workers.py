"""Partition workers: one consumer per partition, processing its calls strictly in order.

The worker owns its partition's frequency state (single writer): it registers each call and
computes the contact counts before handing the call to the cascade, so the counts never race.

Exactly-once accounting (S1): every item a worker takes off its queue ends in exactly one of
- a new verdict (counted by verdict),
- a duplicate (the same call and input already decided earlier in this run),
- a dead letter (unreadable, or still failing after `max_attempts`).
If an attempt stored the verdict and then failed (a lost ack), the retry finds it stored: the
item is decided, not a duplicate, and the stored verdict wins over a dead letter. A verdict
stored by an earlier run (a replay) also counts as decided; the sink is unchanged (S6).
"""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

import structlog

from argus.domain.canonical import input_hash
from argus.domain.enums import Verdict
from argus.domain.models import (
    CallMeta,
    CallRecord,
    CallVerdict,
    ContactCounts,
    DeadLetter,
    IngestItem,
)
from argus.domain.ports import DeadLetterSink, FrequencyStore, VerdictSink
from argus.normalize.timezone import resolve_zones
from argus.state.frequency import contact_counts

Evaluate = Callable[[CallRecord, tuple[ContactCounts, ...]], Awaitable[CallVerdict]]
log = structlog.get_logger("argus.engine")


@dataclass
class Counters:
    """Conservation counters. Invariant once drained: ingested == decided + duplicates + dead."""

    ingested: int = 0
    by_verdict: Counter[Verdict] = field(default_factory=Counter)
    duplicates: int = 0
    dead_lettered: int = 0
    retries: int = 0

    @property
    def decided(self) -> int:
        return sum(self.by_verdict.values())

    def conserved(self) -> bool:
        return self.ingested == self.decided + self.duplicates + self.dead_lettered


@dataclass
class PartitionWorker:
    index: int
    queue: "asyncio.Queue[IngestItem | None]"
    store: FrequencyStore
    evaluate: Evaluate
    verdicts: VerdictSink
    dead_letters: DeadLetterSink
    counters: Counters
    engine_version: str
    candidate_zones: Sequence[str]
    max_attempts: int = 3
    # Keys decided in this run. A borrower lives in one partition, so this set is complete for
    # its calls: it is what tells a repeated input apart from a retry of our own write.
    _decided: set[tuple[str, str]] = field(default_factory=set)

    async def run(self) -> None:
        while True:
            item = await self.queue.get()
            try:
                if item is None:
                    return
                await self._handle(item)
            finally:
                self.queue.task_done()

    async def _handle(self, item: IngestItem) -> None:
        record = item.record
        if record is None:
            self._dead(item, item.error or "unreadable", attempts=0)
            return
        key = (record.call_id, input_hash(record))
        if key in self._decided:  # the same input again in this run
            self.counters.duplicates += 1
            return
        last = "unknown"
        for attempt in range(1, self.max_attempts + 1):
            try:
                verdict = await self._attempt(record)
                # False: already stored (our own lost ack, or an earlier run's verdict).
                self.verdicts.put(verdict, CallMeta.of(record, key[1]))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # retried, then dead-lettered: never lost
                last = type(exc).__name__
                log.warning("call_attempt_failed", call_id=record.call_id, attempt=attempt,
                            error=last, partition=self.index)  # fmt: skip
                if attempt < self.max_attempts:
                    self.counters.retries += 1
                continue
            self._decide(key, verdict)
            return
        kept = self.verdicts.get(record.call_id, key[1], self.engine_version)
        if kept is not None:  # an attempt stored it before failing: that verdict stands
            self._decide(key, kept)
            return
        self._dead(item, f"failed {self.max_attempts} attempts: {last}", self.max_attempts)

    def _decide(self, key: tuple[str, str], verdict: CallVerdict) -> None:
        self._decided.add(key)
        self.counters.by_verdict[verdict.verdict] += 1

    async def _attempt(self, record: CallRecord) -> CallVerdict:
        self.store.register(record.borrower_id, record.call_id, record.started_at)
        zones = resolve_zones(record.customer_tz, self.candidate_zones).keys
        contacts = contact_counts(
            self.store, record.borrower_id, record.call_id, record.started_at, zones
        )
        return await self.evaluate(record, contacts)

    def _dead(self, item: IngestItem, reason: str, attempts: int) -> None:
        call_id = item.record.call_id if item.record is not None else item.call_id
        letter = DeadLetter(position=item.position, call_id=call_id, reason=reason,
                            attempts=attempts)  # fmt: skip
        self.dead_letters.put(letter)
        self.counters.dead_lettered += 1
        log.error("call_dead_lettered", call_id=call_id, position=item.position, reason=reason)
