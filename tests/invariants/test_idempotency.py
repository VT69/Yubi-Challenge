"""S6 — Idempotency: replaying the stream N times leaves the store unchanged, and the audit
chain appends only on the first insert of an idempotency key (DEC-30).

The real engine (inline, no pool) audits a slice of the sample with a repeated call and an
unreadable line, three times into the same --out. After every run the database dump (without
wall-clock columns), the chain, the alerts and the exports are byte-identical to the first.
"""

from pathlib import Path

import pytest

from argus.audit.chain import verify
from argus.engine.audit import AuditSettings, audit_file
from argus.sinks.sqlite_repo import dump, dump_json

pytestmark = pytest.mark.invariant

PACK, MODELS = Path("policies/lending_v1.yaml"), Path("models")
SAMPLE = Path("data/sample/calls.jsonl")


def snapshot(out: Path) -> dict[str, bytes]:
    files = ("audit_chain.jsonl", "alerts.jsonl", "verdicts.jsonl", "dead_letters.jsonl")
    result = {name: (out / name).read_bytes() for name in files}
    result["db"] = dump_json(out / "argus.db").encode()
    return result


def test_s6_replaying_the_stream_three_times_leaves_the_store_unchanged(tmp_path: Path) -> None:
    """S6: three runs of the same input into one store give identical dumps; the chain holds
    exactly one entry per stored verdict and still verifies."""
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()[:40]
    stream = tmp_path / "stream.jsonl"
    stream.write_text("\n".join([*lines, lines[0], "{not json"]) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    settings = AuditSettings(stream, out, PACK, MODELS, workers=0, batch_size=16)

    summaries, snapshots = [], []
    for _ in range(3):
        summaries.append(audit_file(settings))
        snapshots.append(snapshot(out))

    assert snapshots[1] == snapshots[0] and snapshots[2] == snapshots[0]
    tables = dump(out / "argus.db")
    assert len(tables["verdicts"]) == 40 and len(tables["dead_letter"]) == 1
    assert len(tables["review_queue"]) > 0 and len(tables["findings"]) > 0
    check = verify(out / "audit_chain.jsonl")
    assert check.ok and check.entries == 40
    assert sorted(row[6] for row in tables["verdicts"]) == list(range(1, 41))
    first, *replays = summaries
    assert first["chain_entries"] == 40 and first["alerts_raised"] > 0
    for summary in replays:  # replays decide every call again but store and announce nothing
        assert summary["chain_entries"] == 40 and summary["alerts_raised"] == 0
        assert summary["verdicts"] == first["verdicts"] and summary["conserved"] is True
        assert summary["duplicates"] == 1
