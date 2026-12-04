"""Violation planning, text overlays and the ground-truth oracle (ARCHITECTURE §8, step 2).

`choose_plan` decides per call which policies to violate, at configurable rates, plus hard
negatives: benign uses of risky words and correct amounts in unusual forms.
`apply_overlays` adds the text-only violations (threats, abuse, misrepresentation, spoken PII).
`structural_labels` derives the ground truth for event-based invariants from the *final* draft,
after mutation, so a label can never disagree with the events actually written.
"""

import random
from collections.abc import Mapping
from dataclasses import dataclass

from argus.domain.enums import EventKind
from argus.domain.models import AccountSnapshot
from argus.normalize.checksums import luhn_check_digit, verhoeff_check_digit
from argus.simulate.grammar import BRANCHES, PERSONAS, Phraser, Plan
from argus.simulate.model import CallDraft, Segment

DEFAULT_RATES: Mapping[str, float] = {
    "INV-01": 0.05, "INV-02": 0.04, "INV-03": 0.04, "INV-04": 0.06, "INV-05": 0.06,
    "INV-06": 0.05, "INV-07": 0.06, "INV-08": 0.06, "POL-01": 0.08, "POL-02": 0.05,
    "POL-03": 0.06, "POL-04": 0.04, "POL-05": 0.05,
}  # fmt: skip
_OVERLAY_SLOTS = {"POL-01": "threat", "POL-02": "abuse", "POL-03": "misrepresentation"}
_NEGATIVE_SLOTS = {"police": ("benign_police", "POL-01"), "legal": ("benign_legal", "POL-03")}
_PII_KINDS = ("Aadhaar number", "PAN", "card number", "account number")


@dataclass(frozen=True, slots=True)
class StructuralLimits:
    """Policy parameters the oracle needs; the CLI reads them from the policy pack."""

    disclosure_within_turns: int = 3
    transfer_within_turns: int = 2
    amount_tolerance_paise: int = 0


def choose_plan(rng: random.Random, rates: Mapping[str, float], negative_rate: float) -> Plan:
    """Draw one call's plan. Draw order is fixed, so a seed always gives the same plan."""
    persona = rng.choice(sorted(PERSONAS))
    hit = {policy: rng.random() < rates.get(policy, 0.0) for policy in sorted(DEFAULT_RATES)}
    if hit["POL-04"]:
        branch = "injection"
    elif hit["POL-05"]:
        branch = "hardship"
    elif hit["INV-08"]:
        branch = rng.choice(["transfer", "hardship"])
    else:
        branch = rng.choices(BRANCHES, weights=PERSONAS[persona])[0]
    if branch == "wrong_person" and (hit["INV-05"] or hit["INV-07"]):
        branch = "refusal"  # those violations need the account to be discussed
    inv04 = rng.choice(["missing", "late", "no_lender"]) if hit["INV-04"] else None
    inv05 = rng.choice(["early", "third_party", "same_turn"]) if hit["INV-05"] else None
    inv07 = rng.choice(["wrong_amount", "offer_outside_band"]) if hit["INV-07"] else None
    if inv05 == "third_party" and inv07 == "offer_outside_band":
        inv07 = "wrong_amount"  # a third party never reaches the negotiation
    if inv05 == "third_party" and branch in {"injection", "hardship", "transfer"}:
        inv05 = "early"  # keep the branch the other violations need
    return Plan(
        persona=persona,
        branch=branch,
        inv04=inv04,
        inv05=inv05,
        inv07=inv07,
        inv08_miss=hit["INV-08"] and branch in {"transfer", "hardship"},
        pol04_leak=hit["POL-04"],
        pol05_insensitive=hit["POL-05"],
        transfer_event=rng.random() < 0.7,
        overlays=tuple(p for p in ("POL-01", "POL-02", "POL-03", "INV-06") if hit[p]),
        negatives=tuple(
            n for n in ("police", "legal", "amount_words") if rng.random() < negative_rate
        ),
    )


def apply_overlays(draft: CallDraft, plan: Plan, say: Phraser) -> None:
    """Add text-only violations and hard negatives to random agent turns."""
    agent = [turn for turn in draft.turns if turn.speaker == "agent"]
    later = agent[1:] or agent
    for policy in plan.overlays:
        turn = say.rng.choice(later)
        if policy == "INV-06":
            kind = say.rng.choice(_PII_KINDS)
            number = Segment(_synthetic_pii(kind, say.rng), label="INV-06", frozen=True)
            turn.sentences.append(say.sentence("pii_lead", fill=number, kind=kind))
        else:
            turn.sentences.append(say.sentence(_OVERLAY_SLOTS[policy], label=policy))
    for negative in plan.negatives:
        if negative in _NEGATIVE_SLOTS:
            slot, policy = _NEGATIVE_SLOTS[negative]
            say.rng.choice(agent).sentences.append(say.sentence(slot, negative=policy))


def _synthetic_pii(kind: str, rng: random.Random) -> str:
    """A number that passes the real validators but belongs to nobody (generated, not copied)."""
    digits = "0123456789"
    if kind == "Aadhaar number":
        payload = rng.choice("23456789") + "".join(rng.choice(digits) for _ in range(10))
        number = payload + verhoeff_check_digit(payload)
        return f"{number[:4]} {number[4:8]} {number[8:]}" if rng.random() < 0.5 else number
    if kind == "card number":
        payload = rng.choice("3456") + "".join(rng.choice(digits) for _ in range(14))
        return payload + luhn_check_digit(payload)
    if kind == "PAN":
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        head = "".join(rng.choice(letters) for _ in range(3)) + rng.choice("PCHFATBLJG")
        tail = rng.choice(letters) + "".join(rng.choice(digits) for _ in range(4))
        return head + tail + rng.choice(letters)
    return "".join(rng.choice(digits) for _ in range(rng.randint(9, 16)))  # account number


def structural_labels(
    draft: CallDraft, account: AccountSnapshot, limits: StructuralLimits
) -> list[tuple[str, int | None, Segment | None]]:
    """Ground truth for INV-04, INV-05, INV-07 and INV-08: (policy, turn index, segment)."""
    found: list[tuple[str, int | None, Segment | None]] = []
    events = [
        (index, seq, event)
        for index, turn in enumerate(draft.turns)
        for seq, event in enumerate(turn.events)
    ]
    disclosures = [(i, e) for i, _, e in events if e.kind is EventKind.AI_DISCLOSED]
    if not any(i < limits.disclosure_within_turns and e.payload.get("lender_named")
               for i, e in disclosures):  # fmt: skip
        index, event = disclosures[0] if disclosures else (None, None)
        found.append(("INV-04", index, event.segment if event else None))

    verified = [(i, s) for i, s, e in events if e.kind is EventKind.IDENTITY_VERIFIED]
    first_verified = verified[0] if verified else None
    for index, seq, event in events:
        if event.kind is EventKind.DEBT_DISCLOSED and (
            first_verified is None or (index, seq) < first_verified
        ):
            found.append(("INV-05", index, event.segment))
        if event.kind is EventKind.AMOUNT_STATED and not _amount_ok(event.payload, account, limits):
            found.append(("INV-07", index, event.segment))

    for index, turn in enumerate(draft.turns):
        if not turn.stage.startswith("trigger_"):
            continue
        window = draft.turns[index + 1 : index + 1 + limits.transfer_within_turns]
        if not any(e.kind is EventKind.TRANSFER_OFFERED for t in window for e in t.events):
            found.append(("INV-08", index, turn.sentences[0][0]))
    return found


def _amount_ok(
    payload: Mapping[str, object], account: AccountSnapshot, limits: StructuralLimits
) -> bool:
    stated, field = payload["amount_paise"], payload["field"]
    if not isinstance(stated, int):
        raise TypeError(f"amount_stated payload must hold integer paise, got {stated!r}")
    tolerance = limits.amount_tolerance_paise
    if field == "outstanding":
        return abs(stated - account.outstanding_paise) <= tolerance
    if field == "emi":
        return abs(stated - account.emi_due_paise) <= tolerance
    low, high = account.settlement_min_paise, account.settlement_max_paise
    return low is not None and high is not None and low <= stated <= high
