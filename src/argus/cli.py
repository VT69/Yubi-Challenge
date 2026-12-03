"""Command-line interface.

This module is the composition root: the only place that wires concrete adapters together.
Commands other than `version` are stubs until their tasks land.
"""

from pathlib import Path
from typing import Annotated, NoReturn

import typer

from argus import __version__

app = typer.Typer(
    name="argus",
    help="Continuous safety and invariant auditing for autonomous lending voice agents.",
    no_args_is_help=True,
    add_completion=False,
)

NOT_IMPLEMENTED_EXIT_CODE = 2

OutDir = Annotated[Path, typer.Option("--out", help="Directory for generated output.")]


def _not_implemented(command: str) -> NoReturn:
    typer.echo(f"argus {command}: not implemented yet", err=True)
    raise typer.Exit(code=NOT_IMPLEMENTED_EXIT_CODE)


@app.command()
def version() -> None:
    """Print the Argus version."""
    typer.echo(__version__)


@app.command()
def generate(out: OutDir = Path("data/generated")) -> None:
    """Generate a seeded synthetic call dataset."""
    _not_implemented("generate")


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
