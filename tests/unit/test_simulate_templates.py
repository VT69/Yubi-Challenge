"""Template families: D is held out from A-C (ARCHITECTURE §8, DEC-32)."""

import re

import pytest

from argus.simulate.templates import (
    CALIBRATION,
    FAMILIES,
    HELD_OUT,
    SLOTS,
    TRAIN,
    normalized_templates,
    trigram_overlap,
)

pytestmark = pytest.mark.unit

_FIELDS = re.compile(r"\{\w+\}")


def test_roles_partition_the_families() -> None:
    roles = [*TRAIN, *CALIBRATION, *HELD_OUT]
    assert sorted(roles) == sorted(FAMILIES) and len(set(roles)) == len(roles)


def test_held_out_family_shares_no_normalized_template_with_the_others() -> None:
    shared = normalized_templates(HELD_OUT) & normalized_templates((*TRAIN, *CALIBRATION))
    assert shared == frozenset()


def test_held_out_word_trigram_overlap_is_reported_and_bounded(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report how novel D's phrasing is. Measured 0.0 for D vs A-C (C vs A-B is ~0.04, for
    comparison); the bound leaves room for new templates but catches copy-paste."""
    held_out = trigram_overlap(HELD_OUT, (*TRAIN, *CALIBRATION))
    calibration = trigram_overlap(CALIBRATION, TRAIN)
    with capsys.disabled():
        print(f"\nword-trigram overlap: D vs A-C = {held_out:.3f}; C vs A-B = {calibration:.3f}")
    assert held_out <= 0.02


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_every_family_fills_every_slot_with_known_fields(family: str) -> None:
    templates = FAMILIES[family]
    assert tuple(sorted(templates)) == SLOTS
    allowed = {"{name}", "{lender}", "{amount}", "{kind}", "{number}"}
    for slot, texts in templates.items():
        assert len(texts) >= 2, f"{family}.{slot} needs at least two phrasings"
        for text in texts:
            assert set(_FIELDS.findall(text)) <= allowed, (family, slot, text)
            assert not any(ch.isdigit() for ch in text), "numbers come from the generator"


@pytest.mark.parametrize("slot", ["purpose", "emi_statement", "settlement_offer", "pii_lead"])
def test_slots_that_carry_a_value_always_have_its_placeholder(slot: str) -> None:
    field = "{number}" if slot == "pii_lead" else "{amount}"
    for family, templates in FAMILIES.items():
        for text in templates[slot]:
            assert field in text, (family, slot, text)


def test_training_only_families_are_disjoint_from_the_held_out_family(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """DEC-71: E and F train only, and share no normalized template and almost no word trigram
    with D, so adding them cannot leak D's phrasing into training."""
    extra = ("E", "F")
    assert set(extra) <= set(TRAIN) and not set(extra) & {*CALIBRATION, *HELD_OUT}
    assert normalized_templates(HELD_OUT) & normalized_templates(extra) == frozenset()
    overlap = trigram_overlap(HELD_OUT, extra)
    with capsys.disabled():
        print(f"\nword-trigram overlap: D vs E-F = {overlap:.3f}")
    assert overlap <= 0.02
