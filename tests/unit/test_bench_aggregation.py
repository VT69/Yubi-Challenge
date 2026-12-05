"""Benchmark aggregation and Markdown: repeated runs -> median/IQR, and the Markdown restates
bench.json without computing anything new."""

from typing import Any

import pytest

from argus.benchmark import _latency, _throughput, spread
from argus.sinks.bench_markdown import render_markdown

pytestmark = pytest.mark.unit


def test_spread_is_median_and_interquartile_range() -> None:
    assert spread([1.0, 2.0, 3.0, 4.0, 100.0]) == {
        "median": 3.0, "q1": 2.0, "q3": 4.0, "iqr": 2.0, "runs": 5}  # fmt: skip


def _run(p50: float, calls_per_s: float = 10.0) -> dict[str, Any]:
    stage = {"count": 7, "p50": p50, "p95": p50 * 2, "p99": p50 * 3}
    return {"latency_ms": {"call": stage, "rules": stage}, "calls_per_s": calls_per_s,
            "ingested": 7}  # fmt: skip


def test_latency_takes_the_median_of_each_percentile_across_runs() -> None:
    result = _latency([_run(1.0), _run(5.0), _run(2.0)])
    assert result["call"]["samples_per_run"] == 7
    assert result["call"]["p50"]["median"] == 2.0 and result["call"]["p99"]["median"] == 6.0


def test_throughput_speedup_is_relative_to_one_worker() -> None:
    rows = _throughput({1: [_run(1, 10.0)], 2: [_run(1, 15.0), _run(1, 17.0)]})
    assert rows["1"]["speedup_vs_1"] == 1.0 and rows["2"]["median"] == 16.0
    assert rows["2"]["speedup_vs_1"] == 1.6


def test_markdown_restates_the_measured_numbers() -> None:
    caught = {"tp": 9, "fp": 9, "fn": 1, "precision": 0.5, "precision_ci": [0.2, 0.8],
              "recall": 0.9, "recall_ci": [0.6, 0.98], "f1": 0.643}  # fmt: skip
    row = {"positives": 10, "caught": caught, "convicted": caught}
    ops = {"verdicts": {"PASS": 1, "NEEDS_REVIEW": 5, "VIOLATION": 4}, "needs_review_rate": 0.5,
           "needs_review_ci": [0.2, 0.8], "violation_rate": 0.4, "violation_ci": [0.1, 0.7],
           "escalation_rate": 0.3, "escalation_ci": [0.1, 0.6],
           "judge_requests_per_call": 0.4}  # fmt: skip
    result = {
        "environment": {"generated_at": "t", "commit": "abc123", "os": "os", "cpu": "cpu",
                        "logical_cores": 2, "ram": "1 GiB", "python": "3.12", "argus": "0.1",
                        "dataset": {"seed": 3700, "calls": 10, "families": ["A", "D"],
                                    "held_out": ["D"], "prevalence": 0.5},
                        "config": {"latency_calls": 7, "repeats": 3, "throughput_calls": 7,
                                   "throughput_repeats": 1}},
        "latency_ms": _latency([_run(1.234)]),
        "throughput": _throughput({1: [_run(1, 12.5)]}),
        "detection": {"policies": [{"id": "POL-01"}],
                      "evaluation": {g: {"policies": {"POL-01": row}}
                                     for g in ("in-distribution", "held-out")}},
        "calibration": {"POL-01": {g: {"ece": 0.0123, "positive_windows": 4}
                                   for g in ("in-distribution", "held-out")}},
        "operations": ops,
        "scenarios": {"realistic": {**ops, "seed": 3730, "calls": 10, "prevalence": 0.04,
                                    "policies": {"POL-01": row}}},
        "demotion": {"seed": 3800, "calls": 30, "heads": {"POL-02": {
            "tp": 34, "fp": 543, "precision": 0.0589, "precision_low": 0.0421, "floor": 0.9,
            "review_only": True, "consistent": True}}},
    }  # fmt: skip
    markdown = render_markdown(result)
    assert "`abc123`" in markdown and "seed 3700, 10 calls" in markdown
    assert markdown.index("| whole call") > markdown.index("| rules")  # tier order, call last
    assert "| whole call (end to end) | 7 | 1.23 (IQR 0.00) |" in markdown
    assert "| 1 | 12.5 | 0.0 | 1.0x |" in markdown
    assert (
        "| POL-01 | held-out | 10 | 50.0% [20.0, 80.0] | 90.0% [60.0, 98.0] | 0.643 |" in markdown
    )
    assert "| POL-01 | 90.0% | 90.0% | +0.0 pp |" in markdown
    assert "| POL-01 | 0.0123 | 0.0123 | 4 / 4 |" in markdown
    assert "| main (A-D) | 3700 | 10 | 50.0% | 1 / 5 / 4 | 50.0% [20.0, 80.0] |" in markdown
    assert "| realistic (D) | 3730 | 10 | 4.0% | 1 / 5 / 4 |" in markdown
    assert "30.0% [10.0, 60.0] | 0.400 |" in markdown  # escalation rate, requests per call
    assert "| POL-02 | 34 / 543 | 5.9% | 0.042 | 0.9 | True | yes |" in markdown
