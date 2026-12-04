"""S8 — No PII at rest: no sink contains an unredacted PAN, Aadhaar or card number.

Two layers:
- the basis, at the normalization level (T05): whatever generated PII is injected into a call's
  turns, in whatever written or spoken form, the NormalizedCall that every detector and sink
  receives contains no substring that any PII validator accepts;
- the post-run scan (T13): after a real audit of calls that carry PII, nothing the run left
  behind (database, audit chain, alerts, metrics, exports, logs) holds a validatable PII value
  or any of the raw values from the input. The HTML report joins the scan in T14.
"""

import pickle
import re
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.models import CallRecord, Turn
from argus.engine.audit import AuditSettings, audit_file
from argus.normalize.enrich import NormalizedCall, enrich
from argus.normalize.pii import find_pii
from argus.sinks.sqlite_repo import dump_json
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


# Decimal numbers the run computes itself (latency sums, confidences). Their fraction digits can
# pass a checksum by chance (about 1 in 10 for Luhn), so the validator scan masks them; the
# exact raw-value check below still runs over the unmasked text.
_DECIMAL = re.compile(r"\d+\.\d+(?:[eE][-+]?\d+)?")


def _raw_pii(line: str) -> set[str]:
    record = CallRecord.model_validate_json(line)
    return {m.value for turn in record.turns for m in find_pii(turn.text)}


def test_s8_no_sink_or_log_holds_pii_after_an_audit_run(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """S8: audit sample calls that carry PAN/Aadhaar/card numbers, then scan every output file,
    the database dump and the captured logs with the same validators."""
    lines = Path("data/sample/calls.jsonl").read_text(encoding="utf-8").splitlines()
    with_pii = [line for line in lines if _raw_pii(line)]
    assert len(with_pii) >= 5  # the precondition: the input really holds PII
    injected = set().union(*(_raw_pii(line) for line in with_pii))
    stream = tmp_path / "pii.jsonl"
    stream.write_text("\n".join(with_pii + lines[:10]) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    audit_file(AuditSettings(stream, out, Path("policies/lending_v1.yaml"), Path("models"),
                             workers=0))  # fmt: skip

    logs = capfd.readouterr()
    blobs = {path.name: path.read_bytes().decode("utf-8", "replace")
             for path in sorted(out.iterdir()) if path.is_file()}  # fmt: skip
    blobs["argus.db (dump)"] = dump_json(out / "argus.db")
    blobs["logs"] = logs.out + logs.err
    assert {"argus.db", "audit_chain.jsonl", "alerts.jsonl", "metrics.prom"} <= set(blobs)
    for name, text in blobs.items():
        if name == "argus.db" or name.startswith("argus.db-"):
            hits = []  # binary pages: covered by the dump and the raw-value check below
        else:
            hits = [m.kind for m in find_pii(_DECIMAL.sub("0.0", text))]
        assert hits == [], f"{name} holds validatable PII: {hits}"
        compact = text.replace(" ", "").replace("-", "").upper()
        leaked = sorted(v for v in injected if v.upper() in compact)
        assert not leaked, f"{name} holds {len(leaked)} raw PII value(s) from the input"
