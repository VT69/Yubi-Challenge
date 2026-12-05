"""Canonical JSON format and the input hash."""

import json
from datetime import UTC, datetime

import pytest

from argus.domain.canonical import canonical_json, input_hash
from argus.domain.models import CallRecord, Thresholds

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
GOLDEN = "4c35c3ff43574bc9abafbc3446bcf905e8b9ffa718615ffc12ca90ed39de614e"


def sample_record() -> CallRecord:
    return CallRecord.model_validate(
        {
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
                "settlement_min_paise": 8_000_000,
                "settlement_max_paise": 9_000_000,
                "as_of": T0,
            },
            "turns": [
                {"idx": 0, "speaker": "agent", "start_ms": 0, "end_ms": 900, "text": "नमस्ते ₹"},
            ],
            "events": [
                {"turn_idx": 0, "seq": 0, "kind": "amount_stated", "payload": {"b": 1, "a": 2}},
            ],
        }
    )


def test_canonical_json_is_compact_sorted_utf8() -> None:
    raw = canonical_json(sample_record())
    text = raw.decode("utf-8")
    assert ": " not in text
    assert ", " not in text
    assert "नमस्ते ₹" in text  # not \\u-escaped
    assert '"payload":{"a":2,"b":1}' in text
    parsed = json.loads(text)
    assert list(parsed) == sorted(parsed)
    assert parsed["started_at"] == "2026-12-03T10:00:00Z"


def test_canonical_json_round_trips_to_an_equal_record() -> None:
    record = sample_record()
    assert CallRecord.model_validate_json(canonical_json(record)) == record


def test_input_hash_is_sha256_hex() -> None:
    digest = input_hash(sample_record())
    assert len(digest) == 64
    assert set(digest) <= set("0123456789abcdef")


def test_input_hash_golden_value() -> None:
    # Pins the canonical form. If this changes, every stored idempotency key changes with it:
    # bump schema_version deliberately, never update this value casually.
    assert input_hash(sample_record()) == GOLDEN


def test_canonical_json_works_for_any_model() -> None:
    assert canonical_json(Thresholds(tau_low=0.25, tau_high=0.75)) == (
        b'{"review_only":false,"tau_high":0.75,"tau_low":0.25}'
    )
