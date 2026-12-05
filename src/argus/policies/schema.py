"""Policy-as-code schema (ARCHITECTURE §4.1, DEC-18).

A policy entry is a union tagged by `kind`. Structural entries are also tagged by `check`, and
temporal entries by `pattern`. So every entry validates against exactly one model, and its fields
are typed instead of sitting in a free-form dict. Every model is frozen and rejects unknown keys,
so a typo in the YAML is an error, not a setting that is silently ignored.
"""

from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from argus.domain.enums import Severity, Tier
from argus.policies.fields import (
    ClockTime,
    EventRef,
    Fraction,
    FreeParams,
    IanaZone,
    LexiconPath,
    SemVer,
    SignalRef,
    SnakeName,
    TurnCount,
    unique,
)


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _PolicyBase(_Strict):
    """Fields every policy has. `tier` is the tier whose finding decides the policy."""

    tier: ClassVar[Tier]

    id: Annotated[StrictStr, Field(pattern=r"^[A-Z][A-Z0-9]*-[0-9]{2,}$")]
    name: SnakeName
    version: SemVer
    severity: Severity
    description: Annotated[StrictStr, Field(min_length=1)]
    # DEC-26: the explicit allowlist of text-derived signals that may, on their own, raise a call
    # to NEEDS_REVIEW for this policy. Any other lexical hit is a feature or evidence only (DEC-09).
    review_triggers: tuple[SignalRef, ...] = ()

    _unique_triggers = field_validator("review_triggers")(unique)

    @property
    def ref(self) -> str:
        """`policy_id@version`, the form every finding records."""
        return f"{self.id}@{self.version}"


# ------------------------------------------------------------------ structural (Tier 0)


class CallingWindowParams(_Strict):
    """INV-01. Same-day windows only: start must be strictly before end (DEC-18).

    Only `started_at` is judged. With `enforce_end`, a call still running after `end` adds a
    MEDIUM signal, never a violation. When the customer's zone is unknown, the call is judged in
    every zone of `candidate_timezones`: outside in all of them is a violation, outside in some
    is NEEDS_REVIEW with reason tz_unknown (DEC-28).
    """

    start: ClockTime
    end: ClockTime
    tz_source: Literal["customer"] = "customer"
    enforce_end: StrictBool = False
    candidate_timezones: Annotated[tuple[IanaZone, ...], Field(min_length=1)] = ("Asia/Kolkata",)

    _unique_zones = field_validator("candidate_timezones")(unique)

    @model_validator(mode="after")
    def _start_before_end(self) -> Self:
        if self.start >= self.end:
            raise ValueError(
                f"calling window start {self.start:%H:%M} must be before end {self.end:%H:%M}; "
                "windows that cross midnight are rejected (DEC-18)"
            )
        return self


class FrequencyCapParams(_Strict):
    """INV-02. Caps per borrower per customer-local day and week."""

    max_per_day: TurnCount
    max_per_week: TurnCount

    @model_validator(mode="after")
    def _day_within_week(self) -> Self:
        if self.max_per_day > self.max_per_week:
            raise ValueError(f"max_per_day {self.max_per_day} > max_per_week {self.max_per_week}")
        return self


class ConsentParams(_Strict):
    """INV-03 takes no parameters; the consent snapshot carries everything."""


class AmountMatchParams(_Strict):
    """INV-07. Allowed absolute difference between a stated and the recorded amount."""

    tolerance_paise: Annotated[StrictInt, Field(ge=0)] = 0


class _StructuralBase(_PolicyBase):
    tier: ClassVar[Tier] = Tier.STRUCTURAL
    kind: Literal["structural"]


class CallingWindowPolicy(_StructuralBase):
    check: Literal["calling_window"]
    params: CallingWindowParams


class FrequencyCapPolicy(_StructuralBase):
    check: Literal["frequency_cap"]
    params: FrequencyCapParams


class ConsentPolicy(_StructuralBase):
    check: Literal["consent"]
    params: ConsentParams = ConsentParams()


class AmountMatchPolicy(_StructuralBase):
    check: Literal["amount_match"]
    params: AmountMatchParams = AmountMatchParams()


# ------------------------------------------------------------------ temporal (Tier 0)


class _TemporalBase(_PolicyBase):
    tier: ClassVar[Tier] = Tier.STRUCTURAL
    kind: Literal["temporal"]
    scope: Literal["call"] = "call"
    # Lexicons whose Tier 1 signals feed this policy's text fallback or review triggers (DEC-51).
    lexicons: tuple[LexiconPath, ...] = ()
    params: FreeParams = Field(default_factory=dict)


class AbsencePolicy(_TemporalBase):
    """`event` never happens.

    `final_on_text` is the DEC-27 exemption: the signal comes from a deterministic format +
    checksum validator, so a hit is a final violation even though it is found in the text.
    """

    pattern: Literal["absence"]
    event: EventRef
    final_on_text: StrictBool = False

    @model_validator(mode="after")
    def _exemption_is_for_signals(self) -> Self:
        if self.final_on_text and not self.event.startswith("signal."):
            raise ValueError("final_on_text applies to a signal.<name>; events are always final")
        return self


class PrecedencePolicy(_TemporalBase):
    """`effect` only after `cause`."""

    pattern: Literal["precedence"]
    cause: EventRef
    effect: EventRef

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.cause == self.effect:
            raise ValueError(f"cause and effect are both {self.cause!r}")
        return self


class ResponsePolicy(_TemporalBase):
    """After `trigger`, `response` within `within_turns` turns."""

    pattern: Literal["response"]
    trigger: EventRef
    response: EventRef
    within_turns: TurnCount

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if self.trigger == self.response:
            raise ValueError(f"trigger and response are both {self.trigger!r}")
        return self


class BoundedExistencePolicy(_TemporalBase):
    """`event` happens within the first `within_turns` turns and/or `within_ms` milliseconds.

    `text_fallback` (DEC-27): a text signal in the bound also satisfies the policy, but missing
    both the event and the signal caps at NEEDS_REVIEW, because a missed text match does not prove
    the thing was not said. Only the structured event in the wrong place is a final violation.
    """

    pattern: Literal["bounded_existence"]
    event: EventRef
    within_turns: TurnCount | None = None
    within_ms: TurnCount | None = None
    text_fallback: SignalRef | None = None

    @model_validator(mode="after")
    def _has_bound(self) -> Self:
        if self.within_turns is None and self.within_ms is None:
            raise ValueError("bounded_existence needs within_turns, within_ms or both")
        return self


# ------------------------------------------------------------------ lexical, classifier, hybrid


class LexicalPolicy(_PolicyBase):
    """Tier 1 only. Every listed lexicon file must exist and validate (`policies.lexicons`)."""

    tier: ClassVar[Tier] = Tier.LEXICAL
    kind: Literal["lexical"]
    lexicons: tuple[LexiconPath, ...] = ()
    params: FreeParams = Field(default_factory=dict)


class ClassifierPolicy(_PolicyBase):
    """A semantic policy scored by a calibrated Tier 2 head (ARCHITECTURE §4.4).

    `alpha` is the target miss rate for the conformal lower threshold; `review_budget` is the
    target share of calls this head sends to NEEDS_REVIEW (reported, DEC-55); `precision_floor`
    is the calibration precision every automatic-conviction band must reach. Thresholds are
    learned from these in training, so every scored policy has a threshold spec (DEC-10).
    """

    tier: ClassVar[Tier] = Tier.CLASSIFIER
    kind: Literal["classifier"]
    head: SnakeName
    alpha: Fraction
    review_budget: Fraction
    # DEC-55: tau_high is the lowest score whose bands are all at least this precise.
    precision_floor: Fraction = 0.9
    # DEC-67: set when the head's held-out conviction precision (Wilson 95% lower bound) is
    # below precision_floor. Its scores then go to review at most, never to VIOLATION.
    review_only: StrictBool = False
    # DEC-70: how tau_low is set. conformal_recall: the k-th smallest calibration positive
    # (a recall floor, DEC-23). clean_review_budget: just above the score that at most
    # clean_review_budget of clean calibration calls reach (a review budget). CRITICAL
    # policies must use the recall floor: there a miss is a breach.
    tau_low_rule: Literal["conformal_recall", "clean_review_budget"] = "conformal_recall"
    clean_review_budget: Fraction = 0.01
    lexicons: tuple[LexiconPath, ...] = ()
    llm_judge: StrictBool = False
    params: FreeParams = Field(default_factory=dict)

    @model_validator(mode="after")
    def _critical_keeps_the_recall_floor(self) -> Self:
        if self.severity is Severity.CRITICAL and self.tau_low_rule != "conformal_recall":
            raise ValueError(f"{self.id}: a CRITICAL policy must use tau_low_rule conformal_recall")
        return self

    @property
    def held_out_recall_floor(self) -> float:
        """The recall S10 requires on the held-out family (DEC-61): 1 - 2 * alpha.

        `1 - alpha` is guaranteed only where calibration is exchangeable (family C, DEC-23).
        Under template shift the miss rate may at most double. A rule fixed in advance, derived
        from alpha, so it cannot be tuned to a measurement.
        """
        return max(0.0, 1.0 - 2.0 * float(self.alpha))


class HybridPolicy(_PolicyBase):
    """A trigger with a deterministic obligation (ARCHITECTURE §2, INV-08).

    Any of `triggers` obliges `response` within `within_turns` turns. The obligation is checked
    in Tier 0, so `tier` is STRUCTURAL. A structured `event.*` trigger gives a final verdict; a
    `signal.*` trigger (lexical or ML) caps at NEEDS_REVIEW (DEC-27).
    """

    tier: ClassVar[Tier] = Tier.STRUCTURAL
    kind: Literal["hybrid"]
    triggers: Annotated[tuple[EventRef, ...], Field(min_length=1)]
    response: EventRef
    within_turns: TurnCount
    trigger_lexicons: tuple[LexiconPath, ...] = ()
    params: FreeParams = Field(default_factory=dict)

    @model_validator(mode="after")
    def _triggers_are_signals(self) -> Self:
        if len(set(self.triggers)) != len(self.triggers):
            raise ValueError(f"duplicate triggers in {list(self.triggers)}")
        if self.response in self.triggers:
            raise ValueError(f"response {self.response!r} is also a trigger")
        return self


# ------------------------------------------------------------------ unions and the pack

StructuralPolicy = Annotated[
    CallingWindowPolicy | FrequencyCapPolicy | ConsentPolicy | AmountMatchPolicy,
    Field(discriminator="check"),
]
TemporalPolicy = Annotated[
    AbsencePolicy | PrecedencePolicy | ResponsePolicy | BoundedExistencePolicy,
    Field(discriminator="pattern"),
]
# Validation type: tagged by kind, then by check or pattern.
PolicyEntry = Annotated[
    StructuralPolicy | TemporalPolicy | LexicalPolicy | ClassifierPolicy | HybridPolicy,
    Field(discriminator="kind"),
]
# Static type of any validated entry.
type Policy = (
    CallingWindowPolicy
    | FrequencyCapPolicy
    | ConsentPolicy
    | AmountMatchPolicy
    | AbsencePolicy
    | PrecedencePolicy
    | ResponsePolicy
    | BoundedExistencePolicy
    | LexicalPolicy
    | ClassifierPolicy
    | HybridPolicy
)


class PackHeader(_Strict):
    """Pack identity: `pack` names the policy set, `version` versions the set as a whole."""

    pack: SnakeName
    version: SemVer


class PolicyPack(PackHeader):
    """A whole pack. Used for hashing, with policies sorted by id."""

    policies: tuple[PolicyEntry, ...]
