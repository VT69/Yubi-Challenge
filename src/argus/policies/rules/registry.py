"""Build the Tier 0 detectors for a policy pack.

Rules are chosen by the policy's validated *shape* (check or pattern), not by its id, so a new
temporal entry added in YAML (say, "mention the grievance officer before the close") runs with
no code change.
"""

from argus.policies.registry import PolicyRegistry
from argus.policies.rules.amounts import AmountRule
from argus.policies.rules.base import Detector
from argus.policies.rules.metadata import CallingWindowRule, ConsentRule, ContactCapRule
from argus.policies.rules.temporal_rule import TemporalRule
from argus.policies.schema import (
    AbsencePolicy,
    AmountMatchPolicy,
    BoundedExistencePolicy,
    CallingWindowPolicy,
    ConsentPolicy,
    FrequencyCapPolicy,
    HybridPolicy,
    Policy,
    PrecedencePolicy,
    ResponsePolicy,
)


def tier0_detector(policy: Policy) -> Detector | None:
    """The Tier 0 rule for `policy`, or None for lexical and classifier policies."""
    match policy:
        case CallingWindowPolicy():
            return CallingWindowRule(policy)
        case FrequencyCapPolicy():
            return ContactCapRule(policy)
        case ConsentPolicy():
            return ConsentRule(policy)
        case AmountMatchPolicy():
            return AmountRule(policy)
        case (
            AbsencePolicy()
            | PrecedencePolicy()
            | ResponsePolicy()
            | BoundedExistencePolicy()
            | HybridPolicy()
        ):
            return TemporalRule(policy)
        case _:
            return None


def tier0_detectors(registry: PolicyRegistry) -> dict[str, Detector]:
    """Policy id -> Tier 0 detector, for every structural, temporal and hybrid policy."""
    built = {pid: tier0_detector(policy) for pid, policy in registry.items()}
    return {pid: detector for pid, detector in built.items() if detector is not None}
