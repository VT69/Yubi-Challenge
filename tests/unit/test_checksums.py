"""Verhoeff check digit (Aadhaar). Written before the implementation (T05).

Every number here is synthetic: built from a pattern and completed with its check digit.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.normalize.checksums import verhoeff_check_digit, verhoeff_valid

pytestmark = pytest.mark.unit

digit_strings = st.text(alphabet="0123456789", min_size=1, max_size=20)


# ------------------------------------------------------------------ published vectors


@pytest.mark.parametrize(
    ("payload", "check"),
    [
        ("236", "3"),  # the textbook example
        ("12345", "1"),
        ("75872", "2"),
        ("0", "4"),
        ("1", "5"),
    ],
)
def test_known_check_digits(payload: str, check: str) -> None:
    assert verhoeff_check_digit(payload) == check
    assert verhoeff_valid(payload + check)


@pytest.mark.parametrize(
    "aadhaar_like",
    ["234123412346", "987654321012", "500000000006"],  # synthetic: pattern + check digit
)
def test_synthetic_twelve_digit_numbers_validate(aadhaar_like: str) -> None:
    assert verhoeff_valid(aadhaar_like)


@pytest.mark.parametrize("number", ["2364", "123450", "234123412345", "987654321011"])
def test_wrong_check_digit_fails(number: str) -> None:
    assert not verhoeff_valid(number)


# ------------------------------------------------------------------ the properties that matter


@given(digit_strings)
def test_appending_the_check_digit_always_validates(payload: str) -> None:
    assert verhoeff_valid(payload + verhoeff_check_digit(payload))


@given(digit_strings)
def test_exactly_one_check_digit_works(payload: str) -> None:
    assert sum(verhoeff_valid(payload + d) for d in "0123456789") == 1


@given(digit_strings, st.data())
def test_every_single_digit_error_is_caught(payload: str, data: st.DataObject) -> None:
    """Verhoeff's first guarantee: changing any one digit breaks the checksum."""
    number = payload + verhoeff_check_digit(payload)
    i = data.draw(st.integers(0, len(number) - 1), label="position")
    wrong = data.draw(st.sampled_from([d for d in "0123456789" if d != number[i]]), label="digit")
    assert not verhoeff_valid(number[:i] + wrong + number[i + 1 :])


@given(digit_strings, st.data())
def test_every_adjacent_transposition_is_caught(payload: str, data: st.DataObject) -> None:
    """Verhoeff's second guarantee (Luhn misses some, e.g. 09 <-> 90): swapping two
    neighbouring, different digits breaks the checksum."""
    number = payload + verhoeff_check_digit(payload)
    i = data.draw(st.integers(0, len(number) - 2), label="position")
    if number[i] == number[i + 1]:
        return  # swapping equal digits changes nothing
    swapped = number[:i] + number[i + 1] + number[i] + number[i + 2 :]
    assert not verhoeff_valid(swapped)


# ------------------------------------------------------------------ input contract


@pytest.mark.parametrize(
    "bad", ["", "12a4", "12 34", "-123", "\u0661\u0662\u0663", "\uff11\uff12\uff13"]
)
def test_non_digit_input_is_rejected(bad: str) -> None:
    """Only ASCII 0-9: Arabic-Indic and full-width digits pass str.isdigit() but are not ours."""
    with pytest.raises(ValueError):
        verhoeff_check_digit(bad)
    with pytest.raises(ValueError):
        verhoeff_valid(bad)
