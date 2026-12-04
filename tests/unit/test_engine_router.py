"""Routing: stable blake2b partitions, bounded queues with backpressure; the JSONL source."""

import asyncio
import hashlib
from collections import Counter
from pathlib import Path

import pytest

from argus.domain.models import IngestItem
from argus.engine.router import Router, partition_of
from argus.ingest.jsonl import JsonlCallSource

pytestmark = pytest.mark.unit

SAMPLE = Path("data/sample/calls.jsonl")


def test_partition_is_blake2b_mod_p_and_stable_across_processes() -> None:
    key = "BRW-00012-74c9df"
    digest = hashlib.blake2b(key.encode(), digest_size=8).digest()
    assert partition_of(key, 7) == int.from_bytes(digest, "big") % 7
    assert partition_of(key, 7) == 6  # a golden value: hash() would change per process
    assert {partition_of(f"b{i}", 8) for i in range(500)} == set(range(8))
    spread = Counter(partition_of(f"b{i}", 4) for i in range(4000))
    assert max(spread.values()) < 1.15 * min(spread.values())


def test_queue_bound_holds_and_the_producer_waits_for_the_consumer() -> None:
    async def scenario() -> tuple[list[int], int, int]:
        router = Router(partitions=1, queue_size=3)
        consumed = 0

        async def slow_consumer() -> None:
            nonlocal consumed
            while await router.queues[0].get() is not None:
                consumed += 1
                await asyncio.sleep(0.001)

        task = asyncio.create_task(slow_consumer())
        item = IngestItem(position=1, call_id="c", error="x")
        for _ in range(50):  # a producer that never pauses on its own
            await router.route(item)
        consumed_when_done = consumed
        await router.close()
        await task
        return router.high_water, consumed_when_done, consumed

    high_water, when_done, total = asyncio.run(scenario())
    assert high_water == [3]  # never more than the bound
    assert when_done >= 50 - 3 - 1  # the producer could only finish once the consumer caught up
    assert total == 50


def test_jsonl_source_batches_and_keeps_bad_lines(tmp_path: Path) -> None:
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()[:5]
    bad = ['{"call_id": "broken-1", "turns": "nope"}', "not json"]
    path = tmp_path / "calls.jsonl"
    path.write_text("\n".join([*lines[:2], "", *bad, *lines[2:]]) + "\n", encoding="utf-8")
    batches = list(JsonlCallSource(path, batch_size=3).batches())
    assert [len(b) for b in batches] == [3, 3, 1]  # the blank line is skipped
    items = [i for b in batches for i in b]
    assert [i.position for i in items] == [1, 2, 4, 5, 6, 7, 8]
    errors = [(i.position, i.call_id) for i in items if i.error is not None]
    assert errors == [(4, "broken-1"), (5, None)]
    with pytest.raises(ValueError, match="batch_size"):
        JsonlCallSource(path, batch_size=0)
