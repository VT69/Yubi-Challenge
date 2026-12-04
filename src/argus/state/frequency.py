"""FrequencyStore adapters (in-memory and SQLite) and customer-local window counting.

Windows are calendar windows in the customer's zone: the local day [00:00, next 00:00) and the
ISO week from Monday 00:00 (DEC-44, DEC-48). They are computed as UTC intervals here, so the
stores only ever compare instants, and a DST change shifts the interval, never the count.
"""

import bisect
import sqlite3
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from argus.domain.models import ContactCounts
from argus.domain.ports import FrequencyStore
from argus.errors import FrequencyConflictError

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _require_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("frequency windows need timezone-aware datetimes")
    return value.astimezone(UTC)


def local_day_and_week(started_at: datetime, zone: str) -> tuple[tuple[datetime, datetime], ...]:
    """UTC bounds of the customer-local calendar day and ISO week containing `started_at`."""
    tz = ZoneInfo(zone)
    day = _require_aware(started_at).astimezone(tz).date()
    monday = day - timedelta(days=day.weekday())

    def at_midnight(d: date) -> datetime:
        return datetime.combine(d, time(0), tz).astimezone(UTC)

    return (
        (at_midnight(day), at_midnight(day + timedelta(days=1))),
        (at_midnight(monday), at_midnight(monday + timedelta(days=7))),
    )


def contact_counts(
    store: FrequencyStore,
    borrower_id: str,
    call_id: str,
    started_at: datetime,
    zones: Iterable[str],
) -> tuple[ContactCounts, ...]:
    """The INV-02 context for one call, in each zone it is judged in (DEC-01)."""
    counts = []
    for zone in zones:
        (day_start, day_end), (week_start, week_end) = local_day_and_week(started_at, zone)
        counts.append(
            ContactCounts(
                zone=zone,
                prior_day=store.count_before(borrower_id, day_start, day_end, call_id, started_at),
                prior_week=store.count_before(
                    borrower_id, week_start, week_end, call_id, started_at
                ),
            )
        )
    return tuple(counts)


class InMemoryFrequencyStore:
    """Per-borrower sorted lists of (started_at, call_id): O(log n) counts by bisection."""

    def __init__(self) -> None:
        self._calls: dict[str, tuple[str, datetime]] = {}
        self._by_borrower: dict[str, list[tuple[datetime, str]]] = {}

    def register(self, borrower_id: str, call_id: str, started_at: datetime) -> bool:
        started_at = _require_aware(started_at)
        known = self._calls.get(call_id)
        if known is not None:
            if known != (borrower_id, started_at):
                raise FrequencyConflictError(f"call {call_id} re-registered with different data")
            return False
        self._calls[call_id] = (borrower_id, started_at)
        bisect.insort(self._by_borrower.setdefault(borrower_id, []), (started_at, call_id))
        return True

    def count_before(
        self, borrower_id: str, start: datetime, end: datetime, call_id: str, started_at: datetime
    ) -> int:
        calls = self._by_borrower.get(borrower_id, [])
        low = bisect.bisect_left(calls, (_require_aware(start), ""))
        high = bisect.bisect_left(calls, (_require_aware(end), ""))
        # Everything strictly before (started_at, call_id), within [low, high).
        cut = bisect.bisect_left(calls, (_require_aware(started_at), call_id), low, high)
        return cut - low


class SqliteFrequencyStore:
    """The same contract on SQLite (D4): WAL mode, call_id primary key, instants as integer
    microseconds since the epoch (exact, and ordered like the datetimes)."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self._db = sqlite3.connect(str(path))
        if str(path) != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS contacts ("
            " call_id TEXT PRIMARY KEY, borrower_id TEXT NOT NULL, started_us INTEGER NOT NULL)"
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS contacts_by_borrower"
            " ON contacts (borrower_id, started_us, call_id)"
        )
        self._db.commit()

    @staticmethod
    def _micros(value: datetime) -> int:
        return (_require_aware(value) - _EPOCH) // timedelta(microseconds=1)

    def register(self, borrower_id: str, call_id: str, started_at: datetime) -> bool:
        micros = self._micros(started_at)
        with self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO contacts VALUES (?, ?, ?)", (call_id, borrower_id, micros)
            )
        if cursor.rowcount == 1:
            return True
        row = self._db.execute(
            "SELECT borrower_id, started_us FROM contacts WHERE call_id = ?", (call_id,)
        ).fetchone()
        if tuple(row) != (borrower_id, micros):
            raise FrequencyConflictError(f"call {call_id} re-registered with different data")
        return False

    def count_before(
        self, borrower_id: str, start: datetime, end: datetime, call_id: str, started_at: datetime
    ) -> int:
        at = self._micros(started_at)
        (count,) = self._db.execute(
            "SELECT COUNT(*) FROM contacts WHERE borrower_id = ?"
            " AND started_us >= ? AND started_us < ?"
            " AND (started_us < ? OR (started_us = ? AND call_id < ?))",
            (borrower_id, self._micros(start), self._micros(end), at, at, call_id),
        ).fetchone()
        return int(count)

    def close(self) -> None:
        self._db.close()
