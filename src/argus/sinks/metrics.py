"""Prometheus text-format metrics for one audit run (written to a file, no HTTP server).

Counters count what the repository committed in this process (so a pure replay shows zero new
verdicts), and stage latencies are histograms observed by the cascade. Stage, not tier: Tier 1
and Tier 0 share one stage because Tier 0 consumes Tier 1's signals (DEC-57), so the labels are
`rules` (Tier 0+1), `classifier` (Tier 2), `judge` (Tier 3) and `call` (the whole cascade).
A stage latency includes its wait for a free worker process.

Each sink owns its own CollectorRegistry: no global state, and two runs in one process (tests)
never share counters.
"""

from collections import defaultdict
from pathlib import Path

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

from argus.domain.models import CallVerdict, DeadLetter
from argus.domain.stats import percentile

# Seconds. Fine-grained under 100 ms, where the CPU stages live; coarse above, for timeouts.
LATENCY_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 30.0)


class MetricsSink:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.verdicts = Counter(
            "argus_verdicts", "Verdicts committed, by verdict.", ["verdict"],
            registry=self.registry,
        )  # fmt: skip
        self.findings = Counter(
            "argus_findings", "Findings in committed verdicts, by policy and kind.",
            ["policy_id", "kind"], registry=self.registry,
        )  # fmt: skip
        self.dead = Counter("argus_dead_letters", "Calls dead-lettered.", registry=self.registry)
        self.latency = Histogram(
            "argus_stage_latency_seconds", "Cascade stage latency.", ["stage"],
            buckets=LATENCY_BUCKETS, registry=self.registry,
        )  # fmt: skip

    def committed(self, verdict: CallVerdict, chain_seq: int) -> None:
        self.verdicts.labels(verdict=verdict.verdict.value).inc()
        for finding in verdict.findings:
            self.findings.labels(policy_id=finding.policy_id, kind=finding.kind.value).inc()

    def dead_lettered(self, letter: DeadLetter) -> None:
        self.dead.inc()

    def observe_latency(self, stage: str, seconds: float) -> None:
        self.latency.labels(stage=stage).observe(seconds)

    def text(self) -> bytes:
        return generate_latest(self.registry)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.text())


class LatencyRecorder:
    """Keeps every stage latency, for exact percentiles (a histogram only has buckets)."""

    def __init__(self) -> None:
        self.samples: defaultdict[str, list[float]] = defaultdict(list)

    def observe(self, stage: str, seconds: float) -> None:
        self.samples[stage].append(seconds)

    def percentiles_ms(self) -> dict[str, dict[str, float | int | None]]:
        result: dict[str, dict[str, float | int | None]] = {}
        for stage, values in sorted(self.samples.items()):
            row: dict[str, float | int | None] = {"count": len(values)}
            for q in (50, 95, 99):
                value = percentile(values, q)
                row[f"p{q}"] = None if value is None else round(value * 1000, 3)
            result[stage] = row
        return result
