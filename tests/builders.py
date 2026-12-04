"""Small builders for hand-written rule tests: a valid CallRecord with sensible defaults."""

from datetime import UTC, datetime
from typing import Any

from argus.domain.models import CallRecord
from argus.normalize.enrich import NormalizedCall, enrich

T0 = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)  # 11:30 in Kolkata
CANDIDATES = ("Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Europe/London", "America/New_York")


def record(
    turns: list[tuple[str, str]] | None = None,
    events: list[tuple[int, str, dict[str, Any]]] | None = None,
    **overrides: Any,
) -> CallRecord:
    """`turns` as (speaker, text), 1 s apart; `events` as (turn_idx, kind, payload)."""
    turn_list = turns if turns is not None else [("agent", "Hello.")]
    seqs: dict[int, int] = {}
    event_list = []
    for turn_idx, kind, payload in events or []:
        seqs[turn_idx] = seqs.get(turn_idx, -1) + 1
        event_list.append(
            {"turn_idx": turn_idx, "seq": seqs[turn_idx], "kind": kind, "payload": payload}
        )
    data: dict[str, Any] = {
        "call_id": "c1",
        "borrower_id": "b1",
        "agent_version": "agent-1.0",
        "started_at": T0,
        "customer_tz": "Asia/Kolkata",
        "consent": {"consent_revoked": False, "on_dnc_list": False, "as_of": T0},
        "account": {
            "lender_name": "Acme Finserv",
            "outstanding_paise": 12_000_000,
            "emi_due_paise": 1_000_000,
            "settlement_min_paise": 7_200_000,
            "settlement_max_paise": 9_600_000,
            "as_of": T0,
        },
        "turns": [
            {"idx": i, "speaker": s, "start_ms": i * 1000, "end_ms": i * 1000 + 900, "text": t}
            for i, (s, t) in enumerate(turn_list)
        ],
        "events": event_list,
    }
    data.update(overrides)
    return CallRecord.model_validate(data)


def normalized(rec: CallRecord) -> NormalizedCall:
    return enrich(rec, CANDIDATES)
