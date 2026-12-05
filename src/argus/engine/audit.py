"""`argus audit`: run the pipeline over a JSONL file and write the results.

Everything lands under `--out`, which is also the store, so auditing the same input again is a
replay that changes nothing (S6):
- argus.db: SQLite repository (calls, verdicts, findings, review_queue, dead_letter);
- audit_chain.jsonl: the hash chain, one entry per newly stored verdict (DEC-30);
- alerts.jsonl: CRITICAL violations; metrics.prom: Prometheus text for this run;
- verdicts.jsonl, dead_letters.jsonl: exports of the store sorted by key, so they are
  byte-identical across runs and worker counts; audit_summary.json.
"""

import asyncio
import contextlib
import json
import os
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from argus.audit.chain import AuditChain
from argus.detectors.llm.tier3 import judge_from_env
from argus.domain.canonical import canonical_json
from argus.domain.enums import Verdict
from argus.engine.build import open_engine, warm
from argus.engine.pipeline import PipelineResult, run_pipeline
from argus.engine.stages import EngineConfig
from argus.ingest.jsonl import JsonlCallSource
from argus.sinks.alerts import JsonlAlertSink
from argus.sinks.metrics import LatencyRecorder, MetricsSink
from argus.sinks.sqlite_repo import DeadLetterAdapter, SqliteRepository
from argus.state.frequency import InMemoryFrequencyStore


@dataclass(frozen=True, slots=True)
class AuditSettings:
    input_path: Path
    out: Path
    pack_path: Path
    model_dir: Path
    workers: int = 4
    queue_size: int = 64
    batch_size: int = 10_000
    llm: str | None = None  # ARGUS_LLM override (e.g. "mock" for benchmarks); None: environment


@dataclass(frozen=True, slots=True)
class OutputPaths:
    db: Path
    chain: Path
    alerts: Path
    metrics: Path

    @classmethod
    def under(cls, out: Path) -> "OutputPaths":
        return cls(out / "argus.db", out / "audit_chain.jsonl", out / "alerts.jsonl",
                   out / "metrics.prom")  # fmt: skip


def audit_file(settings: AuditSettings) -> dict[str, Any]:
    if not settings.input_path.is_file():
        raise FileNotFoundError(f"no such input file: {settings.input_path}")
    return asyncio.run(_audit(settings))


async def _audit(settings: AuditSettings) -> dict[str, Any]:
    env = os.environ if settings.llm is None else {**os.environ, "ARGUS_LLM": settings.llm}
    judge = judge_from_env(env)
    config = EngineConfig(settings.pack_path, settings.model_dir)
    paths = OutputPaths.under(settings.out)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # Graceful drain instead of a hard stop. Not supported on Windows or off the main thread.
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.add_signal_handler(sig, stop.set)
    metrics, latency = MetricsSink(), LatencyRecorder()

    def on_latency(stage: str, seconds: float) -> None:
        metrics.observe_latency(stage, seconds)
        latency.observe(stage, seconds)

    with (
        open_engine(config, settings.workers, judge, on_latency=on_latency) as engine,
        AuditChain(paths.chain) as chain,
        contextlib.closing(JsonlAlertSink(paths.alerts, engine.cascade.thresholds)) as alerts,
        contextlib.closing(
            SqliteRepository(
                paths.db, chain, (alerts, metrics), thresholds=engine.cascade.thresholds
            )
        ) as repository,
    ):
        await warm(engine)
        started = time.perf_counter_ns()
        result = await run_pipeline(
            JsonlCallSource(settings.input_path, settings.batch_size),
            engine.cascade.evaluate,
            partitions=max(1, settings.workers),
            queue_size=settings.queue_size,
            store_factory=InMemoryFrequencyStore,
            verdicts=repository,
            dead_letters=DeadLetterAdapter(repository),
            engine_version=engine.engine_version,
            candidate_zones=engine.detectors.candidate_zones,
            stop=stop,
        )
        repository.flush()
        elapsed = (time.perf_counter_ns() - started) / 1e9
        summary = _summary(result, elapsed, engine.engine_version, settings.workers)
        summary.update(chain_entries=chain.seq, alerts_raised=alerts.raised,
                       review_open=repository.review_open(),
                       latency_ms=latency.percentiles_ms(),
                       thresholds={pid: t.model_dump() for pid, t
                                   in sorted(engine.cascade.thresholds.items())})  # fmt: skip
        _write_lines(settings.out / "verdicts.jsonl",
                     (canonical_json(v) for v in repository.verdicts()))  # fmt: skip
        _write_lines(settings.out / "dead_letters.jsonl",
                     (canonical_json(d) for d in repository.dead_letters()))  # fmt: skip
    metrics.write(paths.metrics)
    text = json.dumps(summary, indent=2, sort_keys=True) + "\n"
    (settings.out / "audit_summary.json").write_text(text, encoding="utf-8")
    return summary


def _summary(result: PipelineResult, elapsed: float, version: str, workers: int) -> dict[str, Any]:
    counters = result.counters
    return {
        "engine_version": version,
        "workers": workers,
        "ingested": counters.ingested,
        "verdicts": {v.value: counters.by_verdict.get(v, 0) for v in Verdict},
        "duplicates": counters.duplicates,
        "dead_lettered": counters.dead_lettered,
        "retries": counters.retries,
        "conserved": counters.conserved(),
        "stopped_early": result.stopped_early,
        "queue_high_water": list(result.high_water),
        "elapsed_s": round(elapsed, 4),
        "calls_per_s": round(counters.ingested / elapsed, 2) if elapsed > 0 else 0.0,
    }


def _write_lines(path: Path, lines: Any) -> None:
    with path.open("wb") as handle:
        for line in lines:
            handle.write(line + b"\n")
