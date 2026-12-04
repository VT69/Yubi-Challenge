"""The audit pipeline: source -> sort each batch -> router -> partition workers -> sinks.

Each batch is sorted by (started_at, call_id) before routing (DEC-29), so frequency caps count
in call order, not file order. Batch boundaries come from the source, never from timing, so the
verdicts are the same for any number of partitions (S5).

Graceful drain: when `stop` is set, the producer stops taking new items, every partition still
finishes what is already queued, and the counters stay conserved.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from argus.domain.models import IngestItem
from argus.domain.ports import CallSource, DeadLetterSink, FrequencyStore, VerdictSink
from argus.engine.router import Router
from argus.engine.workers import Counters, Evaluate, PartitionWorker


@dataclass(frozen=True, slots=True)
class PipelineResult:
    counters: Counters
    high_water: tuple[int, ...]  # deepest each partition queue got
    stopped_early: bool


def batch_order(item: IngestItem) -> tuple[int, str, str, int]:
    if item.record is None:
        return (1, "", "", item.position)  # unreadable lines last, in file order
    record = item.record
    return (0, record.started_at.isoformat(), record.call_id, item.position)


async def run_pipeline(
    source: CallSource,
    evaluate: Evaluate,
    *,
    partitions: int,
    queue_size: int,
    store_factory: Callable[[], FrequencyStore],
    verdicts: VerdictSink,
    dead_letters: DeadLetterSink,
    engine_version: str,
    candidate_zones: Sequence[str],
    max_attempts: int = 3,
    stop: asyncio.Event | None = None,
) -> PipelineResult:
    router = Router(partitions, queue_size)
    counters = Counters()
    workers = [
        PartitionWorker(
            index=i, queue=queue, store=store_factory(), evaluate=evaluate, verdicts=verdicts,
            dead_letters=dead_letters, counters=counters, engine_version=engine_version,
            candidate_zones=candidate_zones, max_attempts=max_attempts,
        )
        for i, queue in enumerate(router.queues)
    ]  # fmt: skip
    tasks = [asyncio.create_task(w.run(), name=f"partition-{w.index}") for w in workers]
    stopped = False
    try:
        for batch in source.batches():
            for item in sorted(batch, key=batch_order):
                if stop is not None and stop.is_set():
                    stopped = True
                    break
                counters.ingested += 1
                await router.route(item)
            if stopped:
                break
    finally:
        await router.close()  # drain: every queued item is still processed
        await asyncio.gather(*tasks)
    return PipelineResult(counters, tuple(router.high_water), stopped)
