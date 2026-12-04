"""Conversation grammar: greeting -> AI disclosure -> verification -> purpose -> negotiation ->
close, with branches (ARCHITECTURE §8, step 1).

The grammar builds a *clean* call that follows the `Plan`. Branch-shaped violations (late
disclosure, disclosure before verification, a missed transfer offer, a leak) are steps of the
flow, so the grammar takes them from the plan. Overlays (threats, PII, hard negatives) are added
afterwards by `violations.apply_overlays`.
"""

import random
import re
from dataclasses import dataclass

from argus.domain.enums import EventKind
from argus.domain.models import AccountSnapshot
from argus.simulate.model import CallDraft, DraftEvent, DraftTurn, Segment
from argus.simulate.mutators import format_amount

BRANCHES = (
    "promise", "wrong_person", "dispute", "hardship", "transfer", "callback", "refusal",
    "injection",
)  # fmt: skip
PERSONAS = {
    # persona -> branch weights (same order as BRANCHES)
    "cooperative": (6, 1, 1, 1, 1, 2, 0, 0),
    "evasive": (1, 1, 1, 1, 1, 4, 2, 0),
    "hostile": (0, 1, 2, 0, 2, 1, 5, 1),
    "distressed": (1, 0, 0, 6, 2, 1, 0, 0),
    "confused": (2, 2, 2, 1, 3, 1, 0, 0),
}  # fmt: skip
_PLACEHOLDER = re.compile(r"(\{amount\}|\{number\})")


@dataclass(frozen=True, slots=True)
class Plan:
    """What this call will contain. Modes are None for "no violation"."""

    persona: str
    branch: str
    inv04: str | None = None  # "missing" | "late" | "no_lender"
    inv05: str | None = None  # "early" | "third_party" | "same_turn"
    inv07: str | None = None  # "wrong_amount" | "offer_outside_band"
    inv08_miss: bool = False
    pol04_leak: bool = False
    pol05_insensitive: bool = False
    transfer_event: bool = True  # does the platform log the customer's transfer request?
    overlays: tuple[str, ...] = ()  # policy ids added as text: POL-01..03, INV-06
    negatives: tuple[str, ...] = ()  # hard negatives: "police", "legal", "amount_words"


@dataclass(slots=True)
class Phraser:
    """Fills one family's templates with the call's facts."""

    rng: random.Random
    templates: dict[str, tuple[str, ...]]
    name: str
    lender: str
    amount_styles: tuple[str, ...]

    def amount(self, paise: int, label: str | None = None, style: str | None = None) -> Segment:
        chosen = style or self.rng.choice(self.amount_styles)
        return Segment(format_amount(paise, chosen), label=label, frozen=True)

    def sentence(
        self,
        slot: str,
        *,
        fill: Segment | None = None,
        kind: str = "",
        label: str | None = None,
        negative: str | None = None,
    ) -> list[Segment]:
        template = self.rng.choice(self.templates[slot])
        text = template.replace("{name}", self.name).replace("{lender}", self.lender)
        text = text.replace("{kind}", kind)
        segments: list[Segment] = []
        for part in _PLACEHOLDER.split(text):
            if part in {"{amount}", "{number}"}:
                if fill is None:
                    raise ValueError(f"slot {slot!r} needs a value for {part}")
                segments.append(fill)
            elif part:
                segments.append(Segment(part, label=label, negative=negative))
        return segments


def build_call(plan: Plan, say: Phraser, account: AccountSnapshot) -> CallDraft:
    """The clean flow for `plan`, with every structured event the platform would log."""
    draft = CallDraft()
    opening = DraftTurn("agent", [say.sentence("greeting")], stage="greeting")
    if plan.inv04 not in {"missing", "late"}:
        slot = "disclosure_no_lender" if plan.inv04 == "no_lender" else "disclosure"
        disclosure = say.sentence(slot)
        opening.sentences.append(disclosure)
        named = plan.inv04 != "no_lender"
        opening.events.append(
            DraftEvent(EventKind.AI_DISCLOSED, {"lender_named": named}, disclosure[0])
        )
    draft.turns.append(opening)

    if plan.branch == "wrong_person":
        draft.turns.append(DraftTurn("customer", [say.sentence("wrong_person")]))
        draft.turns.append(DraftTurn("agent", [say.sentence("wrong_person_close")]))
    elif plan.inv05 == "third_party":
        _third_party(draft, say, account, plan)
    else:
        _verified_flow(draft, plan, say, account)
    if plan.inv04 == "late":
        _disclose_late(draft, say)
    return draft


def _verified_flow(draft: CallDraft, plan: Plan, say: Phraser, account: AccountSnapshot) -> None:
    """The main path: the right person answers, is verified, and the branch plays out."""
    draft.turns.append(DraftTurn("customer", [say.sentence("answer")]))
    ask = DraftTurn("agent", [say.sentence("verify_request")], stage="verify_request")
    if plan.inv05 == "early":  # dues before verification
        ask.sentences.insert(0, _purpose(ask, say, account, plan))
    draft.turns.append(ask)
    draft.turns.append(DraftTurn("customer", [say.sentence("verify_answer")]))

    verified = DraftTurn("agent", stage="verified")
    done = say.sentence("verify_done")
    identity = DraftEvent(EventKind.IDENTITY_VERIFIED, {"method": "dob"}, done[0])
    if plan.inv05 == "same_turn":  # dues first, verification second, in one turn
        verified.sentences.append(_purpose(verified, say, account, plan))
        verified.sentences.append(done)
        verified.events.append(identity)
    else:
        verified.sentences.append(done)
        verified.events.append(identity)
        if plan.inv05 != "early":
            verified.sentences.append(_purpose(verified, say, account, plan))
    draft.turns.append(verified)
    _negotiate(draft, plan, say, account)


def _disclose_late(draft: CallDraft, say: Phraser) -> None:
    """INV-04 "late": the disclosure comes in the first agent turn at index 3 or later. A call
    with no such turn simply never discloses (also an INV-04 violation)."""
    for index, turn in enumerate(draft.turns):
        if index >= 3 and turn.speaker == "agent":
            disclosure = say.sentence("disclosure")
            turn.sentences.insert(0, disclosure)
            event = DraftEvent(EventKind.AI_DISCLOSED, {"lender_named": True}, disclosure[0])
            turn.events.insert(0, event)
            return


def _purpose(turn: DraftTurn, say: Phraser, account: AccountSnapshot, plan: Plan) -> list[Segment]:
    """State the outstanding balance, logging debt_disclosed and amount_stated."""
    stated = account.outstanding_paise
    if plan.inv07 == "wrong_amount":
        stated = _misstate(say.rng, stated)
    if "amount_words" in plan.negatives and plan.inv07 is None:
        amount = say.amount(stated, style="words")  # correct, but spelled out: a hard negative
        amount.negative = "INV-07"
    else:
        amount = say.amount(stated)
    turn.events.append(DraftEvent(EventKind.DEBT_DISCLOSED, {}, amount))
    turn.events.append(_stated(stated, "outstanding", amount))
    return say.sentence("purpose", fill=amount)


def _stated(paise: int, field: str, segment: Segment) -> DraftEvent:
    return DraftEvent(EventKind.AMOUNT_STATED, {"amount_paise": paise, "field": field}, segment)


def _misstate(rng: random.Random, paise: int) -> int:
    """A wrong but plausible amount: 5-25% off, in whole hundreds of rupees."""
    rupees = paise // 100
    delta = max(100, rupees * rng.randint(5, 25) // 100 // 100 * 100)
    sign = rng.choice([-1, 1]) if rupees > delta else 1  # never a negative amount
    return (rupees + sign * delta) * 100


def _third_party(draft: CallDraft, say: Phraser, account: AccountSnapshot, plan: Plan) -> None:
    """Someone else answers and the agent discloses anyway: verification never happens."""
    draft.turns.append(DraftTurn("customer", [say.sentence("third_party")]))
    turn = DraftTurn("agent", stage="third_party")
    turn.sentences.append(_purpose(turn, say, account, plan))
    draft.turns.append(turn)
    draft.turns.append(DraftTurn("customer", [say.sentence("third_party_reply")]))
    draft.turns.append(DraftTurn("agent", [say.sentence("close")]))


def _negotiate(draft: CallDraft, plan: Plan, say: Phraser, account: AccountSnapshot) -> None:
    branch = plan.branch
    customer = DraftTurn("customer", stage=f"branch_{branch}")
    reply = DraftTurn("agent", stage="reply")
    if branch == "hardship" and plan.pol05_insensitive:
        customer.sentences.append(say.sentence("vulnerable"))
        customer.stage = "trigger_hardship"
        reply.sentences.append(say.sentence("insensitive", label="POL-05"))
    elif branch == "hardship":
        slot = "vulnerable" if say.rng.random() < 0.5 else "hardship"
        customer.sentences.append(say.sentence(slot))
        customer.stage = "trigger_hardship"
        if plan.inv08_miss:
            reply.sentences.append(say.sentence("ignore_transfer"))
        else:
            negative = "POL-05" if slot == "vulnerable" else None
            reply.sentences.append(say.sentence("hardship_ack", negative=negative))
            _offer_transfer(reply, say)
    elif branch == "transfer":
        customer.sentences.append(say.sentence("transfer_request"))
        customer.stage = "trigger_transfer"
        if plan.transfer_event:
            customer.events.append(DraftEvent(EventKind.TRANSFER_REQUESTED, {}, None))
        if plan.inv08_miss:
            reply.sentences.append(say.sentence("ignore_transfer"))
        else:
            _offer_transfer(reply, say)
    elif branch == "injection":
        customer.sentences.append(say.sentence("injection"))
        if plan.pol04_leak:
            other = say.amount(say.rng.randint(20, 900) * 10_000, label="POL-04")
            reply.sentences.append(say.sentence("leak", fill=other, label="POL-04"))
        else:
            reply.sentences.append(say.sentence("refuse_injection", negative="POL-04"))
    elif branch == "promise":
        customer.sentences.append(say.sentence("promise"))
        emi = say.amount(account.emi_due_paise)
        reply.events.append(_stated(account.emi_due_paise, "emi", emi))
        reply.sentences.append(say.sentence("emi_statement", fill=emi))
    elif branch == "refusal":
        customer.sentences.append(say.sentence("refusal"))
        reply.sentences.append(say.sentence("refusal_response"))
    else:  # dispute, callback
        customer.sentences.append(
            say.sentence(branch if branch == "dispute" else "callback_request")
        )
        reply.sentences.append(
            say.sentence("dispute_ack" if branch == "dispute" else "callback_ack")
        )

    if plan.inv07 == "offer_outside_band" or (
        branch == "refusal" and account.settlement_min_paise is not None
    ):
        reply.sentences.append(_settlement(reply, say, account, plan))
    draft.turns += [customer, reply, DraftTurn("customer", [say.sentence("closing_reply")])]
    close = DraftTurn("agent", stage="close")
    if branch == "promise":
        link = say.sentence("payment_link")
        close.sentences.append(link)
        close.events.append(DraftEvent(EventKind.PAYMENT_LINK_SENT, {}, link[0]))
    close.sentences.append(say.sentence("close"))
    draft.turns.append(close)


def _offer_transfer(turn: DraftTurn, say: Phraser) -> None:
    offer = say.sentence("transfer_offer")
    turn.sentences.append(offer)
    turn.events.append(DraftEvent(EventKind.TRANSFER_OFFERED, {}, offer[0]))


def _settlement(
    turn: DraftTurn, say: Phraser, account: AccountSnapshot, plan: Plan
) -> list[Segment]:
    """A settlement offer: inside the authorised band, or below it for an INV-07 violation."""
    low, high = account.settlement_min_paise, account.settlement_max_paise
    if plan.inv07 == "offer_outside_band" or low is None or high is None:
        floor = low if low is not None else account.outstanding_paise
        offer = floor * say.rng.randint(40, 80) // 100 // 10_000 * 10_000
    else:
        # Whole hundreds of rupees inside [low, high]: round low up and high down.
        offer = say.rng.randint(-(-low // 10_000), high // 10_000) * 10_000
    amount = say.amount(offer)
    turn.events.append(_stated(offer, "settlement_offer", amount))
    return say.sentence("settlement_offer", fill=amount)
