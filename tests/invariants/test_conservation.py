"""S1 — Conservation: every ingested call gets exactly one terminal state.

    ingested = PASS + VIOLATION + NEEDS_REVIEW + duplicates + DEAD_LETTER

Concurrent runs over the sample plus a repeated call and two unreadable lines, while the
cascade fails 30% of attempts and the sink fails before (15%) or after (10%, a lost ack)
storing. Hypothesis draws the fault seed, the partition count and the source batch size.
"""

import asyncio
import random
from collections import Counter

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.models import CallRecord, CallVerdict, ContactCounts
from argus.ingest.jsonl import JsonlCallSource
from tests.engine_fakes import RECORDS, SAMPLE, FaultySink, InjectedFaultError, fake_verdict, run
from tests.strategies import heavy

pytestmark = pytest.mark.invariant


@heavy()
@given(seed=st.integers(0, 2**32 - 1), partitions=st.integers(1, 8),
       batch_size=st.integers(1, 64))  # fmt: skip
def test_s1_every_call_is_accounted_for_exactly_once_under_random_faults(
    seed: int, partitions: int, batch_size: int, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """S1: ingested == decided + duplicates + dead-lettered, and each call ends in exactly one
    place, while evaluation and storage fail at random and are retried."""
    rng = random.Random(seed)
    lines = SAMPLE.read_text().splitlines()
    lines += [lines[0], "{not json", '{"call_id": "half-a-record"}']  # a duplicate, 2 bad lines
    path = tmp_path_factory.mktemp("s1") / "calls.jsonl"
    path.write_text("\n".join(lines) + "\n")
    failures: Counter[str] = Counter()

    async def evaluate(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> CallVerdict:
        await asyncio.sleep(rng.random() / 2000)
        if rng.random() < 0.3:
            failures[record.call_id] += 1
            raise InjectedFaultError("cascade failed")
        return fake_verdict(record)

    sink = FaultySink(rng, before=0.15, after=0.1)
    result, dead = run(JsonlCallSource(path, batch_size=batch_size), evaluate, sink,
                       partitions=partitions)  # fmt: skip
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
