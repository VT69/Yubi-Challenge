"""Validation rules of the domain models: one valid and one invalid case per rule."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from argus.domain.enums import EventKind, FindingKind, Severity, Tier, Verdict
from argus.domain.models import (
    AccountSnapshot,
    AgentEvent,
    CallRecord,
    CallVerdict,
    ConsentSnapshot,
    EvidenceSpan,
    Finding,
    Thresholds,
    Turn,
)

pytestmark = pytest.mark.unit

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)


def turn(idx: int, start: int = 0, end: int = 100) -> dict[str, Any]:
    return {"idx": idx, "speaker": "agent", "start_ms": start, "end_ms": end, "text": "hello"}


def event(turn_idx: int, seq: int = 0) -> dict[str, Any]:
    return {"turn_idx": turn_idx, "seq": seq, "kind": "identity_verified", "payload": {}}


def record(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "call_id": "c1",
        "borrower_id": "b1",
        "agent_version": "agent-1.0",
        "started_at": T0,
        "customer_tz": "Asia/Kolkata",
        "consent": {"consent_revoked": False, "on_dnc_list": False, "as_of": T0},
        "account": {
            "lender_name": "Acme Finance",
            "outstanding_paise": 12_000_000,
            "emi_due_paise": 500_000,
            "as_of": T0,
        },
        "turns": [turn(0), turn(1)],
        "events": [event(0), event(1)],
    }
    base.update(overrides)
    return base


def finding(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "policy_id": "POL-01",
        "policy_version": "1",
        "tier": 2,
        "kind": "violation",
        "severity": "HIGH",
        "confidence": 0.4,
        "detector_version": "model:abc",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------- Turn


def test_turn_valid_including_zero_length() -> None:
    assert Turn.model_validate(turn(0, 50, 50)).end_ms == 50


@pytest.mark.parametrize(
    "bad",
    [
        {"end_ms": 10, "start_ms": 20},
        {"idx": -1},
        {"start_ms": -1},
        {"speaker": "supervisor"},
    ],
)
def test_turn_rejects_invalid(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Turn.model_validate(turn(0) | bad)


# ---------------------------------------------------------------- AgentEvent


def test_event_valid() -> None:
    e = AgentEvent.model_validate(event(3, 2) | {"payload": {"amount_paise": 100}})
    assert e.kind is EventKind.IDENTITY_VERIFIED
    assert e.seq == 2


@pytest.mark.parametrize("bad", [{"seq": -1}, {"turn_idx": -1}, {"kind": "teleported"}])
def test_event_rejects_invalid(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AgentEvent.model_validate(event(0) | bad)


# ---------------------------------------------------------------- snapshots


def test_consent_as_of_is_normalized_to_utc() -> None:
    snap = ConsentSnapshot(
        consent_revoked=False, on_dnc_list=False, as_of=datetime(2026, 1, 1, 5, 30, tzinfo=IST)
    )
    assert snap.as_of == datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    assert snap.as_of.utcoffset() == timedelta(0)


def test_consent_rejects_naive_datetime() -> None:
    with pytest.raises(ValidationError):
        ConsentSnapshot(consent_revoked=False, on_dnc_list=False, as_of=datetime(2026, 1, 1))


def account(**overrides: Any) -> dict[str, Any]:
    return record()["account"] | overrides  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "band",
    [
        {},
        {"settlement_min_paise": 5, "settlement_max_paise": 5},
        {"settlement_min_paise": 0, "settlement_max_paise": 9},
    ],
)
def test_account_accepts_valid_band(band: dict[str, Any]) -> None:
    AccountSnapshot.model_validate(account(**band))


@pytest.mark.parametrize(
    "bad",
    [
        {"settlement_min_paise": 5},
        {"settlement_max_paise": 5},
        {"settlement_min_paise": 6, "settlement_max_paise": 5},
        {"outstanding_paise": -1},
        {"emi_due_paise": -1},
        {"outstanding_paise": 1.5},
        {"lender_name": ""},
        {"as_of": datetime(2026, 1, 1)},
    ],
)
def test_account_rejects_invalid(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AccountSnapshot.model_validate(account(**bad))


# ---------------------------------------------------------------- CallRecord


def test_record_valid() -> None:
    rec = CallRecord.model_validate(record())
    assert len(rec.turns) == 2
    assert rec.schema_version == "1"


def test_record_allows_empty_call() -> None:
    assert CallRecord.model_validate(record(turns=[], events=[])).turns == ()


def test_record_started_at_normalized_to_utc() -> None:
    rec = CallRecord.model_validate(record(started_at=datetime(2026, 12, 3, 15, 30, tzinfo=IST)))
    assert rec.started_at == T0
    assert rec.started_at.utcoffset() == timedelta(0)


def test_record_rejects_naive_started_at() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        CallRecord.model_validate(record(started_at=datetime(2026, 12, 3, 10, 0)))


@pytest.mark.parametrize("tz", [None, "UTC", "Asia/Kolkata", "America/New_York"])
def test_record_accepts_valid_or_missing_tz(tz: str | None) -> None:
    assert CallRecord.model_validate(record(customer_tz=tz)).customer_tz == tz


@pytest.mark.parametrize("tz", ["Mars/Olympus_Mons", "IST+5:30", "", "../etc/passwd", "/abs"])
def test_record_keeps_invalid_tz_for_inv01_to_judge(tz: str) -> None:
    """DEC-28: a bad zone is kept as received, so INV-01 sends the call to review, not ingest."""
    assert CallRecord.model_validate(record(customer_tz=tz)).customer_tz == tz


def test_record_still_requires_tz_to_be_a_string() -> None:
    with pytest.raises(ValidationError, match="customer_tz"):
        CallRecord.model_validate(record(customer_tz=530))


@pytest.mark.parametrize(
    "turns",
    [
        [turn(1), turn(2)],  # does not start at 0
        [turn(0), turn(2)],  # gap
        [turn(1), turn(0)],  # unsorted
        [turn(0), turn(0)],  # duplicate
    ],
)
def test_record_rejects_non_contiguous_turns(turns: list[dict[str, Any]]) -> None:
    with pytest.raises(ValidationError, match="contiguous"):
        CallRecord.model_validate(record(turns=turns, events=[]))


def test_record_rejects_event_on_missing_turn() -> None:
    with pytest.raises(ValidationError, match="missing turn"):
        CallRecord.model_validate(record(events=[event(0), event(2)]))


def test_record_rejects_event_on_empty_call() -> None:
    with pytest.raises(ValidationError, match="missing turn"):
        CallRecord.model_validate(record(turns=[], events=[event(0)]))


def test_record_accepts_several_events_in_one_turn_ordered_by_seq() -> None:
    rec = CallRecord.model_validate(record(events=[event(0, 0), event(0, 1), event(1, 0)]))
    assert [(e.turn_idx, e.seq) for e in rec.events] == [(0, 0), (0, 1), (1, 0)]


@pytest.mark.parametrize(
    "events",
    [
        [event(1), event(0)],  # turn order
        [event(0, 1), event(0, 0)],  # seq order inside a turn
        [event(0, 0), event(0, 0)],  # duplicate key
    ],
)
def test_record_rejects_unordered_events(events: list[dict[str, Any]]) -> None:
    with pytest.raises(ValidationError, match="strictly ordered"):
        CallRecord.model_validate(record(events=events))


@pytest.mark.parametrize("field", ["call_id", "borrower_id", "agent_version"])
def test_record_rejects_empty_ids(field: str) -> None:
    with pytest.raises(ValidationError):
        CallRecord.model_validate(record(**{field: ""}))


def test_record_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        CallRecord.model_validate(record(surprise=1))


def test_models_are_frozen() -> None:
    rec = CallRecord.model_validate(record())
    with pytest.raises(ValidationError, match="frozen"):
        rec.call_id = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError, match="frozen"):
        rec.turns[0].text = "other"  # type: ignore[misc]


# ---------------------------------------------------------------- EvidenceSpan


def test_evidence_valid() -> None:
    assert EvidenceSpan(turn_idx=0, char_start=3, char_end=8, quote="hello").quote == "hello"


@pytest.mark.parametrize(
    "bad",
    [
        {"char_start": 8, "char_end": 3, "quote": ""},
        {"char_start": 0, "char_end": 4, "quote": "hello"},
        {"char_start": -1, "char_end": 4, "quote": "hello"},
    ],
)
def test_evidence_rejects_invalid(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        EvidenceSpan.model_validate({"turn_idx": 0} | bad)


# ---------------------------------------------------------------- Finding


@pytest.mark.parametrize(
    "ok",
    [
        {},
        {"tier": 0, "confidence": 1.0},
        {"tier": 0, "kind": "signal", "confidence": 0.3},
        {"tier": 0, "kind": "error", "confidence": 0.0},
        {"confidence": 0.0},
        {"confidence": 1.0},
    ],
)
def test_finding_valid(ok: dict[str, Any]) -> None:
    f = Finding.model_validate(finding(**ok))
    assert isinstance(f.tier, Tier)
    assert isinstance(f.kind, FindingKind)
    assert isinstance(f.severity, Severity)


@pytest.mark.parametrize(
    "bad",
    [
        {"confidence": -0.01},
        {"confidence": 1.01},
        {"confidence": float("nan")},
        {"tier": 4},
        {"kind": "maybe"},
        {"severity": "LOW"},
        {"policy_id": ""},
    ],
)
def test_finding_rejects_invalid(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Finding.model_validate(finding(**bad))


def test_tier0_violation_must_be_certain() -> None:
    with pytest.raises(ValidationError, match="Tier 0"):
        Finding.model_validate(finding(tier=0, confidence=0.99))


# ---------------------------------------------------------------- Thresholds


@pytest.mark.parametrize("low,high", [(0.2, 0.8), (0.5, 0.5), (0.0, 1.0)])
def test_thresholds_valid(low: float, high: float) -> None:
    assert Thresholds(tau_low=low, tau_high=high).tau_low == low


@pytest.mark.parametrize("low,high", [(0.8, 0.2), (-0.1, 0.5), (0.5, 1.1), (float("nan"), 0.5)])
def test_thresholds_invalid(low: float, high: float) -> None:
    with pytest.raises(ValidationError):
        Thresholds(tau_low=low, tau_high=high)


# ---------------------------------------------------------------- CallVerdict


def test_call_verdict_valid() -> None:
    v = CallVerdict(call_id="c1", verdict=Verdict.PASS, input_hash="a" * 64, engine_version="e1")
    assert v.findings == ()


@pytest.mark.parametrize("bad_hash", ["a" * 63, "A" * 64, "g" * 64, ""])
def test_call_verdict_rejects_bad_hash(bad_hash: str) -> None:
    with pytest.raises(ValidationError):
        CallVerdict(call_id="c1", verdict=Verdict.PASS, input_hash=bad_hash, engine_version="e1")
