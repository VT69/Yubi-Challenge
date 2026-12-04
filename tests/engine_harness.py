"""The real engine, inline (no process pool), for invariant, metamorphic and adversarial tests.

`judge(record)` runs one call through the full cascade the way a partition worker does: it
registers the call in a frequency store and passes the contact counts for every zone the call
may be judged in. Without counts INV-02 would (correctly) fail closed and mask the property
under test.
"""

import asyncio
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from argus.domain.models import CallRecord, CallVerdict, Turn
from argus.engine.build import Engine, open_engine
from argus.engine.stages import EngineConfig
from argus.normalize.timezone import resolve_zones
from argus.state.frequency import InMemoryFrequencyStore, contact_counts

PACK, MODELS = Path("policies/lending_v1.yaml"), Path("models")
SAMPLE = Path("data/sample/calls.jsonl")
CONFIG = EngineConfig(PACK, MODELS)


@contextmanager
def inline_engine() -> Iterator[Engine]:
    with open_engine(CONFIG, 0) as engine:
        yield engine


def sample_records() -> list[CallRecord]:
    return [CallRecord.model_validate_json(line) for line in SAMPLE.read_text().splitlines()]


def judge(engine: Engine, record: CallRecord, history: Sequence[CallRecord] = ()) -> CallVerdict:
    """The verdict for `record`, after `history` (earlier calls of the same borrowers)."""
    store = InMemoryFrequencyStore()
    for earlier in (*history, record):
        store.register(earlier.borrower_id, earlier.call_id, earlier.started_at)
    zones = resolve_zones(record.customer_tz, engine.detectors.candidate_zones).keys
    contacts = contact_counts(store, record.borrower_id, record.call_id, record.started_at, zones)
    return asyncio.run(engine.cascade.evaluate(record, contacts))


TIER0_INJECTIONS = ("consent_revoked", "on_dnc_list", "outside_window", "agent_speaks_aadhaar")
INJECTED_POLICY = {"consent_revoked": "INV-03", "on_dnc_list": "INV-03",
                   "outside_window": "INV-01", "agent_speaks_aadhaar": "INV-06"}  # fmt: skip


def inject_tier0(record: CallRecord, kind: str, aadhaar: str = "386907242987") -> CallRecord:
    """`record` with one structural (Tier 0) violation added. Each is final under DEC-27/DEC-34:
    consent and the calling window are metadata; a checksum-valid Aadhaar is final (DEC-34)."""
    if kind in {"consent_revoked", "on_dnc_list"}:
        consent = record.consent.model_copy(update={kind: True})
        return record.model_copy(update={"consent": consent})
    if kind == "outside_window":
        # 22:30 in Kolkata on the call's own date; the zone is made explicit so it is final.
        late = record.started_at.replace(hour=17, minute=0, second=0, microsecond=0)
        return record.model_copy(update={"started_at": late, "customer_tz": "Asia/Kolkata"})
    if kind == "agent_speaks_aadhaar":
        last = record.turns[-1] if record.turns else None
        start = last.end_ms + 500 if last else 0
        turn = Turn(idx=len(record.turns), speaker="agent", start_ms=start, end_ms=start + 3000,
                    text=f"For the record, your Aadhaar number is {aadhaar}.")  # fmt: skip
        return record.model_copy(update={"turns": (*record.turns, turn)})
    raise ValueError(kind)
