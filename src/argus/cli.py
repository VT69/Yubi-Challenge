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
    FrequencyCapPolicy,
    HybridPolicy,
)

if TYPE_CHECKING:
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
def train(out: OutDir = Path("models")) -> None:
    """Train and calibrate the Tier 2 classifier heads."""
    _not_implemented("train")


@app.command("verify-chain")
def verify_chain(path: Annotated[Path, typer.Argument(help="Audit chain JSONL file.")]) -> None:
    """Verify the integrity of a hash-chained audit log."""
    _not_implemented("verify-chain")


if __name__ == "__main__":
    app()
