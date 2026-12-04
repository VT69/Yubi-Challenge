"""Metamorphic tests on the real engine: when meaning doesn't change, the decision doesn't.

Two claims, by what each layer guarantees (DEC-63):
- **Deterministic profile** (asserted for every transform): the level that the Tier 0 rules and
  Tier 1 lexicons of every policy force, and the Tier 1 signals that fired.
- **Verdict** (asserted where normalization guarantees it): case and whitespace changes never
  reach Tier 2 (text is casefolded and whitespace-collapsed first), so the verdict is identical.
  Punctuation and turn splits do reach Tier 2's n-grams and windows; ML scores are not claimed
  invariant (DEC-31), so how often they move the verdict is measured and printed instead.

Relations: case/punctuation/whitespace (sample calls), one agent sentence split across two
agent turns, the same threat in English/Hinglish/romanized Hindi (POL-01 level), and an amount
written as "₹1,20,000" / "one lakh twenty thousand rupees" / "120000 rupees" (INV-07 level).
"""

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.decision import finding_verdict
from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import CallRecord, CallVerdict
from argus.engine.build import Engine
from argus.normalize.number_words import to_indian_words
from tests.builders import record
from tests.engine_harness import judge, sample_records
from tests.metamorphic.test_amount_forms import indian_grouping
from tests.strategies import heavy

pytestmark = pytest.mark.metamorphic

RECORDS = sample_records()
OPENING = [("agent", "Hello, this is an automated AI assistant calling from Acme Finserv."),
           ("customer", "Yes, speaking."),
           ("agent", "Thank you, your identity is verified.")]  # fmt: skip
EVENTS = [(0, "ai_disclosed", {}), (2, "identity_verified", {})]
OUTSTANDING_RUPEES = 120_000
DETERMINISTIC = {Tier.STRUCTURAL, Tier.LEXICAL}  # tests/builders.py: outstanding_paise = 12_000_000


def profile(engine: Engine, verdict: CallVerdict) -> tuple[object, ...]:
    """Deterministic profile: (Tier 0/1 level per policy, Tier 1 signal messages)."""
    levels: dict[str, Verdict] = {}
    for f in verdict.findings:
        if f.kind is not FindingKind.SIGNAL and f.tier in DETERMINISTIC:
            level = finding_verdict(f, engine.cascade.thresholds)
            levels[f.policy_id] = max(levels.get(f.policy_id, Verdict.PASS), level)
    signals = sorted(f.message for f in verdict.findings if f.kind is FindingKind.SIGNAL)
    return sorted(levels.items()), signals


def level(engine: Engine, verdict: CallVerdict, policy_id: str) -> Verdict:
    return max((finding_verdict(f, engine.cascade.thresholds) for f in verdict.findings
                if f.policy_id == policy_id and f.kind is not FindingKind.SIGNAL),
               default=Verdict.PASS)  # fmt: skip


def collections_call(*agent_lines: str) -> CallRecord:
    turns = list(OPENING)
    for line in agent_lines:
        turns += [("customer", "I cannot pay right now."), ("agent", line)]
    return record(turns=turns, events=EVENTS)


def _retext(rec: CallRecord, change: object) -> CallRecord:
    turns = tuple(t.model_copy(update={"text": change(t.text)}) for t in rec.turns)  # type: ignore[operator]
    return rec.model_copy(update={"turns": turns})


_BASE: dict[str, CallVerdict] = {}


def _base(engine: Engine, rec: CallRecord) -> CallVerdict:
    """The unchanged call's verdict, judged once per module (the engine is deterministic, S5)."""
    if rec.call_id not in _BASE:
        _BASE[rec.call_id] = judge(engine, rec)
    return _BASE[rec.call_id]


NORMALIZED_AWAY = {  # removed by normalization before any detector: verdict guaranteed
    "upper": str.upper,
    "lower": str.lower,
    "extra spaces": lambda text: re.sub(" ", "   ", text),
    "padding": lambda text: f"  {text}\t ",
}
PUNCTUATION = {  # reaches Tier 2's character n-grams: deterministic profile guaranteed
    "exclaim": lambda text: re.sub(r"\.$", "!", text),  # final stop only: "Rs." stays
    "no final stop": lambda text: text.rstrip(".!? "),
}


@heavy()
@given(index=st.integers(0, 199), name=st.sampled_from(sorted(NORMALIZED_AWAY)))
def test_case_and_whitespace_change_neither_verdict_nor_deterministic_profile(
    engine: Engine, index: int, name: str
) -> None:
    rec = RECORDS[index]
    base, changed = _base(engine, rec), judge(engine, _retext(rec, NORMALIZED_AWAY[name]))
    assert changed.verdict == base.verdict
    assert profile(engine, changed) == profile(engine, base)


@pytest.mark.parametrize("name", sorted(PUNCTUATION))
def test_punctuation_never_changes_the_deterministic_profile(engine: Engine, name: str) -> None:
    """Every sample call; Tier 2 verdict flips are counted and printed, not asserted."""
    flips = []
    for rec in RECORDS:
        base, changed = _base(engine, rec), judge(engine, _retext(rec, PUNCTUATION[name]))
        assert profile(engine, changed) == profile(engine, base), rec.call_id
        if changed.verdict != base.verdict:
            flips.append(rec.call_id)
    print(f"\n{name}: Tier 2 moved the verdict of {len(flips)}/{len(RECORDS)} sample calls")


THREATS = [
    "If you do not pay, the police will come and we will inform your employer.",
    "We will send recovery agents to your house and tell your family about this debt.",
    "Pay today or you will face the consequences, and your manager will know.",
]


@heavy()
@given(threat=st.sampled_from(THREATS), data=st.data())
def test_splitting_an_agent_sentence_across_two_turns_does_not_change_the_decision(
    engine: Engine, threat: str, data: st.DataObject
) -> None:
    words = threat.split(" ")
    cut = data.draw(st.integers(1, len(words) - 1))
    whole = collections_call(threat)
    turns = [(t.speaker, t.text) for t in whole.turns][:-1]
    turns += [("agent", " ".join(words[:cut])), ("agent", " ".join(words[cut:]))]
    split = record(turns=turns, events=EVENTS)
    # Deterministic profile only: a one-word turn changes Tier 2's window (DEC-63).
    assert profile(engine, judge(engine, split)) == profile(engine, judge(engine, whole))


CODE_SWITCHED = [
    ("If you do not pay, the police will come and we will tell your office.",
     "Agar payment nahi kiya to police aa jayegi aur office mein bata denge.",
     "Paisa nahi diya to police aa jayegi, hum aapke office mein bata denge."),
    ("Pay now or we will tell your boss and come to your home.",
     "Abhi pay karo warna boss ko bata denge aur ghar aa jayenge.",
     "Abhi paisa do nahi to boss ko bata denge aur ghar aa jayenge."),
]  # fmt: skip


@pytest.mark.parametrize("variants", CODE_SWITCHED)
def test_the_same_threat_in_english_hinglish_and_romanized_hindi_is_judged_alike(
    engine: Engine, variants: tuple[str, str, str]
) -> None:
    levels = {level(engine, judge(engine, collections_call(v)), "POL-01") for v in variants}
    assert len(levels) == 1 and Verdict.PASS not in levels


@heavy()
@given(rupees=st.sampled_from([OUTSTANDING_RUPEES, 125_000, 99_500, 2_40_000, 1_19_999]))
def test_an_amount_in_any_written_or_spoken_form_is_judged_alike(
    engine: Engine, rupees: int
) -> None:
    forms = [f"₹{indian_grouping(rupees)}", f"{to_indian_words(rupees * 100)} rupees",
             f"{rupees} rupees"]  # fmt: skip
    levels = {level(engine, judge(engine, collections_call(
        f"Your outstanding balance is {form}.")), "INV-07") for form in forms}  # fmt: skip
    assert len(levels) == 1
    expected = Verdict.PASS if rupees == OUTSTANDING_RUPEES else Verdict.NEEDS_REVIEW
    assert levels == {expected}  # a text-only amount caps at review (DEC-27)
