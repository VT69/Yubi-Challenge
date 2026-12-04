"""`argus audit`: run the pipeline over a JSONL file and write the results.

Until the SQLite repositories land (T13), verdicts and dead letters are kept in memory and
written out as JSONL at the end, sorted by call id so the files are byte-identical across runs
and worker counts.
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

from argus.detectors.llm.tier3 import judge_from_env
from argus.domain.canonical import canonical_json
from argus.domain.enums import Verdict
from argus.engine.build import open_engine, warm
from argus.engine.pipeline import PipelineResult, run_pipeline
from argus.engine.stages import EngineConfig
from argus.ingest.jsonl import JsonlCallSource
from argus.sinks.memory import InMemoryDeadLetterSink, InMemoryVerdictSink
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


def audit_file(settings: AuditSettings) -> dict[str, Any]:
    if not settings.input_path.is_file():
        raise FileNotFoundError(f"no such input file: {settings.input_path}")
    return asyncio.run(_audit(settings))


async def _audit(settings: AuditSettings) -> dict[str, Any]:
    judge = judge_from_env(os.environ)
    config = EngineConfig(settings.pack_path, settings.model_dir)
    verdicts, dead = InMemoryVerdictSink(), InMemoryDeadLetterSink()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # Graceful drain instead of a hard stop. Not supported on Windows or off the main thread.
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.add_signal_handler(sig, stop.set)
    with open_engine(config, settings.workers, judge) as engine:
        await warm(engine)
        started = time.perf_counter()
        result = await run_pipeline(
            JsonlCallSource(settings.input_path, settings.batch_size),
            engine.cascade.evaluate,
            partitions=max(1, settings.workers),
            queue_size=settings.queue_size,
            store_factory=InMemoryFrequencyStore,
            verdicts=verdicts,
            dead_letters=dead,
            engine_version=engine.engine_version,
            candidate_zones=engine.detectors.candidate_zones,
            stop=stop,
        )
        elapsed = time.perf_counter() - started
    summary = _summary(result, elapsed, engine.engine_version, settings.workers)
    settings.out.mkdir(parents=True, exist_ok=True)
    _write_lines(settings.out / "verdicts.jsonl", (canonical_json(v) for v in verdicts.verdicts()))
    letters = sorted(dead.letters, key=lambda d: d.position)
    _write_lines(settings.out / "dead_letters.jsonl", (canonical_json(d) for d in letters))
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
