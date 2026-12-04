"""Partition routing with backpressure (ARCHITECTURE §6).

partition = blake2b(borrower_id) mod P. Built-in hash() is salted per process, so it would send
the same borrower to different partitions on different runs. Each partition has one bounded
queue: when it is full, `route` waits, which slows the producer instead of growing memory.
"""

import asyncio
import hashlib

from argus.domain.models import IngestItem


def partition_of(key: str, partitions: int) -> int:
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % partitions


def routing_key(item: IngestItem) -> str:
    """Valid calls go by borrower (single writer for its frequency state); an unreadable line
    goes by whatever identifies it, only so that it is counted and dead-lettered somewhere."""
    if item.record is not None:
        return item.record.borrower_id
    return item.call_id or f"line-{item.position}"


class Router:
    def __init__(self, partitions: int, queue_size: int) -> None:
        if partitions < 1 or queue_size < 1:
            raise ValueError("partitions and queue_size must be >= 1")
        self.queues: list[asyncio.Queue[IngestItem | None]] = [
            asyncio.Queue(maxsize=queue_size) for _ in range(partitions)
        ]
        self.high_water = [0] * partitions

    async def route(self, item: IngestItem) -> int:
        index = partition_of(routing_key(item), len(self.queues))
        queue = self.queues[index]
        await queue.put(item)  # waits while the queue is full: backpressure
        self.high_water[index] = max(self.high_water[index], queue.qsize())
        return index

    async def close(self) -> None:
        """One end-of-stream marker per partition, behind everything already queued."""
        for queue in self.queues:
            await queue.put(None)
