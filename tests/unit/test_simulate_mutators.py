"""Mutators: integer-only amount rendering that the parser reads back, and label-safe noise."""

import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.normalize.numbers import parse_amounts
from argus.simulate.model import CallDraft, DraftTurn, Segment
from argus.simulate.mutators import (
    AMOUNT_STYLES,
    asr_noise,
    format_amount,
    indian_grouping,
    split_violation,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("rupees", "grouped"),
    [
        (0, "0"),
        (999, "999"),
        (1_000, "1,000"),
        (1_20_000, "1,20,000"),
        (12_34_56_789, "12,34,56,789"),
    ],
)
def test_indian_grouping(rupees: int, grouped: str) -> None:
    assert indian_grouping(rupees) == grouped


@pytest.mark.parametrize(
    ("style", "text"),
    [
        ("symbol", "₹1,20,000"),
        ("rs", "Rs. 1,20,000"),
        ("digits_rupees", "120000 rupees"),
        ("inr", "INR 1,20,000"),
        ("lakh", "1.2 lakh rupees"),
        ("words", "one lakh twenty thousand rupees"),
    ],
)
def test_format_amount_styles(style: str, text: str) -> None:
    assert format_amount(12_000_000, style) == text


@given(rupees=st.integers(1, 5_00_000), style=st.sampled_from(AMOUNT_STYLES))
def test_every_rendering_parses_back_to_the_same_paise(rupees: int, style: str) -> None:
    """The generator's spoken and written amounts are exactly what the engine will read, so an
    INV-07 label never rests on an amount the parser cannot see."""
    paise = rupees * 100
    text = format_amount(paise, style)
    assert [a.value_paise for a in parse_amounts(f"Your dues are {text} today.")] == [paise]


def test_asr_noise_never_touches_labelled_or_frozen_text() -> None:
    rng = random.Random(1)
    for _ in range(200):
        labelled = Segment("we will send the police", label="POL-01")
        frozen = Segment("₹5,000", frozen=True)
        asr_noise(labelled, rng, 1.0)
        asr_noise(frozen, rng, 1.0)
        assert (labelled.text, frozen.text) == ("we will send the police", "₹5,000")


def test_split_moves_half_a_violation_and_its_trailing_sentences_to_a_new_agent_turn() -> None:
    threat = Segment("pay today or the police will come to your house", label="POL-01")
    tail = [Segment("Goodbye.")]
    draft = CallDraft([DraftTurn("agent", [[Segment("Hello.")], [threat], tail])])
    split_violation(draft, random.Random(0), 1.0)
    assert [t.speaker for t in draft.turns] == ["agent", "agent"]
    first, second = draft.turns
    assert first.sentences[-1][0].label == second.sentences[0][0].label == "POL-01"
    joined = f"{first.sentences[-1][0].text} {second.sentences[0][0].text}"
    assert joined == threat.text
    assert second.sentences[-1] is tail
