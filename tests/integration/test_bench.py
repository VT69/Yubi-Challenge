"""`argus bench` on a tiny configuration: every section is measured and written, and the
Markdown only restates numbers that are in bench.json."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app

pytestmark = pytest.mark.integration


@pytest.mark.slow  # about 15 s of process-pool start-ups: run by `make test-all`
def test_bench_writes_json_markdown_and_figures(tmp_path: Path) -> None:
    out = tmp_path / "out"
    args = ["bench", "--out", str(out), "--n", "40", "--repeats", "2", "--latency-calls", "10",
            "--throughput-calls", "10", "--throughput-repeats", "1", "--worker-counts", "1",
            "--calibration-calls", "40"]  # fmt: skip
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    bench = json.loads((out / "bench.json").read_text())
    assert set(bench) == {"environment", "latency_ms", "throughput", "detection", "operations",
                          "calibration"}  # fmt: skip
    env = bench["environment"]
    assert env["dataset"] == {"seed": 3700, "calls": 40, "families": ["A", "B", "C", "D"],
                              "held_out": ["D"]}  # fmt: skip
    assert {"os", "python", "cpu", "logical_cores", "ram", "commit"} <= set(env)
    for stage in ("rules", "classifier", "call"):
        assert bench["latency_ms"][stage]["samples_per_run"] == 10
        assert bench["latency_ms"][stage]["p50"]["runs"] == 2
    assert bench["throughput"]["1"]["calls"] == 10 and bench["throughput"]["1"]["runs"] == 1
    ops = bench["operations"]
    assert ops["calls"] == 40 == sum(ops["verdicts"].values())
    assert ops["judge_requests"] >= ops["calls_with_a_judge_finding"] >= 0
    assert set(bench["calibration"]) == {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05"}
    for groups in bench["calibration"].values():
        assert set(groups) == {"in-distribution", "held-out"}
        for row in groups.values():
            assert (
                0.0 <= row["ece"] <= 1.0 and sum(b["count"] for b in row["bins"]) == row["windows"]
            )
    for pid in bench["calibration"]:
        svg = (out / "bench_figures" / f"reliability-{pid}.svg").read_text()
        assert svg.startswith("<svg") and "<script" not in svg
    markdown = (out / "BENCHMARKS.md").read_text()
    assert f"`{env['commit']}`" in markdown
    assert f"{ops['judge_requests_per_call']:.3f}" in markdown
    call_p50 = bench["latency_ms"]["call"]["p50"]["median"]
    assert re.search(rf"\| whole call \(end to end\) \| 10 \| {call_p50:.2f} ", markdown)
    assert not [p for p in out.iterdir() if p.name.startswith("bench-")]  # scratch removed
