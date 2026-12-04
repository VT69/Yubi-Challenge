"""Spoken and written rupee amounts (DEC-21): table cases, the cue rule and the word renderer."""

import ast
from pathlib import Path

import pytest
from hypothesis import given

from argus.normalize import number_words, numbers
from argus.normalize.number_words import to_indian_words
from argus.normalize.numbers import parse_amounts
from tests.strategies import whole_rupees

pytestmark = pytest.mark.unit

RUPEE = 100  # paise


def values(text: str) -> list[int]:
    return [amount.value_paise for amount in parse_amounts(text)]


@pytest.mark.parametrize(
    ("text", "rupees"),
    [
        # Written forms
        ("₹1,20,000", 120_000),
        ("₹ 1,20,000", 120_000),
        ("120000 rupees", 120_000),
        ("INR 5,000", 5_000),
        ("inr5000", 5_000),
        ("Rs 500", 500),
        ("Rs.500", 500),
        ("500 Rs", 500),
        ("12,34,567 rupees", 1_234_567),  # Indian grouping
        ("1,234,567 rupees", 1_234_567),  # Western grouping
        ("pay 5000/- only", 5_000),
        ("rupees 750", 750),
        ("₹2026", 2_026),  # a currency cue makes even a year-like number money
        # Word forms
        ("one lakh twenty thousand five hundred", 120_500),
        ("fifteen hundred rupees", 1_500),
        ("twelve thousand rupees", 12_000),
        ("twenty-five thousand rupees", 25_000),
        ("rupees five hundred and fifty", 550),
        ("one lakh and twenty thousand", 120_000),
        ("a thousand rupees", 1_000),
        ("zero rupees", 0),
        ("ninety nine rupees", 99),
        ("two thousand crore", 20_000_000_000),
        ("one lakh crore", 10**12),
        # Digits with scale words
        ("1.2 lakh", 120_000),
        ("2 crore", 20_000_000),
        ("5 lakhs", 500_000),
        ("1 lakh 20 thousand", 120_000),
        ("2 crore 50 lakh", 25_000_000),
        ("5 hundred rupees", 500),
        # Romanized Hindi
        ("ek lakh", 100_000),
        ("do hazaar rupaye", 2_000),
        ("paanch sau rupaye", 500),
        ("bees hazaar rupaye", 20_000),
        ("das lakh", 1_000_000),
        ("dedh lakh", 150_000),
        ("dhai lakh", 250_000),
        ("paanch thousand rupees", 5_000),  # code-switched
    ],
)
def test_supported_forms(text: str, rupees: int) -> None:
    assert values(text) == [rupees * RUPEE]


@pytest.mark.parametrize(
    ("text", "paise"),
    [
        ("Rs. 1,20,000.50", 12_000_050),
        ("₹99.5", 9_950),
        ("1.25 lakh", 12_500_000),
        ("1.23456 lakh", 12_345_600),
    ],
)
def test_decimals_are_exact(text: str, paise: int) -> None:
    assert values(text) == [paise]


@pytest.mark.parametrize(
    "text",
    [
        "a few thousand rupees",  # vague
        "some lakhs",
        "thousands of rupees",
        "hundreds of calls",
        "in 2026 we will review",  # year: no currency cue
        "call me at 9876543210",
        "twenty twenty six",
        "twelve thousand steps",  # thousand is not a cue on its own
        "do hazaar",  # nor is hazaar
        "I can do it",  # Hindi "do" needs a scale word after it
        "12,0000 rupees",  # malformed grouping
        "Rs 1.505",  # not a whole number of paise
        "lakh rupees",  # a scale word with no number
        "",
    ],
)
def test_non_amounts_return_nothing(text: str) -> None:
    assert parse_amounts(text) == []


def test_currency_rule_for_years_is_documented_behaviour() -> None:
    """DEC-21: a bare number needs a cue; lakh/crore is itself a cue."""
    assert values("the loan from 2026") == []
    assert values("the loan of ₹2026") == [202_600]
    assert values("1.2 lakh people") == [12_000_000]  # accepted trade-off


def test_spans_point_at_the_original_text() -> None:
    full_width = "\uff11,\uff12\uff10,\uff10\uff10\uff10"  # 1,20,000
    raw = f"Sir, your dues are ₹ {full_width} and EMI is   five   thousand rupees."
    amounts = parse_amounts(raw)
    assert [a.value_paise for a in amounts] == [12_000_000, 500_000]
    for amount in amounts:
        assert raw[amount.start : amount.end] == amount.text
    assert amounts[0].text == f"₹ {full_width}"
    assert amounts[1].text == "five   thousand rupees"


def test_comma_joins_number_words_but_not_separate_numbers() -> None:
    assert values("one lakh, twenty thousand") == [12_000_000]
    assert values("₹5,000, 6,000 calls") == [500_000]  # 6,000 has no cue of its own
    assert values("₹5,000, ₹6,000") == [500_000, 600_000]


def test_hindi_number_word_needs_a_scale_word() -> None:
    """ "do" is 2 only in "do hazaar"/"do sau"; otherwise "can you do rupees 500" reads as ₹2."""
    assert values("can you do rupees 500") == [50_000]
    assert values("ek rupaye") == []


def test_a_scale_word_never_repeats_within_one_amount() -> None:
    """A repeated amount ("one lakh, one lakh") is two amounts, never 1,00,001."""
    assert values("one lakh one lakh") == [10_000_000, 10_000_000]
    assert values("one lakh, one lakh rupees") == [10_000_000, 10_000_000]
    assert values("rupees five thousand three thousand") == [500_000]  # 3 thousand: no cue
    assert values("Rs 5 thousand, Rs 3 thousand") == [500_000, 300_000]


def test_hundred_only_multiplies_a_group_below_one_hundred() -> None:
    assert values("\u20b9500 hundred") == [50_000]
    assert values("fifteen hundred rupees") == [150_000]


def test_several_amounts_in_order() -> None:
    text = "outstanding Rs 1,20,000, EMI 5000 rupees, settle for 80 thousand rupees"
    assert values(text) == [12_000_000, 500_000, 8_000_000]


def test_digit_strings_too_long_to_be_money_are_ignored() -> None:
    assert values("₹" + "9" * 16) == []
    assert values("₹1." + "0" * 5000) == []  # would exceed Python's int-parsing limit


def test_accepts_a_normalized_text() -> None:
    from argus.normalize.text import normalize

    assert values("x") == []
    assert [a.value_paise for a in parse_amounts(normalize("Rs 10"))] == [1_000]


# ------------------------------------------------------------------ to_indian_words


@pytest.mark.parametrize(
    ("rupees", "words"),
    [
        (0, "zero"),
        (7, "seven"),
        (15, "fifteen"),
        (40, "forty"),
        (99, "ninety nine"),
        (100, "one hundred"),
        (1_500, "one thousand five hundred"),
        (120_500, "one lakh twenty thousand five hundred"),
        (10_000_000, "one crore"),
        (1_234_567_890, "one hundred twenty three crore forty five lakh "
                        "sixty seven thousand eight hundred ninety"),
        (10**12, "one lakh crore"),
    ],
)  # fmt: skip
def test_to_indian_words(rupees: int, words: str) -> None:
    assert to_indian_words(rupees * RUPEE) == words


@pytest.mark.parametrize("paise", [-100, 150, 10**16 * RUPEE])
def test_to_indian_words_rejects_unrenderable_amounts(paise: int) -> None:
    with pytest.raises(ValueError, match="rupees"):
        to_indian_words(paise)


@given(whole_rupees)
def test_words_round_trip(rupees: int) -> None:
    """parse_amounts(to_indian_words(x) + " rupees") == x for any whole-rupee amount."""
    text = to_indian_words(rupees * RUPEE) + " rupees"
    amounts = parse_amounts(text)
    assert [a.value_paise for a in amounts] == [rupees * RUPEE]
    assert amounts[0].text == text


# ------------------------------------------------------------------ no float on money


@pytest.mark.parametrize("module", [numbers, number_words])
def test_money_modules_use_no_floats(module: object) -> None:
    """Acceptance criterion: no float arithmetic on money (no float literal, no float())."""
    source = Path(module.__file__).read_text(encoding="utf-8")  # type: ignore[attr-defined]
    tree = ast.parse(source)
    floats = [
        node.lineno
        for node in ast.walk(tree)
        if (isinstance(node, ast.Constant) and isinstance(node.value, float))
        or (isinstance(node, ast.Name) and node.id == "float")
    ]
    assert floats == []
