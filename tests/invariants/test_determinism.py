"""S5 — Determinism: same input + same versions gives a byte-identical verdict.

Proven at two levels:
- domain level (T02): input_hash is identical for semantically equal records, changes when any
  field changes, and decide() is a pure function of the set of findings;
- engine level (T15): the same call judged twice gives byte-identical canonical verdicts, and a
  whole run gives byte-identical verdicts.jsonl for 1 and 8 workers.
"""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from argus.domain.canonical import canonical_json, input_hash
from argus.domain.decision import decide
from argus.domain.enums import EventKind
from argus.domain.models import CallRecord, Finding, Thresholds
from argus.engine.audit import AuditSettings, audit_file
from argus.engine.build import Engine
from tests.engine_harness import MODELS, PACK, SAMPLE, judge, sample_records
from tests.strategies import IST, call_records, findings, heavy, thresholds_maps

pytestmark = pytest.mark.invariant

Dump = dict[str, Any]


# ---------------------------------------------------------------- semantically equal records


@given(record=call_records())
def test_hash_survives_json_round_trip(record: CallRecord) -> None:
    """S5: a record re-read from its canonical JSON hashes identically."""
    reloaded = CallRecord.model_validate_json(canonical_json(record))
    assert reloaded == record
    assert input_hash(reloaded) == input_hash(record)


@given(record=call_records())
def test_hash_ignores_timezone_offset_of_the_same_instant(record: CallRecord) -> None:
    """S5: 10:00Z and 15:30+05:30 are the same instant, so they are the same input."""
    dump = record.model_dump()
    dump["started_at"] = record.started_at.astimezone(IST)
    dump["consent"]["as_of"] = record.consent.as_of.astimezone(IST)
    dump["account"]["as_of"] = record.account.as_of.astimezone(IST)
    assert input_hash(CallRecord.model_validate(dump)) == input_hash(record)


@given(record=call_records())
def test_hash_ignores_payload_key_order(record: CallRecord) -> None:
    """S5: dict insertion order is not meaning."""
    dump = record.model_dump()
    for event in dump["events"]:
        event["payload"] = dict(reversed(list(event["payload"].items())))
    assert input_hash(CallRecord.model_validate(dump)) == input_hash(record)


@given(record=call_records())
def test_hash_is_stable_across_repeated_calls(record: CallRecord) -> None:
    assert len({input_hash(record) for _ in range(3)}) == 1


# ---------------------------------------------------------------- any field change


def _bump_text(value: str) -> str:
    return value + "x"


def _shift(value: Any) -> Any:
    return value + timedelta(seconds=1)


def _other_tz(value: str | None) -> str | None:
    return "Asia/Dubai" if value != "Asia/Dubai" else None


def _top(field: str, change: Callable[[Any], Any]) -> Callable[[Dump], bool]:
    def apply(d: Dump) -> bool:
        d[field] = change(d[field])
        return True

    return apply


def _nested(parent: str, field: str, change: Callable[[Any], Any]) -> Callable[[Dump], bool]:
    def apply(d: Dump) -> bool:
        d[parent][field] = change(d[parent][field])
        return True

    return apply


def _widen_band(d: Dump) -> bool:
    acc = d["account"]
    if acc["settlement_max_paise"] is None:
        acc["settlement_min_paise"] = acc["settlement_max_paise"] = 0
    else:
        acc["settlement_max_paise"] += 1
    return True


def _lower_band_min(d: Dump) -> bool:
    acc = d["account"]
    if not acc["settlement_min_paise"]:
        return False
    acc["settlement_min_paise"] -= 1
    return True


def _turn(change: Callable[[Dump], None]) -> Callable[[Dump], bool]:
    def apply(d: Dump) -> bool:
        if not d["turns"]:
            return False
        change(d["turns"][-1])
        return True

    return apply


def _event(change: Callable[[Dump], None]) -> Callable[[Dump], bool]:
    def apply(d: Dump) -> bool:
        if not d["events"]:
            return False
        change(d["events"][-1])
        return True

    return apply


def _set(key: str, change: Callable[[Any], Any]) -> Callable[[Dump], None]:
    def apply(item: Dump) -> None:
        item[key] = change(item[key])

    return apply


def _flip_speaker(turn: Dump) -> None:
    turn["speaker"] = "customer" if turn["speaker"] == "agent" else "agent"


def _other_kind(event: Dump) -> None:
    kinds = [k for k in EventKind if k != event["kind"]]
    event["kind"] = kinds[0]


def _add_payload_key(event: Dump) -> None:
    event["payload"] = {**event["payload"], "\x00extra": 1}


def _drop_last_turn(d: Dump) -> bool:
    if not d["turns"]:
        return False
    last = len(d["turns"]) - 1
    d["turns"].pop()
    d["events"] = [e for e in d["events"] if e["turn_idx"] != last]
    return True


def _append_turn(d: Dump) -> bool:
    n = len(d["turns"])
    d["turns"].append({"idx": n, "speaker": "agent", "start_ms": 0, "end_ms": 0, "text": ""})
    return True


def _drop_last_event(d: Dump) -> bool:
    if not d["events"]:
        return False
    d["events"].pop()
    return True


def _bump_last_event_seq(d: Dump) -> bool:
    if not d["events"]:
        return False
    d["events"][-1]["seq"] += 1  # still strictly after the previous key
    return True


# Each entry changes exactly one logical field. The key names the top-level field it touches,
# so test_every_record_field_has_a_mutation can check that no field is left unexercised.
MUTATIONS: dict[str, dict[str, Callable[[Dump], bool]]] = {
    "schema_version": {"schema_version": _top("schema_version", _bump_text)},
    "call_id": {"call_id": _top("call_id", _bump_text)},
    "borrower_id": {"borrower_id": _top("borrower_id", _bump_text)},
    "agent_version": {"agent_version": _top("agent_version", _bump_text)},
    "started_at": {"started_at": _top("started_at", _shift)},
    "customer_tz": {"customer_tz": _top("customer_tz", _other_tz)},
    "consent": {
        "consent.revoked": _nested("consent", "consent_revoked", lambda v: not v),
        "consent.dnc": _nested("consent", "on_dnc_list", lambda v: not v),
        "consent.as_of": _nested("consent", "as_of", _shift),
    },
    "account": {
        "account.lender": _nested("account", "lender_name", _bump_text),
        "account.outstanding": _nested("account", "outstanding_paise", lambda v: v + 1),
        "account.emi": _nested("account", "emi_due_paise", lambda v: v + 1),
        "account.band_max": _widen_band,
        "account.band_min": _lower_band_min,
        "account.as_of": _nested("account", "as_of", _shift),
    },
    "turns": {
        "turn.text": _turn(_set("text", _bump_text)),
        "turn.speaker": _turn(_flip_speaker),
        "turn.end_ms": _turn(_set("end_ms", lambda v: v + 1)),
        "turn.start_ms": _turn(
            lambda t: t.update(start_ms=t["start_ms"] + 1, end_ms=t["end_ms"] + 1)
        ),
        "turn.drop": _drop_last_turn,
        "turn.append": _append_turn,
    },
    "events": {
        "event.kind": _event(_other_kind),
        "event.payload": _event(_add_payload_key),
        "event.seq": _bump_last_event_seq,
        "event.drop": _drop_last_event,
    },
}
ALL_MUTATIONS = {name: fn for group in MUTATIONS.values() for name, fn in group.items()}


def test_every_record_field_has_a_mutation() -> None:
    """Guards the next test: a new CallRecord field must get a mutation here, or this fails."""
    assert set(MUTATIONS) == set(CallRecord.model_fields)


@given(record=call_records(), name=st.sampled_from(sorted(ALL_MUTATIONS)))
def test_hash_changes_when_any_field_changes(record: CallRecord, name: str) -> None:
    """S5: any change to any field yields a different input_hash."""
    dump = record.model_dump()
    dump["turns"], dump["events"] = list(dump["turns"]), list(dump["events"])
    assume(ALL_MUTATIONS[name](dump))
    mutated = CallRecord.model_validate(dump)
    assert mutated != record
    assert input_hash(mutated) != input_hash(record)


# ---------------------------------------------------------------- decide is pure


@given(found=st.lists(findings(), max_size=8), bands=thresholds_maps(), data=st.data())
def test_decide_ignores_finding_order(
    found: list[Finding], bands: dict[str, Thresholds], data: st.DataObject
) -> None:
    """S5: the verdict depends on which findings exist, not on detector completion order."""
    shuffled = data.draw(st.permutations(found))
    assert decide(shuffled, bands) is decide(found, bands)


# ---------------------------------------------------------------- engine level

SAMPLE_RECORDS = sample_records()


@heavy()
@given(index=st.integers(0, 199))
def test_s5_the_same_call_judged_twice_gives_byte_identical_verdicts(
    engine: Engine, index: int
) -> None:
    record = SAMPLE_RECORDS[index]
    first, second = judge(engine, record), judge(engine, record)
    assert canonical_json(first) == canonical_json(second)
    assert first.input_hash == input_hash(record)


def audit(tmp_path: Path, workers: int) -> tuple[bytes, dict[str, object]]:
    out = tmp_path / f"w{workers}"
    summary = audit_file(AuditSettings(SAMPLE, out, PACK, MODELS, workers=workers, queue_size=4,
                                       batch_size=64))  # fmt: skip
    return (out / "verdicts.jsonl").read_bytes(), summary


def test_s5_verdicts_are_identical_for_one_and_eight_workers(tmp_path: Path) -> None:
    one, summary_one = audit(tmp_path, 1)
    eight, summary_eight = audit(tmp_path, 8)
    assert one == eight  # byte-identical: same verdicts, findings and order
    for summary in (summary_one, summary_eight):
        assert summary["ingested"] == 200 and summary["conserved"] is True
        assert summary["dead_lettered"] == 0 and summary["duplicates"] == 0
    assert len(one.splitlines()) == 200
