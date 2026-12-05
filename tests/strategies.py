"""Reusable Hypothesis strategies for domain objects.

Every strategy builds *valid* objects: tests that want invalid input construct it explicitly.
"""

from datetime import UTC, datetime, timedelta, timezone

from hypothesis import settings
from hypothesis import strategies as st

from argus.domain.enums import EventKind, FindingKind, Severity, Tier
from argus.domain.models import (
    AccountSnapshot,
    AgentEvent,
    CallRecord,
    ConsentSnapshot,
    EvidenceSpan,
    Finding,
    Thresholds,
    Turn,
)
from argus.normalize.checksums import luhn_check_digit, verhoeff_check_digit

IST = timezone(timedelta(hours=5, minutes=30))
# "Mars/Olympus_Mons" is not an IANA zone: records keep it and INV-01 treats it as unknown (DEC-28).
CUSTOMER_TZS = [None, "Asia/Kolkata", "UTC", "Asia/Dubai", "America/New_York", "Mars/Olympus_Mons"]
# POL-99 has no thresholds in thresholds_maps(), to exercise the "unknown band" path.
POLICY_IDS = ["INV-01", "INV-05", "POL-01", "POL-02", "POL-03", "POL-99"]
SCORED_POLICY_IDS = ["POL-01", "POL-02", "POL-03"]

short_ids = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=12)
aware_datetimes = st.datetimes(
    min_value=datetime(2026, 1, 1),
    max_value=datetime(2027, 12, 31),
    timezones=st.sampled_from([UTC, IST]),
)
paise = st.integers(min_value=0, max_value=10**10)
json_scalars = st.one_of(
    st.none(), st.booleans(), st.integers(-(10**9), 10**9), st.text(max_size=8)
)
payloads = st.dictionaries(st.text(min_size=1, max_size=6), json_scalars, max_size=3)
probabilities = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


@st.composite
def turns(draw: st.DrawFn, idx: int = 0) -> Turn:
    start = draw(st.integers(min_value=0, max_value=3_600_000))
    duration = draw(st.integers(min_value=0, max_value=60_000))
    return Turn(
        idx=idx,
        speaker=draw(st.sampled_from(["agent", "customer"])),
        start_ms=start,
        end_ms=start + duration,
        text=draw(st.text(max_size=40)),
    )


@st.composite
def turn_tuples(draw: st.DrawFn, max_turns: int = 8) -> tuple[Turn, ...]:
    n = draw(st.integers(min_value=0, max_value=max_turns))
    return tuple(draw(turns(idx=i)) for i in range(n))


@st.composite
def agent_events(draw: st.DrawFn, turn_idx: int = 0, seq: int = 0) -> AgentEvent:
    return AgentEvent(
        turn_idx=turn_idx,
        seq=seq,
        kind=draw(st.sampled_from(EventKind)),
        payload=draw(payloads),
    )


@st.composite
def event_tuples(draw: st.DrawFn, n_turns: int) -> tuple[AgentEvent, ...]:
    """Events on existing turns, strictly ordered by (turn_idx, seq)."""
    if n_turns == 0:
        return ()
    keys = draw(
        st.lists(st.tuples(st.integers(0, n_turns - 1), st.integers(0, 3)), unique=True, max_size=6)
    )
    return tuple(draw(agent_events(turn_idx=t, seq=s)) for t, s in sorted(keys))


@st.composite
def consent_snapshots(draw: st.DrawFn) -> ConsentSnapshot:
    return ConsentSnapshot(
        consent_revoked=draw(st.booleans()),
        on_dnc_list=draw(st.booleans()),
        as_of=draw(aware_datetimes),
    )


@st.composite
def account_snapshots(draw: st.DrawFn) -> AccountSnapshot:
    band = draw(st.none() | st.tuples(paise, paise).map(sorted))
    return AccountSnapshot(
        lender_name=draw(st.sampled_from(["Acme Finance", "Bharat Credit", "Lender X"])),
        outstanding_paise=draw(paise),
        emi_due_paise=draw(paise),
        settlement_min_paise=None if band is None else band[0],
        settlement_max_paise=None if band is None else band[1],
        as_of=draw(aware_datetimes),
    )


@st.composite
def call_records(draw: st.DrawFn, max_turns: int = 8) -> CallRecord:
    call_turns = draw(turn_tuples(max_turns=max_turns))
    return CallRecord(
        call_id=draw(short_ids),
        borrower_id=draw(short_ids),
        agent_version=draw(st.sampled_from(["agent-1.0", "agent-1.1"])),
        started_at=draw(aware_datetimes),
        customer_tz=draw(st.sampled_from(CUSTOMER_TZS)),
        consent=draw(consent_snapshots()),
        account=draw(account_snapshots()),
        turns=call_turns,
        events=draw(event_tuples(len(call_turns))),
    )


@st.composite
def evidence_spans(draw: st.DrawFn) -> EvidenceSpan:
    quote = draw(st.text(min_size=0, max_size=20))
    start = draw(st.integers(min_value=0, max_value=500))
    return EvidenceSpan(
        turn_idx=draw(st.integers(0, 20)),
        char_start=start,
        char_end=start + len(quote),
        quote=quote,
    )


@st.composite
def findings(
    draw: st.DrawFn,
    tier: Tier | None = None,
    kind: FindingKind | None = None,
) -> Finding:
    """Any valid finding; pin `tier` and/or `kind` to narrow it."""
    tier = draw(st.sampled_from(Tier)) if tier is None else tier
    kind = draw(st.sampled_from(FindingKind)) if kind is None else kind
    certain = tier is Tier.STRUCTURAL and kind is FindingKind.VIOLATION
    return Finding(
        policy_id=draw(st.sampled_from(POLICY_IDS)),
        policy_version="1",
        tier=tier,
        kind=kind,
        severity=draw(st.sampled_from(Severity)),
        confidence=1.0 if certain else draw(probabilities),
        evidence=draw(st.none() | evidence_spans()),
        detector_version=draw(st.sampled_from(["rule:abc", "model:def"])),
    )


@st.composite
def non_tier0_violations(draw: st.DrawFn) -> Finding:
    """Any finding except a Tier 0 violation: everything ML or LLM tiers could emit."""
    finding = draw(findings())
    if finding.tier is Tier.STRUCTURAL and finding.kind is FindingKind.VIOLATION:
        return finding.model_copy(update={"tier": draw(st.sampled_from(list(Tier)[1:]))})
    return finding


@st.composite
def thresholds(draw: st.DrawFn, review_only: bool | None = None) -> Thresholds:
    """Any valid band; demoted (review_only) or not at random unless pinned (DEC-67)."""
    low, high = sorted((draw(probabilities), draw(probabilities)))
    demoted = draw(st.booleans()) if review_only is None else review_only
    return Thresholds(tau_low=low, tau_high=high, review_only=demoted)


def thresholds_maps() -> st.SearchStrategy[dict[str, Thresholds]]:
    """Thresholds for a random subset of the scored policies (POL-99 is never present)."""
    return st.dictionaries(st.sampled_from(SCORED_POLICY_IDS), thresholds())


# ------------------------------------------------------------------ text normalization

# Characters that stress normalization: case folding that changes length (ß, İ), compatibility
# forms (ligature, full-width digits, circled digit), combining marks, odd whitespace,
# zero-width and control characters, obfuscation separators and leetspeak digits.
_MESSY_ALPHABET = (
    "abcdeilopsAPOLICE0123457@$ -._*,"
    "\xdf\u0130\ufb01\uff11\uff12\u2460\u0301\u0308\xa8"
    "\xa0\t\n\u2003\u200b\xad\x00₹"
)
messy_texts = st.text(alphabet=_MESSY_ALPHABET, max_size=40)
whole_rupees = st.integers(min_value=0, max_value=10**14 - 1)


# ------------------------------------------------------------------ synthetic PII (T05)
# Every value is generated to satisfy its format and checksum. None is copied from a real person.

_DIGIT = st.sampled_from("0123456789")
_SPOKEN_DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def aadhaar_from(payload: str) -> str:
    """A synthetic Aadhaar-format number: 11-digit payload + its Verhoeff check digit."""
    return payload + verhoeff_check_digit(payload)


def card_from(payload: str) -> str:
    """A synthetic card-format number: payload + its Luhn check digit."""
    return payload + luhn_check_digit(payload)


@st.composite
def aadhaar_numbers(draw: st.DrawFn) -> str:
    first = draw(st.sampled_from("23456789"))
    return aadhaar_from(first + "".join(draw(st.lists(_DIGIT, min_size=10, max_size=10))))


@st.composite
def card_numbers(draw: st.DrawFn) -> str:
    length = draw(st.integers(13, 19))
    first = draw(st.sampled_from("3456"))
    rest = draw(st.lists(_DIGIT, min_size=length - 2, max_size=length - 2))
    return card_from(first + "".join(rest))


@st.composite
def pan_numbers(draw: st.DrawFn) -> str:
    letters = st.sampled_from("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    head = "".join(draw(st.lists(letters, min_size=3, max_size=3)))
    holder = draw(st.sampled_from("PCHFATBLJG"))
    digits = "".join(draw(st.lists(_DIGIT, min_size=4, max_size=4)))
    return f"{head}{holder}{draw(letters)}{digits}{draw(letters)}"


@st.composite
def spoken_forms(draw: st.DrawFn, digits: str) -> str:
    """One way a number might be written or read out: plain, grouped, hyphenated, full-width,
    or spoken digit by digit."""
    style = draw(st.sampled_from(["plain", "groups", "hyphens", "fullwidth", "spoken"]))
    if style == "groups":
        return " ".join(digits[i : i + 4] for i in range(0, len(digits), 4))
    if style == "hyphens":
        return "-".join(digits[i : i + 4] for i in range(0, len(digits), 4))
    if style == "fullwidth":
        return "".join(chr(0xFF10 + int(d)) for d in digits)
    if style == "spoken":
        return " ".join(_SPOKEN_DIGITS[int(d)] for d in digits)
    return digits


def heavy() -> settings:
    """Settings for properties that run the real pipeline or engine per example: a third of the
    active profile's examples (dev 16, ci 100), at least 10."""
    return settings(max_examples=max(10, (settings.default.max_examples or 30) // 3))
