"""Metamorphic tests for amounts: the same amount in any written or spoken form parses equal.

ARCHITECTURE §7: "₹1,20,000" vs "one lakh twenty thousand" vs "120000 rupees", plus case,
punctuation, whitespace and code-switching changes.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.normalize.number_words import to_indian_words
from argus.normalize.numbers import parse_amounts
from tests.strategies import whole_rupees

pytestmark = pytest.mark.metamorphic


def indian_grouping(n: int) -> str:
    """12345678 -> "1,23,45,678"."""
    digits = str(n)
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([head, *groups, tail])


def forms(rupees: int) -> list[str]:
    return [
        f"₹{rupees}",
        f"₹{indian_grouping(rupees)}",
        f"Rs. {rupees:,}",
        f"INR {indian_grouping(rupees)}",
        f"{rupees} rupees",
        f"{rupees}/-",
        f"{to_indian_words(rupees * 100)} rupees",
        f"rupees {to_indian_words(rupees * 100)}",
    ]


def only_value(text: str) -> int:
    amounts = parse_amounts(text)
    assert len(amounts) == 1, (text, amounts)
    return amounts[0].value_paise


@given(whole_rupees)
def test_digit_grouped_and_word_forms_agree(rupees: int) -> None:
    assert {only_value(form) for form in forms(rupees)} == {rupees * 100}


@given(whole_rupees, st.sampled_from(["your dues are {} today.", "{}, please pay", "pay {}"]))
def test_surrounding_sentence_does_not_change_the_value(rupees: int, template: str) -> None:
    for form in forms(rupees):
        assert only_value(template.format(form)) == rupees * 100


@given(whole_rupees)
def test_case_and_whitespace_do_not_change_the_value(rupees: int) -> None:
    for form in forms(rupees):
        assert only_value(form.upper()) == only_value(form)
        assert only_value("  " + form.replace(" ", " \t ") + "  ") == only_value(form)


@pytest.mark.parametrize(
    ("rupees", "variants"),
    [
        (120_000, ["₹1,20,000", "one lakh twenty thousand", "120000 rupees", "1.2 lakh",
                   "ek lakh bees hazaar", "1 lakh 20 thousand", "ONE LAKH, TWENTY THOUSAND"]),
        (2_000, ["₹2,000", "two thousand rupees", "do hazaar rupaye", "2 thousand rupees",
                 "Rs. 2000", "\uff12\uff10\uff10\uff10 rupees"]),
        (500, ["₹500", "five hundred rupees", "paanch sau rupaye", "Rs 500/-"]),
        (150_000, ["1.5 lakh", "dedh lakh", "one lakh fifty thousand", "₹1,50,000"]),
        (1_500, ["fifteen hundred rupees", "one thousand five hundred rupees", "₹1,500"]),
    ],
)  # fmt: skip
def test_hinglish_and_english_forms_agree(rupees: int, variants: list[str]) -> None:
    assert {only_value(v) for v in variants} == {rupees * 100}
