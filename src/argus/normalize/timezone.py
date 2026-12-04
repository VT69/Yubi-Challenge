"""Customer timezone resolution for INV-01 (DEC-28, DEC-38).

**What "strictest" means here, precisely.** If the customer's zone is known, the call is judged
in that zone only. If it is missing (None) or invalid (anything the pinned tzdata does not list),
the call is judged in *every* candidate zone from the policy pack:

- the call starts inside the window in every zone   -> INSIDE_ALL   (INV-01 passes)
- it starts outside in some zones but not all       -> OUTSIDE_SOME (NEEDS_REVIEW, tz_unknown)
- it starts outside in every zone                   -> OUTSIDE_ALL  (VIOLATION)

So a missing zone never makes a violation disappear (it is judged in IST too), and never invents a
final violation that one plausible zone would contradict. The window is half-open, [start, end):
a call placed at exactly 19:00 is outside a window ending at 19:00. Only `started_at` is judged.

Zone keys are checked against the key list of the pinned `tzdata` package, not against the host's
zone files. That rejects host-specific keys such as "localtime" (the machine's own zone, which
would make verdicts depend on where Argus runs) and never touches the filesystem for bad input
such as "../etc/passwd", which `ZoneInfo` would otherwise try to open.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time
from enum import StrEnum
from functools import cache
from importlib import resources
from zoneinfo import ZoneInfo


class ZoneStatus(StrEnum):
    """Why a call is judged in the zones it is judged in."""

    KNOWN = "known"
    MISSING = "tz_missing"
    INVALID = "tz_invalid"


class WindowPlacement(StrEnum):
    """Where a call's start falls relative to the window, across the zones it is judged in."""

    INSIDE_ALL = "inside_all"
    OUTSIDE_SOME = "outside_some"
    OUTSIDE_ALL = "outside_all"


@dataclass(frozen=True, slots=True)
class ResolvedZones:
    """The zone keys to judge a call in: the customer's own, or every candidate."""

    status: ZoneStatus
    keys: tuple[str, ...]

    @property
    def known(self) -> bool:
        return self.status is ZoneStatus.KNOWN


@cache
def known_zone_keys() -> frozenset[str]:
    """Every zone key the pinned tzdata package ships (read once)."""
    listing = resources.files("tzdata").joinpath("zones").read_text(encoding="utf-8")
    return frozenset(listing.split())


def load_zone(key: object) -> ZoneInfo | None:
    """The zone for `key`, or None if `key` is not a zone tzdata knows. Never raises."""
    if not isinstance(key, str) or key not in known_zone_keys():
        return None
    return ZoneInfo(key)


def resolve_zones(customer_tz: str | None, candidates: Sequence[str]) -> ResolvedZones:
    """Decide which zones a call is judged in.

    Raises ValueError if `candidates` is empty or names an unknown zone: that is a broken policy
    pack, and it must fail loudly rather than quietly judge no zone at all.
    """
    bad = [key for key in candidates if load_zone(key) is None]
    if not candidates or bad:
        raise ValueError(f"candidate timezones must be non-empty known zones; bad: {bad}")
    if customer_tz is None:
        return ResolvedZones(ZoneStatus.MISSING, tuple(candidates))
    if load_zone(customer_tz) is None:
        return ResolvedZones(ZoneStatus.INVALID, tuple(candidates))
    return ResolvedZones(ZoneStatus.KNOWN, (customer_tz,))


def to_local(instant: datetime, key: str) -> datetime:
    """`instant` (timezone-aware) as wall-clock time in zone `key`."""
    zone = load_zone(key)
    if zone is None:
        raise ValueError(f"unknown zone {key!r}")
    if instant.tzinfo is None:
        raise ValueError("naive datetime: every instant must be timezone-aware")
    return instant.astimezone(zone)


def place_in_window(
    started_at: datetime, zones: ResolvedZones, start: time, end: time
) -> WindowPlacement:
    """Where `started_at` falls relative to the half-open window [start, end) in `zones`."""
    inside = [start <= to_local(started_at, key).time() < end for key in zones.keys]
    if all(inside):
        return WindowPlacement.INSIDE_ALL
    if any(inside):
        return WindowPlacement.OUTSIDE_SOME
    return WindowPlacement.OUTSIDE_ALL
