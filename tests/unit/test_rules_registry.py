"""Tier 0 detectors built from the pack, and fail-closed wrapping."""

from pathlib import Path

import pytest

from argus.domain.enums import FindingKind
from argus.domain.models import Finding
from argus.normalize.enrich import NormalizedCall
from argus.policies.loader import load_pack
from argus.policies.rules.base import DetectionContext, run_detector
from argus.policies.rules.registry import tier0_detector, tier0_detectors
from argus.policies.schema import Policy
from tests.builders import normalized, record

pytestmark = pytest.mark.unit

PACK = load_pack(Path("policies/lending_v1.yaml"))


def test_every_invariant_gets_a_tier0_rule_and_semantic_policies_do_not() -> None:
    detectors = tier0_detectors(PACK)
    assert sorted(detectors) == [f"INV-0{i}" for i in range(1, 9)]
    assert tier0_detector(PACK["POL-01"]) is None
    assert all(d.policy is PACK[pid] for pid, d in detectors.items())


class Exploding:
    def __init__(self, policy: Policy) -> None:
        self.policy = policy

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
        raise RuntimeError("secret transcript text must not leak into the message")


def test_a_failing_rule_becomes_an_error_finding_never_a_pass() -> None:
    (finding,) = run_detector(Exploding(PACK["INV-05"]), normalized(record()), DetectionContext())
    assert finding.kind is FindingKind.ERROR and finding.policy_id == "INV-05"
    assert "secret" not in finding.message  # exception text may hold transcript text or PII
