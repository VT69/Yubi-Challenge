"""PII detectors: PAN, Aadhaar, card, bank account and Indian mobile numbers (INV-06, S8).

`find_pii(text)` returns every match with its span in the *original* string. Detection runs on the
normalized view (NFKC + casefold), so full-width digits, odd spaces and upper/lower case don't
hide a number, and the offset map turns each hit back into exact original offsets.

Digit-based PII is found in two steps:

1. **Units.** A unit is a written digit group ("2341") or a spoken digit ("two", "oh"; "double
   four" -> "44", "triple nine" -> "999"). Units next to each other, separated only by a space or
   hyphen (plus commas between spoken digits), form a *run*. "2341 2341 2346",
   "98765-43210" and "two three four one ..." are each one run.
2. **Classification.** Inside a run, the longest stretch of whole units that classifies wins,
   scanning left to right:
   - 9-18 digits after an account context word ("account", "a/c", "acct", "khata") -> ACCOUNT.
     The context wins over the checksums: a 12-digit account number passes Verhoeff 1 time in 10.
   - 12 digits, first digit 2-9, Verhoeff-valid -> AADHAAR.
   - 13-19 digits, Luhn-valid -> CARD.
   - 10 digits starting 6-9, optionally after 0, 91 or +91 -> MOBILE.

PAN is ten characters, AAAAA9999A, whose 4th letter is the holder type (P person, C company, H
HUF, F firm, A AOP, T trust, B BOI, L local authority, J artificial juridical person, G govt).
Limitations: Hindi digit words and PAN spelled out letter by letter are not detected.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum

from argus.normalize.checksums import luhn_valid, verhoeff_valid
from argus.normalize.text import normalize


class PiiKind(StrEnum):
    """Token prefixes: <PAN_1>, <AADHAAR_1>, ..."""

    PAN = "PAN"
    AADHAAR = "AADHAAR"
    CARD = "CARD"
    ACCOUNT = "ACCOUNT"
    MOBILE = "MOBILE"


@dataclass(frozen=True, slots=True)
class PiiMatch:
    """One PII hit. `value` is the canonical raw value: it is PII, so it is kept out of repr."""

    kind: PiiKind
    start: int  # original string offsets, half-open
    end: int
    value: str = field(repr=False)


_PAN = re.compile(r"(?<!\w)[a-z]{3}[pchfatbljg][a-z][ -]?[0-9]{4}[ -]?[a-z](?!\w)")
_SPOKEN = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}  # fmt: skip
_REPEAT = {"double": 2, "triple": 3}
# A written number is bounded by non-digits, not by non-word characters: ASR or obfuscation
# can glue it to a word ("reads386907242987"), and that is still a spoken Aadhaar.
_UNIT = re.compile(
    r"(?<![0-9])(?P<num>[0-9]+)(?![0-9])"
    rf"|(?<![^\W\d_])(?P<word>{'|'.join(sorted(_SPOKEN, key=len, reverse=True))})(?![^\W\d_])"
    r"|(?<![^\W\d_])(?P<repeat>double|triple) (?P<repeated>"
    rf"{'|'.join(sorted(_SPOKEN, key=len, reverse=True))})(?![^\W\d_])"
)
_NUMBER_GAP = re.compile(r" ?- ?| ")  # between two written groups: never "," or "." (amounts)
_SPOKEN_GAP = re.compile(r"[ ,-]{1,3}")
_ACCOUNT_CONTEXT = re.compile(r"(?<![^\W\d_])(?:account|a/c|acct|khata)(?![^\W\d_])")
_CONTEXT_CHARS = 40
_MAX_DIGITS = 20  # longest thing classified: +91 plus a mobile is 12, a card is 19


@dataclass(frozen=True, slots=True)
class _Unit:
    digits: str
    start: int  # normalized-view offsets
    end: int
    spoken: bool


def find_pii(text: str) -> list[PiiMatch]:
    """Every PII match in `text`, ordered by start, non-overlapping."""
    view = normalize(text).normalized
    normalized = view.text
    hits: list[tuple[PiiKind, int, int, str]] = []
    for match in _PAN.finditer(normalized):
        value = re.sub(r"[ -]", "", match.group()).upper()
        hits.append((PiiKind.PAN, match.start(), match.end(), value))
    taken = [(start, end) for _, start, end, _ in hits]
    for run in _runs(normalized, taken):
        hits.extend(_classify_run(normalized, run))

    found = []
    for kind, start, end, value in sorted(hits, key=lambda hit: hit[1]):
        if kind is PiiKind.MOBILE and start > 0 and normalized[start - 1] == "+":
            start -= 1  # keep "+91" whole, so no stray "+" is left in front of the token
        lo, hi = view.to_original(start, end)
        found.append(PiiMatch(kind, lo, hi, value))
    return found


def _units(normalized: str, taken: list[tuple[int, int]]) -> Iterator[_Unit]:
    for match in _UNIT.finditer(normalized):
        if any(start < match.end() and match.start() < end for start, end in taken):
            continue  # inside a PAN
        if match.group("num") is not None:
            yield _Unit(match.group("num"), match.start(), match.end(), spoken=False)
        elif match.group("word") is not None:
            yield _Unit(_SPOKEN[match.group("word")], match.start(), match.end(), spoken=True)
        else:
            digit = _SPOKEN[match.group("repeated")] * _REPEAT[match.group("repeat")]
            yield _Unit(digit, match.start(), match.end(), spoken=True)


def _runs(normalized: str, taken: list[tuple[int, int]]) -> Iterator[list[_Unit]]:
    run: list[_Unit] = []
    for unit in _units(normalized, taken):
        if run and _joins(normalized, run[-1], unit):
            run.append(unit)
            continue
        if run:
            yield run
        run = [unit]
    if run:
        yield run


def _joins(normalized: str, left: _Unit, right: _Unit) -> bool:
    gap = normalized[left.end : right.start]
    pattern = _NUMBER_GAP if not (left.spoken or right.spoken) else _SPOKEN_GAP
    return pattern.fullmatch(gap) is not None


def _classify_run(normalized: str, run: list[_Unit]) -> Iterator[tuple[PiiKind, int, int, str]]:
    i = 0
    while i < len(run):
        context = normalized[max(0, run[i].start - _CONTEXT_CHARS) : run[i].start]
        has_context = _ACCOUNT_CONTEXT.search(context) is not None
        stretches = []  # (end unit index, digits) for every stretch from i of <= _MAX_DIGITS
        digits = ""
        for j in range(i, len(run)):
            digits += run[j].digits
            if len(digits) > _MAX_DIGITS:
                break
            stretches.append((j + 1, digits))
        for j, digits in reversed(stretches):  # longest stretch first
            classified = _classify(digits, has_context)
            if classified is not None:
                kind, value = classified
                yield kind, run[i].start, run[j - 1].end, value
                i = j
                break
        else:
            i += 1


def _classify(digits: str, account_context: bool) -> tuple[PiiKind, str] | None:
    if account_context and 9 <= len(digits) <= 18:
        return PiiKind.ACCOUNT, digits
    if len(digits) == 12 and digits[0] in "23456789" and verhoeff_valid(digits):
        return PiiKind.AADHAAR, digits
    if 13 <= len(digits) <= 19 and luhn_valid(digits):
        return PiiKind.CARD, digits
    for prefix in ("", "0", "91"):
        rest = digits[len(prefix) :]
        if digits.startswith(prefix) and len(rest) == 10 and rest[0] in "6789":
            return PiiKind.MOBILE, rest
    return None
