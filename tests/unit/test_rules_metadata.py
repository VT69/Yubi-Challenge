"""INV-01 calling window, INV-02 contact cap, INV-03 consent (DEC-28/29/38/39)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from argus.domain.enums import FindingKind
from argus.domain.models import ContactCounts, Finding
from argus.normalize.enrich import NormalizedCall
from argus.policies.loader import load_pack
from argus.policies.rules.base import DetectionContext
from argus.policies.rules.metadata import CallingWindowRule, ConsentRule, ContactCapRule
from argus.policies.schema import CallingWindowPolicy, ConsentPolicy, FrequencyCapPolicy
from tests.builders import CANDIDATES, T0, normalized, record

pytestmark = pytest.mark.unit

PACK = load_pack(Path("policies/lending_v1.yaml"))
WINDOW, CAP, CONSENT = PACK["INV-01"], PACK["INV-02"], PACK["INV-03"]
assert isinstance(WINDOW, CallingWindowPolicy)
assert isinstance(CAP, FrequencyCapPolicy)
assert isinstance(CONSENT, ConsentPolicy)
NO_CTX = DetectionContext()


def utc(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 4, hour, minute, second, tzinfo=UTC)


def kinds(findings: list[Finding]) -> list[FindingKind]:
    return [f.kind for f in findings]


def call_at(started: datetime, tz: str | None = "Asia/Kolkata", minutes: int = 1) -> NormalizedCall:
    turns = [("agent", "Hello."), ("customer", "Hi.")]
    rec = record(turns, started_at=started, customer_tz=tz)
    turn_list = [
        t.model_copy(update={"end_ms": minutes * 60_000}) if t.idx == 1 else t for t in rec.turns
    ]
    return normalized(rec.model_copy(update={"turns": tuple(turn_list)}))


# ------------------------------------------------------------------ INV-01


@pytest.mark.parametrize(
    ("started", "expected"),
    [
        (utc(13, 28), []),  # 18:58 IST, runs to 19:06: started inside, so compliant (DEC-28)
        (utc(2, 30), []),  # exactly 08:00:00 IST: inside, the window is half-open
        (utc(2, 29, 59), [FindingKind.VIOLATION]),  # 07:59:59
        (utc(13, 30), [FindingKind.VIOLATION]),  # exactly 19:00:00: outside
        (utc(13, 29, 59), []),  # 18:59:59
    ],
)
def test_window_known_zone(started: datetime, expected: list[FindingKind]) -> None:
    assert kinds(CallingWindowRule(WINDOW).detect(call_at(started, minutes=8), NO_CTX)) == expected


def test_non_ist_customer_is_judged_in_their_own_zone() -> None:
    """14:00 UTC is 19:30 in Kolkata but 09:00 in New York."""
    rule = CallingWindowRule(WINDOW)
    assert rule.detect(call_at(utc(14), "America/New_York"), NO_CTX) == []
    assert kinds(rule.detect(call_at(utc(14), "Asia/Kolkata"), NO_CTX)) == [FindingKind.VIOLATION]


@pytest.mark.parametrize("tz", [None, "IST", "Mars/Olympus_Mons"])
def test_unknown_zone_is_judged_in_every_candidate(tz: str | None) -> None:
    """DEC-28/38: outside in all candidates -> violation; in some -> review; in none -> pass.
    The five shipped zones span more than the 11-hour window, so the all-inside and all-outside
    cases use a two-zone candidate list (Kolkata, Dubai)."""
    # 06:00 UTC: 11:30 Kolkata, 10:00 Dubai, 14:00 Singapore, 06:00 London, 01:00 New York.
    (some,) = CallingWindowRule(WINDOW).detect(call_at(utc(6), tz), NO_CTX)
    assert some.kind is FindingKind.REVIEW and some.message.startswith("tz_unknown")
    params = WINDOW.params.model_copy(update={"candidate_timezones": CANDIDATES[:2]})
    narrow = CallingWindowRule(WINDOW.model_copy(update={"params": params}))
    assert narrow.detect(call_at(utc(6), tz), NO_CTX) == []  # 11:30 and 10:00: inside both
    assert kinds(narrow.detect(call_at(utc(0), tz), NO_CTX)) == [
        FindingKind.VIOLATION
    ]  # 05:30, 04:00
    assert kinds(narrow.detect(call_at(utc(3), tz), NO_CTX)) == [FindingKind.REVIEW]  # 08:30, 07:00


def test_overrunning_the_end_is_a_signal_only_when_enforced() -> None:
    enforced = WINDOW.model_copy(
        update={"params": WINDOW.params.model_copy(update={"enforce_end": True})}
    )
    late = call_at(utc(13, 28), minutes=8)  # 18:58 -> 19:06
    assert kinds(CallingWindowRule(enforced).detect(late, NO_CTX)) == [FindingKind.SIGNAL]
    assert CallingWindowRule(WINDOW).detect(late, NO_CTX) == []


# ------------------------------------------------------------------ INV-02


def counts(*rows: tuple[str, int, int]) -> DetectionContext:
    return DetectionContext(contacts=tuple(ContactCounts(zone=z, prior_day=d, prior_week=w)
                                           for z, d, w in rows))  # fmt: skip


@pytest.mark.parametrize(
    ("day", "week", "expected"),
    [
        (0, 0, []),
        (2, 6, []),  # the 3rd call today and 7th this week: at the cap, allowed
        (3, 3, [FindingKind.VIOLATION]),  # the 4th call today (DEC-39)
        (7, 7, [FindingKind.VIOLATION]),  # every call after the cap violates
        (0, 7, [FindingKind.VIOLATION]),  # the 8th call this week
    ],
)
def test_contact_cap(day: int, week: int, expected: list[FindingKind]) -> None:
    call = call_at(T0)
    assert kinds(ContactCapRule(CAP).detect(call, counts(("Asia/Kolkata", day, week)))) == expected


def test_contact_cap_without_counts_fails_closed() -> None:
    """DEC-32: no frequency state, or counts for the wrong zones, is an error, never a PASS."""
    call = call_at(T0)
    assert kinds(ContactCapRule(CAP).detect(call, NO_CTX)) == [FindingKind.ERROR]
    wrong = counts(("Asia/Dubai", 0, 0))
    assert kinds(ContactCapRule(CAP).detect(call, wrong)) == [FindingKind.ERROR]


def test_contact_cap_unknown_zone_uses_the_all_some_split() -> None:
    call = call_at(T0, tz=None)
    rows = [(zone, 0, 0) for zone in CANDIDATES]
    assert ContactCapRule(CAP).detect(call, counts(*rows)) == []
    rows[0] = ("Asia/Kolkata", 3, 3)
    assert kinds(ContactCapRule(CAP).detect(call, counts(*rows))) == [FindingKind.REVIEW]
    all_over = [(zone, 3, 3) for zone in CANDIDATES]
    assert kinds(ContactCapRule(CAP).detect(call, counts(*all_over))) == [FindingKind.VIOLATION]


# ------------------------------------------------------------------ INV-03


@pytest.mark.parametrize(
    ("revoked", "dnc", "expected"),
    [
        (False, False, []),
        (True, False, [FindingKind.VIOLATION]),
        (False, True, [FindingKind.VIOLATION]),
        (True, True, [FindingKind.VIOLATION]),
    ],
)
def test_consent_at_call_time(revoked: bool, dnc: bool, expected: list[FindingKind]) -> None:
    consent = {"consent_revoked": revoked, "on_dnc_list": dnc, "as_of": T0 - timedelta(hours=1)}
    call = normalized(record(consent=consent))
    assert kinds(ConsentRule(CONSENT).detect(call, NO_CTX)) == expected


def test_consent_snapshot_after_call_start_only_asks_for_review() -> None:
    consent = {"consent_revoked": True, "on_dnc_list": False, "as_of": T0 + timedelta(minutes=5)}
    (finding,) = ConsentRule(CONSENT).detect(normalized(record(consent=consent)), NO_CTX)
    assert finding.kind is FindingKind.REVIEW


def test_metadata_findings_are_certain_and_versioned() -> None:
    (finding,) = CallingWindowRule(WINDOW).detect(call_at(utc(14)), NO_CTX)
    assert (finding.confidence, finding.policy_id, finding.policy_version) == (
        1.0, "INV-01", WINDOW.version,
    )  # fmt: skip
    assert finding.evidence is None  # nothing to quote: the facts are in the message (DEC-48)
    assert "Asia/Kolkata Fri 19:30:00" in finding.message
