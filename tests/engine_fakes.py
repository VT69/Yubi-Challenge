"""Fakes for pipeline tests: a hash-derived fake cascade, a sink that fails at random, a list
source, and a runner. Shared by the S1 invariant and the pipeline integration tests."""

import asyncio
import random
from pathlib import Path

from argus.domain.canonical import input_hash
from argus.domain.enums import Verdict
from argus.domain.models import CallMeta, CallRecord, CallVerdict, IngestItem
from argus.engine.pipeline import PipelineResult, run_pipeline
from argus.sinks.memory import InMemoryDeadLetterSink, InMemoryVerdictSink
from argus.state.frequency import InMemoryFrequencyStore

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
