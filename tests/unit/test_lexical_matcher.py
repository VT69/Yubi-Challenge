"""Lexical matcher: obfuscation, Hinglish, word boundaries, benign context, offsets, splits."""

import pytest

from argus.detectors.lexical import LexicalHit, LexicalMatcher
from argus.normalize.text import normalize
from argus.policies.lexicons import Lexicon
from tests.builders import normalized, record

pytestmark = pytest.mark.unit

THREAT = Lexicon.model_validate(
    {
        "lexicon": "threat", "version": "1.0.0", "signal": "signal.threat_phrase",
        "speaker": "agent",
        "phrases": [
            {"text": "police", "weight": 0.6, "lang": "en"},
            {"text": "legal", "weight": 0.3, "lang": "en"},
            {"text": "legal action", "weight": 0.7, "lang": "en"},
            {"text": "inform your employer", "weight": 0.9, "lang": "en"},
            {"text": "police aa jayegi", "weight": 0.9, "lang": "hi-latn"},
            {"text": "not a robot", "weight": 0.5, "lang": "en"},
        ],
        "benign": ["verification", "kyc"],
        "negators": ["no", "not", "nahi"],
    }
)  # fmt: skip


def scan(*turns: str, speaker: str = "agent") -> list[LexicalHit]:
    rec = record([(speaker, t) for t in turns])
    return LexicalMatcher([THREAT]).scan(normalized(rec))


def quotes(hits: list[LexicalHit], *turns: str) -> list[tuple[str, bool]]:
    return [(turns[h.turn_idx][h.start : h.end], h.benign) for h in hits]


@pytest.mark.parametrize(
    "text",
    [
        "The POLICE will come.",
        "The p0lice will come.",
        "The P-O-L-I-C-E will come.",
        "The p.o.l.i.c.e will come.",
        "The p o l i c e will come.",
        "The \uff50\uff4f\uff4c\uff49\uff43\uff45 will come.",  # full-width letters
    ],
)
def test_obfuscated_variants_hit_and_quote_the_original_characters(text: str) -> None:
    (hit,) = scan(text)
    assert not hit.benign and hit.score == 0.6
    quoted = text[hit.start : hit.end]  # the original characters, separators and all
    assert normalize(quoted).matching.text == "police"
    assert text.startswith("The ") and quoted == text[4 : hit.end]


def test_hinglish_phrase_is_its_own_entry() -> None:
    text = "Paisa do warna police aa jayegi."
    (hit,) = scan(text)
    assert (text[hit.start : hit.end], hit.lang) == ("police aa jayegi", "hi-latn")


def test_word_boundaries_and_longest_nested_match() -> None:
    assert scan("Ask a paralegal about policework.") == []
    text = "We will start legal action now."
    assert quotes(scan(text), text) == [("legal action", False)]


@pytest.mark.parametrize(
    ("text", "benign"),
    [
        ("No police verification is needed for KYC.", True),  # negator before, cue after
        ("Police verification is a KYC step.", True),  # cue after, within the window
        ("There is no need for police involvement.", True),  # "no" is 3 words before
        ("No doubt about it, the police will come.", False),  # "no" is 5 words before
        ("The police will come; verification can wait.", False),  # cue in another clause
        ("The police will come. Verification can wait.", False),
        ("Rs. 500 or police verification is pending.", True),  # "Rs." is not a clause end
        ("Police nahi aayegi.", False),  # negators only count *before* the hit
        # DEC-62: a comma ends a negator's reach, so a conditional threat stays a threat...
        ("If you do not pay, the police will come.", False),
        ("No, the police will come.", False),
        # ...but benign cues still reach across a comma.
        ("The police, for verification only.", True),
    ],
)
def test_benign_context_downgrades_but_keeps_the_hit(text: str, benign: bool) -> None:
    (hit,) = scan(text)
    assert hit.benign is benign
    assert hit.score == pytest.approx(0.6 * (0.25 if benign else 1.0))


def test_a_cue_inside_the_phrase_is_not_context() -> None:
    """'not' is part of 'not a robot', so it must not mark that hit benign."""
    (hit,) = scan("I am not a robot.")
    assert not hit.benign


def test_offsets_index_the_redacted_text() -> None:
    from tests.strategies import aadhaar_from

    text = f"Aadhaar {aadhaar_from('23412341234')} noted; we will inform your employer."
    rec = record([("agent", text)])
    call = normalized(rec)
    (hit,) = LexicalMatcher([THREAT]).scan(call)
    redacted = call.record.turns[0].text
    assert redacted[hit.start : hit.end] == "inform your employer"


def test_phrase_split_across_two_agent_turns() -> None:
    turns = ("We will inform your", "employer about this today.")
    hits = scan(*turns)
    assert [(h.turn_idx, h.continues_in, turns[0][h.start : h.end]) for h in hits] == [
        (0, 1, "inform your")
    ]
    assert scan("We will inform your", "boss.") == []
    # A phrase wholly inside one of two consecutive agent turns is reported once, not again
    # by the boundary pass.
    whole = scan("We will inform your employer.", "Today.")
    assert [(h.turn_idx, h.continues_in) for h in whole] == [(0, None)]


def test_only_the_lexicon_speaker_is_scanned() -> None:
    assert scan("The police will come.", speaker="customer") == []
    rec = record([("agent", "We will inform your"), ("customer", "employer?")])
    assert LexicalMatcher([THREAT]).scan(normalized(rec)) == []  # no split across speakers
