"""`argus run`: generate a seeded evaluation set, audit it, score it, write the report.

Steps (ARCHITECTURE §9): generate families A-C (in-distribution) plus held-out D into
out/data/, audit them into the store under out/ (engine/audit.py), score the verdicts against
the generator's labels, then write metrics.json and report.html.

Like cli.py this is a composition root: it is the one place outside tests where generator
labels meet engine output. The engine itself never sees them (it reads calls.jsonl only).
"""

import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from argus.audit.chain import verify
from argus.detectors.classifier.model import read_thresholds
from argus.domain.decision import finding_verdict
from argus.domain.models import CallVerdict, Thresholds
from argus.engine.audit import AuditSettings, audit_file
from argus.environment import environment
from argus.monitoring.evaluation import evaluate
from argus.policies.loader import load_pack
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.io import read_labels, write_dataset
from argus.sinks.report import ReportInput, invariant_status, render

HELD_OUT = frozenset({"D"})
REVIEW_TOP = 20


def default_workers() -> int:
    return max(1, min(4, os.cpu_count() or 1))


# What one `argus run` writes. Removed before each run so the store and the audit chain start
# empty: otherwise a pack or model change appends a second set of verdicts to the old ones.
# Test reports (junit*.xml) and bench outputs are left alone: other commands write them.
RUN_OUTPUTS = ("argus.db", "argus.db-wal", "argus.db-shm", "audit_chain.jsonl", "alerts.jsonl",
               "metrics.prom", "verdicts.jsonl", "dead_letters.jsonl", "audit_summary.json",
               "metrics.json", "report.html")  # fmt: skip


def clean_run_outputs(out: Path) -> None:
    for name in RUN_OUTPUTS:
        (out / name).unlink(missing_ok=True)
    shutil.rmtree(out / "data", ignore_errors=True)


def run_end_to_end(
    out: Path,
    generator: GeneratorConfig,
    *,
    pack_path: Path,
    model_dir: Path,
    workers: int,
    junit: Path | None = None,
) -> dict[str, Any]:
    """Run everything; return the metrics written to out/metrics.json."""
    clean_run_outputs(out)
    data_dir = out / "data"
    calls_path, labels_path = write_dataset(generate(generator), data_dir)
    summary = audit_file(AuditSettings(calls_path, out, pack_path, model_dir, workers=workers))

    scored = score_run(out, summary, labels_path, pack_path)
    evaluation, verdicts, thresholds, policies = scored
    chain_check = verify(out / "audit_chain.jsonl")
    chain = {"ok": chain_check.ok, "entries": chain_check.entries, "head": chain_check.head,
             "first_bad_seq": chain_check.first_bad_seq, "reason": chain_check.reason}  # fmt: skip
    # Default: what `make test` and `make test-invariants` wrote into the same folder.
    junits = [junit] if junit is not None else [out / "junit.xml", out / "junit-invariants.xml"]
    invariants = invariant_status(*junits)
    environment = _environment(generator, workers, [j for j in junits if j.is_file()])
    review = _review(out / "argus.db", verdicts, thresholds)

    metrics = {"summary": summary, "evaluation": evaluation, "chain": chain,
               "invariants": invariants, "environment": environment}  # fmt: skip
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8")  # fmt: skip
    report = ReportInput(summary=summary, evaluation=evaluation, policies=policies,
                         review=review, chain=chain, environment=environment,
                         invariants=invariants,
                         curves=read_thresholds(model_dir).get("curves", {}))  # fmt: skip
    (out / "report.html").write_text(render(report), encoding="utf-8")
    return metrics


def score_run(
    out: Path, summary: dict[str, Any], labels_path: Path, pack_path: Path
) -> tuple[dict[str, Any], list[CallVerdict], dict[str, Thresholds], list[dict[str, str]]]:
    """Score one audit run against its labels: (evaluation, verdicts, thresholds, policies)."""
    labels = {label.call_id: label for label in read_labels(labels_path)}
    truth = {cid: label.violated for cid, label in labels.items()}
    groups = {cid: "held-out" if label.family in HELD_OUT else "in-distribution"
              for cid, label in labels.items()}  # fmt: skip
    thresholds = {pid: Thresholds.model_validate(t) for pid, t in summary["thresholds"].items()}
    # The store may hold verdicts from earlier runs: score only this engine's verdicts.
    engine = summary["engine_version"]
    verdicts = [v for v in _read_verdicts(out / "verdicts.jsonl")
                if v.call_id in truth and v.engine_version == engine]  # fmt: skip
    pack = load_pack(pack_path)
    policies = [{"id": p.id, "name": p.name, "severity": p.severity.value,
                 "kind": type(p).__name__.removesuffix("Policy")}
                for p in sorted(pack.values(), key=lambda p: p.id)]  # fmt: skip
    evaluation = evaluate(verdicts, truth, groups, [p["id"] for p in policies], thresholds)
    return evaluation, verdicts, thresholds, policies


def _read_verdicts(path: Path) -> list[CallVerdict]:
    with path.open(encoding="utf-8") as handle:
        return [CallVerdict.model_validate_json(line) for line in handle if line.strip()]


def _review(
    db_path: Path, verdicts: list[CallVerdict], thresholds: dict[str, Thresholds]
) -> list[dict[str, Any]]:
    """The top of the store's review queue (its order: priority desc, call_id), for this run."""
    by_key = {(v.call_id, v.input_hash, v.engine_version): v for v in verdicts}
    db = sqlite3.connect(db_path)
    try:
        rows = db.execute(
            "SELECT call_id, input_hash, engine_version, priority, top_policy FROM review_queue "
            "WHERE status = 'open' ORDER BY priority DESC, call_id"
        ).fetchall()
    finally:
        db.close()
    items = []
    for call_id, input_hash, engine_version, priority, top_policy in rows:
        verdict = by_key.get((call_id, input_hash, engine_version))
        if verdict is None:
            continue
        evidence = [
            {"policy_id": f.policy_id, "level": finding_verdict(f, thresholds).value,
             "turn_idx": f.evidence.turn_idx if f.evidence else None,
             "quote": f.evidence.quote if f.evidence else None, "message": f.message}
            for f in verdict.findings
            if finding_verdict(f, thresholds).value != "PASS"
        ]  # fmt: skip
        items.append({"call_id": call_id, "priority": priority, "top_policy": top_policy,
                      "evidence": evidence})  # fmt: skip
        if len(items) == REVIEW_TOP:
            break
    return items


def _environment(generator: GeneratorConfig, workers: int, junits: list[Path]) -> dict[str, Any]:
    return {
        **environment(),
        "workers": workers,
        "dataset": f"seed {generator.seed}, {generator.n} calls, families "
        f"{','.join(generator.families)} (held out: {','.join(sorted(HELD_OUT))})",
        "invariant_results": ", ".join(str(j) for j in junits) or "none found",
    }
