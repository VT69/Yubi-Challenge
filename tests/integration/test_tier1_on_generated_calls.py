"""Tier 1 on generated calls: spans are exact, and Tier 1 signals reach Tier 0 (INV-04/08)."""

from collections import Counter

import pytest

from argus.detectors.tier1 import Tier1Detector
from argus.domain.enums import FindingKind
from argus.normalize.enrich import enrich
from argus.policies.lexicons import load_lexicons
from argus.policies.rules.base import DetectionContext
from argus.policies.rules.registry import tier0_detector
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.metadata import ZONES
from tests.unit.test_temporal_factory import PACK

pytestmark = pytest.mark.integration


def test_tier1_spans_are_exact_and_signals_feed_tier0() -> None:
    detector = Tier1Detector(PACK, load_lexicons("policies/lending_v1.yaml", PACK))
    inv04, inv08 = tier0_detector(PACK["INV-04"]), tier0_detector(PACK["INV-08"])
    assert inv04 is not None and inv08 is not None
    calls = generate(GeneratorConfig(n=500, seed=1700, families=("A", "B", "C", "D")))
    outcome: Counter[str] = Counter()
    for call in calls:
        normalized = enrich(call.record, ZONES)
        result = detector.scan(normalized)
        texts = [t.text for t in normalized.record.turns]
        for hit in result.hits:
            assert 0 <= hit.start < hit.end <= len(texts[hit.turn_idx])
        for finding in result.findings:
            span = finding.evidence
            assert span is not None
            assert texts[span.turn_idx][span.char_start : span.char_end] == span.quote
            assert finding.kind in {FindingKind.SIGNAL, FindingKind.REVIEW}  # never final
        bare, fed = DetectionContext(), DetectionContext(signals=result.signals)
        labelled = "INV-08" in call.labels.violated
        before = bool(inv08.detect(normalized, bare))
        after = bool(inv08.detect(normalized, fed))
        outcome["inv08_labelled"] += labelled
        outcome["inv08_flagged_before"] += labelled and before
        outcome["inv08_flagged_after"] += labelled and after
        # INV-04: a template match can only turn MISSING into PASS, never add a violation.
        kinds_bare = {f.kind for f in inv04.detect(normalized, bare)}
        kinds_fed = {f.kind for f in inv04.detect(normalized, fed)}
        assert kinds_fed <= kinds_bare
    before, after = outcome["inv08_flagged_before"], outcome["inv08_flagged_after"]
    print(f"\nINV-08 labelled {outcome['inv08_labelled']}: flagged {before} -> {after} with Tier 1")
    assert after > before
