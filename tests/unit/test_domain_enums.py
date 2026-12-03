"""Ordering, weights and serialization of the domain enums."""

import json

import pytest

from argus.domain.enums import Severity, Tier, Verdict

pytestmark = pytest.mark.unit


def test_verdict_total_order() -> None:
    assert Verdict.PASS < Verdict.NEEDS_REVIEW < Verdict.VIOLATION
    assert Verdict.VIOLATION > Verdict.NEEDS_REVIEW > Verdict.PASS
    assert Verdict.PASS <= Verdict.PASS
    assert Verdict.VIOLATION >= Verdict.VIOLATION
    # Alphabetical order would say NEEDS_REVIEW < PASS < VIOLATION; ranking must not.
    assert sorted(Verdict) == [Verdict.PASS, Verdict.NEEDS_REVIEW, Verdict.VIOLATION]
    assert max(Verdict.NEEDS_REVIEW, Verdict.PASS) is Verdict.NEEDS_REVIEW


def test_severity_order_and_weights() -> None:
    assert Severity.MEDIUM < Severity.HIGH < Severity.CRITICAL
    assert Severity.CRITICAL >= Severity.HIGH
    assert Severity.MEDIUM <= Severity.MEDIUM
    assert Severity.CRITICAL > Severity.MEDIUM
    weights = [s.weight for s in sorted(Severity)]
    assert weights == sorted(weights)
    assert all(0.0 < w <= 1.0 for w in weights)


@pytest.mark.parametrize("enum_cls", [Verdict, Severity])
def test_ordered_enums_refuse_comparison_with_plain_strings(enum_cls: type[Verdict]) -> None:
    member = next(iter(enum_cls))
    for compare in (
        lambda: member < "ZZZ",
        lambda: member <= "ZZZ",
        lambda: member > "ZZZ",
        lambda: member >= "ZZZ",
    ):
        with pytest.raises(TypeError):
            compare()


def test_enums_serialize_as_readable_values() -> None:
    assert json.dumps([Verdict.NEEDS_REVIEW, Severity.HIGH, Tier.STRUCTURAL]) == (
        '["NEEDS_REVIEW", "HIGH", 0]'
    )


def test_verdict_and_severity_cannot_be_ordered_against_each_other() -> None:
    with pytest.raises(TypeError):
        _ = Verdict.PASS < Severity.HIGH
