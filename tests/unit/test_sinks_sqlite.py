"""SQLite repository: idempotent upserts, atomic per-call writes, chaining after commit
exactly once, review-queue order, alerts and metrics observers."""

import hashlib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from argus.audit.chain import AuditChain, verify
from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import CallMeta, CallVerdict, DeadLetter, EvidenceSpan, Finding, Thresholds
from argus.sinks.alerts import JsonlAlertSink
from argus.sinks.metrics import MetricsSink
from argus.sinks.sqlite_repo import SqliteRepository, dump, verdict_hash

pytestmark = pytest.mark.unit

ENGINE = "test-engine"
STARTED = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
THRESHOLDS = {"POL-01": Thresholds(tau_low=0.3, tau_high=0.9)}


def h(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def finding(policy: str, kind: FindingKind, severity: Severity, confidence: float,
            tier: Tier = Tier.CLASSIFIER) -> Finding:  # fmt: skip
    span = EvidenceSpan(turn_idx=1, char_start=0, char_end=4, quote="<PAN")
    return Finding(policy_id=policy, policy_version="1", tier=tier, kind=kind, severity=severity,
                   confidence=confidence, evidence=span, detector_version="d/1")  # fmt: skip


def verdict(call_id: str, v: Verdict, *findings: Finding) -> CallVerdict:
    return CallVerdict(call_id=call_id, verdict=v, findings=findings, input_hash=h(call_id),
                       engine_version=ENGINE)  # fmt: skip


def meta(v: CallVerdict) -> CallMeta:
    return CallMeta(call_id=v.call_id, input_hash=v.input_hash, borrower_id="b-1",
                    agent_version="a/1", started_at=STARTED, turns=3, events=1)  # fmt: skip


def open_repo(tmp_path: Path, batch_size: int = 200) -> tuple[SqliteRepository, AuditChain]:
    chain = AuditChain(tmp_path / "chain.jsonl")
    return SqliteRepository(tmp_path / "argus.db", chain, batch_size=batch_size), chain


def test_put_is_idempotent_on_the_key_and_get_round_trips(tmp_path: Path) -> None:
    repo, chain = open_repo(tmp_path)
    v = verdict("c1", Verdict.PASS)
    assert repo.put(v, meta(v)) is True
    assert repo.put(v, meta(v)) is False
    assert repo.get("c1", v.input_hash, ENGINE) == v
    assert repo.get("c1", v.input_hash, "other-engine") is None
    repo.close()
    chain.close()
    assert verify(tmp_path / "chain.jsonl").entries == 1


def test_a_failed_write_leaves_no_partial_rows_so_the_retry_stores_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, chain = open_repo(tmp_path)
    v = verdict("c1", Verdict.NEEDS_REVIEW,
                finding("POL-01", FindingKind.VIOLATION, Severity.HIGH, 0.5))  # fmt: skip

    def broken(*_: object) -> tuple[object, ...]:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr("argus.sinks.sqlite_repo._finding_row", broken)
    with pytest.raises(sqlite3.OperationalError):
        repo.put(v, meta(v))
    monkeypatch.undo()
    assert repo.get("c1", v.input_hash, ENGINE) is None  # the verdict row was rolled back too
    assert repo.put(v, meta(v)) is True
    repo.close()
    chain.close()
    tables = dump(tmp_path / "argus.db")
    assert len(tables["verdicts"]) == len(tables["findings"]) == len(tables["review_queue"]) == 1


def test_verdicts_are_chained_only_after_commit_in_batches(tmp_path: Path) -> None:
    repo, chain = open_repo(tmp_path, batch_size=3)
    for i in range(5):
        v = verdict(f"c{i}", Verdict.PASS)
        repo.put(v, meta(v))
    assert chain.seq == 3  # one batch committed and chained; two rows still pending
    repo.close()
    assert chain.seq == 5
    chain.close()
    seqs = [row[6] for row in dump(tmp_path / "argus.db")["verdicts"]]
    assert sorted(seqs) == [1, 2, 3, 4, 5]


def test_recovery_reuses_the_seq_of_a_verdict_the_chain_already_holds(tmp_path: Path) -> None:
    """A crash after the chain append but before chain_seq was committed leaves chain_seq NULL.
    On reopen those verdicts get their existing seq back: none is chained twice."""
    repo, chain = open_repo(tmp_path)
    for i in range(4):
        v = verdict(f"c{i}", Verdict.PASS)
        repo.put(v, meta(v))
    repo.close()
    chain.close()
    before = {row[0]: row[6] for row in dump(tmp_path / "argus.db")["verdicts"]}
    db = sqlite3.connect(tmp_path / "argus.db")
    db.execute("UPDATE verdicts SET chain_seq = NULL WHERE call_id IN ('c1', 'c3')")
    db.commit()
    db.close()

    repo, chain = open_repo(tmp_path)
    repo.close()
    chain.close()
    check = verify(tmp_path / "chain.jsonl")
    assert check.ok and check.entries == 4
    assert {row[0]: row[6] for row in dump(tmp_path / "argus.db")["verdicts"]} == before


def test_recovery_appends_a_verdict_missing_from_the_chain(tmp_path: Path) -> None:
    repo, chain = open_repo(tmp_path)
    v = verdict("c1", Verdict.PASS)
    repo.put(v, meta(v))
    repo._commit()  # committed, then the process dies before flush chains it
    chain.close()
    repo._db.close()
    repo, chain = open_repo(tmp_path)
    assert chain.seq == 1
    repo.close()
    chain.close()
    assert dump(tmp_path / "argus.db")["verdicts"][0][6] == 1


def test_review_queue_is_ordered_by_severity_weight_times_uncertainty(tmp_path: Path) -> None:
    repo, chain = open_repo(tmp_path)
    cases = [
        verdict("low", Verdict.NEEDS_REVIEW,
                finding("POL-01", FindingKind.VIOLATION, Severity.MEDIUM, 0.5)),  # 0.3
        verdict("top", Verdict.NEEDS_REVIEW,
                finding("POL-01", FindingKind.VIOLATION, Severity.CRITICAL, 0.5)),  # 1.0
        verdict("mid", Verdict.NEEDS_REVIEW,
                finding("POL-01", FindingKind.VIOLATION, Severity.CRITICAL, 0.8)),  # 0.4
        verdict("err", Verdict.NEEDS_REVIEW,
                finding("POL-02", FindingKind.ERROR, Severity.HIGH, 0.0)),  # 0.6
        verdict("pass", Verdict.PASS),  # not queued
    ]  # fmt: skip
    for v in cases:
        repo.put(v, meta(v))
    queue = repo.review_queue()
    assert [item.call_id for item in queue] == ["top", "err", "mid", "low"]
    assert queue[0].priority == pytest.approx(1.0) and queue[1].top_policy == "POL-02"
    assert repo.review_open() == 4
    repo.close()
    chain.close()


def test_dead_letters_are_committed_at_once_and_idempotent(tmp_path: Path) -> None:
    repo, chain = open_repo(tmp_path)
    letter = DeadLetter(position=7, call_id=None, reason="unreadable", attempts=0)
    repo.put_dead(letter)
    repo.put_dead(letter)
    assert dump(tmp_path / "argus.db")["dead_letter"] == [(7, "", "unreadable", 0)]
    assert repo.dead_letters() == [letter]
    repo.close()
    chain.close()


def test_alerts_fire_once_for_convicting_critical_findings_only(tmp_path: Path) -> None:
    chain = AuditChain(tmp_path / "chain.jsonl")
    alerts, metrics = JsonlAlertSink(tmp_path / "alerts.jsonl", THRESHOLDS), MetricsSink()
    repo = SqliteRepository(tmp_path / "argus.db", chain, (alerts, metrics))
    convicted = verdict(
        "c1", Verdict.VIOLATION, finding("POL-01", FindingKind.VIOLATION, Severity.CRITICAL, 0.95)
    )
    in_band = verdict(
        "c2", Verdict.NEEDS_REVIEW, finding("POL-01", FindingKind.VIOLATION, Severity.CRITICAL, 0.5)
    )
    high = verdict(
        "c3",
        Verdict.VIOLATION,
        finding("INV-03", FindingKind.VIOLATION, Severity.HIGH, 1.0, Tier.STRUCTURAL),
    )
    for v in (convicted, in_band, high, convicted):  # fmt: skip
        repo.put(v, meta(v))
    repo.put_dead(DeadLetter(position=1, call_id="x", reason="boom", attempts=3))
    repo.close()
    alerts.close()
    chain.close()
    lines = (tmp_path / "alerts.jsonl").read_text().splitlines()
    assert len(lines) == 1 and '"call_id":"c1"' in lines[0] and '"policy_id":"POL-01"' in lines[0]
    assert "<PAN" not in lines[0]  # alerts carry the location, never the quote
    text = metrics.text().decode()
    assert 'argus_verdicts_total{verdict="VIOLATION"} 2.0' in text
    assert 'argus_verdicts_total{verdict="NEEDS_REVIEW"} 1.0' in text
    assert "argus_dead_letters_total 1.0" in text


def test_verdict_hash_is_sha256_of_canonical_json() -> None:
    v = verdict("c1", Verdict.PASS)
    assert verdict_hash(v) == verdict_hash(CallVerdict.model_validate_json(v.model_dump_json()))
    assert len(verdict_hash(v)) == 64
