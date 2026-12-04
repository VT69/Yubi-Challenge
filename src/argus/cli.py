"""Command-line interface.

This module is the composition root: the only place that wires concrete adapters together.
Commands that are not implemented yet exit with NOT_IMPLEMENTED_EXIT_CODE.
"""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated, NoReturn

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

NOT_IMPLEMENTED_EXIT_CODE = 2

OutDir = Annotated[Path, typer.Option("--out", help="Directory for generated output.")]
PolicyPath = Annotated[Path, typer.Option("--policies", help="Policy pack YAML.")]
DEFAULT_PACK = Path("policies/lending_v1.yaml")


def _not_implemented(command: str) -> NoReturn:
    typer.echo(f"argus {command}: not implemented yet", err=True)
    raise typer.Exit(code=NOT_IMPLEMENTED_EXIT_CODE)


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
def audit(out: OutDir = Path("out")) -> None:
    """Audit a JSONL file of calls."""
    _not_implemented("audit")


@app.command()
def run(out: OutDir = Path("out")) -> None:
    """Run the full pipeline end to end on sample data."""
    _not_implemented("run")


@app.command()
def bench(out: OutDir = Path("out")) -> None:
    """Run reproducible benchmarks."""
    _not_implemented("bench")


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
        HeadSpec(p.id, p.version, p.head, p.alpha, p.review_budget)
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
    """Verify the integrity of a hash-chained audit log."""
    _not_implemented("verify-chain")


if __name__ == "__main__":
    app()
