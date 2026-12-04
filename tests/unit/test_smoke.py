"""Smoke tests: the package imports, the CLI wires up, and the test harness behaves."""

import importlib
import socket
from pathlib import Path

import pytest
from typer.testing import CliRunner

import argus
from argus.cli import NOT_IMPLEMENTED_EXIT_CODE, app

runner = CliRunner()

PACKAGES = [
    "domain",
    "normalize",
    "policies",
    "detectors",
    "state",
    "engine",
    "audit",
    "sinks",
    "ingest",
    "monitoring",
    "simulate",
]


@pytest.mark.unit
def test_version_matches_package_metadata() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == argus.__version__ == "0.1.0"


@pytest.mark.unit
@pytest.mark.parametrize("package", PACKAGES)
def test_every_package_imports_and_documents_itself(package: str) -> None:
    module = importlib.import_module(f"argus.{package}")
    assert module.__doc__, f"argus.{package} needs a docstring stating its responsibility"
    assert "Allowed dependencies" in module.__doc__


@pytest.mark.unit
@pytest.mark.parametrize(
    "args",
    [["bench"]],
)
def test_stub_commands_exit_with_not_implemented(args: list[str]) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == NOT_IMPLEMENTED_EXIT_CODE
    assert "not implemented yet" in result.output


@pytest.mark.unit
def test_run_accepts_the_docker_default_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The Dockerfile's CMD must parse, and its defaults must reach the runner. The full run is
    # exercised in tests/integration/test_run_end_to_end.py; here the runner is stubbed.
    import json

    cmd_line = next(line for line in Path("Dockerfile").read_text().splitlines()
                    if line.startswith("CMD "))  # fmt: skip
    args = json.loads(cmd_line.removeprefix("CMD "))
    assert args[:2] == ["run", "--out"]
    seen: dict[str, object] = {}

    def fake_run(out: Path, generator: object, **kwargs: object) -> dict[str, object]:
        seen.update(out=out, generator=generator, **kwargs)
        summary = {"ingested": 0, "verdicts": {}, "conserved": True}
        return {"summary": summary, "chain": {"ok": True}}

    monkeypatch.setattr("argus.runner.run_end_to_end", fake_run)
    out = tmp_path / "out"
    result = runner.invoke(app, [*args[:2], str(out), *args[3:]])
    assert result.exit_code == 0, result.output
    assert seen["out"] == out
    generator = seen["generator"]
    assert generator.n == 2000 and generator.families == ("A", "B", "C", "D")  # type: ignore[attr-defined]
    assert isinstance(seen["workers"], int) and 1 <= seen["workers"] <= 4


@pytest.mark.unit
def test_network_is_blocked_during_tests() -> None:
    with pytest.raises(RuntimeError, match="network access blocked"):
        socket.create_connection(("192.0.2.1", 80), timeout=1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(RuntimeError, match="network access blocked"):
            sock.connect(("192.0.2.1", 80))
    finally:
        sock.close()
