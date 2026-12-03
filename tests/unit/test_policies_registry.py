"""PolicyRegistry: immutability, lookups and the reproducibility hash."""

import copy
import random
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

from argus.domain.enums import PolicyKind, Tier
from argus.errors import PolicyPackError
from argus.policies.loader import parse_pack
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import CallingWindowPolicy
from tests import policy_samples as s

pytestmark = pytest.mark.unit

LENDING_TEXT = s.LENDING_PACK.read_text(encoding="utf-8")
LENDING_DATA: dict[str, Any] = yaml.safe_load(LENDING_TEXT)
LENDING = parse_pack(LENDING_TEXT, source="lending_v1.yaml")


def sample_registry() -> PolicyRegistry:
    return parse_pack(s.pack_text(s.classifier(), s.precedence(), s.calling_window(), s.hybrid()))


# ------------------------------------------------------------------ mapping behaviour


def test_registry_is_an_id_keyed_mapping_in_sorted_order() -> None:
    registry = sample_registry()
    assert list(registry) == ["INV-01", "INV-05", "INV-08", "POL-01"]
    assert "INV-05" in registry
    assert registry["INV-01"].kind == "structural"
    assert registry.get("NOPE-01") is None


def test_missing_id_raises_key_error_naming_the_pack() -> None:
    with pytest.raises(KeyError, match=r"NOPE-01.*sample@1\.0\.0"):
        sample_registry()["NOPE-01"]


def test_registry_is_immutable() -> None:
    registry = sample_registry()
    with pytest.raises(TypeError):
        registry["X-01"] = registry["INV-01"]  # type: ignore[index]
    with pytest.raises(AttributeError, match="immutable"):
        registry._by_id = {}  # type: ignore[misc]
    with pytest.raises(AttributeError, match="immutable"):
        del registry._name
    with pytest.raises(TypeError):
        registry._by_id["X-01"] = registry["INV-01"]  # type: ignore[index]


def test_duplicate_ids_are_rejected() -> None:
    policy = LENDING["INV-01"]
    with pytest.raises(PolicyPackError, match="duplicate policy id 'INV-01'"):
        PolicyRegistry("lending", "1.0.0", [policy, policy])


def test_constructor_validates_pack_header() -> None:
    with pytest.raises(ValueError, match="semantic version"):
        PolicyRegistry("lending", "1.0", [LENDING["INV-01"]])


def test_lookup_by_kind_and_tier() -> None:
    registry = sample_registry()
    assert [p.id for p in registry.by_kind(PolicyKind.TEMPORAL)] == ["INV-05"]
    assert [p.id for p in registry.by_kind(PolicyKind.LEXICAL)] == []
    assert [p.id for p in registry.by_tier(Tier.STRUCTURAL)] == ["INV-01", "INV-05", "INV-08"]
    assert [p.id for p in registry.by_tier(Tier.CLASSIFIER)] == ["POL-01"]
    assert registry.by_tier(Tier.LLM_JUDGE) == ()


# ------------------------------------------------------------------ pack_hash


def _shuffled(value: Any, rng: random.Random) -> Any:
    """Recursively shuffle mapping key order (lists keep their order)."""
    if isinstance(value, dict):
        items = list(value.items())
        rng.shuffle(items)
        return {key: _shuffled(item, rng) for key, item in items}
    if isinstance(value, list):
        return [_shuffled(item, rng) for item in value]
    return value


def test_pack_hash_is_sha256_hex() -> None:
    assert len(LENDING.pack_hash) == 64
    assert int(LENDING.pack_hash, 16) >= 0


@given(rng=st.randoms(use_true_random=False))
def test_pack_hash_ignores_key_order_policy_order_and_formatting(rng: random.Random) -> None:
    data = _shuffled(copy.deepcopy(LENDING_DATA), rng)
    rng.shuffle(data["policies"])
    text = yaml.safe_dump(data, sort_keys=False, default_flow_style=rng.choice([True, False]))
    assert parse_pack(text).pack_hash == LENDING.pack_hash


def test_pack_hash_ignores_comments() -> None:
    assert "#" in LENDING_TEXT
    stripped = yaml.safe_dump(LENDING_DATA, sort_keys=True)
    assert "#" not in stripped
    assert parse_pack(stripped).pack_hash == LENDING.pack_hash


def test_pack_hash_is_stable_for_equivalent_spellings() -> None:
    """Defaults written out explicitly mean the same pack, so the hash does not move."""
    data = copy.deepcopy(LENDING_DATA)
    for entry in data["policies"]:
        if entry["id"] == "INV-01":
            entry["params"]["tz_source"] = "customer"
        if entry["id"] == "POL-02":
            entry["llm_judge"] = False
    assert parse_pack(yaml.safe_dump(data)).pack_hash == LENDING.pack_hash


@pytest.mark.parametrize("index", range(len(LENDING_DATA["policies"])))
def test_pack_hash_changes_when_any_policy_changes(index: int) -> None:
    for field, value in [("version", "9.9.9"), ("description", "changed")]:
        data = copy.deepcopy(LENDING_DATA)
        data["policies"][index][field] = value
        assert parse_pack(yaml.safe_dump(data)).pack_hash != LENDING.pack_hash, field


def test_pack_hash_changes_when_a_param_or_header_changes() -> None:
    data = copy.deepcopy(LENDING_DATA)
    window = next(p for p in data["policies"] if p["id"] == "INV-01")
    window["params"]["end"] = "18:00"
    changed = parse_pack(yaml.safe_dump(data))
    assert isinstance(changed["INV-01"], CallingWindowPolicy)
    assert changed.pack_hash != LENDING.pack_hash

    data = copy.deepcopy(LENDING_DATA)
    data["version"] = "1.0.1"
    assert parse_pack(yaml.safe_dump(data)).pack_hash != LENDING.pack_hash
