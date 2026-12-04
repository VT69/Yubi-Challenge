"""`argus run`: generate a seeded evaluation set, audit it, score it, write the report.

Steps (ARCHITECTURE §9): generate families A-C (in-distribution) plus held-out D into
out/data/, audit them into the store under out/ (engine/audit.py), score the verdicts against
the generator's labels, then write metrics.json and report.html.

Like cli.py this is a composition root: it is the one place outside tests where generator
labels meet engine output. The engine itself never sees them (it reads calls.jsonl only).
"""

import json
import os
import platform
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from argus import __version__
from argus.audit.chain import verify
from argus.domain.decision import finding_verdict
from argus.domain.models import CallVerdict, Thresholds
from argus.engine.audit import AuditSettings, audit_file
from argus.monitoring.evaluation import evaluate
from argus.policies.loader import load_pack
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.io import read_labels, write_dataset
from argus.sinks.report import ReportInput, invariant_status, render

HELD_OUT = frozenset({"D"})
REVIEW_TOP = 20


def default_workers() -> int:
    return max(1, min(4, os.cpu_count() or 1))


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
    data_dir = out / "data"
    calls_path, labels_path = write_dataset(generate(generator), data_dir)
    summary = audit_file(AuditSettings(calls_path, out, pack_path, model_dir, workers=workers))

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
    chain_check = verify(out / "audit_chain.jsonl")
    chain = {"ok": chain_check.ok, "entries": chain_check.entries, "head": chain_check.head,
             "first_bad_seq": chain_check.first_bad_seq, "reason": chain_check.reason}  # fmt: skip
    junit = junit if junit is not None else out / "junit.xml"
    invariants = invariant_status(junit)
    environment = _environment(generator, workers, junit if junit.is_file() else None)
    review = _review(out / "argus.db", verdicts, thresholds)

    metrics = {"summary": summary, "evaluation": evaluation, "chain": chain,
               "invariants": invariants, "environment": environment}  # fmt: skip
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8")  # fmt: skip
    report = ReportInput(summary=summary, evaluation=evaluation, policies=policies,
                         review=review, chain=chain, environment=environment,
                         invariants=invariants)  # fmt: skip
    (out / "report.html").write_text(render(report), encoding="utf-8")
    return metrics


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


def _environment(generator: GeneratorConfig, workers: int, junit: Path | None) -> dict[str, Any]:
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "argus": __version__,
        "commit": _commit(),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu": _cpu_model(),
        "logical_cores": os.cpu_count(),
        "workers": workers,
        "dataset": f"seed {generator.seed}, {generator.n} calls, families "
        f"{','.join(generator.families)} (held out: {','.join(sorted(HELD_OUT))})",
        "invariant_results": str(junit) if junit else "none found",
    }


def _commit() -> str:
    """ARGUS_COMMIT (set in Docker builds), else read .git directly: no subprocess."""
    if commit := os.environ.get("ARGUS_COMMIT"):
        return commit
    git = Path(".git")
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = head.removeprefix("ref: ")
        if (git / ref).is_file():
            return (git / ref).read_text(encoding="utf-8").strip()
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except OSError:
        pass
    return "unknown"


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"
