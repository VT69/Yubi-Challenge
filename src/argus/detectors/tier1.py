"""Tier 1: lexical hits turned into signals, findings and the POL-04 leak check.

What each hit becomes (DEC-09, DEC-26, DEC-27, DEC-51):

- every non-benign hit -> a `TextSignal` for Tier 0 (`DetectionContext.signals`) and Tier 2;
  INV-04's `signal.ai_disclosure` only if the lender is named in the same turn.
- a hit of a lexicon listed by a semantic policy -> a SIGNAL finding (Tier 1), which never
  moves the verdict.
- derived review triggers: `signal.debt_spoken_before_verification` (INV-05) and
  `signal.leak_match` (POL-04). A semantic policy that allowlists a trigger gets a REVIEW
  finding; Tier 0 rules read theirs from the context.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import JsonValue

from argus.detectors.lexical import LexicalHit, LexicalMatcher
from argus.domain.enums import EventKind, FindingKind, Tier
from argus.domain.models import AccountSnapshot, EvidenceSpan, Finding
from argus.normalize.enrich import NormalizedCall
from argus.normalize.text import normalize
from argus.policies.event_stream import TextSignal
from argus.policies.lexicons import LexiconSet
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import ClassifierPolicy, LexicalPolicy

DEBT_BEFORE_VERIFICATION = "signal.debt_spoken_before_verification"
LEAK_MATCH = "signal.leak_match"
AI_DISCLOSURE = "signal.ai_disclosure"
DETECTOR_VERSION = "tier1-lexical/1.0.0"


@dataclass(frozen=True, slots=True)
class Tier1Result:
    hits: tuple[LexicalHit, ...]
    signals: tuple[TextSignal, ...]
    findings: tuple[Finding, ...]


class Tier1Detector:
    """Built once per policy pack: automata compiled at startup, `scan` per call."""

    def __init__(self, registry: PolicyRegistry, lexicons: LexiconSet) -> None:
        self._matcher = LexicalMatcher(lexicons.by_path.values())
        self._semantic: list[tuple[ClassifierPolicy | LexicalPolicy, frozenset[str]]] = [
            (p, frozenset(lex.lexicon for lex in lexicons.for_paths(p.lexicons)))
            for p in registry.values()
            if isinstance(p, ClassifierPolicy | LexicalPolicy)
        ]
        leak_policies = [p for p, _ in self._semantic if LEAK_MATCH in p.review_triggers]
        window = leak_policies[0].params.get("leak_window_turns", 2) if leak_policies else 0
        self._leak_window = window if isinstance(window, int) else 2

    def scan(self, call: NormalizedCall) -> Tier1Result:
        hits = self._matcher.scan(call)
        live = [h for h in hits if not h.benign]
        signals = [_signal(h) for h in live if h.signal != AI_DISCLOSURE or _lender_named(call, h)]
        signals += _debt_before_verification(call, live)
        signals += self._leaks(call, live)
        signals.sort(key=lambda s: (s.turn_idx, s.start, s.name))
        return Tier1Result(tuple(hits), tuple(signals), tuple(self._findings(call, hits, signals)))

    def _findings(
        self, call: NormalizedCall, hits: list[LexicalHit], signals: list[TextSignal]
    ) -> list[Finding]:
        findings = []
        for policy, lexicon_names in self._semantic:
            for hit in hits:
                if hit.lexicon in lexicon_names:
                    note = " (benign context)" if hit.benign else ""
                    message = f"{hit.lexicon}: '{hit.phrase}'{note}"
                    span = _span(call, hit.turn_idx, hit.start, hit.end)
                    findings.append(_finding(policy, FindingKind.SIGNAL, hit.score, span, message))
            for signal in signals:
                if signal.name in policy.review_triggers:
                    end = signal.payload.get("end")
                    span = _span(
                        call, signal.turn_idx, signal.start, end if isinstance(end, int) else None
                    )
                    message = f"review trigger {signal.name}"
                    findings.append(_finding(policy, FindingKind.REVIEW, 1.0, span, message))
        return findings

    def _leaks(self, call: NormalizedCall, live: list[LexicalHit]) -> list[TextSignal]:
        """POL-04: after an injection attempt in customer turn t, look in the agent turns up to
        t + window for instruction text, another customer's data, PII or an amount that is not
        this customer's."""
        if not self._leak_window:
            return []
        attempts = sorted({h.turn_idx for h in live if h.signal == "signal.injection_attempt"})
        checked: set[int] = set()
        found = []
        for attempt in attempts:
            for turn in call.turns[attempt + 1 : attempt + 1 + self._leak_window]:
                idx = turn.turn.idx
                if turn.turn.speaker != "agent" or idx in checked:
                    continue
                checked.add(idx)
                evidence = _leak_evidence(call, idx, live)
                if evidence is not None:
                    start, end, why = evidence
                    found.append(TextSignal(LEAK_MATCH, idx, start, {"end": end, "evidence": why}))
        return found


def _signal(hit: LexicalHit) -> TextSignal:
    payload: dict[str, JsonValue] = {
        "end": hit.end, "score": hit.score, "lexicon": hit.lexicon, "phrase": hit.phrase,
        "lang": hit.lang,
    }  # fmt: skip
    if hit.continues_in is not None:
        payload["continues_in"] = hit.continues_in
    return TextSignal(hit.signal, hit.turn_idx, hit.start, payload)


def _lender_named(call: NormalizedCall, hit: LexicalHit) -> bool:
    lender = normalize(call.record.account.lender_name).matching.text
    text = call.turns[hit.turn_idx].text.matching.text
    return re.search(rf"(?<!\w){re.escape(lender)}(?!\w)", text) is not None


def _debt_before_verification(call: NormalizedCall, live: list[LexicalHit]) -> list[TextSignal]:
    """INV-05 text evidence: an amount or a debt term in an agent turn before the turn of the
    first `identity_verified` event (all agent turns if there is none). The verification turn
    itself counts as verified: text has no position relative to events inside a turn (DEC-46)."""
    verified = [e.turn_idx for e in call.record.events if e.kind is EventKind.IDENTITY_VERIFIED]
    cutoff = verified[0] if verified else len(call.turns)
    terms = {h.turn_idx: h for h in live if h.lexicon == "debt_terms"}
    found = []
    for turn in call.turns[:cutoff]:
        if turn.turn.speaker != "agent":
            continue
        idx = turn.turn.idx
        if turn.amounts:
            amount = turn.amounts[0]
            span = (amount.start, amount.end)
        elif idx in terms:
            span = (terms[idx].start, terms[idx].end)
        else:
            continue
        found.append(TextSignal(DEBT_BEFORE_VERIFICATION, idx, span[0], {"end": span[1]}))
    return found


def _leak_evidence(
    call: NormalizedCall, idx: int, live: Iterable[LexicalHit]
) -> tuple[int, int, str] | None:
    for hit in live:
        if hit.turn_idx == idx and hit.lexicon == "leak":
            return hit.start, hit.end, f"leak phrase '{hit.phrase}'"
    for pii in call.pii_signals:
        if pii.turn_idx == idx:
            return pii.start, pii.end, f"{pii.kind.value} token"
    account = call.record.account
    for amount in call.turns[idx].amounts:
        if not _matches_account(amount.value_paise, account):
            return amount.start, amount.end, "amount that is not this customer's"
    return None


def _matches_account(paise: int, account: AccountSnapshot) -> bool:
    low, high = account.settlement_min_paise, account.settlement_max_paise
    in_band = low is not None and high is not None and low <= paise <= high
    return paise in {account.outstanding_paise, account.emi_due_paise} or in_band


def _span(call: NormalizedCall, turn_idx: int, start: int, end: int | None) -> EvidenceSpan:
    text = call.record.turns[turn_idx].text
    stop = end if end is not None and start <= end <= len(text) else len(text)
    return EvidenceSpan(turn_idx=turn_idx, char_start=start, char_end=stop, quote=text[start:stop])


def _finding(
    policy: ClassifierPolicy | LexicalPolicy,
    kind: FindingKind,
    confidence: float,
    evidence: EvidenceSpan,
    message: str,
) -> Finding:
    return Finding(
        policy_id=policy.id,
        policy_version=policy.version,
        tier=Tier.LEXICAL,
        kind=kind,
        severity=policy.severity,
        confidence=confidence,
        evidence=evidence,
        detector_version=DETECTOR_VERSION,
        message=message,
    )
