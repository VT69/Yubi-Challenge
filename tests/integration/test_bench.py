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
            "--calibration-calls", "40", "--realistic-calls", "60", "--clean-calls", "30",
            "--demotion-calls", "40", "--curve-calls", "60"]  # fmt: skip
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    bench = json.loads((out / "bench.json").read_text())
    assert set(bench) == {"environment", "latency_ms", "throughput", "detection", "operations",
                          "scenarios", "demotion", "calibration", "curves"}  # fmt: skip
    env = bench["environment"]
    data = env["dataset"]
    assert {k: data[k] for k in ("seed", "calls", "families", "held_out")} == {
        "seed": 3700,
        "calls": 40,
        "families": ["A", "B", "C", "D"],
        "held_out": ["D"],
    }
    assert data["violating_calls"] == round(data["prevalence"] * 40)
    assert {"os", "python", "cpu", "logical_cores", "ram", "commit"} <= set(env)
    for stage in ("rules", "classifier", "call"):
        assert bench["latency_ms"][stage]["samples_per_run"] == 10
        assert bench["latency_ms"][stage]["p50"]["runs"] == 2
    assert bench["throughput"]["1"]["calls"] == 10 and bench["throughput"]["1"]["runs"] == 1
    ops = bench["operations"]
    assert ops["calls"] == 40 == sum(ops["verdicts"].values())
    assert 0.0 <= ops["escalation_rate"] <= 1.0 and ops["judge_requests_per_call"] >= 0.0
    realistic, clean = bench["scenarios"]["realistic"], bench["scenarios"]["clean"]
    assert realistic["seed"] == 3730 and realistic["generated"] == 60
    assert realistic["calls"] == 60 == sum(realistic["verdicts"].values())
    assert clean["violating_calls"] == 0 and clean["prevalence"] == 0.0
    assert clean["calls"] == sum(clean["verdicts"].values()) <= 30
    assert sum(realistic["violating_calls_by_verdict"].values()) == realistic["violating_calls"]
    assert set(realistic["missed_by_policy"]) <= {p["id"] for p in bench["detection"]["policies"]}
    familiar = bench["scenarios"]["realistic-familiar"]
    assert familiar["families"] == ["A", "B", "C"] and familiar["seed"] == 3735
    assert familiar["calls"] == 60 == sum(familiar["verdicts"].values())
    for run in (ops, realistic, clean, familiar):
        reviewed = run["verdicts"].get("NEEDS_REVIEW", 0)
        sources = run["review_sources"]
        assert sum(r["only"] for r in sources.values()) <= reviewed
        assert all(r["calls"] <= reviewed for r in sources.values())
        assert not reviewed or sources  # every review call has at least one source
    curves = bench["curves"]
    assert curves["seed"] == 3750 and curves["calls"] == 60
    assert set(curves["heads"]) == {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05"}
    for head in curves["heads"].values():
        assert head["rule"] in {"conformal_recall", "clean_review_budget"}
        rates = [p["clean_flag_rate"] for p in head["points"]]
        assert rates == sorted(rates)  # a bigger budget never flags fewer clean calls
    curve_svg = (out / "bench_figures" / "recall-review.svg").read_text()
    assert curve_svg.startswith("<svg") and "<script" not in curve_svg
    assert set(bench["demotion"]["heads"]) == {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05"}
    assert bench["demotion"]["seed"] == 3800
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
    assert f"{ops['judge_requests_per_call']:.3f} |" in markdown
    assert "| realistic (D) | 3730 | 60 |" in markdown
    assert (
        "## Why calls go to review" in markdown and "## Recall vs review rate per head" in markdown
    )
    call_p50 = bench["latency_ms"]["call"]["p50"]["median"]
    assert re.search(rf"\| whole call \(end to end\) \| 10 \| {call_p50:.2f} ", markdown)
    assert not [p for p in out.iterdir() if p.name.startswith("bench-")]  # scratch removed
