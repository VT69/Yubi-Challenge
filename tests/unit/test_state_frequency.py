"""FrequencyStore contract, run against both adapters: idempotency, ordering, local windows."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from argus.domain.ports import FrequencyStore
from argus.errors import FrequencyConflictError
from argus.state.frequency import (
    InMemoryFrequencyStore,
    SqliteFrequencyStore,
    contact_counts,
    local_day_and_week,
)

pytestmark = pytest.mark.unit

IST = "Asia/Kolkata"


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[FrequencyStore]:
    if request.param == "memory":
        yield InMemoryFrequencyStore()
    else:
        sqlite = SqliteFrequencyStore(tmp_path / "freq.db")
        yield sqlite
        sqlite.close()


def day_count(store: FrequencyStore, call_id: str, started: datetime, zone: str = IST) -> int:
    (counts,) = contact_counts(store, "b1", call_id, started, [zone])
    return counts.prior_day


def test_registration_is_idempotent_by_call_id(store: FrequencyStore) -> None:
    """S6 basis: replaying a call never double-counts."""
    assert store.register("b1", "c1", at(4, 6)) is True
    assert store.register("b1", "c1", at(4, 6)) is False
    assert store.register("b1", "c1", at(4, 6).astimezone(UTC)) is False
    assert day_count(store, "c9", at(4, 7)) == 1


def test_same_id_with_different_data_is_a_conflict(store: FrequencyStore) -> None:
    store.register("b1", "c1", at(4, 6))
    with pytest.raises(FrequencyConflictError):
        store.register("b1", "c1", at(4, 7))
    with pytest.raises(FrequencyConflictError):
        store.register("b2", "c1", at(4, 6))


def test_counts_only_earlier_calls_in_started_at_then_call_id_order(store: FrequencyStore) -> None:
    """DEC-29: order is (started_at, call_id), not arrival; the call itself never counts."""
    for call_id, started in [("c3", at(4, 8)), ("c1", at(4, 6)), ("b", at(4, 7)), ("a", at(4, 7))]:
        store.register("b1", call_id, started)
    order = [("c1", at(4, 6)), ("a", at(4, 7)), ("b", at(4, 7)), ("c3", at(4, 8))]
    assert [day_count(store, c, s) for c, s in order] == [0, 1, 2, 3]
    assert day_count(store, "zz", at(4, 12)) == 4  # 17:30 IST: a later call sees all four


def test_other_borrowers_never_count(store: FrequencyStore) -> None:
    store.register("b2", "x", at(4, 6))
    assert day_count(store, "c1", at(4, 7)) == 0


def test_day_window_is_customer_local_midnight_to_midnight(store: FrequencyStore) -> None:
    """IST midnight is 18:30 UTC. A call at 18:29 UTC on 3 Dec is 23:59 IST on the 3rd; one at
    18:30 UTC is 00:00 IST on the 4th, a new day. In London, both are on the 3rd."""
    store.register("b1", "late", at(3, 18, 29))
    assert day_count(store, "next", at(3, 18, 30)) == 0
    assert day_count(store, "next", at(3, 18, 30), "Europe/London") == 1


def test_week_window_is_the_local_iso_week(store: FrequencyStore) -> None:
    """Sunday 6 Dec 23:00 IST and Monday 7 Dec 00:00 IST are different ISO weeks."""
    store.register("b1", "sunday", at(6, 17, 30))  # 23:00 IST Sunday
    (monday,) = contact_counts(store, "b1", "monday", at(6, 18, 30), [IST])  # 00:00 IST Monday
    (same_week,) = contact_counts(store, "b1", "later", at(6, 18, 0), [IST])  # 23:30 IST Sunday
    assert (monday.prior_week, same_week.prior_week) == (0, 1)


def test_dst_changes_the_interval_not_the_count() -> None:
    """London's 29 Mar 2026 is 23 hours long; the day bounds follow the zone's clock."""
    (day_start, day_end), _ = local_day_and_week(
        datetime(2026, 3, 29, 12, tzinfo=UTC), "Europe/London"
    )
    assert day_end - day_start == timedelta(hours=23)


def test_sqlite_store_persists_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "freq.db"
    first = SqliteFrequencyStore(path)
    first.register("b1", "c1", at(4, 6))
    first.close()
    second = SqliteFrequencyStore(path)
    assert second.register("b1", "c1", at(4, 6)) is False
    assert day_count(second, "c2", at(4, 7)) == 1
    second.close()


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        InMemoryFrequencyStore().register("b1", "c1", datetime(2026, 12, 4, 6))


@settings(max_examples=60)
@given(
    calls=st.lists(
        st.tuples(st.sampled_from(["b1", "b2"]), st.integers(0, 6 * 24 * 60)), max_size=25
    ),
    replays=st.integers(1, 3),
)
def test_adapters_agree_and_replays_change_nothing(
    calls: list[tuple[str, int]], replays: int
) -> None:
    memory, sqlite = InMemoryFrequencyStore(), SqliteFrequencyStore()
    start = at(1, 0)
    rows = [(b, f"c{i:03d}", start + timedelta(minutes=m)) for i, (b, m) in enumerate(calls)]
    for _ in range(replays):
        for borrower, call_id, started in rows:
            memory.register(borrower, call_id, started)
            sqlite.register(borrower, call_id, started)
    for borrower, call_id, started in rows:
        day = local_day_and_week(started, IST)[0]
        expected = sum(
            1
            for b, c, s in rows
            if b == borrower and (s, c) < (started, call_id) and day[0] <= s < day[1]
        )
        assert day_count_for(memory, borrower, call_id, started) == expected
        assert day_count_for(sqlite, borrower, call_id, started) == expected
    sqlite.close()


def day_count_for(store: FrequencyStore, borrower: str, call_id: str, started: datetime) -> int:
    (counts,) = contact_counts(store, borrower, call_id, started, [IST])
    return counts.prior_day
