"""S2 — Fail closed: a detector exception or timeout never produces PASS.

Proven at two levels:
- decision level (T02): any error finding means the verdict is never PASS;
- engine level (T15): faults injected at random into normalization, Tier 1, every Tier 0 rule
  and Tier 2 of the real engine, plus a stage timeout, never yield PASS, and every policy the
  broken component speaks for carries an ERROR finding.
"""

import asyncio
from collections.abc import Callable
from typing import NoReturn

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Verdict
from argus.domain.models import ContactCounts, Finding, Thresholds
from argus.engine import stages
from argus.engine.build import Engine, open_engine, warm
from argus.engine.cascade import Timeouts
from argus.normalize.timezone import resolve_zones
from argus.policies.loader import load_pack
from argus.policies.rules.registry import tier0_detectors
from tests.engine_harness import CONFIG, PACK, judge, sample_records
from tests.strategies import findings, heavy, thresholds_maps

pytestmark = pytest.mark.invariant

RECORDS = sample_records()
RECORD = RECORDS[0]


@given(
    others=st.lists(findings(), max_size=8),
    error=findings(kind=FindingKind.ERROR),
    position=st.integers(min_value=0, max_value=8),
    bands=thresholds_maps(),
)
def test_any_error_finding_means_never_pass(
    others: list[Finding], error: Finding, position: int, bands: dict[str, Thresholds]
) -> None:
    """S2: wherever an error finding sits, and whatever else was found, the verdict is not PASS."""
    combined = [*others[:position], error, *others[position:]]
    assert decide(combined, bands) >= Verdict.NEEDS_REVIEW


@given(errors=st.lists(findings(kind=FindingKind.ERROR), min_size=1, max_size=5))
def test_errors_alone_go_to_review_not_violation(errors: list[Finding]) -> None:
    """S2: errors are doubt, not guilt: on their own they route to a human, never to VIOLATION."""
    assert decide(errors, {}) is Verdict.NEEDS_REVIEW


# ---------------------------------------------------------------- engine level

RULES = sorted(tier0_detectors(load_pack(PACK)))
COMPONENTS = ["enrich", "tier1", "classifier", *RULES]


class _Broken:
    def __init__(self, policy: object, error: type[Exception]) -> None:
        self.policy, self.error = policy, error

    def detect(self, call: object, ctx: object) -> list[Finding]:
        raise self.error("injected")


def _raiser(error: type[Exception]) -> Callable[..., NoReturn]:
    def raise_(*_: object, **__: object) -> NoReturn:
        raise error("injected")

    return raise_


@heavy()
@given(
    index=st.integers(0, 199),
    broken=st.sets(st.sampled_from(COMPONENTS), min_size=1, max_size=4),
    error=st.sampled_from([RuntimeError, ValueError, KeyError, ZeroDivisionError, MemoryError]),
)
def test_s2_random_detector_faults_in_the_real_engine_never_yield_pass(
    engine: Engine, index: int, broken: set[str], error: type[Exception]
) -> None:
    """S2: break any mix of components; the call is never PASS, and each broken component's
    policies all carry an ERROR finding."""
    record = RECORDS[index]
    loaded = stages._detectors()
    with pytest.MonkeyPatch.context() as mp:
        if "enrich" in broken:
            mp.setattr(stages, "enrich", _raiser(error))
        if "tier1" in broken:
            mp.setattr(loaded.tier1, "scan", _raiser(error))
        if "classifier" in broken:
            mp.setattr(loaded.classifier, "detect_batch", _raiser(error))
        for pid in broken & set(RULES):
            mp.setitem(loaded.tier0, pid, _Broken(loaded.tier0[pid].policy, error))
        verdict = judge(engine, record)
    assert verdict.verdict is not Verdict.PASS
    errored = {f.policy_id for f in verdict.findings if f.kind is FindingKind.ERROR}
    expected: set[str] = set()
    if "enrich" in broken:  # nothing could be read: every rule and head is unjudged
        expected = set(loaded.rules_ids) | set(loaded.classifier_ids)
    else:
        if "tier1" in broken or "classifier" in broken:
            expected |= set(loaded.classifier_ids)
        expected |= broken & set(RULES)
    assert expected <= errored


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
