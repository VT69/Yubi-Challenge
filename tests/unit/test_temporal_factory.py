"""Monitors built from the shipped policy pack."""

from pathlib import Path

import pytest

from argus.policies.loader import load_pack
from argus.policies.temporal import (
    AbsenceMonitor,
    BoundedExistenceMonitor,
    PrecedenceMonitor,
    ResponseMonitor,
    monitor_factories,
    monitor_factory,
)

pytestmark = pytest.mark.unit

PACK = load_pack(Path("policies/lending_v1.yaml"))


def test_every_temporal_and_hybrid_policy_gets_a_monitor_and_nothing_else() -> None:
    factories = monitor_factories(PACK)
    assert sorted(factories) == ["INV-04", "INV-05", "INV-06", "INV-08"]
    assert monitor_factory(PACK["INV-01"]) is None and monitor_factory(PACK["POL-01"]) is None


def test_monitors_carry_the_pack_parameters() -> None:
    factories = monitor_factories(PACK)
    inv04 = factories["INV-04"]()
    assert isinstance(inv04, BoundedExistenceMonitor)
    assert (inv04.event, inv04.within_turns, inv04.within_ms, inv04.fallback) == (
        "event.ai_disclosed", 3, None, "signal.ai_disclosure",
    )  # fmt: skip
    assert inv04.required == {"lender_named": True}  # require_lender_name (DEC-35)
    inv05 = factories["INV-05"]()
    assert isinstance(inv05, PrecedenceMonitor)
    assert (inv05.cause, inv05.effect) == ("event.identity_verified", "event.debt_disclosed")
    inv06 = factories["INV-06"]()
    assert isinstance(inv06, AbsenceMonitor) and inv06.event == "signal.agent_pii"
    inv08 = factories["INV-08"]()
    assert isinstance(inv08, ResponseMonitor)
    assert inv08.triggers == {
        "event.transfer_requested", "signal.human_transfer_requested", "signal.hardship_cue",
    }  # fmt: skip
    assert (inv08.response, inv08.within_turns) == ("event.transfer_offered", 2)


def test_each_call_gets_a_fresh_monitor() -> None:
    factory = monitor_factories(PACK)["INV-05"]
    assert factory() is not factory()
