"""Number vocabulary (English and basic romanized Hindi) and the Indian-system word renderer.

Values are exact: integers, or a Fraction for "dedh" (1.5) and "dhai" (2.5). No floats touch money.
"""

from enum import StrEnum
from fractions import Fraction
from typing import Final

THOUSAND: Final = 1_000
LAKH: Final = 100_000
CRORE: Final = 10_000_000
# Largest rupee amount to_indian_words renders: under one crore crore (DEC-21).
MAX_RENDERED_RUPEES: Final = CRORE * CRORE


class Role(StrEnum):
    """How a number word combines with its neighbours."""

    ZERO = "zero"
    UNIT = "unit"  # 1-9
    TEEN = "teen"  # 10-19
    TEN = "ten"  # 20, 30, ... 90
    HUNDRED = "hundred"
    SCALE = "scale"  # thousand, lakh, crore
    DIGITS = "digits"  # a written number such as 1,20,000 or 1.2
    # Only a number when a hundred or scale word follows ("do hazaar", "a lakh", "dedh lakh").
    MULTIPLIER = "multiplier"


_UNITS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
          "eighteen", "nineteen"]  # fmt: skip
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

_HINDI: dict[str, Fraction] = {
    word: Fraction(value)
    for value, words in {
        1: ["ek"], 2: ["do"], 3: ["teen"], 4: ["char", "chaar"], 5: ["paanch", "panch"],
        6: ["chhe", "chhah", "chah"], 7: ["saat"], 8: ["aath"], 9: ["nau"], 10: ["das"],
        11: ["gyarah", "gyaarah"], 12: ["barah", "baarah"], 13: ["terah"], 14: ["chaudah"],
        15: ["pandrah"], 16: ["solah"], 17: ["satrah"], 18: ["atharah"], 19: ["unnis"],
        20: ["bees"], 25: ["pachees"], 30: ["tees"], 40: ["chalis", "chaalis"],
        50: ["pachas", "pachaas"], 60: ["saath"], 70: ["sattar"], 80: ["assi"], 90: ["nabbe"],
    }.items()
    for word in words
}  # fmt: skip

WORDS: Final[dict[str, tuple[Role, Fraction]]] = {
    "zero": (Role.ZERO, Fraction(0)),
    **{w: (Role.UNIT, Fraction(i)) for i, w in enumerate(_UNITS, start=1)},
    **{w: (Role.TEEN, Fraction(i)) for i, w in enumerate(_TEENS, start=10)},
    **{w: (Role.TEN, Fraction(10 * i)) for i, w in enumerate(_TENS, start=2)},
    "hundred": (Role.HUNDRED, Fraction(100)),
    "sau": (Role.HUNDRED, Fraction(100)),
    **{w: (Role.SCALE, Fraction(THOUSAND)) for w in ["thousand", "hazaar", "hazar", "hajar"]},
    **{w: (Role.SCALE, Fraction(LAKH)) for w in ["lakh", "lakhs", "lac", "lacs", "laakh"]},
    **{w: (Role.SCALE, Fraction(CRORE)) for w in ["crore", "crores", "karod", "karor"]},
    "a": (Role.MULTIPLIER, Fraction(1)),
    "dedh": (Role.MULTIPLIER, Fraction(3, 2)),
    "dhai": (Role.MULTIPLIER, Fraction(5, 2)),
    **{w: (Role.MULTIPLIER, value) for w, value in _HINDI.items()},
}

# May join number words: "five hundred and fifty", "twenty-five", "one lakh, twenty thousand".
CONNECTORS: Final = frozenset({"and", "-", ","})
PREFIX_CUES: Final = frozenset({"₹", "rs", "inr", "rupees", "rupee"})
SUFFIX_CUES: Final = frozenset(
    {"rupees", "rupee", "rs", "inr", "/-", "rupaye", "rupaiye", "rupay", "rupiya", "rupiye"}
)


def to_indian_words(paise: int) -> str:
    """Render a whole-rupee amount in Indian-system English words.

    120_050_000 paise -> "twelve lakh five thousand five hundred". No "and", no currency word.
    Raises ValueError for negative amounts, part-rupee amounts and amounts of one crore crore or
    more (DEC-21).
    """
    if paise < 0 or paise % 100:
        raise ValueError(f"{paise} paise is not a non-negative whole number of rupees")
    rupees = paise // 100
    if rupees >= MAX_RENDERED_RUPEES:
        raise ValueError(f"{rupees} rupees is too large to render (limit: one crore crore)")
    return " ".join(_words(rupees)) if rupees else "zero"


def _words(n: int) -> list[str]:
    """Words for 0 < n < one crore crore. The crore multiplier is itself rendered recursively."""
    parts: list[str] = []
    crores, n = divmod(n, CRORE)
    if crores:
        parts += [*_words(crores), "crore"]
    for scale, name in ((LAKH, "lakh"), (THOUSAND, "thousand")):
        count, n = divmod(n, scale)
        if count:
            parts += [*_below_hundred(count), name]
    hundreds, n = divmod(n, 100)
    if hundreds:
        parts += [_UNITS[hundreds - 1], "hundred"]
    if n:
        parts += _below_hundred(n)
    return parts


def _below_hundred(n: int) -> list[str]:
    if n < 10:
        return [_UNITS[n - 1]]
    if n < 20:
        return [_TEENS[n - 10]]
    tens, unit = divmod(n, 10)
    return [_TENS[tens - 2]] + ([_UNITS[unit - 1]] if unit else [])
