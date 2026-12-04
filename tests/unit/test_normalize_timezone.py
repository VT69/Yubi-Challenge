"""Timezone resolution and window placement (DEC-28, DEC-38)."""

from datetime import UTC, datetime, time

import pytest
from hypothesis import given
from hypothesis import strategies as st

from argus.normalize.timezone import (
    ResolvedZones,
    WindowPlacement,
    ZoneStatus,
    known_zone_keys,
    load_zone,
    place_in_window,
    resolve_zones,
    to_local,
)

pytestmark = pytest.mark.unit

CANDIDATES = ("Asia/Kolkata", "America/New_York")
OPEN, CLOSE = time(8), time(19)


def utc(hour: int, minute: int = 0, second: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, 4, hour, minute, second, tzinfo=UTC)


# ------------------------------------------------------------------ resolution


def test_known_zone_is_judged_alone() -> None:
    zones = resolve_zones("America/New_York", CANDIDATES)
    assert zones == ResolvedZones(ZoneStatus.KNOWN, ("America/New_York",))
    assert zones.known


def test_missing_zone_uses_every_candidate() -> None:
    assert resolve_zones(None, CANDIDATES) == ResolvedZones(ZoneStatus.MISSING, CANDIDATES)


@pytest.mark.parametrize(
    "bad",
    [
        "Mars/Olympus_Mons",
        "localtime",  # the host's own zone: would make verdicts depend on the machine
        "posixrules",
        "asia/kolkata",  # keys are case-sensitive (a case-insensitive disk would accept it)
        "Asia/Kolkata/",
        "America",  # a directory, not a zone
        "../etc/passwd",
        "IST",
        "+05:30",
        "",
        "\x00",
        "x" * 300,
    ],
)
def test_invalid_zone_is_treated_like_a_missing_one(bad: str) -> None:
    assert load_zone(bad) is None
    zones = resolve_zones(bad, CANDIDATES)
    assert zones == ResolvedZones(ZoneStatus.INVALID, CANDIDATES)
    assert not zones.known


@given(st.text(max_size=40))
def test_load_zone_never_raises(key: str) -> None:
    zone = load_zone(key)
    assert zone is None or zone.key == key


@pytest.mark.parametrize("candidates", [(), ("Asia/Kolkata", "Nowhere/Land")])
def test_bad_candidate_list_is_a_config_error(candidates: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="candidate timezones"):
        resolve_zones("Asia/Kolkata", candidates)


def test_zone_keys_come_from_the_pinned_tzdata() -> None:
    keys = known_zone_keys()
    assert {"Asia/Kolkata", "America/New_York", "UTC"} <= keys
    assert "localtime" not in keys


# ------------------------------------------------------------------ placement


def test_non_ist_customer_is_judged_in_their_own_zone() -> None:
    """14:00 UTC is 19:30 in Kolkata (outside) but 09:00 in New York (inside)."""
    new_york = resolve_zones("America/New_York", CANDIDATES)
    assert place_in_window(utc(14), new_york, OPEN, CLOSE) is WindowPlacement.INSIDE_ALL
    kolkata = resolve_zones("Asia/Kolkata", CANDIDATES)
    assert place_in_window(utc(14), kolkata, OPEN, CLOSE) is WindowPlacement.OUTSIDE_ALL


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (utc(13, 15), WindowPlacement.INSIDE_ALL),  # 18:45 IST, 08:15 New York
        (utc(14), WindowPlacement.OUTSIDE_SOME),  # 19:30 IST, 09:00 New York
        (utc(3), WindowPlacement.OUTSIDE_SOME),  # 08:30 IST, 22:00 New York
        (utc(1), WindowPlacement.OUTSIDE_ALL),  # 06:30 IST, 20:00 New York
    ],
)
def test_unknown_zone_strictest_interpretation(
    instant: datetime, expected: WindowPlacement
) -> None:
    """DEC-28: all inside -> pass; some outside -> review; all outside -> violation."""
    for customer_tz in (None, "Mars/Olympus_Mons"):
        zones = resolve_zones(customer_tz, CANDIDATES)
        assert place_in_window(instant, zones, OPEN, CLOSE) is expected


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (utc(2, 30), WindowPlacement.INSIDE_ALL),  # exactly 08:00 IST: inside
        (utc(13, 29, 59), WindowPlacement.INSIDE_ALL),  # 18:59:59 IST
        (utc(13, 30), WindowPlacement.OUTSIDE_ALL),  # exactly 19:00 IST: outside
        (utc(2, 29, 59), WindowPlacement.OUTSIDE_ALL),  # 07:59:59 IST
    ],
)
def test_window_is_half_open(instant: datetime, expected: WindowPlacement) -> None:
    kolkata = resolve_zones("Asia/Kolkata", CANDIDATES)
    assert place_in_window(instant, kolkata, OPEN, CLOSE) is expected


def test_daylight_saving_is_applied() -> None:
    """12:30 UTC is 08:30 EDT in July (inside) but 07:30 EST in December (outside)."""
    new_york = resolve_zones("America/New_York", CANDIDATES)
    july = utc(12, 30, month=7)
    assert place_in_window(july, new_york, OPEN, CLOSE) is WindowPlacement.INSIDE_ALL
    assert place_in_window(utc(12, 30), new_york, OPEN, CLOSE) is WindowPlacement.OUTSIDE_ALL


def test_to_local_rejects_naive_and_unknown() -> None:
    with pytest.raises(ValueError, match="naive"):
        to_local(datetime(2026, 12, 4, 10), "Asia/Kolkata")
    with pytest.raises(ValueError, match="unknown zone"):
        to_local(utc(10), "Nowhere/Land")
    assert to_local(utc(10), "Asia/Kolkata").hour == 15
