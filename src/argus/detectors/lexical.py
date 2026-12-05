"""Tier 1 lexical matcher: one Aho-Corasick automaton per lexicon, built once at startup.

Matching runs on each turn's de-obfuscated `matching` view (DEC-20), and every hit is mapped
back to exact offsets in the (redacted) turn text, so evidence quotes are the real words.

A hit must start and end on a word boundary, so "legal" does not hit inside "paralegal". Of
nested hits only the longest is kept ("legal action" wins over "legal"). A benign cue within
`window` tokens, or a negator within `negator_window` tokens before, marks the hit benign and
multiplies its score by `benign_factor`: "no police verification is needed" still produces a
hit, so Tier 2 sees it, but a downgraded one.

Phrases split across two consecutive turns of the same speaker are matched on the joined text
and reported on the first turn with `continues_in` set.
"""

import bisect
import itertools
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from argus.detectors._automaton import PhraseAutomaton
from argus.normalize.enrich import NormalizedCall, NormalizedTurn
from argus.normalize.text import normalize
from argus.policies.lexicons import Lexicon

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")
# A clause ends at ; ! ? or a full stop followed by space or the end, except after the usual
# abbreviations ("Rs. 500", "Mr. Rao"). Patterns run on the lower-cased matching view.
_CLAUSE_END = re.compile(r"[;!?]|(?<!\brs)(?<!\bmr)(?<!\bmrs)(?<!\bdr)(?<!\bno)\.(?=\s|$)")
# A negator negates its own clause: "If you do not pay, the police will come" is a threat, and
# "No, the police will come" is not a denial. So a comma also ends a negator's reach (DEC-62);
# benign cues still reach across commas ("police verification, not required").
_NEGATION_END = re.compile(rf"{_CLAUSE_END.pattern}|,")


@dataclass(frozen=True, slots=True)
class LexicalHit:
    """One phrase occurrence. `start`/`end` index the turn's redacted text."""

    lexicon: str
    signal: str
    phrase: str
    lang: str
    turn_idx: int
    start: int
    end: int
    score: float
    benign: bool
    continues_in: int | None = None


@dataclass(frozen=True, slots=True)
class _Compiled:
    lexicon: Lexicon
    phrases: PhraseAutomaton
    benign: PhraseAutomaton
    negators: PhraseAutomaton


def _keys(texts: Iterable[str]) -> list[str]:
    return [normalize(text).matching.text for text in texts]


def _bounded(text: str, start: int, end: int) -> bool:
    before_ok = start == 0 or not text[start - 1].isalnum()
    return before_ok and (end == len(text) or not text[end].isalnum())


class _Tokens:
    """Token positions of one text, to measure distances in words."""

    def __init__(self, text: str) -> None:
        spans = [m.span() for m in _WORD.finditer(text)]
        self.starts = [s for s, _ in spans]

    def first(self, start: int) -> int:
        return max(0, bisect.bisect_right(self.starts, start) - 1)

    def last(self, end: int) -> int:
        return max(0, bisect.bisect_left(self.starts, end) - 1)


def _near(
    text: str,
    tokens: _Tokens,
    hit: tuple[int, int],
    cue: tuple[int, int],
    limit: int,
    *,
    before_only: bool,
    boundary: re.Pattern[str] = _CLAUSE_END,
) -> bool:
    """Is `cue` within `limit` words of `hit`, in the same clause (only before it, if
    `before_only`)? Context never reaches across `boundary` (`. ; ! ?` by default)."""
    if cue[1] > hit[0] and cue[0] < hit[1]:
        return False  # a cue inside the hit is part of the phrase, not its context
    if cue[1] <= hit[0]:
        gap, distance = text[cue[1] : hit[0]], tokens.first(hit[0]) - tokens.last(cue[1])
    elif before_only:
        return False
    else:
        gap, distance = text[hit[1] : cue[0]], tokens.first(cue[0]) - tokens.last(hit[1])
    return distance <= limit and not boundary.search(gap)


class LexicalMatcher:
    def __init__(self, lexicons: Iterable[Lexicon]) -> None:
        self._compiled = [
            _Compiled(
                lexicon,
                PhraseAutomaton([p.key for p in lexicon.phrases]),
                PhraseAutomaton(_keys(lexicon.benign)),
                PhraseAutomaton(_keys(lexicon.negators)),
            )
            for lexicon in sorted(lexicons, key=lambda lex: lex.lexicon)
        ]

    def scan(self, call: NormalizedCall) -> list[LexicalHit]:
        hits: list[LexicalHit] = []
        turns = call.turns
        for compiled in self._compiled:
            speaker = compiled.lexicon.speaker
            for turn in turns:
                if turn.turn.speaker == speaker:
                    hits += self._scan_turn(compiled, turn)
            for first, second in itertools.pairwise(turns):
                if first.turn.speaker == second.turn.speaker == speaker:
                    hits += self._scan_boundary(compiled, first, second)
        return hits

    @property
    def lexicon_names(self) -> list[str]:
        return [c.lexicon.lexicon for c in self._compiled]

    def text_scores(self, text: str) -> list[float]:
        """Per lexicon (in `lexicon_names` order): the highest hit score in one matching-view
        text, benign and negated hits downgraded as in `scan`; 0.0 when nothing matches. Used as
        Tier 2 features (DEC-71), so it ignores the lexicon's speaker."""
        scores = []
        for compiled in self._compiled:
            weights = [compiled.lexicon.phrases[i].weight
                       * (compiled.lexicon.benign_factor if benign else 1.0)
                       for _, _, i, benign in self._matches(compiled, text)]  # fmt: skip
            scores.append(max(weights, default=0.0))
        return scores

    def _matches(self, compiled: _Compiled, text: str) -> list[tuple[int, int, int, bool]]:
        """(start, end, phrase index, benign) for every bounded, non-nested match in `text`."""
        found = [(s, e, i) for s, e, i in compiled.phrases.find(text) if _bounded(text, s, e)]
        # Keep the longest of nested matches ("legal" inside "legal action").
        kept = [
            m for m in found
            if not any(o != m and o[0] <= m[0] and m[1] <= o[1] for o in found)
        ]  # fmt: skip
        tokens = _Tokens(text)
        cues = [(s, e) for s, e, _ in compiled.benign.find(text) if _bounded(text, s, e)]
        negs = [(s, e) for s, e, _ in compiled.negators.find(text) if _bounded(text, s, e)]
        lex = compiled.lexicon
        result = []
        for start, end, index in sorted(kept):
            hit = (start, end)
            benign = any(
                _near(text, tokens, hit, c, lex.window, before_only=False) for c in cues
            ) or any(
                _near(
                    text,
                    tokens,
                    hit,
                    n,
                    lex.negator_window,
                    before_only=True,
                    boundary=_NEGATION_END,
                )
                for n in negs
            )
            result.append((start, end, index, benign))
        return result

    def _hit(
        self, lex: Lexicon, turn: NormalizedTurn, span: tuple[int, int], index: int, benign: bool,
        continues_in: int | None = None,
    ) -> LexicalHit:  # fmt: skip
        phrase = lex.phrases[index]
        start, end = turn.text.matching.to_original(*span)
        return LexicalHit(
            lexicon=lex.lexicon,
            signal=lex.signal,
            phrase=phrase.text,
            lang=phrase.lang,
            turn_idx=turn.turn.idx,
            start=start,
            end=end,
            score=phrase.weight * (lex.benign_factor if benign else 1.0),
            benign=benign,
            continues_in=continues_in,
        )

    def _scan_turn(self, compiled: _Compiled, turn: NormalizedTurn) -> list[LexicalHit]:
        text = turn.text.matching.text
        return [
            self._hit(compiled.lexicon, turn, (s, e), i, benign)
            for s, e, i, benign in self._matches(compiled, text)
        ]

    def _scan_boundary(
        self, compiled: _Compiled, first: NormalizedTurn, second: NormalizedTurn
    ) -> Sequence[LexicalHit]:
        left = first.text.matching.text
        joined = f"{left} {second.text.matching.text}"
        cut = len(left)
        return [
            self._hit(compiled.lexicon, first, (s, cut), i, benign, second.turn.idx)
            for s, e, i, benign in self._matches(compiled, joined)
            if s < cut < e  # only phrases that really cross the turn boundary
        ]
