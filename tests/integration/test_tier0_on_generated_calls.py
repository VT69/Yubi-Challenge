"""All Tier 0 rules against the generator's independent labels (DEC-43), with a real
frequency store. This is the out-of-the-unit-test check that rule semantics and ground truth
agree, including the cases that can only reach review."""

from collections import defaultdict

import pytest

from argus.domain.enums import FindingKind
from argus.domain.models import Finding
from argus.normalize.enrich import enrich
from argus.policies.rules.base import DetectionContext, run_detector
from argus.policies.rules.registry import tier0_detectors
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.metadata import ZONES
from argus.state.frequency import InMemoryFrequencyStore, contact_counts
from tests.unit.test_temporal_factory import PACK

pytestmark = pytest.mark.integration

FINAL_BOTH_WAYS = ("INV-03", "INV-05")  # decided by structured inputs only: exact agreement


def test_tier0_findings_agree_with_generator_labels() -> None:
    calls = generate(GeneratorConfig(n=800, seed=1600, families=("A", "B", "C", "D")))
    store = InMemoryFrequencyStore()
    for call in calls:  # the engine registers every placed call (DEC-39)
        store.register(call.record.borrower_id, call.record.call_id, call.record.started_at)
    detectors = tier0_detectors(PACK)
    seen: dict[str, set[FindingKind]] = defaultdict(set)

    for call in calls:
        record = call.record
        normalized = enrich(record, ZONES)
        counts = contact_counts(
            store, record.borrower_id, record.call_id, record.started_at, normalized.zones.keys
        )
        ctx = DetectionContext(contacts=counts)
        labels = call.labels.violated
        for policy_id, detector in detectors.items():
            findings = run_detector(detector, normalized, ctx)
            kinds = {f.kind for f in findings}
            seen[policy_id] |= kinds
            _check_finding_shape(findings)
            violation, flagged = FindingKind.VIOLATION in kinds, bool(kinds - {FindingKind.SIGNAL})
            labelled = policy_id in labels
            where = (policy_id, record.call_id)
            assert FindingKind.ERROR not in kinds, where
            if policy_id in FINAL_BOTH_WAYS:
                assert violation == labelled, where
            elif policy_id in {"INV-01", "INV-02"}:
                # Known zone: exact. Unknown zone: a label needs at least review, and a
                # violation needs a label (it was outside in every candidate, incl. the true one).
                if normalized.zones.known:
                    assert violation == labelled, where
                assert not violation or labelled, where
                assert not labelled or flagged, where
            elif policy_id == "INV-04":
                assert flagged == labelled, where  # missing -> review; late / no lender -> final
            elif policy_id in {"INV-06", "INV-07"}:
                assert violation <= labelled and (not labelled or flagged), where
            elif policy_id == "INV-08":
                assert not violation or labelled, where  # semantic triggers arrive with T09

    # The run must exercise each outcome, or the agreement above proves little.
    assert FindingKind.VIOLATION in seen["INV-01"] and FindingKind.REVIEW in seen["INV-01"]
    for policy_id in ("INV-02", "INV-03", "INV-04", "INV-05", "INV-06", "INV-07", "INV-08"):
        assert FindingKind.VIOLATION in seen[policy_id], policy_id


def _check_finding_shape(findings: list[Finding]) -> None:
    """Acceptance: confidence 1.0 and id@version on every Tier 0 finding; an evidence span on
    every violation that is about something said (everything but INV-01/02/03)."""
    for finding in findings:
        assert finding.confidence == 1.0 and finding.policy_version
        if finding.kind is FindingKind.VIOLATION and finding.policy_id not in {
            "INV-01", "INV-02", "INV-03",
        }:  # fmt: skip
            assert finding.evidence is not None, finding
