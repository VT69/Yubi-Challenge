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
    [["generate"], ["audit"], ["run"], ["bench"], ["train"], ["verify-chain", "chain.jsonl"]],
)
def test_stub_commands_exit_with_not_implemented(args: list[str]) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == NOT_IMPLEMENTED_EXIT_CODE
    assert "not implemented yet" in result.output


@pytest.mark.unit
def test_run_accepts_the_docker_default_arguments(tmp_path: Path) -> None:
    # The Dockerfile's CMD is ["run", "--out", "/app/out"]; the option must parse.
    result = runner.invoke(app, ["run", "--out", str(tmp_path / "out")])
    assert result.exit_code == NOT_IMPLEMENTED_EXIT_CODE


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
