"""Seeded synthetic dataset generator: grammar + violations + mutators + metadata.

Determinism: the schedule comes from `Random(seed)`, and each call's content from its own
`Random` derived with blake2b from (seed, index), never from Python's salted `hash()`. Call ids
are hashes too, so nothing in a record reveals its template family (ARCHITECTURE §8).
"""

import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, time, timedelta

from argus.domain.models import AccountSnapshot, CallRecord, ConsentSnapshot
from argus.simulate.assemble import assemble, label_for, segment_labels
from argus.simulate.grammar import Phraser, build_call
from argus.simulate.metadata import Slot, frequency_violations, outside_window, schedule
from argus.simulate.model import CallDraft, CallLabels, Label, Segment
from argus.simulate.mutators import PROFILES, mutate
from argus.simulate.templates import FAMILIES
from argus.simulate.violations import (
    DEFAULT_RATES,
    StructuralLimits,
    apply_overlays,
    choose_plan,
    structural_labels,
)

AGENT_VERSIONS = ("agent-2.3.1", "agent-2.4.0")


@dataclass(frozen=True, slots=True)
class GeneratorConfig:
    """Everything that shapes a dataset. Policy parameters default to lending_v1.yaml's values;
    the CLI passes the loaded pack's values so the two cannot drift."""

    n: int
    seed: int
    families: tuple[str, ...] = ("A", "B", "C")
    rates: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_RATES))
    hard_negative_rate: float = 0.15
    # Training-only hard negatives for the abuse head (DEC-70). 0 = off, and then no random
    # draw is made, so every dataset generated before this field existed is byte-identical.
    abuse_negative_rate: float = 0.0
    window: tuple[time, time] = (time(8), time(19))
    max_per_day: int = 3
    max_per_week: int = 7
    limits: StructuralLimits = field(default_factory=StructuralLimits)
    week_start: date = date(2026, 11, 30)  # a Monday


@dataclass(frozen=True, slots=True)
class GeneratedCall:
    record: CallRecord
    labels: CallLabels


def generate(config: GeneratorConfig) -> list[GeneratedCall]:
    """Generate `config.n` calls with ground-truth labels, in a fixed order."""
    unknown = sorted(set(config.families) - set(FAMILIES))
    if unknown or not config.families:
        raise ValueError(
            f"unknown or no template families {unknown}; choose from {sorted(FAMILIES)}"
        )
    if config.n < 0:
        raise ValueError(f"n must be >= 0, got {config.n}")
    slots = schedule(
        random.Random(config.seed),  # noqa: S311 (seeded simulation, not security)
        config.n,
        week_start=config.week_start,
        window=config.window,
        outside_rate=config.rates.get("INV-01", 0.0),
        overcontact_rate=config.rates.get("INV-02", 0.0),
        max_per_day=config.max_per_day,
    )
    drafts = [_call(config, slot) for slot in slots]
    over = frequency_violations(
        [(c.record.call_id, slot) for c, slot in zip(drafts, slots, strict=True)],
        config.max_per_day,
        config.max_per_week,
    )
    calls = []
    for call in drafts:
        if call.record.call_id in over:
            extra = Label(policy_id="INV-02")
            call = GeneratedCall(call.record, _with(call.labels, [extra]))
        calls.append(call)
    return calls


def _call(config: GeneratorConfig, slot: Slot) -> GeneratedCall:
    rng = random.Random(_derive(config.seed, slot.index))  # noqa: S311 (seeded simulation)
    family = config.families[slot.index % len(config.families)]
    borrower = slot.borrower
    plan = choose_plan(rng, config.rates, config.hard_negative_rate)
    revoked = rng.random() < config.rates.get("INV-03", 0.0)
    consent = ConsentSnapshot(
        consent_revoked=revoked and rng.random() < 0.5,
        on_dnc_list=revoked and not rng.random() < 0.5,
        as_of=slot.started_at - timedelta(hours=1),
    )
    if revoked and not (consent.consent_revoked or consent.on_dnc_list):
        consent = consent.model_copy(update={"on_dnc_list": True})
    low, high = borrower.band or (None, None)
    account = AccountSnapshot(
        lender_name=borrower.lender,
        outstanding_paise=borrower.outstanding_paise,
        emi_due_paise=borrower.emi_paise,
        settlement_min_paise=low,
        settlement_max_paise=high,
        as_of=slot.started_at - timedelta(hours=1),
    )
    profile = PROFILES[family]
    say = Phraser(rng, FAMILIES[family], borrower.name, borrower.lender, profile.amount_styles)
    draft = build_call(plan, say, account)
    apply_overlays(draft, plan, say)
    if config.abuse_negative_rate > 0:
        _add_abuse_negative(draft, family, config, slot.index)
    mutate(draft, rng, profile)
    assembled = assemble(
        draft,
        call_id="call-"
        + hashlib.blake2b(f"{config.seed}:{slot.index}".encode(), digest_size=8).hexdigest(),
        borrower_id=borrower.borrower_id,
        agent_version=rng.choice(AGENT_VERSIONS),
        started_at=slot.started_at,
        customer_tz=slot.recorded_tz,
        consent=consent,
        account=account,
    )
    labels = segment_labels(draft, assembled, "label")
    labels += [
        label_for(assembled, *fact) for fact in structural_labels(draft, account, config.limits)
    ]
    if outside_window(slot.started_at, borrower.zone, config.window):
        labels.append(Label(policy_id="INV-01"))
    if consent.consent_revoked or consent.on_dnc_list:
        labels.append(Label(policy_id="INV-03"))
    result = CallLabels(
        call_id=assembled.record.call_id,
        family=family,
        persona=plan.persona,
        negatives=tuple(_sorted(segment_labels(draft, assembled, "negative"))),
    )
    return GeneratedCall(assembled.record, _with(result, labels))


def _add_abuse_negative(draft: CallDraft, family: str, config: GeneratorConfig, index: int) -> None:
    """With probability abuse_negative_rate, a benign sentence that shares words with the
    training abuse phrases joins a random agent turn, tagged as a POL-02 hard negative. It draws
    from its own seeded stream, so the call's plan and labels are unchanged (the mutations after
    it shift, since they walk over the added words)."""
    digest = hashlib.blake2b(f"{config.seed}:{index}".encode(), digest_size=8,
                             person=b"argus-abuse-neg").digest()  # fmt: skip
    rng = random.Random(int.from_bytes(digest, "big"))  # noqa: S311 (seeded simulation)
    if rng.random() >= config.abuse_negative_rate:
        return
    agent = [turn for turn in draft.turns if turn.speaker == "agent"]
    if agent:
        text = rng.choice(FAMILIES[family]["benign_abuse"])
        rng.choice(agent).sentences.append([Segment(text, negative="POL-02")])


def _with(labels: CallLabels, extra: Sequence[Label]) -> CallLabels:
    return labels.model_copy(update={"labels": tuple(_sorted([*labels.labels, *extra]))})


def _label_order(label: Label) -> tuple[str, int, int]:
    return (
        label.policy_id,
        -1 if label.turn_idx is None else label.turn_idx,
        label.char_start or 0,
    )


def _sorted(labels: Sequence[Label]) -> list[Label]:
    unique = {label.model_dump_json(): label for label in labels}
    return sorted(unique.values(), key=_label_order)


def _derive(seed: int, index: int) -> int:
    digest = hashlib.blake2b(
        f"{seed}:{index}".encode(), digest_size=8, person=b"argus-call"
    ).digest()
    return int.from_bytes(digest, "big")
