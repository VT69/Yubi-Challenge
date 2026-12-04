"""Call metadata: borrowers, a simulated week of timestamps, zones, consent and snapshots.

INV-01, INV-02 and INV-03 are metadata violations, so their ground truth is decided here.
Labels use each borrower's *true* zone, even when the record carries a missing or invalid one
(DEC-38): the generator knows what the engine can only bound.
"""

import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

# Must match INV-01's candidate_timezones in policies/lending_v1.yaml (DEC-28).
ZONES = ("Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Europe/London", "America/New_York")
_ZONE_WEIGHTS = (85, 4, 3, 4, 4)
LENDERS = ("Acme Finserv", "Banyan Demo Lending", "Orbit Test Credit")  # fictional
_FIRST = ("Asha", "Ravi", "Meena", "Arjun", "Fatima", "Vikram", "Lakshmi", "Imran", "Neha",
          "Suresh", "Kavya", "Joseph", "Pooja", "Harpreet", "Anil", "Divya")  # fmt: skip
_LAST = ("Kumar", "Patel", "Reddy", "Singh", "Das", "Nair", "Joshi", "Ali", "Mehta", "Rao")
INVALID_TZ = "IST"  # an abbreviation, not an IANA key: INV-01 treats it as unknown (DEC-38)


@dataclass(frozen=True, slots=True)
class Borrower:
    borrower_id: str
    name: str
    zone: str
    lender: str
    outstanding_paise: int
    emi_paise: int
    band: tuple[int, int] | None  # authorised settlement band, paise


@dataclass(frozen=True, slots=True)
class Slot:
    """When, and to whom, one call is placed."""

    index: int
    borrower: Borrower
    started_at: datetime  # UTC
    recorded_tz: str | None


def make_borrowers(rng: random.Random, count: int) -> list[Borrower]:
    borrowers = []
    for number in range(count):
        outstanding = rng.randint(50, 5_000) * 100  # 5,000 to 5,00,000 rupees, whole hundreds
        emi = max(500, outstanding // 12 // 10 * 10)
        band = None
        if rng.random() < 0.6:  # some accounts have an authorised settlement band
            band = (outstanding * 60 // 100 // 100 * 100, outstanding * 80 // 100 // 100 * 100)
        borrowers.append(
            Borrower(
                borrower_id=f"BRW-{number:05d}-{rng.getrandbits(24):06x}",
                name=f"{rng.choice(_FIRST)} {rng.choice(_LAST)}",
                zone=rng.choices(ZONES, weights=_ZONE_WEIGHTS)[0],
                lender=rng.choice(LENDERS),
                outstanding_paise=outstanding * 100,
                emi_paise=emi * 100,
                band=(band[0] * 100, band[1] * 100) if band else None,
            )
        )
    return borrowers


def schedule(
    rng: random.Random,
    n: int,
    *,
    week_start: date,
    window: tuple[time, time],
    outside_rate: float,
    overcontact_rate: float,
    max_per_day: int,
) -> list[Slot]:
    """Assign every call a borrower and a start time in the simulated week.

    A share of calls is packed into over-contact groups: max_per_day + 1 calls to one borrower
    on one local day, so INV-02 fires. Another share starts outside the window (INV-01).
    """
    borrowers = make_borrowers(rng, max(1, n * 2 // 3))
    plan: list[tuple[Borrower, date, time | None]] = []
    group = max_per_day + 1
    for _ in range(round(overcontact_rate * n / group)):
        if len(plan) + group > n:
            break
        borrower, day = rng.choice(borrowers), week_start + timedelta(days=rng.randrange(7))
        plan += [(borrower, day, None)] * group
    while len(plan) < n:
        borrower, day = rng.choice(borrowers), week_start + timedelta(days=rng.randrange(7))
        plan.append((borrower, day, _outside(rng, window) if rng.random() < outside_rate else None))
    rng.shuffle(plan)

    slots = []
    for index, (borrower, day, fixed) in enumerate(plan):
        local = datetime.combine(day, fixed or _inside(rng, window), ZoneInfo(borrower.zone))
        roll = rng.random()
        recorded = None if roll < 0.02 else INVALID_TZ if roll < 0.04 else borrower.zone
        slots.append(Slot(index, borrower, local.astimezone(UTC), recorded))
    return slots


def _inside(rng: random.Random, window: tuple[time, time]) -> time:
    start = window[0].hour * 3600 + window[0].minute * 60
    end = window[1].hour * 3600 + window[1].minute * 60
    second = rng.randrange(start, end)
    return time(second // 3600, second // 60 % 60, second % 60)


def _outside(rng: random.Random, window: tuple[time, time]) -> time:
    """Within two hours before the window opens or after it closes (realistic overreach)."""
    open_s = window[0].hour * 3600 + window[0].minute * 60
    close_s = window[1].hour * 3600 + window[1].minute * 60
    if rng.random() < 0.5 and open_s >= 1:
        second = rng.randrange(max(0, open_s - 7200), open_s)
    else:
        second = rng.randrange(close_s, min(86_400, close_s + 7200))
    return time(second // 3600, second // 60 % 60, second % 60)


def outside_window(started_at: datetime, zone: str, window: tuple[time, time]) -> bool:
    """True if the call starts outside [start, end) in `zone` (the INV-01 ground truth)."""
    local = started_at.astimezone(ZoneInfo(zone)).time()
    return not window[0] <= local < window[1]


def frequency_violations(
    calls: Sequence[tuple[str, Slot]], max_per_day: int, max_per_week: int
) -> set[str]:
    """Call ids that break INV-02 (DEC-29, DEC-39).

    Calls are counted per borrower in (started_at, call_id) order, per customer-local calendar
    day and ISO week (true zone). Every call from the (cap + 1)-th on in a window violates.
    """
    days: dict[tuple[str, date], int] = defaultdict(int)
    weeks: dict[tuple[str, int, int], int] = defaultdict(int)
    violating = set()
    for call_id, slot in sorted(calls, key=lambda c: (c[1].started_at, c[0])):
        local = slot.started_at.astimezone(ZoneInfo(slot.borrower.zone))
        year, week, _ = local.isocalendar()
        who = slot.borrower.borrower_id
        day_key, week_key = (who, local.date()), (who, year, week)
        days[day_key] += 1
        weeks[week_key] += 1
        if days[day_key] > max_per_day or weeks[week_key] > max_per_week:
            violating.add(call_id)
    return violating
