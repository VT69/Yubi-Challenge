"""Template families A-F. A, B, E and F train, C calibrates, D is held out (ARCHITECTURE §8).
E and F are training-only diversity families (DEC-71): no other role ever uses them.

Every family fills the same slots, so the grammar is shared and only the wording differs.
Placeholders: {name}, {lender}, {amount}, {kind}, {number}.
"""

from typing import Final

from argus.simulate.templates import family_a, family_b, family_c, family_d, family_e, family_f

FAMILIES: Final[dict[str, dict[str, tuple[str, ...]]]] = {
    "A": family_a.TEMPLATES,
    "B": family_b.TEMPLATES,
    "C": family_c.TEMPLATES,
    "D": family_d.TEMPLATES,
    "E": family_e.TEMPLATES,
    "F": family_f.TEMPLATES,
}
TRAIN: Final = ("A", "B", "E", "F")
CALIBRATION: Final = ("C",)
HELD_OUT: Final = ("D",)
SLOTS: Final = tuple(sorted(family_a.TEMPLATES))


def _normalized(text: str) -> str:
    from argus.normalize.text import normalize

    return normalize(text).normalized.text


def normalized_templates(families: tuple[str, ...]) -> frozenset[str]:
    """Every template string of `families`, NFKC + casefold + whitespace-collapsed."""
    return frozenset(
        _normalized(text)
        for family in families
        for texts in FAMILIES[family].values()
        for text in texts
    )


def word_trigrams(families: tuple[str, ...]) -> frozenset[tuple[str, ...]]:
    grams: set[tuple[str, ...]] = set()
    for text in normalized_templates(families):
        words = text.split()
        grams.update(tuple(words[i : i + 3]) for i in range(len(words) - 2))
    return frozenset(grams)


def trigram_overlap(held_out: tuple[str, ...], others: tuple[str, ...]) -> float:
    """Share of `held_out`'s word trigrams that also occur in `others` (0 = fully novel)."""
    grams = word_trigrams(held_out)
    return len(grams & word_trigrams(others)) / len(grams) if grams else 0.0
