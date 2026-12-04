"""Pipeline guarantees with a fake cascade: per-borrower order, contact counts, graceful drain.
S1 conservation under faults lives in tests/invariants/test_conservation.py."""

import asyncio
import random
from collections import Counter, defaultdict

import pytest

from argus.domain.models import CallRecord, CallVerdict, ContactCounts, IngestItem
from argus.sinks.memory import InMemoryVerdictSink
from tests.engine_fakes import (
    RECORDS,
    ListSource,
    fake_verdict,
    run,
)

pytestmark = pytest.mark.integration


def test_each_borrower_is_processed_in_call_order_across_partitions() -> None:
    rng = random.Random(3)
    seen: dict[str, list[CallRecord]] = defaultdict(list)

    async def evaluate(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> CallVerdict:
        await asyncio.sleep(rng.random() / 1000)  # jitter interleaves the partitions
        seen[record.borrower_id].append(record)
        return fake_verdict(record)

    shuffled = RECORDS[:]
    rng.shuffle(shuffled)
    items = [IngestItem(position=i + 1, record=r) for i, r in enumerate(shuffled)]
    run(ListSource(items, batch_size=len(items)), evaluate, InMemoryVerdictSink(), partitions=8)
    assert sum(len(v) for v in seen.values()) == len(RECORDS)
    for records in seen.values():
        keys = [(r.started_at, r.call_id) for r in records]
        assert keys == sorted(keys)  # DEC-29 order, whatever the file order was


def test_contact_counts_reach_the_cascade_in_call_order() -> None:
    """The partition owner registers each call before counting, in (started_at, call_id)
    order, so a borrower's n-th call of the day sees n-1 prior calls."""
    by_call: dict[str, int] = {}

    async def evaluate(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> CallVerdict:
        by_call[record.call_id] = max(c.prior_week for c in contacts)
        return fake_verdict(record)

    items = [IngestItem(position=i + 1, record=r) for i, r in enumerate(reversed(RECORDS))]
    run(ListSource(items, batch_size=len(items)), evaluate, InMemoryVerdictSink(), partitions=3)
    borrower = Counter(r.borrower_id for r in RECORDS).most_common(1)[0][0]
    ordered = sorted((r for r in RECORDS if r.borrower_id == borrower),
                     key=lambda r: (r.started_at, r.call_id))  # fmt: skip
    counts = [by_call[r.call_id] for r in ordered]
    assert counts == sorted(counts) and counts[0] == 0 and counts[-1] >= 1


def test_graceful_drain_stops_intake_and_finishes_what_is_queued() -> None:
    stop = asyncio.Event()
    processed = 0

    async def evaluate(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> CallVerdict:
        nonlocal processed
        processed += 1
        if processed == 20:
            stop.set()  # e.g. SIGTERM arrives mid-run
        await asyncio.sleep(0)
        return fake_verdict(record)

    items = [IngestItem(position=i + 1, record=r) for i, r in enumerate(RECORDS)]
    sink = InMemoryVerdictSink()
    result, dead = run(ListSource(items, 50), evaluate, sink, partitions=2, stop=stop)
    assert result.stopped_early
    assert 20 <= result.counters.ingested < len(RECORDS)
    assert result.counters.conserved() and dead.letters == []
    assert len(sink.verdicts()) == result.counters.ingested  # everything taken in was finished


def test_a_replay_leaves_the_sink_unchanged_and_still_accounts_for_every_call() -> None:
    """At-least-once delivery + idempotent writes: replaying the whole input changes nothing."""

    async def evaluate(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> CallVerdict:
        return fake_verdict(record)

    items = [IngestItem(position=i + 1, record=r) for i, r in enumerate(RECORDS)]
    sink = InMemoryVerdictSink()
    first, _ = run(ListSource(items, 64), evaluate, sink, partitions=4)
    before = sink.verdicts()
    again, _ = run(ListSource(items, 64), evaluate, sink, partitions=4)
    assert sink.verdicts() == before
    assert again.counters.by_verdict == first.counters.by_verdict
    assert again.counters.duplicates == 0 and again.counters.conserved()
