"""Replace PII in a call's turns with typed tokens, and collect INV-06 signals (ARCHITECTURE §5).

Tokens are consistent within one call: the same Aadhaar spoken twice becomes <AADHAAR_1> both
times, a second one becomes <AADHAAR_2>. The token -> value vault lives in memory only. It hides
its values from repr and refuses to be pickled, so it cannot be logged or persisted by accident.
`enrich` drops it, so nothing downstream of normalization ever holds raw PII.

INV-06 signals are emitted for agent turns only, for PAN, Aadhaar, card and account numbers (a
phone number is redacted but is not an INV-06 breach). `final` is True for the format + checksum
validated kinds (DEC-34) and False for account numbers, which are found by context words alone, so
under DEC-27 they can only send a call to review.
"""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NoReturn

from argus.domain.models import Turn
from argus.normalize.pii import PiiKind, find_pii

INV06_KINDS = frozenset({PiiKind.PAN, PiiKind.AADHAAR, PiiKind.CARD, PiiKind.ACCOUNT})
FINAL_KINDS = frozenset({PiiKind.PAN, PiiKind.AADHAAR, PiiKind.CARD})


class PiiVault:
    """Token -> raw value for one call, in memory only."""

    __slots__ = ("_by_token", "_by_value", "_counts")

    def __init__(self) -> None:
        self._by_token: dict[str, str] = {}
        self._by_value: dict[tuple[PiiKind, str], str] = {}
        self._counts: dict[PiiKind, int] = {}

    def token_for(self, kind: PiiKind, value: str) -> str:
        """The call-stable token for `value`, allocating the next number on first sight."""
        key = (kind, value)
        if key not in self._by_value:
            self._counts[kind] = self._counts.get(kind, 0) + 1
            token = f"<{kind.value}_{self._counts[kind]}>"
            self._by_value[key] = token
            self._by_token[token] = value
        return self._by_value[key]

    def reveal(self, token: str) -> str:
        """The raw value behind `token`, for an authorised caller; the pipeline never calls it."""
        return self._by_token[token]

    def __len__(self) -> int:
        return len(self._by_token)

    def __repr__(self) -> str:
        return f"PiiVault({len(self)} tokens)"

    def __reduce__(self) -> NoReturn:
        raise TypeError("PiiVault holds raw PII and must never be serialized or persisted")


@dataclass(frozen=True, slots=True)
class PiiSignal:
    """Agent-spoken PII for INV-06. [start, end) is the token's span in the redacted turn text."""

    turn_idx: int
    kind: PiiKind
    token: str
    start: int
    end: int
    final: bool


@dataclass(frozen=True, slots=True)
class RedactedTurns:
    """Redacted turns, INV-06 signals, and the in-memory vault."""

    turns: tuple[Turn, ...]
    signals: tuple[PiiSignal, ...]
    vault: PiiVault = field(repr=False, compare=False)


def redact(turns: Iterable[Turn]) -> RedactedTurns:
    """Replace every PII match in every turn with its call-stable token."""
    vault = PiiVault()
    redacted: list[Turn] = []
    signals: list[PiiSignal] = []
    for turn in turns:
        text, hits = _redact_text(turn.text, vault)
        redacted.append(turn.model_copy(update={"text": text}))
        if turn.speaker != "agent":
            continue
        for kind, token, start in hits:
            if kind in INV06_KINDS:
                end = start + len(token)
                signals.append(PiiSignal(turn.idx, kind, token, start, end, kind in FINAL_KINDS))
    return RedactedTurns(tuple(redacted), tuple(signals), vault)


def _redact_text(text: str, vault: PiiVault) -> tuple[str, list[tuple[PiiKind, str, int]]]:
    """Redact until nothing is found: the result is a fixpoint of find_pii.

    One pass is not always enough. Account numbers need a context word within a few characters,
    and redaction shortens text (twelve spoken digits become one token), so a context word can
    come within reach of a number only after the first pass. Each pass replaces at least one digit
    or letter unit and tokens add none, so the loop ends. Returns (kind, token, start) per token,
    with starts in the final text.
    """
    hits: list[tuple[PiiKind, str, int]] = []
    while matches := find_pii(text):
        pieces: list[str] = []
        position = delta = 0
        shifts: list[tuple[int, int]] = []  # (end of a replaced span, total shift after it)
        new_hits: list[tuple[PiiKind, str, int]] = []
        for match in matches:
            token = vault.token_for(match.kind, match.value)
            pieces += [text[position : match.start], token]
            new_hits.append((match.kind, token, match.start + delta))
            delta += len(token) - (match.end - match.start)
            shifts.append((match.end, delta))
            position = match.end
        pieces.append(text[position:])
        text = "".join(pieces)
        # Earlier tokens never overlap a new match, so each just moves by the shift before it.
        hits = [(k, t, start + _shift_before(shifts, start)) for k, t, start in hits]
        hits = sorted(hits + new_hits, key=lambda hit: hit[2])
    return text, hits


def _shift_before(shifts: list[tuple[int, int]], offset: int) -> int:
    index = bisect_right([end for end, _ in shifts], offset)
    return shifts[index - 1][1] if index else 0
