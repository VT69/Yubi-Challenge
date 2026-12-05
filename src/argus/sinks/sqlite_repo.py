"""SQLite repository (WAL) behind the Repository port (D4, DEC-04).

- Idempotent: every table is keyed by (call_id, input_hash, engine_version) and written with
  INSERT OR IGNORE, so retries and replays change nothing (S6).
- Atomic per call: one call's rows (verdict, call, findings, review item) are written under a
  SAVEPOINT, so a failed write leaves none of them and the worker's retry starts clean.
- Batched: rows go into an open transaction; `flush` commits every `batch_size` new verdicts.
- Chained after commit: only committed, newly inserted verdicts are appended to the audit chain
  (DEC-30), and each row records its chain_seq. A crash after commit leaves chain_seq NULL; the
  next open looks those verdicts up in the chain first (a crash after the append) and appends
  only the missing ones, so every committed verdict is chained exactly once.
- No PII at rest: `calls` holds identifiers and shape, not the transcript. Evidence quotes come
  from redacted text.
"""

import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from argus.audit.chain import AuditChain
from argus.domain.canonical import canonical_json
from argus.domain.decision import review_priority
from argus.domain.enums import FindingKind, Verdict
from argus.domain.models import CallMeta, CallVerdict, DeadLetter, Finding, ReviewItem, Thresholds
from argus.domain.ports import RepositoryObserver

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    call_id TEXT NOT NULL, input_hash TEXT NOT NULL, engine_version TEXT NOT NULL,
    borrower_id TEXT NOT NULL, agent_version TEXT NOT NULL, started_at TEXT NOT NULL,
    turns INTEGER NOT NULL, events INTEGER NOT NULL,
    PRIMARY KEY (call_id, input_hash, engine_version));
CREATE TABLE IF NOT EXISTS verdicts (
    call_id TEXT NOT NULL, input_hash TEXT NOT NULL, engine_version TEXT NOT NULL,
    verdict TEXT NOT NULL, verdict_hash TEXT NOT NULL, verdict_json TEXT NOT NULL,
    chain_seq INTEGER, recorded_at TEXT NOT NULL,
    PRIMARY KEY (call_id, input_hash, engine_version));
CREATE TABLE IF NOT EXISTS findings (
    call_id TEXT NOT NULL, input_hash TEXT NOT NULL, engine_version TEXT NOT NULL,
    ordinal INTEGER NOT NULL, policy_id TEXT NOT NULL, policy_version TEXT NOT NULL,
    tier INTEGER NOT NULL, kind TEXT NOT NULL, severity TEXT NOT NULL, confidence REAL NOT NULL,
    turn_idx INTEGER, char_start INTEGER, char_end INTEGER, quote TEXT,
    detector_version TEXT NOT NULL, message TEXT NOT NULL,
    PRIMARY KEY (call_id, input_hash, engine_version, ordinal));
CREATE TABLE IF NOT EXISTS review_queue (
    call_id TEXT NOT NULL, input_hash TEXT NOT NULL, engine_version TEXT NOT NULL,
    priority REAL NOT NULL, top_policy TEXT, status TEXT NOT NULL DEFAULT 'open',
    PRIMARY KEY (call_id, input_hash, engine_version));
CREATE INDEX IF NOT EXISTS review_order ON review_queue (status, priority DESC, call_id);
CREATE TABLE IF NOT EXISTS dead_letter (
    position INTEGER NOT NULL, call_id TEXT NOT NULL, reason TEXT NOT NULL,
    attempts INTEGER NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY (position, call_id, reason));
"""
WALL_CLOCK_COLUMNS = frozenset({"recorded_at"})  # excluded when comparing dumps (DEC-30)
TABLES = ("calls", "verdicts", "findings", "review_queue", "dead_letter")


def verdict_hash(verdict: CallVerdict) -> str:
    return hashlib.sha256(canonical_json(verdict)).hexdigest()


class SqliteRepository:
    def __init__(
        self,
        path: Path,
        chain: AuditChain,
        observers: Sequence[RepositoryObserver] = (),
        batch_size: int = 200,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        thresholds: Mapping[str, Thresholds] | None = None,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Autocommit mode: transactions and savepoints are opened explicitly below.
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._chain, self._observers = chain, tuple(observers)
        self._batch_size, self._now = batch_size, now
        # Only for review priority: a demoted head's surest scores rank as fully uncertain.
        self._thresholds: Mapping[str, Thresholds] = thresholds or {}
        self._pending: list[CallVerdict] = []
        self._reconcile()

    # -- VerdictSink
    def put(self, verdict: CallVerdict, meta: CallMeta) -> bool:
        if not self._db.in_transaction:
            self._db.execute("BEGIN")
        self._db.execute("SAVEPOINT put_call")
        try:
            inserted = self._insert(verdict, meta)
        except BaseException:
            self._db.execute("ROLLBACK TO put_call")
            self._db.execute("RELEASE put_call")
            raise
        self._db.execute("RELEASE put_call")
        if not inserted:
            return False
        self._pending.append(verdict)
        if len(self._pending) >= self._batch_size:
            self.flush()
        return True

    def _insert(self, verdict: CallVerdict, meta: CallMeta) -> bool:
        key = (verdict.call_id, verdict.input_hash, verdict.engine_version)
        inserted = self._db.execute(
            "INSERT OR IGNORE INTO verdicts VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
            (*key, verdict.verdict.value, verdict_hash(verdict),
             canonical_json(verdict).decode("utf-8"), self._stamp()),
        ).rowcount  # fmt: skip
        if not inserted:
            return False
        self._db.execute(
            "INSERT OR IGNORE INTO calls VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (*key, meta.borrower_id, meta.agent_version, meta.started_at.isoformat(),
             meta.turns, meta.events),
        )  # fmt: skip
        self._db.executemany(
            "INSERT OR IGNORE INTO findings VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(*key, i, *_finding_row(f)) for i, f in enumerate(verdict.findings)],
        )
        if verdict.verdict is Verdict.NEEDS_REVIEW:
            priority, top = _priority(verdict.findings, self._thresholds)
            self._db.execute(
                "INSERT OR IGNORE INTO review_queue VALUES (?, ?, ?, ?, ?, 'open')",
                (*key, priority, top),
            )
        return True

    def get(self, call_id: str, input_hash: str, engine_version: str) -> CallVerdict | None:
        row = self._db.execute(
            "SELECT verdict_json FROM verdicts WHERE call_id=? AND input_hash=? AND "
            "engine_version=?",
            (call_id, input_hash, engine_version),
        ).fetchone()
        return None if row is None else CallVerdict.model_validate_json(row[0])

    def verdicts(self) -> Iterator[CallVerdict]:
        """Every stored verdict in key order (insertion order depends on scheduling)."""
        rows = self._db.execute(
            "SELECT verdict_json FROM verdicts ORDER BY call_id, input_hash, engine_version"
        )
        for (text,) in rows:
            yield CallVerdict.model_validate_json(text)

    def dead_letters(self) -> list[DeadLetter]:
        rows = self._db.execute(
            "SELECT position, call_id, reason, attempts FROM dead_letter "
            "ORDER BY position, call_id, reason"
        ).fetchall()
        return [DeadLetter(position=r[0], call_id=r[1] or None, reason=r[2], attempts=r[3])
                for r in rows]  # fmt: skip

    # -- DeadLetterSink
    def put_dead(self, letter: DeadLetter) -> None:
        if not self._db.in_transaction:
            self._db.execute("BEGIN")
        inserted = self._db.execute(
            "INSERT OR IGNORE INTO dead_letter VALUES (?, ?, ?, ?, ?)",
            (letter.position, letter.call_id or "", letter.reason, letter.attempts,
             self._stamp()),
        ).rowcount  # fmt: skip
        self.flush()  # dead letters are rare and must not be lost: commit (and chain) now
        if inserted:
            for observer in self._observers:
                observer.dead_lettered(letter)

    # -- Repository
    def flush(self) -> None:
        """Commit, then chain what was committed, then record each chain_seq."""
        self._commit()
        if not self._pending:
            return
        self._db.execute("BEGIN")
        for verdict in self._pending:
            self._chain_one(verdict)
        self._pending.clear()
        self._commit()

    def review_queue(self, limit: int = 50) -> list[ReviewItem]:
        rows = self._db.execute(
            "SELECT call_id, input_hash, engine_version, priority, top_policy FROM review_queue "
            "WHERE status = 'open' ORDER BY priority DESC, call_id LIMIT ?",
            (limit,),
        ).fetchall()
        return [ReviewItem(call_id=r[0], input_hash=r[1], engine_version=r[2], priority=r[3],
                           top_policy=r[4]) for r in rows]  # fmt: skip

    def review_open(self) -> int:
        row = self._db.execute("SELECT COUNT(*) FROM review_queue WHERE status = 'open'")
        return int(row.fetchone()[0])

    def close(self) -> None:
        self.flush()
        self._db.close()

    # -- internals
    def _commit(self) -> None:
        if self._db.in_transaction:
            self._db.execute("COMMIT")

    def _chain_one(self, verdict: CallVerdict, seq: int | None = None) -> None:
        if seq is None:
            seq = self._chain.append(verdict.call_id, verdict_hash(verdict))
        self._db.execute(
            "UPDATE verdicts SET chain_seq = ? WHERE call_id=? AND input_hash=? AND "
            "engine_version=?",
            (seq, verdict.call_id, verdict.input_hash, verdict.engine_version),
        )
        for observer in self._observers:
            observer.committed(verdict, seq)

    def _reconcile(self) -> None:
        """Chain committed verdicts that a crash left unchained (chain_seq IS NULL). A verdict
        the chain already holds (the crash came after the append) keeps its existing seq."""
        rows = self._db.execute(
            "SELECT verdict_json FROM verdicts WHERE chain_seq IS NULL ORDER BY call_id, "
            "input_hash, engine_version"
        ).fetchall()
        if not rows:
            return
        chained = self._chain.seqs_by_verdict_hash()
        self._db.execute("BEGIN")
        for (text,) in rows:
            verdict = CallVerdict.model_validate_json(text)
            self._chain_one(verdict, chained.get(verdict_hash(verdict)))
        self._commit()

    def _stamp(self) -> str:
        return self._now().astimezone(UTC).isoformat()


class DeadLetterAdapter:
    """The DeadLetterSink face of the repository (its method is `put`)."""

    def __init__(self, repository: SqliteRepository) -> None:
        self._repository = repository

    def put(self, letter: DeadLetter) -> None:
        self._repository.put_dead(letter)


def dump(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every table's rows in primary-key order, without wall-clock columns (S6, DEC-30)."""
    db = sqlite3.connect(path)
    try:
        result: dict[str, list[tuple[object, ...]]] = {}
        for table in TABLES:
            info = db.execute(f"PRAGMA table_info({table})").fetchall()
            columns = [r[1] for r in info if r[1] not in WALL_CLOCK_COLUMNS]
            keys = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5] > 0]
            # Identifiers come from TABLES and the schema itself, never from input.
            query = f"SELECT {', '.join(columns)} FROM {table} ORDER BY {', '.join(keys)}"  # noqa: S608
            result[table] = [tuple(row) for row in db.execute(query)]
        return result
    finally:
        db.close()


def dump_json(path: Path) -> str:
    return json.dumps(dump(path), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _finding_row(f: Finding) -> tuple[object, ...]:
    span = f.evidence
    return (f.policy_id, f.policy_version, int(f.tier), f.kind.value, f.severity.value,
            f.confidence, span.turn_idx if span else None, span.char_start if span else None,
            span.char_end if span else None, span.quote if span else None, f.detector_version,
            f.message)  # fmt: skip


def _priority(
    findings: Sequence[Finding], thresholds: Mapping[str, Thresholds]
) -> tuple[float, str | None]:
    scored = [f for f in findings if f.kind is not FindingKind.SIGNAL]
    if not scored:
        return 0.0, None
    top = max(scored, key=lambda f: (review_priority([f], thresholds), f.policy_id))
    return review_priority(findings, thresholds), top.policy_id
