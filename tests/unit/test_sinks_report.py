"""Report rendering: escaping, PII-token highlighting, invariant status, no external assets."""

from pathlib import Path

import pytest

from argus.sinks import svg
from argus.sinks.report import ReportInput, highlight, invariant_status, render

pytestmark = pytest.mark.unit


def test_highlight_escapes_text_and_marks_pii_tokens() -> None:
    out = str(highlight("pay <PAN_1> now <script>x</script>"))
    assert '<span class="pii">&lt;PAN_1&gt;</span>' in out
    assert "<script>" not in out and "&lt;script&gt;" in out


def test_svg_labels_are_escaped() -> None:
    chart = svg.interval_dots([("<b>", {"held-out": (0.5, (0.2, 0.8))})], "t")
    assert "<b>" not in chart and "&lt;b&gt;" in chart


def test_invariant_status_reads_junit_and_defaults_to_not_run(tmp_path: Path) -> None:
    assert {row["status"] for row in invariant_status(None)} == {"not run"}
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite name="pytest">'
        '<testcase classname="tests.invariants.test_audit_chain" name="a"/>'
        '<testcase classname="tests.invariants.test_audit_chain" name="b"/>'
        '<testcase classname="tests.invariants.test_idempotency" name="c">'
        '<failure message="x"/></testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    rows = {row["id"]: row for row in invariant_status(junit)}
    assert rows["S9"]["status"] == "passed" and rows["S9"]["tests"] == 2
    assert rows["S6"]["status"] == "failed"
    assert rows["S1"]["status"] == "not run"


def _input(review_quote: str) -> ReportInput:
    caught = {"precision": 0.5, "precision_ci": (0.1, 0.9), "recall": 1.0,
              "recall_ci": (0.5, 1.0), "f1": 0.67}  # fmt: skip
    row = {"positives": 1, "caught": caught, "convicted": caught}
    group = {"calls": 2, "verdicts": {"PASS": 1, "NEEDS_REVIEW": 1, "VIOLATION": 0},
             "policies": {"POL-01": row}}  # fmt: skip
    summary = {"engine_version": "e", "ingested": 2, "workers": 1, "calls_per_s": 10.0,
               "verdicts": {"PASS": 1, "NEEDS_REVIEW": 1, "VIOLATION": 0}, "dead_lettered": 0,
               "duplicates": 0, "retries": 0, "conserved": True, "alerts_raised": 0,
               "review_open": 1, "latency_ms": {"call": {"count": 2, "p50": 1.0, "p95": 2.0,
                                                         "p99": 2.0}}}  # fmt: skip
    review = [{"call_id": "c1", "priority": 0.6, "top_policy": "POL-01",
               "evidence": [{"policy_id": "POL-01", "level": "NEEDS_REVIEW", "turn_idx": 2,
                             "quote": review_quote, "message": ""}]}]  # fmt: skip
    return ReportInput(
        summary=summary,
        evaluation={"all": group, "in-distribution": group, "held-out": group},
        policies=[{"id": "POL-01", "name": "harassment", "severity": "HIGH", "kind": "Classifier"}],
        review=review,
        chain={"ok": True, "entries": 2, "first_bad_seq": None},
        environment={"generated_at": "t", "python": "3.12"},
    )


def test_render_is_self_contained_and_shows_every_section() -> None:
    html = render(_input("your <PAN_1> is overdue"))
    assert "<script" not in html and "https://" not in html and "<link" not in html
    for heading in ("Summary", "Verdict distribution", "Detection quality per policy",
                    "In-distribution vs held-out", "Review queue", "Latency per stage",
                    "System invariants", "Environment"):  # fmt: skip
        assert f"<h2>{heading}" in html
    assert '<mark>your <span class="pii">&lt;PAN_1&gt;</span> is overdue</mark>' in html
    assert html.count("<svg") == 3


def test_invariant_status_merges_files_and_keeps_the_worst_outcome(tmp_path: Path) -> None:
    case = '<testcase classname="tests.invariants.test_recall_floor" name="s10">{}</testcase>'
    fast, full = tmp_path / "junit.xml", tmp_path / "junit-invariants.xml"
    fast.write_text(f"<testsuite>{case.format('')}</testsuite>", encoding="utf-8")
    full.write_text(f"<testsuite>{case.format('<failure/>')}</testsuite>", encoding="utf-8")
    rows = {row["id"]: row for row in invariant_status(fast, full, tmp_path / "missing.xml")}
    assert rows["S10"]["status"] == "failed" and rows["S10"]["tests"] == 1
