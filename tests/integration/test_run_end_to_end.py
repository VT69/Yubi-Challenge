"""`argus run` in-process on 200 calls: every output exists, conservation holds, the chain
verifies, and the report is self-contained with no unredacted PII."""

import json
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app
from argus.domain.models import CallRecord
from argus.normalize.pii import find_pii
from tests.pii_scan import leaked_values, validator_hits

pytestmark = pytest.mark.integration


def test_run_writes_a_complete_self_contained_report_without_pii(tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = CliRunner().invoke(app, ["run", "--out", str(out), "--n", "200", "--workers", "0"])
    assert result.exit_code == 0, result.output

    for name in ("verdicts.jsonl", "metrics.json", "metrics.prom", "report.html",
                 "argus.db", "audit_chain.jsonl", "alerts.jsonl"):  # fmt: skip
        assert (out / name).is_file() and (out / name).stat().st_size > 0, name
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    summary = metrics["summary"]
    assert summary["ingested"] == 200 and summary["conserved"] is True
    assert (
        sum(summary["verdicts"].values()) + summary["duplicates"] + summary["dead_lettered"] == 200
    )
    assert metrics["chain"]["ok"] and metrics["chain"]["entries"] == 200
    assert {"all", "in-distribution", "held-out"} <= set(metrics["evaluation"])
    assert metrics["evaluation"]["held-out"]["calls"] == 50  # round-robin over A, B, C, D
    assert len((out / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()) == 200

    html = (out / "report.html").read_text(encoding="utf-8")
    assert "<script" not in html and "<link" not in html
    # Four inline charts (verdicts, recall, recall vs review rate, latency); no other URL.
    assert re.findall(r"https?://[^\"' ]+", html) == ["http://www.w3.org/2000/svg"] * 4
    raw = {m.value for line in (out / "data" / "calls.jsonl").read_text().splitlines()
           for turn in CallRecord.model_validate_json(line).turns
           for m in find_pii(turn.text)}  # fmt: skip
    assert raw, "precondition: the generated calls carry PII"
    assert validator_hits(html) == []
    assert leaked_values(html, raw) == []


def test_a_second_run_starts_from_a_clean_run_directory(tmp_path: Path) -> None:
    """No store or chain carry-over: two runs into one folder end with one run's entries, and
    files other commands write there (test reports, bench output) are kept."""
    out = tmp_path / "out"
    out.mkdir()
    (out / "junit.xml").write_text("<testsuites/>", encoding="utf-8")
    (out / "bench.json").write_text("{}", encoding="utf-8")
    args = ["run", "--out", str(out), "--n", "40", "--workers", "0"]
    assert CliRunner().invoke(app, args).exit_code == 0
    assert CliRunner().invoke(app, [*args[:-4], "--n", "60", "--workers", "0"]).exit_code == 0
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["summary"]["ingested"] == 60 and metrics["summary"]["duplicates"] == 0
    assert metrics["chain"]["ok"] and metrics["chain"]["entries"] == 60
    assert len((out / "audit_chain.jsonl").read_text(encoding="utf-8").splitlines()) == 60
    assert (out / "junit.xml").read_text(encoding="utf-8") == "<testsuites/>"
    assert (out / "bench.json").read_text(encoding="utf-8") == "{}"
