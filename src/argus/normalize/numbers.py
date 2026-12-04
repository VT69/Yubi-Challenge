"""Spoken and written rupee amounts -> integer paise, with spans into the original text (DEC-21).

Money rule: a number phrase is an amount only if it has a currency cue. That is a prefix
(₹, Rs, Rs., INR, rupees), a suffix (rupees, rs, /-, rupaye, ...), or a lakh/crore scale word
inside the phrase, since lakh and crore are effectively always money in a collections call.
So "2026" alone is a year, not ₹2,026, while "₹2026" and "1.2 lakh" are amounts.

Arithmetic is exact (int and Fraction). A phrase that does not come to a whole number of paise
is dropped rather than rounded.
"""

import re
from dataclasses import dataclass
from fractions import Fraction

from argus.normalize.number_words import (
    CONNECTORS,
    CRORE,
    LAKH,
    PREFIX_CUES,
    SUFFIX_CUES,
    WORDS,
    Role,
)
from argus.normalize.text import NormalizedText, normalize

# Integer part longer than this is not an amount (and stays far below int-parsing limits).
_MAX_DIGITS = 15
_TOKEN = re.compile(r"(?P<num>[0-9]+(?:,[0-9]+)*(?:\.[0-9]+)?)|(?P<word>[^\W\d_]+)|/-|₹|\S")
# 1,20,000 (Indian) or 120,000 (Western) grouping; a bare digit string is always fine.
_GROUPED = re.compile(r"[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+")


@dataclass(frozen=True, slots=True)
class ParsedAmount:
    """An amount found in text. [start, end) indexes the original string and includes cues."""

    value_paise: int
    start: int
    end: int
    text: str


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    start: int
    end: int
    number: tuple[Role, Fraction] | None  # None unless a digit string or a number word


_NUMBER_WORDS = frozenset({Role.UNIT, Role.TEEN, Role.TEN, Role.MULTIPLIER, Role.DIGITS})
# Which role may directly precede each role in one phrase (None = start of the phrase).
_MAY_FOLLOW: dict[Role, frozenset[Role | None]] = {
    Role.ZERO: frozenset({None}),
    Role.DIGITS: frozenset({None, Role.SCALE}),
    Role.MULTIPLIER: frozenset({None, Role.SCALE}),
    Role.TEN: frozenset({None, Role.SCALE, Role.HUNDRED}),
    Role.TEEN: frozenset({None, Role.SCALE, Role.HUNDRED}),
    Role.UNIT: frozenset({None, Role.SCALE, Role.HUNDRED, Role.TEN}),
    Role.HUNDRED: _NUMBER_WORDS,
    Role.SCALE: _NUMBER_WORDS | {Role.HUNDRED, Role.SCALE},
}


class _Phrase:
    """Accumulates one number phrase; `accepts` says whether the next number can join it."""

    def __init__(self) -> None:
        self.total = Fraction(0)  # value of completed scale groups
        self.group = Fraction(0)  # value since the last scale word
        self.last: Role | None = None
        self.last_scale = 0
        self.has_indian_scale = False

    @property
    def value(self) -> Fraction:
        return self.total + self.group

    @property
    def complete(self) -> bool:
        return self.last is not None and self.last != Role.MULTIPLIER

    def accepts(self, role: Role, value: Fraction) -> bool:
        if self.last not in _MAY_FOLLOW[role]:
            return False
        if role is Role.HUNDRED:
            # "five hundred", "fifteen hundred", "do sau"; never twice in one group.
            return 0 < self.group < 100
        if role is Role.SCALE:
            return self._scale_fits(int(value))
        return True

    def _scale_fits(self, scale: int) -> bool:
        """Scales decrease (lakh before thousand); only crore may multiply what precedes it."""
        crore_over_smaller = scale == CRORE and self.last_scale < CRORE
        if self.last is Role.SCALE:
            return crore_over_smaller  # "one lakh crore", "two thousand crore"
        return self.group > 0 and (
            self.last_scale == 0 or scale < self.last_scale or crore_over_smaller
        )

    def take(self, role: Role, value: Fraction) -> None:
        if role in {Role.DIGITS, Role.MULTIPLIER}:
            self.group = value
        elif role in {Role.UNIT, Role.TEEN, Role.TEN}:
            self.group += value
        elif role is Role.HUNDRED:
            self.group *= 100
        elif role is Role.SCALE:
            scale = int(value)
            if self.last_scale and scale > self.last_scale:  # crore after a smaller scale
                self.total = (self.total + self.group) * scale
            else:
                self.total += self.group * scale
            self.group = Fraction(0)
            self.last_scale = scale
            self.has_indian_scale |= scale >= LAKH
        self.last = role


def parse_amounts(source: str | NormalizedText) -> list[ParsedAmount]:
    """Find every rupee amount in `source`, in order of appearance."""
    text = source if isinstance(source, NormalizedText) else normalize(source)
    tokens = _tokenize(text.normalized.text)
    found: list[ParsedAmount] = []
    i = 0
    while i < len(tokens):
        amount, next_i = _amount_at(tokens, i, text)
        if amount is None:
            i += 1
        else:
            found.append(amount)
            i = next_i
    return found


def _amount_at(
    tokens: list[_Token], i: int, text: NormalizedText
) -> tuple[ParsedAmount | None, int]:
    """Try to read [prefix cue] number phrase [suffix cue] starting at token i."""
    j = i
    has_prefix = tokens[i].text in PREFIX_CUES
    if has_prefix:
        j += 1
        if tokens[i].text in {"rs", "inr"} and j < len(tokens) and tokens[j].text == ".":
            j += 1
    phrase = _longest_phrase(tokens, j)
    if phrase is None:
        return None, i
    end, value, has_indian_scale = phrase
    has_suffix = end < len(tokens) and tokens[end].text in SUFFIX_CUES
    if has_suffix:
        end += 1

    paise = value * 100
    if not (has_prefix or has_suffix or has_indian_scale) or paise.denominator != 1:
        return None, i
    start, stop = text.normalized.to_original(tokens[i].start, tokens[end - 1].end)
    return ParsedAmount(int(paise), start, stop, text.original[start:stop]), end


def _longest_phrase(tokens: list[_Token], i: int) -> tuple[int, Fraction, bool] | None:
    """Longest complete number phrase starting at token i: (end index, value, has lakh/crore).

    If the phrase is stopped by a hundred or scale word that cannot join it, the words after its
    last scale really began the next amount: "one lakh one lakh" is two amounts, not 1,00,001.
    The phrase then ends at that last scale word.
    """
    phrase = _Phrase()
    best: tuple[int, Fraction, bool] | None = None
    best_at_scale: tuple[int, Fraction, bool] | None = None
    j = i
    while j < len(tokens):
        token = tokens[j]
        if token.text in CONNECTORS and phrase.last is not None:
            following = tokens[j + 1].number if j + 1 < len(tokens) else None
            if following is None or not phrase.accepts(*following):
                break
            j += 1
            continue
        if token.number is None:
            break
        if not phrase.accepts(*token.number):
            if token.number[0] in {Role.HUNDRED, Role.SCALE} and best_at_scale is not None:
                return best_at_scale
            break
        phrase.take(*token.number)
        j += 1
        if phrase.complete:
            best = (j, phrase.value, phrase.has_indian_scale)
            if phrase.last is Role.SCALE:
                best_at_scale = best
    return best


def _tokenize(normalized: str) -> list[_Token]:
    tokens: list[_Token] = []
    for match in _TOKEN.finditer(normalized):
        word, digits = match.group("word"), match.group("num")
        number: tuple[Role, Fraction] | None = None
        if digits is not None:
            number = _digit_value(digits)
        elif word is not None and word in WORDS:
            number = WORDS[word]
        tokens.append(_Token(match.group(), match.start(), match.end(), number))
    return tokens


def _digit_value(digits: str) -> tuple[Role, Fraction] | None:
    whole, _, fraction = digits.partition(".")
    if _GROUPED.fullmatch(whole) is None:
        return None  # malformed grouping such as 12,0000
    plain = whole.replace(",", "")
    if len(plain) > _MAX_DIGITS or len(fraction) > _MAX_DIGITS:
        return None
    value = Fraction(int(plain))
    if fraction:
        value += Fraction(int(fraction), 10 ** len(fraction))
    return Role.DIGITS, value
