"""`argus bench` (ARCHITECTURE §8): latency, throughput, detection, calibration and operations.

Every number is measured in this invocation, on freshly generated data and the real engine;
nothing is copied from an earlier run (DEC-64). Runs write to a temporary folder inside `out`
that is removed afterwards; only bench.json, BENCHMARKS.md and the reliability SVGs remain.

- Latency: inline engine (workers=0, no queueing between processes), one discarded warm-up
  run, then `repeats` runs. Each run gives p50/p95/p99 per stage; the median and IQR of each
  percentile across runs are reported. Stages: rules (Tier 0+1), classifier (Tier 2), call.
- Throughput: steady-state calls/s of the full pipeline (ingest -> engine -> SQLite, audit log)
  per worker count; pool start-up and model loading are excluded (`audit_file` times only the
  stream). Median and IQR across `throughput_repeats` runs.
- Detection and operations: one run on the whole dataset, scored like `argus run`. LLM
  escalation is counted with the engine's routing rule on that run (DEC-68), not a judge run.
- Scenarios (bench_scenarios.py): realistic ~4% prevalence and clean-only, both held-out
  family D, plus the demotion evidence set and a check of the pack's review_only flags.
- Curves (bench_curves.py): recall vs clean-call review rate per head on fresh family D.
- Calibration: window-level ECE and reliability bins per Tier 2 head, on fresh labelled calls
  from the training families (A-C) and from the held-out family D.
"""

import json
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from argus.bench_curves import recall_review_curves
from argus.bench_scenarios import demotion_check, prevalence, run_scenario, scenarios
from argus.bench_scenarios import operations as scenario_operations
from argus.detectors.classifier.model import load_model
from argus.detectors.classifier.thresholds import expected_calibration_error, reliability
from argus.detectors.classifier.train import LabelledCall, window_labels
from argus.domain.models import Thresholds
from argus.engine.audit import AuditSettings, audit_file
from argus.environment import environment
from argus.runner import HELD_OUT, default_workers, score_run
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.io import write_dataset
from argus.sinks.bench_markdown import render_markdown
from argus.sinks.svg import recall_review_curve, reliability_diagram

# (n, families, seed) -> labelled calls; built by the CLI, which owns generator -> label mapping.
LabelledFactory = Callable[[int, tuple[str, ...], int], Sequence[LabelledCall]]


@dataclass(frozen=True, slots=True)
class BenchConfig:
    latency_calls: int = 500
    repeats: int = 5
    warmup_calls: int = 50
    throughput_calls: int = 1000
    throughput_repeats: int = 3
    worker_counts: tuple[int, ...] = (1, 2, 4, 8)
    calibration_calls: int = 2000
    realistic_calls: int = 4000
    clean_calls: int = 2000
    demotion_calls: int = 3000
    curve_calls: int = 3000


def run_bench(
    out: Path,
    generator: GeneratorConfig,
    config: BenchConfig,
    *,
    pack_path: Path,
    model_dir: Path,
    labelled: LabelledFactory,
) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bench-", dir=out) as tmp:
        work = Path(tmp)
        calls_path, labels_path = write_dataset(generate(generator), work / "data")

        def audit(name: str, path: Path, workers: int) -> dict[str, Any]:
            return audit_file(AuditSettings(path, work / name, pack_path, model_dir, workers))

        audit("warmup", _head(calls_path, config.warmup_calls, work), 0)
        latency = _latency([
            audit(f"latency-{i}", _head(calls_path, config.latency_calls, work), 0)
            for i in range(config.repeats)])  # fmt: skip
        throughput = _throughput({
            w: [audit(f"tp-{w}-{i}", _head(calls_path, config.throughput_calls, work), w)
                for i in range(config.throughput_repeats)]
            for w in config.worker_counts})  # fmt: skip

        workers = default_workers()
        summary = audit("detection", calls_path, workers)
        evaluation, verdicts, _, policies = score_run(work / "detection", summary,
                                                      labels_path, pack_path)  # fmt: skip
        thresholds = {pid: Thresholds.model_validate(t)
                      for pid, t in summary["thresholds"].items()}  # fmt: skip
        operations = scenario_operations(summary, verdicts, thresholds, pack_path)
        dataset_prevalence = prevalence(labels_path)

        def audit_scenario(name: str, path: Path) -> dict[str, Any]:
            return audit(name, path, workers)

        runs = {s.name: run_scenario(s, generator, work, audit_scenario, pack_path)
                for s in scenarios(config.realistic_calls, config.clean_calls,
                                   config.demotion_calls)}  # fmt: skip
        demotion = runs.pop("demotion")

    calibration = _calibration(model_dir, labelled, config.calibration_calls, generator.seed)
    model, meta = load_model(model_dir)
    curve_seed = generator.seed + 50  # 3750 for the default: still in the evaluation range
    curve_data = labelled(config.curve_calls, ("D",), curve_seed)
    curves = {"seed": curve_seed, "calls": config.curve_calls, "families": ["D"],
              "heads": recall_review_curves(model, curve_data, meta["policies"])}  # fmt: skip
    result = {
        "environment": {
            **environment(),
            "dataset": {
                "seed": generator.seed,
                "calls": generator.n,
                "families": list(generator.families),
                "held_out": sorted(HELD_OUT),
                **dataset_prevalence,
            },
            "detection_workers": workers,
            "config": asdict(config),
        },
        "latency_ms": latency,
        "throughput": throughput,
        "detection": {
            "policies": policies,
            "evaluation": evaluation,
            "verdicts_scored": len(verdicts),
        },
        "operations": operations,
        "scenarios": runs,
        "demotion": {
            "seed": demotion["seed"],
            "calls": demotion["calls"],
            "families": demotion["families"],
            "heads": demotion_check(demotion["policies"], pack_path),
        },
        "calibration": calibration,
        "curves": curves,
    }
    _write(out, result)
    return result


def _head(path: Path, n: int, work: Path) -> Path:
    """The first n calls of the dataset, as their own file (cached per n)."""
    target = work / "data" / f"first-{n}.jsonl"
    if not target.exists():
        with path.open("rb") as source:
            lines = [line for _, line in zip(range(n), source, strict=False)]
        target.write_bytes(b"".join(lines))
    return target


def spread(values: Sequence[float]) -> dict[str, float | int]:
    """Median and interquartile range (numpy's linear quantiles) of repeated measurements."""
    array = np.asarray(values, dtype=np.float64)
    q1, median, q3 = (float(v) for v in np.percentile(array, [25, 50, 75]))
    return {"median": round(median, 3), "q1": round(q1, 3), "q3": round(q3, 3),
            "iqr": round(q3 - q1, 3), "runs": len(values)}  # fmt: skip


def _latency(runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    stages = sorted({stage for run in runs for stage in run["latency_ms"]})
    result: dict[str, Any] = {}
    for stage in stages:
        rows = [run["latency_ms"][stage] for run in runs if stage in run["latency_ms"]]
        percentiles = {q: spread([r[q] for r in rows]) for q in ("p50", "p95", "p99")}
        result[stage] = {"samples_per_run": rows[0]["count"], **percentiles}
    return result


def _throughput(runs: dict[int, list[dict[str, Any]]]) -> dict[str, Any]:
    rows = {str(w): {"calls": r[0]["ingested"], **spread([x["calls_per_s"] for x in r])}
            for w, r in sorted(runs.items())}  # fmt: skip
    base = rows.get("1", {}).get("median")
    for row in rows.values():
        row["speedup_vs_1"] = round(float(row["median"]) / float(base), 2) if base else None
    return rows


def _calibration(model_dir: Path, labelled: LabelledFactory, n: int, seed: int) -> dict[str, Any]:
    model, _ = load_model(model_dir)
    # Seeds offset from the dataset's, inside the DEC-22 evaluation range for the default 3700.
    groups = {"in-distribution": (("A", "B", "C"), seed + 10), "held-out": (("D",), seed + 20)}
    result: dict[str, Any] = {}
    for group, (families, group_seed) in groups.items():
        data = labelled(n, families, group_seed)
        windows, probabilities = model.window_probabilities([c.call for c in data])
        for pid, scores in sorted(probabilities.items()):
            labels = window_labels(windows, data, pid)
            values = scores.tolist()
            result.setdefault(pid, {})[group] = {
                "calls": len(data), "seed": group_seed, "windows": len(values),
                "positive_windows": sum(labels),
                "ece": expected_calibration_error(values, labels),
                "bins": [asdict(b) for b in reliability(values, labels)],
            }  # fmt: skip
    return result


def _write(out: Path, result: dict[str, Any]) -> None:
    (out / "bench.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                    encoding="utf-8")  # fmt: skip
    figures = out / "bench_figures"
    figures.mkdir(exist_ok=True)
    for pid, groups in result["calibration"].items():
        points = {g: [(b["mean_confidence"], b["positive_rate"], b["count"]) for b in row["bins"]]
                  for g, row in groups.items()}  # fmt: skip
        svg = reliability_diagram(points, f"{pid} reliability (windows)")
        (figures / f"reliability-{pid}.svg").write_text(svg + "\n", encoding="utf-8")
    curve_svg = recall_review_curve(result["curves"]["heads"])
    (figures / "recall-review.svg").write_text(curve_svg + "\n", encoding="utf-8")
    (out / "BENCHMARKS.md").write_text(render_markdown(result), encoding="utf-8")
