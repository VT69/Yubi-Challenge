"""S7 — Evidence integrity: every evidence span exists verbatim in the redacted transcript.

For every finding with evidence, `quote == redacted_turn_text[char_start:char_end]`, the turn
exists, and the quote holds no validatable PII (it is redacted text). Checked on every finding
the real engine produces for the whole sample, and for generated calls from every template
family, adversarial family D included.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.cli import _generator_config
from argus.domain.models import CallRecord, CallVerdict
from argus.engine.build import Engine
from argus.normalize.enrich import enrich
from argus.normalize.pii import find_pii
from argus.policies.loader import load_pack
from argus.simulate.generator import generate
from argus.simulate.seeds import SEED_RANGES
from tests.engine_harness import PACK, judge, sample_records
from tests.strategies import heavy

pytestmark = pytest.mark.invariant

PACK_REGISTRY = load_pack(PACK)


def evidence_problems(engine: Engine, record: CallRecord, verdict: CallVerdict) -> list[str]:
    redacted = enrich(record, engine.detectors.candidate_zones).record.turns
    problems = []
    for f in verdict.findings:
        span = f.evidence
        if span is None:
            continue
        where = f"{record.call_id} {f.policy_id} tier {int(f.tier)} turn {span.turn_idx}"
        if not 0 <= span.turn_idx < len(redacted):
            problems.append(f"{where}: no such turn")
            continue
        text = redacted[span.turn_idx].text
        if not span.char_end <= len(text) or text[span.char_start : span.char_end] != span.quote:
            problems.append(f"{where}: quote is not text[{span.char_start}:{span.char_end}]")
        if find_pii(span.quote):
            problems.append(f"{where}: quote holds PII")
    return problems


def test_s7_every_finding_on_the_sample_quotes_the_redacted_transcript(engine: Engine) -> None:
    """S7 over all 200 sample calls and every finding they produce."""
    problems, quoted = [], 0
    for record in sample_records():
        verdict = judge(engine, record)
        quoted += sum(f.evidence is not None for f in verdict.findings)
        problems += evidence_problems(engine, record, verdict)
    assert quoted > 200  # the sample really exercises evidence
    assert problems == []


@heavy()
@given(seed=st.sampled_from(SEED_RANGES["evaluation"]), family=st.sampled_from("ABCD"))
def test_s7_generated_calls_from_every_family_quote_the_redacted_transcript(
    engine: Engine, seed: int, family: str
) -> None:
    calls = generate(_generator_config(PACK_REGISTRY, n=6, seed=seed, families=(family,)))
    for generated in calls:
        verdict = judge(engine, generated.record)
        assert evidence_problems(engine, generated.record, verdict) == []
