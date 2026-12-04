"""Pipeline guarantees with a fake cascade: S1 conservation under faults, per-borrower order,
graceful drain."""

import asyncio
import random
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from argus.domain.canonical import input_hash
from argus.domain.enums import Verdict
from argus.domain.models import CallMeta, CallRecord, CallVerdict, ContactCounts, IngestItem
from argus.engine.pipeline import PipelineResult, run_pipeline
from argus.ingest.jsonl import JsonlCallSource
from argus.sinks.memory import InMemoryDeadLetterSink, InMemoryVerdictSink
from argus.state.frequency import InMemoryFrequencyStore

pytestmark = pytest.mark.integration

SAMPLE = Path("data/sample/calls.jsonl")
RECORDS = [CallRecord.model_validate_json(line) for line in SAMPLE.read_text().splitlines()]
VERSION = "test-engine"
ZONES = ("Asia/Kolkata", "Asia/Dubai")


class InjectedFaultError(Exception):
    """An injected fault."""


def fake_verdict(record: CallRecord) -> CallVerdict:
    verdict = list(Verdict)[int(input_hash(record), 16) % 3]
    return CallVerdict(call_id=record.call_id, verdict=verdict, input_hash=input_hash(record),
                       engine_version=VERSION)  # fmt: skip


class FaultySink(InMemoryVerdictSink):
    """Fails some writes before storing, and some after storing (the ack is lost)."""

    def __init__(self, rng: random.Random, before: float, after: float) -> None:
        super().__init__()
        self.rng, self.before, self.after = rng, before, after

    def put(self, verdict: CallVerdict, meta: CallMeta) -> bool:
        if self.rng.random() < self.before:
            raise InjectedFaultError("write failed")
        stored = super().put(verdict, meta)
        if self.rng.random() < self.after:
            raise InjectedFaultError("ack lost")
        return stored


class ListSource:
    def __init__(self, items: list[IngestItem], batch_size: int) -> None:
        self.items, self.batch_size = items, batch_size

    def batches(self):  # type: ignore[no-untyped-def]
        for start in range(0, len(self.items), self.batch_size):
            yield self.items[start : start + self.batch_size]


def run(source: object, evaluate: object, verdicts: InMemoryVerdictSink, partitions: int,
        stop: asyncio.Event | None = None, dead: InMemoryDeadLetterSink | None = None,
        ) -> tuple[PipelineResult, InMemoryDeadLetterSink]:  # fmt: skip
    dead = dead or InMemoryDeadLetterSink()
    result = asyncio.run(
        run_pipeline(
            source, evaluate, partitions=partitions, queue_size=4,  # type: ignore[arg-type]
            store_factory=InMemoryFrequencyStore, verdicts=verdicts, dead_letters=dead,
            engine_version=VERSION, candidate_zones=ZONES, max_attempts=3, stop=stop,
        )
    )  # fmt: skip
    return result, dead


@pytest.mark.parametrize("seed", range(20))
def test_s1_every_call_is_accounted_for_exactly_once_under_random_faults(
    seed: int, tmp_path: Path
) -> None:
    """S1: ingested == decided + duplicates + dead-lettered, and each call ends in exactly one
    place, while evaluation and storage fail at random and are retried."""
    rng = random.Random(seed)
    lines = SAMPLE.read_text().splitlines()
    lines += [lines[0], "{not json", '{"call_id": "half-a-record"}']  # a duplicate, 2 bad lines
    path = tmp_path / "calls.jsonl"
    path.write_text("\n".join(lines) + "\n")
    failures: Counter[str] = Counter()

    async def evaluate(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> CallVerdict:
        await asyncio.sleep(rng.random() / 2000)
        if rng.random() < 0.3:
            failures[record.call_id] += 1
            raise InjectedFaultError("cascade failed")
        return fake_verdict(record)

    sink = FaultySink(rng, before=0.15, after=0.1)
    result, dead = run(JsonlCallSource(path, batch_size=37), evaluate, sink, partitions=5)
    counters = result.counters
    assert counters.ingested == len(lines) == 203
    assert counters.conserved()
    stored = {v.call_id for v in sink.verdicts()}
    dead_ids = [d.call_id for d in dead.letters]
    assert len(dead_ids) == counters.dead_lettered >= 2  # at least the two unreadable lines
    # The repeated line is two input items: each ends decided, duplicate or dead. If the first
    # copy is dead-lettered, the second is simply decided.
    twice = RECORDS[0].call_id
    assert int(twice in stored) + counters.duplicates + dead_ids.count(twice) == 2
    once = {i for i in dead_ids if i is not None} - {twice}
    assert stored.isdisjoint(once)  # a single input never ends both stored and dead
    assert stored | once >= {r.call_id for r in RECORDS} - {twice}  # ...and never neither
    assert sum(counters.by_verdict.values()) == len(stored)
    for letter in dead.letters:
        if letter.attempts:  # dead after retries: it really failed every time
            assert letter.call_id is not None and letter.attempts == 3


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
