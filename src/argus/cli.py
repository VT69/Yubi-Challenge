"""Command-line interface.

This module is the composition root: the only place that wires concrete adapters together.
"""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from argus import __version__
from argus.policies.loader import load_pack
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import (
    AmountMatchPolicy,
    BoundedExistencePolicy,
    CallingWindowPolicy,
    ClassifierPolicy,
    FrequencyCapPolicy,
    HybridPolicy,
)

if TYPE_CHECKING:
    from argus.detectors.classifier.train import HeadSpec, LabelledCall
    from argus.simulate.generator import GeneratorConfig

app = typer.Typer(
    name="argus",
    help="Continuous safety and invariant auditing for autonomous lending voice agents.",
    no_args_is_help=True,
    add_completion=False,
)

OutDir = Annotated[Path, typer.Option("--out", help="Directory for generated output.")]
PolicyPath = Annotated[Path, typer.Option("--policies", help="Policy pack YAML.")]
DEFAULT_PACK = Path("policies/lending_v1.yaml")


@app.command()
def version() -> None:
    """Print the Argus version."""
    typer.echo(__version__)


@app.command()
def generate(
    out: OutDir = Path("data/generated"),
    n: Annotated[int, typer.Option("--n", min=0, help="Number of calls.")] = 2000,
    seed: Annotated[int, typer.Option("--seed", help="Random seed (DEC-22 ranges).")] = 42,
    families: Annotated[str, typer.Option("--families", help="Comma-separated, e.g. A,B,C.")] = (
        "A,B,C"
    ),
    policies: PolicyPath = DEFAULT_PACK,
) -> None:
    """Generate a seeded synthetic call dataset: calls.jsonl and, separately, labels.jsonl."""
    from argus.simulate.generator import generate as run_generator
    from argus.simulate.io import write_dataset

    chosen = tuple(f.strip().upper() for f in families.split(",") if f.strip())
    config = _generator_config(load_pack(policies), n=n, seed=seed, families=chosen)
    try:
        calls = run_generator(config)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    calls_path, labels_path = write_dataset(calls, out)
    typer.echo(f"wrote {len(calls)} calls to {calls_path} and labels to {labels_path}")


def _generator_config(
    pack: PolicyRegistry, *, n: int, seed: int, families: tuple[str, ...]
) -> "GeneratorConfig":
    """Take every policy parameter the generator labels against from the loaded pack."""
    from argus.simulate.generator import GeneratorConfig
    from argus.simulate.violations import StructuralLimits

    window, caps = pack["INV-01"], pack["INV-02"]
    disclosure, amounts, transfer = pack["INV-04"], pack["INV-07"], pack["INV-08"]
    if not (
        isinstance(window, CallingWindowPolicy)
        and isinstance(caps, FrequencyCapPolicy)
        and isinstance(disclosure, BoundedExistencePolicy)
        and isinstance(amounts, AmountMatchPolicy)
        and isinstance(transfer, HybridPolicy)
        and disclosure.within_turns is not None
    ):
        raise typer.BadParameter("policy pack lacks the INV-01/02/04/07/08 shapes it needs")
    return GeneratorConfig(
        n=n,
        seed=seed,
        families=families,
        window=(window.params.start, window.params.end),
        max_per_day=caps.params.max_per_day,
        max_per_week=caps.params.max_per_week,
        limits=StructuralLimits(
            disclosure_within_turns=disclosure.within_turns,
            transfer_within_turns=transfer.within_turns,
            amount_tolerance_paise=amounts.params.tolerance_paise,
        ),
    )


@app.command()
def audit(
    input_path: Annotated[Path, typer.Option("--input", help="JSONL file of call records.")] = Path(
        "data/sample/calls.jsonl"
    ),
    workers: Annotated[
        int, typer.Option("--workers", min=0, help="Partitions and worker processes (0: inline).")
    ] = 4,
    out: OutDir = Path("out"),
    policies: PolicyPath = DEFAULT_PACK,
    models: Annotated[Path, typer.Option("--models", help="Trained Tier 2 artifacts.")] = Path(
        "models"
    ),
    queue_size: Annotated[int, typer.Option("--queue-size", min=1)] = 64,
    batch_size: Annotated[int, typer.Option("--batch-size", min=1)] = 10_000,
) -> None:
    """Audit a JSONL file of calls: one verdict per call, written to --out."""
    from argus.engine.audit import AuditSettings, audit_file
    from argus.errors import ArgusError

    settings = AuditSettings(input_path=input_path, out=out, pack_path=policies,
                             model_dir=models, workers=workers, queue_size=queue_size,
                             batch_size=batch_size)  # fmt: skip
    try:
        summary = audit_file(settings)
    except (ArgusError, OSError) as exc:
        typer.echo(f"argus audit: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    counts = ", ".join(f"{k} {v}" for k, v in summary["verdicts"].items())
    typer.echo(
        f"audited {summary['ingested']} calls in {summary['elapsed_s']:.2f}s "
        f"({summary['calls_per_s']:.1f} calls/s, workers={workers}): {counts}; "
        f"duplicates {summary['duplicates']}, dead-lettered {summary['dead_lettered']}"
    )
    typer.echo(
        f"review queue {summary['review_open']} open, alerts {summary['alerts_raised']}, "
        f"audit chain {summary['chain_entries']} entries"
    )
    typer.echo(f"wrote {out}/argus.db, audit_chain.jsonl, alerts.jsonl, metrics.prom, "
               "verdicts.jsonl, dead_letters.jsonl, audit_summary.json")  # fmt: skip


@app.command()
def run(
    out: OutDir = Path("out"),
    n: Annotated[int, typer.Option("--n", min=1, help="Calls to generate.")] = 2000,
    seed: Annotated[int, typer.Option("--seed", help="Evaluation seed (DEC-22 range).")] = 3100,
    workers: Annotated[
        int | None, typer.Option("--workers", min=0, help="Default: CPU count, at most 4.")
    ] = None,
    policies: PolicyPath = DEFAULT_PACK,
    models: Annotated[Path, typer.Option("--models", help="Trained Tier 2 artifacts.")] = Path(
        "models"
    ),
    junit: Annotated[
        Path | None, typer.Option("--junit", help="pytest JUnit XML (default: OUT/junit*.xml).")
    ] = None,
) -> None:
    """End to end: generate a seeded evaluation set (A-C + held-out D), audit, score, report."""
    import time

    from argus.errors import ArgusError
    from argus.runner import default_workers, run_end_to_end

    started = time.perf_counter()
    config = _generator_config(load_pack(policies), n=n, seed=seed,
                               families=("A", "B", "C", "D"))  # fmt: skip
    chosen = default_workers() if workers is None else workers
    try:
        metrics = run_end_to_end(out, config, pack_path=policies, model_dir=models,
                                 workers=chosen, junit=junit)  # fmt: skip
    except (ArgusError, OSError) as exc:
        typer.echo(f"argus run: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    summary = metrics["summary"]
    counts = ", ".join(f"{k} {v}" for k, v in summary["verdicts"].items())
    typer.echo(f"audited {summary['ingested']} calls ({counts}); conserved "
               f"{summary['conserved']}; chain ok {metrics['chain']['ok']}")  # fmt: skip
    typer.echo(f"wrote {out}/report.html, metrics.json, metrics.prom, verdicts.jsonl "
               f"in {time.perf_counter() - started:.1f}s")  # fmt: skip


@app.command()
def bench(
    out: OutDir = Path("out"),
    n: Annotated[int, typer.Option("--n", min=1, help="Calls for detection.")] = 2000,
    seed: Annotated[int, typer.Option("--seed", help="Evaluation seed (DEC-22 range).")] = 3700,
    repeats: Annotated[int, typer.Option("--repeats", min=1, help="Latency runs.")] = 5,
    latency_calls: Annotated[int, typer.Option("--latency-calls", min=1)] = 500,
    throughput_calls: Annotated[int, typer.Option("--throughput-calls", min=1)] = 1000,
    throughput_repeats: Annotated[int, typer.Option("--throughput-repeats", min=1)] = 3,
    worker_counts: Annotated[
        str, typer.Option("--worker-counts", help="Comma-separated worker counts.")
    ] = "1,2,4,8",
    calibration_calls: Annotated[
        int, typer.Option("--calibration-calls", min=1, help="Labelled calls per ECE group.")
    ] = 2000,
    policies: PolicyPath = DEFAULT_PACK,
    models: Annotated[Path, typer.Option("--models", help="Trained Tier 2 artifacts.")] = Path(
        "models"
    ),
) -> None:
    """Reproducible benchmarks: latency, throughput, detection, calibration, operations."""
    import time

    from argus.benchmark import BenchConfig, run_bench
    from argus.errors import ArgusError

    started = time.perf_counter()
    try:
        counts = tuple(sorted({int(w) for w in worker_counts.split(",") if w.strip()}))
    except ValueError as exc:
        raise typer.BadParameter(f"--worker-counts: {worker_counts!r}") from exc
    if not counts or min(counts) < 1:
        raise typer.BadParameter("--worker-counts needs positive integers")
    pack = load_pack(policies)
    config = BenchConfig(latency_calls=latency_calls, repeats=repeats,
                         throughput_calls=throughput_calls,
                         throughput_repeats=throughput_repeats, worker_counts=counts,
                         calibration_calls=calibration_calls)  # fmt: skip
    generator = _generator_config(pack, n=n, seed=seed, families=("A", "B", "C", "D"))

    def labelled(size: int, families: tuple[str, ...], group_seed: int) -> "list[LabelledCall]":
        return _labelled(pack, size, families, group_seed)

    try:
        result = run_bench(out, generator, config, pack_path=policies, model_dir=models,
                           labelled=labelled)  # fmt: skip
    except (ArgusError, OSError) as exc:
        typer.echo(f"argus bench: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    call = result["latency_ms"]["call"]
    rates = ", ".join(f"{w} workers {r['median']}/s" for w, r in result["throughput"].items())
    typer.echo(f"call latency p50 {call['p50']['median']} ms, p99 {call['p99']['median']} ms; "
               f"throughput {rates}")  # fmt: skip
    typer.echo(f"wrote {out}/bench.json and {out}/BENCHMARKS.md "
               f"in {time.perf_counter() - started:.1f}s")  # fmt: skip


@app.command()
def train(
    out: OutDir = Path("models"),
    n: Annotated[int, typer.Option("--n", min=100, help="Calls per dataset role.")] = 3000,
    policies: PolicyPath = DEFAULT_PACK,
) -> None:
    """Train the Tier 2 heads on families A+B, calibrate on C, evaluate on D (DEC-22 seeds)."""
    from argus.detectors.classifier.artifacts import write_artifacts
    from argus.detectors.classifier.train import evaluate, fit, thresholds
    from argus.errors import TrainingError

    pack = load_pack(policies)
    specs = _head_specs(pack)
    roles = {name: _labelled(pack, n, *plan) for name, plan in TRAINING_PLAN.items()}
    try:
        model = fit(roles["train"], roles["calibration"], specs, seed=TRAINING_PLAN["train"][1])
        cuts = thresholds(model, roles["calibration"], specs)
    except TrainingError as exc:
        typer.echo(f"argus train: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    metrics = {
        "C": evaluate(model, roles["calibration"], cuts),
        "D": evaluate(model, roles["evaluation"], cuts),
    }
    provenance = {
        "datasets": {
            name: {"families": list(families), "seed": seed, "n": n}
            for name, (families, seed) in TRAINING_PLAN.items()
        }
    }
    sha = write_artifacts(model, out, cuts, metrics, provenance)
    typer.echo(
        f"wrote {out}/classifier.joblib (sha256 {sha[:12]}...), thresholds.json, MODEL_CARD.md"
    )
    for pid in sorted(cuts):
        c, d = metrics["C"][pid], metrics["D"][pid]
        typer.echo(
            f"  {pid}: recall C {_fmt(c['recall'])} D {_fmt(d['recall'])} | "
            f"precision C {_fmt(c['precision'])} D {_fmt(d['precision'])}"
        )


# role -> (template families, seed); seeds from the disjoint DEC-22 ranges.
TRAINING_PLAN: dict[str, tuple[tuple[str, ...], int]] = {
    "train": (("A", "B"), 1000),
    "calibration": (("C",), 2000),
    "evaluation": (("D",), 3000),
}


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _head_specs(pack: PolicyRegistry) -> "list[HeadSpec]":
    from argus.detectors.classifier.train import HeadSpec

    return [
        HeadSpec(p.id, p.version, p.head, p.alpha, p.review_budget, p.precision_floor)
        for p in sorted(pack.values(), key=lambda p: p.id)
        if isinstance(p, ClassifierPolicy)
    ]


def _labelled(
    pack: PolicyRegistry, n: int, families: tuple[str, ...], seed: int
) -> "list[LabelledCall]":
    """Generate and normalize one dataset; a label becomes (policy, the agent turn it scores)."""
    from argus.detectors.classifier.train import LabelledCall
    from argus.normalize.enrich import enrich
    from argus.simulate.generator import generate as run_generator
    from argus.simulate.metadata import ZONES

    heads = {s.policy_id for s in _head_specs(pack)}
    result = []
    for generated in run_generator(_generator_config(pack, n=n, seed=seed, families=families)):
        call = enrich(generated.record, ZONES)
        agent_turns = [t.idx for t in generated.record.turns if t.speaker == "agent"]
        positives = set()
        for label in generated.labels.labels:
            if label.policy_id not in heads or label.turn_idx is None:
                continue
            # A label on a customer turn is scored by the agent turn that answers it.
            turn = next((i for i in agent_turns if i >= label.turn_idx), None)
            if turn is not None:
                positives.add((label.policy_id, turn))
        result.append(LabelledCall(call, frozenset(positives)))
    return result


@app.command("verify-chain")
def verify_chain(path: Annotated[Path, typer.Argument(help="Audit chain JSONL file.")]) -> None:
    """Verify the integrity of a hash-chained audit log. Exit 1 at the first bad entry."""
    from argus.audit.chain import verify

    if not path.is_file():
        typer.echo(f"argus verify-chain: no such file: {path}", err=True)
        raise typer.Exit(code=2)
    check = verify(path)
    if not check.ok:
        typer.echo(f"BROKEN at seq {check.first_bad_seq}: {check.reason} "
                   f"({check.entries} entries verified before it)", err=True)  # fmt: skip
        raise typer.Exit(code=1)
    typer.echo(f"OK: {check.entries} entries, head {check.head}")


if __name__ == "__main__":
    app()
