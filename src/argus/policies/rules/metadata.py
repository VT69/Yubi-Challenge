"""Metadata invariants: INV-01 calling window, INV-02 contact cap, INV-03 consent / DNC.

They judge structured metadata, so a violation is final, but there is no transcript text to
quote: the finding's message carries the facts (local times, counts, snapshot flags) and the
evidence span is None, as the Finding model allows (DEC-48).
"""

from argus.domain.enums import FindingKind
from argus.domain.models import Finding
from argus.normalize.enrich import NormalizedCall
from argus.normalize.timezone import WindowPlacement, place_in_window, resolve_zones, to_local
from argus.policies.rules.base import DetectionContext, Rule
from argus.policies.schema import CallingWindowPolicy, ConsentPolicy, FrequencyCapPolicy


class CallingWindowRule(Rule):
    """INV-01 (DEC-28, DEC-38): the call must *start* inside [start, end) in the customer's zone.

    Unknown or invalid zone: judged in every candidate zone. Outside in all -> violation; in
    some -> review (`tz_unknown`). Running past `end` is a signal only, and only if
    `enforce_end` is set.
    """

    detector_version = "tier0-window/1.0.0"

    def __init__(self, policy: CallingWindowPolicy) -> None:
        super().__init__(policy)
        self.params = policy.params

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
        record = call.record
        zones = resolve_zones(record.customer_tz, self.params.candidate_timezones)
        start, end = self.params.start, self.params.end
        placement = place_in_window(record.started_at, zones, start, end)
        local = ", ".join(
            f"{key} {to_local(record.started_at, key):%a %H:%M:%S}" for key in zones.keys
        )
        window = f"[{start:%H:%M}, {end:%H:%M})"
        findings = []
        if placement is WindowPlacement.OUTSIDE_ALL:
            findings.append(
                self.finding(FindingKind.VIOLATION, message=f"started outside {window}: {local}")
            )
        elif placement is WindowPlacement.OUTSIDE_SOME:
            message = f"tz_unknown ({zones.status.value}): outside {window} in some of {local}"
            findings.append(self.finding(FindingKind.REVIEW, message=message))
        if self.params.enforce_end and placement is WindowPlacement.INSIDE_ALL:
            for key in zones.keys:
                begin, finish = to_local(record.started_at, key), to_local(call.ended_at, key)
                if finish.date() != begin.date() or finish.time() > end:
                    message = f"call ran past {end:%H:%M} in {key} (ended {finish:%H:%M:%S})"
                    findings.append(self.finding(FindingKind.SIGNAL, message=message))
                    break
        return findings


class ContactCapRule(Rule):
    """INV-02 (DEC-01, DEC-29, DEC-39): this call is over the cap if at least `max_per_day`
    calls came before it in its customer-local day, or `max_per_week` in its ISO week.

    Counts come from the context, one per zone the call is judged in; an unknown zone uses the
    same all/some split as INV-01. No counts at all is an error (DEC-32): the rule cannot clear
    a call it could not check.
    """

    detector_version = "tier0-contact-cap/1.0.0"

    def __init__(self, policy: FrequencyCapPolicy) -> None:
        super().__init__(policy)
        self.params = policy.params

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
        expected = set(call.zones.keys)
        if ctx.contacts is None or {c.zone for c in ctx.contacts} != expected:
            message = f"missing contact counts for zones {sorted(expected)}"
            return [self.finding(FindingKind.ERROR, message=message)]
        day, week = self.params.max_per_day, self.params.max_per_week
        over = [c for c in ctx.contacts if c.prior_day >= day or c.prior_week >= week]
        if not over:
            return []
        facts = "; ".join(
            f"{c.zone}: {c.prior_day} earlier today (cap {day}), "
            f"{c.prior_week} this week (cap {week})"
            for c in sorted(over, key=lambda c: c.zone)
        )
        if len(over) == len(ctx.contacts):
            return [self.finding(FindingKind.VIOLATION, message=f"over contact cap: {facts}")]
        return [self.finding(FindingKind.REVIEW, message=f"tz_unknown: over cap in {facts}")]


class ConsentRule(Rule):
    """INV-03: no call to a number with revoked consent or on the DNC list *at call time*.

    The snapshot must describe the moment the call started. A snapshot taken after the start
    that shows a block may describe a later change, so it can only ask for review.
    """

    detector_version = "tier0-consent/1.0.0"

    def __init__(self, policy: ConsentPolicy) -> None:
        super().__init__(policy)

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
        consent = call.record.consent
        reasons = [
            name
            for name, blocked in (("consent revoked", consent.consent_revoked),
                                  ("on DNC list", consent.on_dnc_list))
            if blocked
        ]  # fmt: skip
        if not reasons:
            return []
        facts = f"{' and '.join(reasons)} as of {consent.as_of:%Y-%m-%dT%H:%M:%SZ}"
        if consent.as_of <= call.record.started_at:
            return [self.finding(FindingKind.VIOLATION, message=f"called while {facts}")]
        return [self.finding(FindingKind.REVIEW, message=f"snapshot after call start: {facts}")]
