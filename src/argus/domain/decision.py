"""The decision function (ARCHITECTURE §4.6): findings in, one verdict out.

Each finding maps to the least verdict it forces, and the call verdict is the maximum of those.
Taking a maximum is what makes the function monotonic: adding a finding can only keep or raise
the verdict (S3), and a Tier 0 violation, which forces VIOLATION, can never be outvoted (S4).
"""

from collections.abc import Iterable, Mapping

from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import Finding, Thresholds


def finding_verdict(finding: Finding, thresholds_by_policy: Mapping[str, Thresholds]) -> Verdict:
    """Return the least verdict this one finding forces on its call."""
    if finding.kind is FindingKind.SIGNAL:
        return Verdict.PASS
    if finding.kind is FindingKind.ERROR:
        # Fail closed: a detector that crashed or timed out has not cleared the call (S2).
        return Verdict.NEEDS_REVIEW
    if finding.kind is FindingKind.REVIEW:
        # Text-derived doubt (DEC-26, DEC-27): enough to send to a human, never enough to convict.
        # It is a floor like every other finding, so it cannot lower a VIOLATION found elsewhere.
        return Verdict.NEEDS_REVIEW
    if finding.tier is Tier.STRUCTURAL:
        return Verdict.VIOLATION
    thresholds = thresholds_by_policy.get(finding.policy_id)
    if thresholds is None:
        # A score we cannot place on a band is doubt, and doubt goes to a human.
        return Verdict.NEEDS_REVIEW
    if finding.confidence >= thresholds.tau_high:
        # A demoted head (DEC-67) has not earned automatic conviction: its surest calls go to a
        # human. This covers Tier 3 too, which is placed on the same thresholds.
        return Verdict.NEEDS_REVIEW if thresholds.review_only else Verdict.VIOLATION
    if finding.confidence >= thresholds.tau_low:
        return Verdict.NEEDS_REVIEW
    return Verdict.PASS


def decide(findings: Iterable[Finding], thresholds_by_policy: Mapping[str, Thresholds]) -> Verdict:
    """Return the call verdict: the maximum verdict forced by any finding, PASS if none."""
    return max(
        (finding_verdict(f, thresholds_by_policy) for f in findings),
        default=Verdict.PASS,
    )


def uncertainty(
    finding: Finding, thresholds_by_policy: Mapping[str, Thresholds] | None = None
) -> float:
    """How unsure a finding is, in [0, 1]: 1 at p = 0.5, on error or for review; 0 at p = 0 or 1.

    A demoted head's score at or above tau_high counts as 1.0: the model would convict, the
    policy says only a human may (DEC-67), so it must not sink to the bottom of the queue.
    """
    if finding.kind in {FindingKind.ERROR, FindingKind.REVIEW}:
        return 1.0
    cut = (thresholds_by_policy or {}).get(finding.policy_id)
    demoted = cut is not None and cut.review_only and finding.tier is not Tier.STRUCTURAL
    if demoted and cut is not None and finding.confidence >= cut.tau_high:
        return 1.0
    return 1.0 - abs(2.0 * finding.confidence - 1.0)


def review_priority(
    findings: Iterable[Finding], thresholds_by_policy: Mapping[str, Thresholds] | None = None
) -> float:
    """Return max(severity weight x uncertainty) over verdict-bearing findings, 0.0 if none.

    Signals are skipped because they never move the verdict, so they should not move the queue.
    """
    return max(
        (
            f.severity.weight * uncertainty(f, thresholds_by_policy)
            for f in findings
            if f.kind is not FindingKind.SIGNAL
        ),
        default=0.0,
    )
