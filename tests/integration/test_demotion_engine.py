"""Precision-floor demotion through the real engine (DEC-67), with the mock LLM judge on.

On every sample call, no finding of a review_only policy forces VIOLATION under the engine's own
thresholds. The test is not vacuous: without demotion, some of those findings would convict.
"""

import asyncio

import pytest

from argus.detectors.llm.tier3 import judge_from_env
from argus.domain.decision import finding_verdict
from argus.domain.enums import Tier, Verdict
from argus.engine.build import open_engine
from argus.normalize.timezone import resolve_zones
from argus.policies.schema import ClassifierPolicy
from argus.state.frequency import InMemoryFrequencyStore, contact_counts
from tests.engine_harness import CONFIG, sample_records

pytestmark = pytest.mark.integration


def test_demoted_heads_never_convict_on_real_calls_even_with_the_judge() -> None:
    records = sample_records()
    with open_engine(CONFIG, 0, judge_from_env({"ARGUS_LLM": "mock"})) as engine:
        demoted = {p.id for p in engine.detectors.registry.values()
                   if isinstance(p, ClassifierPolicy) and p.review_only}  # fmt: skip
        assert demoted, "the pack demotes at least one head"
        cuts = engine.cascade.thresholds
        uncapped = {pid: t.model_copy(update={"review_only": False}) for pid, t in cuts.items()}
        store = InMemoryFrequencyStore()
        would_convict, judged = 0, 0
        for record in records:
            store.register(record.borrower_id, record.call_id, record.started_at)
            zones = resolve_zones(record.customer_tz, engine.detectors.candidate_zones).keys
            counts = contact_counts(store, record.borrower_id, record.call_id,
                                    record.started_at, zones)  # fmt: skip
            verdict = asyncio.run(engine.cascade.evaluate(record, counts))
            for f in verdict.findings:
                if f.policy_id not in demoted:
                    continue
                assert finding_verdict(f, cuts) <= Verdict.NEEDS_REVIEW, (record.call_id, f)
                would_convict += finding_verdict(f, uncapped) is Verdict.VIOLATION
                judged += f.tier is Tier.LLM_JUDGE
    assert would_convict > 0, "some demoted findings would convict without demotion"
    assert judged > 0, "the judge spoke for a demoted head and was capped too"
