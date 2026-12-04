"""Check-digit algorithms used by the PII validators (INV-06, S8).

Verhoeff validates Aadhaar numbers; Luhn validates card numbers. Every function accepts only a
non-empty string of ASCII digits 0-9 and raises ValueError otherwise. Normalization has already
turned full-width and other Unicode digits into ASCII, so anything else here is a caller bug.
"""

from typing import Final

_DIGITS: Final = frozenset("0123456789")

# Verhoeff (1969). D is multiplication in the dihedral group D5 (the symmetries of a pentagon).
# D5 is not commutative, so swapping two neighbouring digits changes the result: that is what
# catches the transpositions Luhn misses.
_D: Final = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
# _P[k] is the permutation (1 5 7 6 2 8 3 0 9 4) applied k times; it repeats every 8 positions.
# Scrambling each digit by its position is what makes the same digit count differently elsewhere.
_P: Final = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)
_INV: Final = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)  # _D[a][_INV[a]] == 0


def _require_digits(value: str) -> None:
    # Not str.isdigit(): it also accepts Arabic-Indic and full-width digits.
    if not value or not _DIGITS.issuperset(value):
        raise ValueError(f"expected a non-empty string of ASCII digits, got {len(value)} chars")


def _verhoeff_state(digits: str, first_position: int) -> int:
    """Fold the digits right to left; position 0 is the (existing or future) check digit."""
    state = 0
    for position, char in enumerate(reversed(digits), start=first_position):
        state = _D[state][_P[position % 8][int(char)]]
    return state


def verhoeff_check_digit(digits: str) -> str:
    """Return the Verhoeff check digit to append to `digits`: "236" -> "3"."""
    _require_digits(digits)
    # The check digit will take position 0, so the payload starts at position 1.
    return str(_INV[_verhoeff_state(digits, first_position=1)])


def verhoeff_valid(number: str) -> bool:
    """True if `number` (payload + check digit) passes the Verhoeff check: "2363" -> True."""
    _require_digits(number)
    return _verhoeff_state(number, first_position=0) == 0


def luhn_valid(number: str) -> bool:
    """True if `number` passes the Luhn (mod 10) check used by payment card numbers."""
    _require_digits(number)
    total = 0
    for position, char in enumerate(reversed(number)):
        value = int(char)
        if position % 2:  # every second digit from the right is doubled
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def luhn_check_digit(digits: str) -> str:
    """Return the Luhn check digit to append to `digits` (used to build synthetic test cards)."""
    _require_digits(digits)
    return next(d for d in "0123456789" if luhn_valid(digits + d))
