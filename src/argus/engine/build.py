"""Assemble a running engine: detectors, the process pool, the judge and the engine version."""

import asyncio
import multiprocessing
from collections.abc import Iterator
from concurrent.futures import Executor, ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass

from argus import __version__
from argus.detectors.llm.tier3 import JudgeSettings
from argus.engine.cascade import Cascade, LatencyObserver, Timeouts, ignore_latency
from argus.engine.stages import Detectors, EngineConfig, init_worker, load_detectors, warm_up


@dataclass(frozen=True, slots=True)
class Engine:
    cascade: Cascade
    detectors: Detectors
    executor: Executor | None
    workers: int

    @property
    def engine_version(self) -> str:
        return self.cascade.engine_version


def engine_version(detectors: Detectors, judge: JudgeSettings | None) -> str:
    """Everything that can change a verdict for the same input: code, pack, lexicons, model,
    and whether a judge ran. Part of the idempotency key (DEC-30)."""
    model = detectors.classifier.detector_version.rsplit("/", 1)[-1]
    judge_mode = "off" if judge is None else type(judge.judge).__name__.lower()
    return (f"argus-{__version__}+pack.{detectors.registry.pack_hash[:12]}"
            f"+lex.{detectors.lexicon_hash[:12]}+model.{model}+judge.{judge_mode}")  # fmt: skip


@contextmanager
def open_engine(
    config: EngineConfig,
    workers: int,
    judge: JudgeSettings | None = None,
    timeouts: Timeouts | None = None,
    on_latency: LatencyObserver = ignore_latency,
) -> Iterator[Engine]:
    """workers >= 1: a pool of that many processes (spawned, so no forked event-loop state).
    workers == 0: everything inline in this process (tests, debugging)."""
    if workers < 0:
        raise ValueError("workers must be >= 0")
    detectors = load_detectors(config)  # thresholds and versions; also validates the artifacts
    executor: ProcessPoolExecutor | None = None
    if workers == 0:
        init_worker(config)
    else:
        executor = ProcessPoolExecutor(
            max_workers=workers,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=init_worker,
            initargs=(config,),
        )
    try:
        cascade = Cascade(
            detectors,
            detectors.classifier.thresholds,
            engine_version(detectors, judge),
            executor=executor,
            judge=judge,
            timeouts=timeouts or Timeouts(),
            on_latency=on_latency,
        )
        yield Engine(cascade, detectors, executor, workers)
    finally:
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)


async def warm(engine: Engine) -> None:
    """Start every worker process and load its detectors before timing or timeouts begin."""
    if engine.executor is None:
        return
    loop = asyncio.get_running_loop()
    await asyncio.gather(
        *(loop.run_in_executor(engine.executor, warm_up) for _ in range(engine.workers * 2))
    )
