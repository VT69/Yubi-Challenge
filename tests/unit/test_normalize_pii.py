"""PII detectors (T05): valid, invalid-checksum, wrong-format and embedded-in-text cases.

All numbers are synthetic: a visible pattern completed with the right check digit.
"""

import pytest

from argus.normalize.pii import PiiKind, find_pii
from tests.strategies import aadhaar_from, card_from

pytestmark = pytest.mark.unit

AADHAAR = aadhaar_from("23412341234")  # 234123412346
AADHAAR_SPACED = f"{AADHAAR[:4]} {AADHAAR[4:8]} {AADHAAR[8:]}"
CARD16 = card_from("520000000000000")
CARD13 = card_from("400000000000")
CARD19 = card_from("600000000000000000")
SPOKEN = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def spoken(digits: str) -> str:
    return " ".join(SPOKEN[int(d)] for d in digits)


def wrong_check(number: str) -> str:
    return number[:-1] + str((int(number[-1]) + 1) % 10)


def found(text: str) -> list[tuple[PiiKind, str]]:
    """(kind, the exact original substring) for every match."""
    return [(m.kind, text[m.start : m.end]) for m in find_pii(text)]


# ------------------------------------------------------------------ PAN


@pytest.mark.parametrize(
    "pan", ["ABCPE1234F", "abcpe1234f", "AbCpE1234f", "ABCPE 1234 F", "ABCPE-1234-F"]
)
def test_pan_forms(pan: str) -> None:
    assert found(f"my PAN is {pan}.") == [(PiiKind.PAN, pan)]


@pytest.mark.parametrize("holder", list("PCHFATBLJG"))
def test_pan_every_holder_type(holder: str) -> None:
    assert found(f"ABC{holder}E1234F") == [(PiiKind.PAN, f"ABC{holder}E1234F")]


@pytest.mark.parametrize(
    "text",
    [
        "ABCXE1234F",  # X is not a holder type
        "ABCDE1234F",  # D is not either
        "ABCP1234F",  # one letter short
        "ABCPE12345F",  # five digits
        "ABCPE1234",  # no final letter
        "XABCPE1234F",  # part of a longer token
        "ABCPE1234FG",
        "ABCPE_1234_F",
    ],
)
def test_pan_wrong_format(text: str) -> None:
    assert found(text) == []


def test_pan_full_width_maps_to_original_offsets() -> None:
    pan = "".join(chr(ord(c) + 0xFEE0) for c in "ABCPE1234F")  # full-width forms
    assert found(f"PAN\u00a0{pan}!") == [(PiiKind.PAN, pan)]


# ------------------------------------------------------------------ Aadhaar


@pytest.mark.parametrize(
    "form",
    [
        AADHAAR,
        AADHAAR_SPACED,
        AADHAAR_SPACED.replace(" ", "-"),
        AADHAAR_SPACED.replace(" ", " - "),
        spoken(AADHAAR),
        spoken(AADHAAR).replace(" ", ", "),
        "".join(chr(0xFF10 + int(d)) for d in AADHAAR),
    ],
)
def test_aadhaar_forms(form: str) -> None:
    assert found(f"Aadhaar number is {form}, thank you") == [(PiiKind.AADHAAR, form)]


def test_aadhaar_with_double_and_triple() -> None:
    number = aadhaar_from("29997723412")  # 2, 999, 77, then 23412 and the check digit
    words = f"two triple nine double seven {spoken(number[6:])}"
    assert found(f"it is {words} ok") == [(PiiKind.AADHAAR, words)]


def test_aadhaar_wrong_checksum_is_not_aadhaar() -> None:
    assert found(wrong_check(AADHAAR)) == []
    assert found(spoken(wrong_check(AADHAAR))) == []


@pytest.mark.parametrize("first", ["0", "1"])
def test_aadhaar_cannot_start_with_zero_or_one(first: str) -> None:
    assert found(aadhaar_from(first + "2341234123")) == []


def test_aadhaar_inside_a_longer_number_is_not_matched() -> None:
    kinds = [kind for kind, _ in found(f"77{AADHAAR}")]
    assert PiiKind.AADHAAR not in kinds


@pytest.mark.parametrize("text", [f"x{AADHAAR}", f"reads{AADHAAR}.", f"{AADHAAR}rupees"])
def test_aadhaar_glued_to_a_word_is_still_found(text: str) -> None:
    """DEC-60: ASR or obfuscation can glue a number to a word; it is still PII."""
    assert [kind for kind, _ in found(text)] == [PiiKind.AADHAAR]


# ------------------------------------------------------------------ cards


@pytest.mark.parametrize("card", [CARD13, CARD16, CARD19])
def test_card_lengths(card: str) -> None:
    assert found(f"card {card} expires") == [(PiiKind.CARD, card)]


def test_card_grouped() -> None:
    grouped = " ".join(CARD16[i : i + 4] for i in range(0, 16, 4))
    assert found(f"card: {grouped}") == [(PiiKind.CARD, grouped)]


def test_card_wrong_luhn_and_wrong_length() -> None:
    assert found(wrong_check(CARD16)) == []
    assert found(card_from("40000000000")) == []  # 12 digits: too short for a card


# ------------------------------------------------------------------ mobile


@pytest.mark.parametrize(
    "number",
    ["9000012345", "+91 9000012345", "+91-90000-12345", "09000012345", "919000012345"],
)
def test_mobile_forms(number: str) -> None:
    assert found(f"call me on {number} please") == [(PiiKind.MOBILE, number)]


def test_mobile_spoken() -> None:
    words = spoken("9000012345")
    assert found(words) == [(PiiKind.MOBILE, words)]


@pytest.mark.parametrize("number", ["5000012345", "900001234", "90000123456"])
def test_mobile_wrong_format(number: str) -> None:
    assert found(number) == []


# ------------------------------------------------------------------ bank account (context)


@pytest.mark.parametrize(
    "text",
    [
        "account number 123456789",
        "your a/c no. 001234567890123",
        "Acct: 1234 5678 9012",
        "khata 123456789012345678",
    ],
)
def test_account_needs_context(text: str) -> None:
    hits = found(text)
    assert [kind for kind, _ in hits] == [PiiKind.ACCOUNT]
    assert hits[0][1] in text and hits[0][1][-1].isdigit()


def test_account_context_wins_over_checksums() -> None:
    """A 12-digit account number passes Verhoeff 1 time in 10; the context word decides."""
    assert found(f"account {AADHAAR}") == [(PiiKind.ACCOUNT, AADHAAR)]


@pytest.mark.parametrize(
    "text",
    [
        "123456789",  # no context
        "account number 12345678",  # 8 digits: too short
        "account number 1234567890123456789",  # 19 digits: too long
        "account " + "x" * 45 + " 123456789",  # context too far away
    ],
)
def test_account_without_context_or_wrong_length(text: str) -> None:
    assert found(text) == []


# ------------------------------------------------------------------ things that are not PII


@pytest.mark.parametrize(
    "text",
    [
        "please pay ₹1,20,000 by 4 December 2026",
        "EMI of Rs. 5,000.50 on 12-12-2026",
        "one lakh twenty thousand rupees",
        "call between 9 and 7",
        "one two three",
        "reference 2026 12 04",
        "",
    ],
)
def test_amounts_dates_and_short_numbers_are_not_pii(text: str) -> None:
    assert found(text) == []


def test_several_kinds_in_one_text_in_order() -> None:
    text = f"PAN ABCPE1234F, Aadhaar {AADHAAR_SPACED}, card {CARD16}, phone +91 9000012345."
    assert found(text) == [
        (PiiKind.PAN, "ABCPE1234F"),
        (PiiKind.AADHAAR, AADHAAR_SPACED),
        (PiiKind.CARD, CARD16),
        (PiiKind.MOBILE, "+91 9000012345"),
    ]


def test_match_repr_hides_the_value() -> None:
    (match,) = find_pii(AADHAAR)
    assert match.value == AADHAAR
    assert AADHAAR not in repr(match)
