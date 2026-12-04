"""Text normalization: the two views and the offset map back to the original (DEC-20)."""

import re

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from argus.normalize.text import MappedText, NormalizedText, normalize
from tests.strategies import messy_texts

pytestmark = pytest.mark.unit


# ------------------------------------------------------------------ normalized view


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Hello   WORLD", "hello world"),
        ("  leading and trailing \n", "leading and trailing"),
        ("tab\there\nnewline\xa0nbsp\u2003em", "tab here newline nbsp em"),
        ("Stra\xdfe", "strasse"),  # casefold can lengthen
        ("\ufb01ne", "fine"),  # NFKC ligature
        ("\uff11\uff12\uff10", "120"),  # full-width digits
        ("cafe\u0301", "caf\xe9"),  # combining accent composes
        ("po\u200blice", "police"),  # zero-width space dropped
        ("de\xadbt", "debt"),  # soft hyphen dropped
        ("nul\x00byte", "nulbyte"),
        ("", ""),
        (" \t\n ", ""),
    ],
)
def test_normalized_view(raw: str, expected: str) -> None:
    assert normalize(raw).normalized.text == expected


def test_lone_surrogate_becomes_replacement_character() -> None:
    assert normalize("a\ud800b").normalized.text == "a\ufffdb"


def test_collapsed_space_maps_to_the_whole_whitespace_run() -> None:
    text = normalize("pay \t\n now")
    index = text.normalized.text.index(" ")
    assert text.original_text(text.normalized, index, index + 1) == " \t\n "


def test_expanded_character_maps_to_its_single_source() -> None:
    text = normalize("Gro\xdf")  # -> "gross"
    assert text.normalized.text == "gross"
    assert text.original_text(text.normalized, 3, 4) == "\xdf"
    assert text.original_text(text.normalized, 0, 5) == "Gro\xdf"


# ------------------------------------------------------------------ matching view


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("we will call the P-O-L-I-C-E", "we will call the police"),
        ("p.o.l.i.c.e", "police"),
        ("p o l i c e", "police"),
        ("p * o * l * i * c * e", "police"),
        ("p_o_l_i_c_e", "police"),
        ("p-0-l-1-c-3", "police"),  # joined, then de-leeted
        ("p0l1ce station", "police station"),
        ("j@il", "jail"),
        ("pay 5000 now", "pay 5000 now"),  # leet only inside tokens with a letter
        ("call 1 2 3 4", "call 1 2 3 4"),  # a run of digits only is not joined
        ("p-o", "p-o"),  # fewer than three letters: left alone
        ("e-mail me", "e-mail me"),
        ("first-class", "first-class"),
    ],
)
def test_matching_view(raw: str, expected: str) -> None:
    assert normalize(raw).matching.text == expected


def test_matching_span_maps_to_the_obfuscated_original() -> None:
    raw = "Sir, the P - O - L - I - C - E will come."
    text = normalize(raw)
    start = text.matching.text.index("police")
    assert text.original_text(text.matching, start, start + 6) == "P - O - L - I - C - E"


def test_matching_view_never_changes_the_normalized_view() -> None:
    text = normalize("P-0-L-1-C-E")
    assert text.normalized.text == "p-0-l-1-c-e"
    assert text.matching.text == "police"


# ------------------------------------------------------------------ map invariants


def _check_map(view: MappedText, original: str) -> None:
    assert len(view.starts) == len(view.ends) == len(view.text)
    assert view.original_length == len(original)
    assert list(view.starts) == sorted(view.starts)
    assert list(view.ends) == sorted(view.ends)
    for start, end in zip(view.starts, view.ends, strict=True):
        assert 0 <= start < end <= len(original)


@given(st.text(max_size=60))
def test_maps_are_well_formed_for_any_text(raw: str) -> None:
    text = normalize(raw)
    _check_map(text.normalized, raw)
    _check_map(text.matching, raw)


@given(messy_texts)
def test_maps_are_well_formed_for_messy_text(raw: str) -> None:
    text = normalize(raw)
    _check_map(text.normalized, raw)
    _check_map(text.matching, raw)


def _aligned(view: MappedText, index: int) -> bool:
    """True if `index` is the first output character of its source chunk (or the end)."""
    if index in (0, len(view.text)):
        return True
    return view.starts[index] != view.starts[index - 1]


@given(messy_texts, st.data())
def test_offset_map_round_trip(raw: str, data: st.DataObject) -> None:
    """Every normalized span maps to original text that normalizes back to the same span.

    Spans are chunk-aligned and do not start or end on a collapsed space: a span that begins
    halfway through "ss" (from ß) cannot round-trip by construction.
    """
    text = normalize(raw)
    view = text.normalized
    assume(view.text)
    start = data.draw(st.integers(0, len(view.text) - 1), label="start")
    end = data.draw(st.integers(start + 1, len(view.text)), label="end")
    assume(_aligned(view, start) and _aligned(view, end))
    assume(view.text[start] != " " and view.text[end - 1] != " ")

    original = text.original_text(view, start, end)
    assert normalize(original).normalized.text == view.text[start:end]


# A matching-view token: letters, digits or leet symbols, each with any combining marks.
_MATCH_TOKEN = re.compile(r"(?:(?:[^\W_]|[@$])[̀-ͯ]*)+")


@given(st.one_of(messy_texts, st.text(max_size=40)))
def test_matching_token_round_trip(raw: str) -> None:
    """A whole token found in the matching view (what a lexicon hit is) maps to original text
    whose matching view is that same token. Tokens that cut through one source chunk (e.g. the
    "1" that NFKC makes from U+00BC, one quarter) are skipped: they cannot round-trip.
    """
    text = normalize(raw)
    view = text.matching
    for match in _MATCH_TOKEN.finditer(view.text):
        start, end = match.span()
        if not (_aligned(view, start) and _aligned(view, end)):
            continue
        original = text.original_text(view, start, end)
        assert normalize(original).matching.text == match.group()


@given(messy_texts)
def test_normalization_is_idempotent(raw: str) -> None:
    once = normalize(raw).normalized.text
    assert normalize(once).normalized.text == once


def test_to_original_validates_the_span() -> None:
    view = normalize("abc").normalized
    assert view.to_original(1, 1) == (1, 1)
    assert view.to_original(3, 3) == (3, 3)
    with pytest.raises(ValueError, match="outside"):
        view.to_original(2, 4)
    with pytest.raises(ValueError, match="outside"):
        view.to_original(2, 1)


def test_normalized_text_is_frozen() -> None:
    text = normalize("x")
    assert isinstance(text, NormalizedText)
    with pytest.raises(AttributeError):
        text.original = "y"  # type: ignore[misc]
