"""S8 — No PII at rest: no sink contains an unredacted PAN, Aadhaar or card number.

This file proves the basis of S8 at the normalization level (T05): whatever generated PII is
injected into a call's turns, in whatever written or spoken form, the NormalizedCall that every
detector and sink receives contains no substring that any PII validator accepts. The post-run
scan of the database, logs and report is added with the sinks.
"""

import pickle

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.models import CallRecord, Turn
from argus.normalize.enrich import NormalizedCall, enrich
from argus.normalize.pii import find_pii
from tests.strategies import (
    aadhaar_numbers,
    call_records,
    card_numbers,
    pan_numbers,
    spoken_forms,
)

pytestmark = pytest.mark.invariant

# Filler that sits right next to the PII, including words that change how numbers are read:
# context words, spoken digits, "double", separators and amounts.
_FILLER = st.sampled_from(
    ["my", "is", "the", "account", "number", "card", "pan", "aadhaar", "one", "oh", "double",
     "rupees", "₹500", ",", "-", ":", "please", "thanks", "\u00a0", "ok."]
)  # fmt: skip


@st.composite
def turns_with_pii(draw: st.DrawFn, turn: Turn) -> tuple[Turn, list[str]]:
    """`turn` with generated PAN/Aadhaar/card numbers mixed into its text."""
    injected: list[str] = []
    parts: list[str] = []
    for _ in range(draw(st.integers(1, 6))):
        kind = draw(st.sampled_from(["pan", "aadhaar", "card", "filler"]))
        if kind == "pan":
            value = draw(pan_numbers())
            injected.append(value)
            parts.append(draw(st.sampled_from([value, value.lower()])))
        elif kind in {"aadhaar", "card"}:
            value = draw(aadhaar_numbers() if kind == "aadhaar" else card_numbers())
            injected.append(value)
            parts.append(draw(spoken_forms(value)))
        else:
            parts.append(draw(_FILLER))
    return turn.model_copy(update={"text": " ".join(parts)}), injected


@st.composite
def records_with_pii(draw: st.DrawFn) -> tuple[CallRecord, list[str]]:
    record = draw(call_records(max_turns=4))
    turns, injected = [], []
    for turn in record.turns:
        new_turn, values = draw(turns_with_pii(turn))
        turns.append(new_turn)
        injected.extend(values)
    return record.model_copy(update={"turns": tuple(turns)}), injected


def _texts(call: NormalizedCall) -> list[str]:
    return [t.turn.text for t in call.turns] + [t.text for t in call.record.turns]


@given(records_with_pii())
def test_normalized_call_holds_no_validatable_pii(case: tuple[CallRecord, list[str]]) -> None:
    """S8 basis: after enrich(), no validator accepts any substring, and no injected value
    survives in any form (as written, or with spaces and hyphens removed)."""
    record, injected = case
    call = enrich(record, ["Asia/Kolkata"])
    for text in _texts(call):
        assert find_pii(text) == []
        compact = text.replace(" ", "").replace("-", "").upper()
        for value in injected:
            assert value not in compact
    serialized = repr(call) + str(pickle.dumps(call))
    for value in injected:
        assert value not in serialized
