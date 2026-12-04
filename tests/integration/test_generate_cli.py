"""`argus generate` writes calls and labels separately, from the policy pack's parameters."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app
from argus.simulate.io import read_calls, read_labels

pytestmark = pytest.mark.integration


def test_generate_writes_two_aligned_files(tmp_path: Path) -> None:
    args = [
        "generate",
        "--n",
        "40",
        "--seed",
        "1001",
        "--families",
        "A,B,C",
        "--out",
        str(tmp_path),
    ]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    calls = read_calls(tmp_path / "calls.jsonl")
    labels = read_labels(tmp_path / "labels.jsonl")
    assert [c.call_id for c in calls] == [lab.call_id for lab in labels]
    assert {lab.family for lab in labels} == {"A", "B", "C"}


def test_generate_rejects_an_unknown_family(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["generate", "--families", "A,Q", "--out", str(tmp_path)])
    assert result.exit_code != 0
    assert not (tmp_path / "calls.jsonl").exists()


def test_sample_dataset_is_reproducible_from_its_seed(tmp_path: Path) -> None:
    """data/sample/ is exactly `argus generate --n 200 --seed 7 --families A,B,C,D`."""
    args = [
        "generate",
        "--n",
        "200",
        "--seed",
        "7",
        "--families",
        "A,B,C,D",
        "--out",
        str(tmp_path),
    ]
    assert CliRunner().invoke(app, args).exit_code == 0
    for name in ("calls.jsonl", "labels.jsonl"):
        assert (tmp_path / name).read_bytes() == Path("data/sample", name).read_bytes()
