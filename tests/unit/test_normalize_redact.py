"""Redaction: call-stable typed tokens, INV-06 signals, and a vault that cannot leak."""

import pickle
from typing import Literal

import pytest

from argus.domain.models import Turn
from argus.normalize.pii import PiiKind, find_pii
from argus.normalize.redact import PiiVault, redact
from tests.strategies import aadhaar_from, card_from

pytestmark = pytest.mark.unit

AADHAAR_1 = aadhaar_from("23412341234")
AADHAAR_2 = aadhaar_from("56785678567")
CARD = card_from("520000000000000")


def turn(idx: int, text: str, speaker: Literal["agent", "customer"] = "agent") -> Turn:
    return Turn(idx=idx, speaker=speaker, start_ms=idx * 1000, end_ms=idx * 1000 + 900, text=text)


def test_tokens_are_typed_and_stable_within_a_call() -> None:
    result = redact(
        [
            turn(0, f"Aadhaar {AADHAAR_1}?", "customer"),
            turn(1, f"I have {AADHAAR_1} and {AADHAAR_2}, PAN ABCPE1234F"),
            turn(2, f"repeat: {AADHAAR_1}", "customer"),
        ]
    )
    assert [t.text for t in result.turns] == [
        "Aadhaar <AADHAAR_1>?",
        "I have <AADHAAR_1> and <AADHAAR_2>, PAN <PAN_1>",
        "repeat: <AADHAAR_1>",
    ]


def test_same_digits_written_differently_get_the_same_token() -> None:
    spaced = f"{AADHAAR_1[:4]} {AADHAAR_1[4:8]} {AADHAAR_1[8:]}"
    result = redact([turn(0, AADHAAR_1), turn(1, spaced)])
    assert [t.text for t in result.turns] == ["<AADHAAR_1>", "<AADHAAR_1>"]


def test_turn_metadata_and_plain_text_are_unchanged() -> None:
    original = turn(3, "Please pay ₹1,20,000 by Friday.", "customer")
    (redacted,) = redact([original]).turns
    assert redacted == original


def test_signals_only_for_agent_turns_and_inv06_kinds() -> None:
    result = redact(
        [
            turn(0, f"my card is {CARD}", "customer"),  # customer: no signal
            turn(1, f"Your card {CARD}, phone 9000012345, a/c 123456789"),
        ]
    )
    agent_text = result.turns[1].text
    assert agent_text == "Your card <CARD_1>, phone <MOBILE_1>, a/c <ACCOUNT_1>"
    kinds = [(s.turn_idx, s.kind, s.final) for s in result.signals]
    # Mobile is redacted but is not INV-06; an account number is found by context only, so it
    # is not final (DEC-27/34).
    assert kinds == [(1, PiiKind.CARD, True), (1, PiiKind.ACCOUNT, False)]
    for signal in result.signals:
        assert agent_text[signal.start : signal.end] == signal.token


def test_vault_reveals_but_never_prints_or_pickles() -> None:
    result = redact([turn(0, f"Aadhaar {AADHAAR_1}")])
    assert result.vault.reveal("<AADHAAR_1>") == AADHAAR_1
    assert len(result.vault) == 1
    assert AADHAAR_1 not in repr(result.vault)
    assert AADHAAR_1 not in repr(result)
    with pytest.raises(TypeError, match="never be serialized"):
        pickle.dumps(result.vault)


def test_vault_numbers_each_kind_separately() -> None:
    vault = PiiVault()
    assert vault.token_for(PiiKind.PAN, "A") == "<PAN_1>"
    assert vault.token_for(PiiKind.CARD, "A") == "<CARD_1>"
    assert vault.token_for(PiiKind.PAN, "B") == "<PAN_2>"
    assert vault.token_for(PiiKind.PAN, "A") == "<PAN_1>"


def test_redaction_is_idempotent() -> None:
    once = redact([turn(0, f"PAN ABCPE1234F card {CARD} +91 9000012345")])
    twice = redact(once.turns)
    assert twice.turns == once.turns
    assert len(twice.vault) == 0


def test_redaction_reaches_a_fixpoint_when_context_comes_into_reach() -> None:
    """Found by the S8 property. "123456789" is more than 40 characters after "account" in the
    original, so the first pass misses it; once the spoken digits (in reach of "account", so an
    ACCOUNT) shrink to a token, it is within reach. Redaction must scan again, or the redacted
    text still holds an account number."""
    words = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
    spoken = " ".join(words[int(d)] for d in AADHAAR_1)
    result = redact([turn(0, f"account holder {spoken} ok 123456789 and PAN ABCPE1234F")])
    text = result.turns[0].text
    assert text == "account holder <ACCOUNT_1> ok <ACCOUNT_2> and PAN <PAN_1>"
    assert find_pii(text) == []
    assert [(s.token, text[s.start : s.end]) for s in result.signals] == [
        ("<ACCOUNT_1>", "<ACCOUNT_1>"),
        ("<ACCOUNT_2>", "<ACCOUNT_2>"),
        ("<PAN_1>", "<PAN_1>"),
    ]
