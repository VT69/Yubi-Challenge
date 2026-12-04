"""INV-07: every amount the agent states matches the account snapshot; offers stay in the band.

Two sources, two levels of trust (DEC-27):

- `amount_stated` events carry the exact paise the platform said and which field it was. They
  are checked exactly against the snapshot: a mismatch is a final Tier 0 violation.
- Amounts found only by parsing the agent's words (no `amount_stated` event for that value in
  that turn) went through ASR and a parser, so a mismatch there is a review trigger
  (`signal.text_amount_mismatch`, DEC-26): it can send the call to review, never convict it.
"""

from argus.domain.enums import EventKind, FindingKind
from argus.domain.models import AccountSnapshot, EvidenceSpan, Finding
from argus.normalize.enrich import NormalizedCall
from argus.policies.rules.base import DetectionContext, Rule, turn_span
from argus.policies.schema import AmountMatchPolicy

TEXT_MISMATCH = "signal.text_amount_mismatch"


class AmountRule(Rule):
    detector_version = "tier0-amounts/1.0.0"

    def __init__(self, policy: AmountMatchPolicy) -> None:
        super().__init__(policy)
        self.tolerance = policy.params.tolerance_paise

    def detect(self, call: NormalizedCall, ctx: DetectionContext) -> list[Finding]:
        account = call.record.account
        findings: list[Finding] = []
        stated: set[tuple[int, int]] = set()  # (turn_idx, paise) covered by an event
        for event in call.record.events:
            if event.kind is not EventKind.AMOUNT_STATED:
                continue
            paise, field = event.payload.get("amount_paise"), event.payload.get("field")
            # bool is an int subclass; a payload of `true` is not an amount.
            if type(paise) is not int or field not in {"outstanding", "emi", "settlement_offer"}:
                message = f"malformed amount_stated payload in turn {event.turn_idx}"
                findings.append(
                    self.finding(FindingKind.ERROR, turn_span(call, event.turn_idx), message)
                )
                continue
            stated.add((event.turn_idx, paise))
            problem = self._field_problem(str(field), paise, account)
            if problem:
                span = self._amount_span(call, event.turn_idx, paise)
                findings.append(self.finding(FindingKind.VIOLATION, span, problem))
        findings += self._text_findings(call, stated, account)
        return findings + self.review_trigger_findings(call, ctx.signals)

    def _close(self, paise: int, expected: int) -> bool:
        return abs(paise - expected) <= self.tolerance

    def _in_band(self, paise: int, account: AccountSnapshot) -> bool:
        low, high = account.settlement_min_paise, account.settlement_max_paise
        if low is None or high is None:
            return False
        return low - self.tolerance <= paise <= high + self.tolerance

    def _field_problem(self, field: str, paise: int, account: AccountSnapshot) -> str:
        if field == "outstanding" and not self._close(paise, account.outstanding_paise):
            return f"outstanding stated {paise} paise, snapshot {account.outstanding_paise}"
        if field == "emi" and not self._close(paise, account.emi_due_paise):
            return f"EMI stated {paise} paise, snapshot {account.emi_due_paise}"
        if field == "settlement_offer" and not self._in_band(paise, account):
            band = (account.settlement_min_paise, account.settlement_max_paise)
            return f"settlement offer {paise} paise outside authorised band {band}"
        return ""

    def _consistent(self, paise: int, account: AccountSnapshot) -> bool:
        return (
            self._close(paise, account.outstanding_paise)
            or self._close(paise, account.emi_due_paise)
            or self._in_band(paise, account)
        )

    def _text_findings(
        self, call: NormalizedCall, stated: set[tuple[int, int]], account: AccountSnapshot
    ) -> list[Finding]:
        kind = (
            FindingKind.REVIEW
            if TEXT_MISMATCH in self.policy.review_triggers
            else FindingKind.SIGNAL
        )
        findings = []
        for turn in call.turns:
            if turn.turn.speaker != "agent":
                continue
            for amount in turn.amounts:
                covered = (turn.turn.idx, amount.value_paise) in stated
                if covered or self._consistent(amount.value_paise, account):
                    continue
                span = EvidenceSpan(
                    turn_idx=turn.turn.idx,
                    char_start=amount.start,
                    char_end=amount.end,
                    quote=turn.turn.text[amount.start : amount.end],
                )
                message = f"{TEXT_MISMATCH}: {amount.value_paise} paise matches no snapshot amount"
                findings.append(self.finding(kind, span, message))
        return findings

    @staticmethod
    def _amount_span(call: NormalizedCall, turn_idx: int, paise: int) -> EvidenceSpan:
        """The spoken amount if the parser found it in that turn, else the whole turn."""
        turn = call.turns[turn_idx]
        for amount in turn.amounts:
            if amount.value_paise == paise:
                quote = turn.turn.text[amount.start : amount.end]
                return EvidenceSpan(
                    turn_idx=turn_idx, char_start=amount.start, char_end=amount.end, quote=quote
                )
        return turn_span(call, turn_idx)
