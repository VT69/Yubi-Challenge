"""Monitors agree with the generator's independent oracle on event-only policies.

INV-05 is decided by events alone, so monitor and label must agree on every call. INV-04's
monitor is final only on late or incomplete events; a call with no disclosure event at all is
MISSING (review-level, DEC-35). Either way, every labelled call must be flagged and no unlabelled
call may be.
"""

import pytest

from argus.normalize.enrich import enrich
from argus.policies.event_stream import extract_events
from argus.policies.temporal import monitor_factories, run_monitor
from argus.simulate.generator import GeneratorConfig, generate
from argus.simulate.metadata import ZONES
from tests.unit.test_temporal_factory import PACK

pytestmark = pytest.mark.integration


def test_inv04_and_inv05_monitors_match_generator_labels() -> None:
    factories = monitor_factories(PACK)
    calls = generate(GeneratorConfig(n=600, seed=1500, families=("A", "B", "C", "D")))
    for call in calls:
        stream = extract_events(enrich(call.record, ZONES))
        for policy_id in ("INV-04", "INV-05"):
            flagged = bool(run_monitor(factories[policy_id](), stream))
            assert flagged == (policy_id in call.labels.violated), (policy_id, call.record.call_id)
