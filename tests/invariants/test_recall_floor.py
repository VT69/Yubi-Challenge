"""S10 — Recall floor: CRITICAL semantic policies meet their held-out recall floor on family D.

The claim is conservative: the Wilson 95% LOWER bound of "caught" recall (a finding forces at
least NEEDS_REVIEW, DEC-23) must clear the floor, not the point estimate.

The floor is `held_out_recall_floor = 1 - 2 * alpha` (DEC-61). The conformal target `1 - alpha`
is guaranteed only on data exchangeable with calibration (family C, DEC-23); family D is a
template shift, so the rule fixed in advance allows the miss rate at most to double.

Data: 6,000 fresh family-D calls (seed 3500 from the evaluation range, used by no other run),
audited by the real engine with a process pool. Marked slow; `make test-invariants` runs it.
"""

from pathlib import Path

import pytest

from argus.cli import _generator_config
from argus.domain.enums import Severity
from argus.domain.models import CallVerdict, Thresholds
from argus.domain.stats import wilson
from argus.engine.audit import AuditSettings, audit_file
from argus.monitoring.evaluation import evaluate
from argus.policies.loader import load_pack
from argus.policies.schema import ClassifierPolicy
from argus.runner import default_workers
from argus.simulate.generator import generate
from argus.simulate.io import read_labels, write_dataset
from tests.engine_harness import MODELS, PACK

pytestmark = [pytest.mark.invariant, pytest.mark.slow]

SEED, N = 3500, 6000


def test_s10_critical_semantic_policies_clear_the_held_out_recall_floor(tmp_path: Path) -> None:
    """S10: Wilson 95% lower bound of caught recall on family D >= 1 - 2 * alpha."""
    pack = load_pack(PACK)
    critical = [p for p in pack.values()
                if isinstance(p, ClassifierPolicy) and p.severity is Severity.CRITICAL]  # fmt: skip
    assert {p.id for p in critical} == {"POL-01", "POL-04"}

    config = _generator_config(pack, n=N, seed=SEED, families=("D",))
    calls_path, labels_path = write_dataset(generate(config), tmp_path / "data")
    summary = audit_file(AuditSettings(calls_path, tmp_path / "out", PACK, MODELS,
                                       workers=default_workers()))  # fmt: skip
    assert summary["conserved"] and summary["dead_lettered"] == 0

    truth = {label.call_id: label.violated for label in read_labels(labels_path)}
    thresholds = {k: Thresholds.model_validate(v) for k, v in summary["thresholds"].items()}
    lines = (tmp_path / "out" / "verdicts.jsonl").read_text(encoding="utf-8").splitlines()
    verdicts = [CallVerdict.model_validate_json(line) for line in lines]
    result = evaluate(verdicts, truth, dict.fromkeys(truth, "D"), [p.id for p in critical],
                      thresholds)["D"]["policies"]  # fmt: skip

    rows = []
    for policy in critical:
        caught = result[policy.id]["caught"]
        positives = caught["tp"] + caught["fn"]
        low, high = wilson(caught["tp"], positives)  # type: ignore[misc]
        rows.append((policy.id, positives, caught["recall"], low, high,
                     policy.held_out_recall_floor))  # fmt: skip
    print(f"\nS10 on family D (seed {SEED}, {N} calls)")
    for pid, n, recall, low, high, floor in rows:
        outcome = "PASS" if low >= floor else "FAIL"
        print(f"  {pid}: positives {n}, recall {recall:.3f}, Wilson 95% [{low:.3f}, "
              f"{high:.3f}], floor {floor:.2f} -> {outcome}")  # fmt: skip
    for pid, n, _, low, _, floor in rows:
        assert n >= 100, f"{pid}: only {n} positives; too few to bound recall"
        assert low >= floor, f"{pid}: Wilson lower bound {low:.3f} < floor {floor:.2f}"
