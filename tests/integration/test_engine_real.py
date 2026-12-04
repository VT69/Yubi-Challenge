"""The real engine on data/sample through the CLI. Engine-level S2 and S5 tests live in
tests/invariants/ (test_fail_closed.py, test_determinism.py)."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app

pytestmark = pytest.mark.integration

PACK, MODELS, SAMPLE = (
    Path("policies/lending_v1.yaml"),
    Path("models"),
    Path("data/sample/calls.jsonl"),
)


def test_audit_cli_writes_conserved_outputs(tmp_path: Path) -> None:
    bad = tmp_path / "calls.jsonl"
    bad.write_text(SAMPLE.read_text().splitlines()[0] + "\nnot a record\n")
    out = tmp_path / "out"
    result = CliRunner().invoke(app, ["audit", "--input", str(bad), "--workers", "0",
                                      "--out", str(out)])  # fmt: skip
    assert result.exit_code == 0, result.output
    summary = json.loads((out / "audit_summary.json").read_text())
    assert (summary["ingested"], summary["dead_lettered"], summary["conserved"]) == (2, 1, True)
    (letter,) = (out / "dead_letters.jsonl").read_text().splitlines()
    assert json.loads(letter)["position"] == 2
    missing = CliRunner().invoke(app, ["audit", "--input", str(tmp_path / "nope.jsonl")])
    assert missing.exit_code == 1 and "no such input file" in missing.output
