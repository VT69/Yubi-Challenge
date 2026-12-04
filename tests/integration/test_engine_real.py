"""The real engine on data/sample: deterministic under concurrency, fail closed, CLI output."""

import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app
from argus.domain.enums import FindingKind, Verdict
from argus.domain.models import CallRecord, ContactCounts
from argus.engine import stages
from argus.engine.audit import AuditSettings, audit_file
from argus.engine.build import open_engine, warm
from argus.engine.cascade import Timeouts
from argus.engine.stages import EngineConfig
from argus.normalize.timezone import resolve_zones

pytestmark = pytest.mark.integration

PACK, MODELS, SAMPLE = (
    Path("policies/lending_v1.yaml"),
    Path("models"),
    Path("data/sample/calls.jsonl"),
)
CONFIG = EngineConfig(PACK, MODELS)
RECORD = CallRecord.model_validate_json(SAMPLE.read_text().splitlines()[0])


def audit(tmp_path: Path, workers: int) -> tuple[bytes, dict[str, object]]:
    out = tmp_path / f"w{workers}"
    summary = audit_file(AuditSettings(SAMPLE, out, PACK, MODELS, workers=workers, queue_size=4,
                                       batch_size=64))  # fmt: skip
    return (out / "verdicts.jsonl").read_bytes(), summary


def test_s5_verdicts_are_identical_for_one_and_eight_workers(tmp_path: Path) -> None:
    one, summary_one = audit(tmp_path, 1)
    eight, summary_eight = audit(tmp_path, 8)
    assert one == eight  # byte-identical: same verdicts, findings and order
    for summary in (summary_one, summary_eight):
        assert summary["ingested"] == 200 and summary["conserved"] is True
        assert summary["dead_lettered"] == 0 and summary["duplicates"] == 0
    assert len(one.splitlines()) == 200


def test_a_stage_that_overruns_its_timeout_fails_closed() -> None:
    async def scenario() -> list[object]:
        with open_engine(CONFIG, 1, timeouts=Timeouts(rules_s=1e-6, classifier_s=1e-6)) as engine:
            await warm(engine)
            verdict = await engine.cascade.evaluate(RECORD, ())
            return [verdict, engine.detectors.rules_ids]

    verdict, rules_ids = asyncio.run(scenario())
    assert verdict.verdict is Verdict.NEEDS_REVIEW  # type: ignore[attr-defined]
    findings = verdict.findings  # type: ignore[attr-defined]
    assert all(f.kind is FindingKind.ERROR for f in findings)
    assert {f.policy_id for f in findings} == set(rules_ids)  # type: ignore[arg-type]
    assert any("timed out" in f.message for f in findings)


def test_a_detector_exception_becomes_error_findings_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> object:
        with open_engine(CONFIG, 0) as engine:  # inline, so the patch reaches the detector

            def broken(call: object) -> None:
                raise RuntimeError("lexicon bug")

            monkeypatch.setattr(stages._detectors().tier1, "scan", broken)
            zones = resolve_zones(RECORD.customer_tz, engine.detectors.candidate_zones).keys
            contacts = tuple(ContactCounts(zone=z, prior_day=0, prior_week=0) for z in zones)
            return await engine.cascade.evaluate(RECORD, contacts)

    verdict = asyncio.run(scenario())
    errors = [f for f in verdict.findings if f.kind is FindingKind.ERROR]  # type: ignore[attr-defined]
    assert {f.policy_id for f in errors} == {"POL-01", "POL-02", "POL-03", "POL-04", "POL-05"}
    assert any(f.tier == 0 for f in verdict.findings if f.kind is not FindingKind.ERROR)  # type: ignore[attr-defined]
    assert verdict.verdict is not Verdict.PASS  # type: ignore[attr-defined]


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
