"""Text normalization with an offset map back to the original string (DEC-20).

`normalize(text)` returns two views of the same text:

- `normalized`: NFKC + casefold, format characters dropped, whitespace runs collapsed to one
  space, no leading or trailing space. Used by the amount parser and for exact comparison.
- `matching`: `normalized`, then de-obfuscated for lexicon matching. Runs of three or more
  single characters split by - . * _ or spaces are joined ("p-o-l-i-c-e" -> "police"). Leetspeak
  is mapped only inside tokens that contain a letter, so "p0l1ce" -> "police" but "5000" stays.

Every character of each view records the half-open span [start, end) of original characters it
came from. Any span found in a view therefore maps back to exact original offsets, which is what
evidence spans need (S7).
"""

import re
import unicodedata
from dataclasses import dataclass

# Characters that read as letters when used to obfuscate a word. Applied to the matching view only.
_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)
_UNIT = r"(?:[^\W_]|[@$])"
# A single unit, then two or more (separator, single unit) pairs: "p-o-l", "a . b . c".
_SPACED_RUN = re.compile(rf"(?<![^\W_]|[@$]){_UNIT}(?:[-.*_ ]{{1,3}}{_UNIT}(?![^\W_]|[@$])){{2,}}")
_SEPARATORS = frozenset("-.*_ ")
_TOKEN = re.compile(rf"{_UNIT}+")


@dataclass(frozen=True, slots=True)
class MappedText:
    """A derived string plus, per character, the original span it came from.

    `starts` and `ends` are non-decreasing, and the same length as `text`.
    """

    text: str
    starts: tuple[int, ...]
    ends: tuple[int, ...]
    original_length: int

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Map the half-open span [start, end) of `text` to original offsets."""
        if not 0 <= start <= end <= len(self.text):
            raise ValueError(f"span [{start}, {end}) is outside text of length {len(self.text)}")
        if start == end:
            position = self.starts[start] if start < len(self.text) else self.original_length
            return position, position
        return self.starts[start], self.ends[end - 1]


@dataclass(frozen=True, slots=True)
class NormalizedText:
    """The original string and its two mapped views."""

    original: str
    normalized: MappedText
    matching: MappedText

    def original_text(self, view: MappedText, start: int, end: int) -> str:
        """The original substring behind [start, end) of `view`."""
        lo, hi = view.to_original(start, end)
        return self.original[lo:hi]


def normalize(text: str) -> NormalizedText:
    """Build the normalized and matching views of `text`."""
    normalized = _normalized_view(text)
    return NormalizedText(original=text, normalized=normalized, matching=_matching_view(normalized))


def _chunks(text: str) -> list[tuple[int, int]]:
    """Split into a base character plus any following combining marks (category M*).

    Normalizing chunk by chunk keeps every output character attributable to one original span,
    and NFKC composition only happens within such a chunk (except Hangul jamo; see DEC-20).
    """
    bounds: list[tuple[int, int]] = []
    start = 0
    for index in range(1, len(text) + 1):
        if index == len(text) or not unicodedata.category(text[index]).startswith("M"):
            bounds.append((start, index))
            start = index
    return bounds


def _fold(piece: str) -> str:
    # casefold can produce text that is not NFKC (e.g. it decomposes), so NFKC both sides.
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", piece).casefold())


def _normalized_view(text: str) -> MappedText:
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    pending_space: tuple[int, int] | None = None  # original span of a whitespace run

    for lo, hi in _chunks(text):
        for char in _fold(text[lo:hi]):
            category = unicodedata.category(char)
            if char.isspace():
                pending_space = (pending_space[0] if pending_space else lo, hi)
                continue
            if category in {"Cf", "Cc"}:  # zero-width joiners, soft hyphens, control bytes
                continue
            if category == "Cs":  # a lone surrogate cannot be encoded; keep its place visibly
                char = "\ufffd"
            if pending_space is not None and chars:
                chars.append(" ")
                starts.append(pending_space[0])
                ends.append(pending_space[1])
            pending_space = None
            chars.append(char)
            starts.append(lo)
            ends.append(hi)

    return MappedText("".join(chars), tuple(starts), tuple(ends), len(text))


def _matching_view(view: MappedText) -> MappedText:
    keep = [True] * len(view.text)
    for match in _SPACED_RUN.finditer(view.text):
        run = match.group()
        if not any(char.isalpha() for char in run):
            continue  # "1 2 3" is a number read out, not an obfuscated word
        for offset, char in enumerate(run):
            if char in _SEPARATORS:
                keep[match.start() + offset] = False

    indices = [i for i, kept in enumerate(keep) if kept]
    joined = "".join(view.text[i] for i in indices)
    deleeted = _TOKEN.sub(_deleet_token, joined)
    return MappedText(
        deleeted,
        tuple(view.starts[i] for i in indices),
        tuple(view.ends[i] for i in indices),
        view.original_length,
    )


def _deleet_token(match: re.Match[str]) -> str:
    token = match.group()
    if any(char.isalpha() for char in token):
        return token.translate(_LEET)
    return token
