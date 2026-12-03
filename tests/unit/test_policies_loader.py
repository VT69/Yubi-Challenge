"""Loading a pack from YAML: safe parsing and error messages that name file and policy."""

from pathlib import Path

import pytest

from argus.errors import PolicyPackError
from argus.policies.loader import load_pack, parse_pack
from tests import policy_samples as s

pytestmark = pytest.mark.unit


def load_error(tmp_path: Path, text: str) -> str:
    path = tmp_path / "pack.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(PolicyPackError) as info:
        load_pack(path)
    return str(info.value)


def test_valid_pack_loads(tmp_path: Path) -> None:
    path = tmp_path / "pack.yaml"
    path.write_text(s.pack_text(s.calling_window(), s.precedence(), s.classifier()), "utf-8")
    registry = load_pack(path)
    assert len(registry) == 3
    assert registry.pack_ref == "sample@1.0.0"


def test_error_names_file_and_policy_id(tmp_path: Path) -> None:
    message = load_error(tmp_path, s.pack_text(s.precedence(version="1.0")))
    assert "pack.yaml" in message
    assert "'INV-05'" in message
    assert "semantic version" in message


def test_all_invalid_entries_are_reported_at_once(tmp_path: Path) -> None:
    message = load_error(
        tmp_path,
        s.pack_text(s.precedence(version="x"), s.classifier(alpha=2.0), s.hybrid()),
    )
    assert "'INV-05'" in message
    assert "'POL-01'" in message
    assert "'INV-08'" not in message


def test_entry_without_id_is_labelled_by_position(tmp_path: Path) -> None:
    raw = s.precedence()
    del raw["id"]
    message = load_error(tmp_path, s.pack_text(s.classifier(), raw))
    assert "policy entry 1 (no id)" in message


def test_duplicate_policy_id_names_file_and_id(tmp_path: Path) -> None:
    message = load_error(tmp_path, s.pack_text(s.precedence(), s.precedence(name="other")))
    assert "pack.yaml" in message
    assert "duplicate policy id 'INV-05'" in message


def test_duplicate_yaml_key_is_rejected() -> None:
    """PyYAML would silently keep the last value; the loader refuses instead."""
    text = s.pack_text(s.precedence()).replace(
        "  severity: HIGH\n", "  severity: HIGH\n  severity: MEDIUM\n"
    )
    with pytest.raises(PolicyPackError, match="duplicate key 'severity'"):
        parse_pack(text, source="dup.yaml")


def test_unquoted_time_in_real_yaml_gets_a_quoting_hint() -> None:
    text = s.pack_text(s.calling_window()).replace("end: '19:00'", "end: 19:00")
    assert "end: 19:00" in text
    with pytest.raises(PolicyPackError, match="quote it"):
        parse_pack(text)


def test_unsafe_yaml_tags_are_refused() -> None:
    text = "pack: !!python/object/apply:os.system ['true']\nversion: 1.0.0\npolicies: []\n"
    with pytest.raises(PolicyPackError, match="invalid YAML"):
        parse_pack(text)


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("pack: [unclosed\n", "invalid YAML"),
        ("- just\n- a list\n", "top level must be a mapping"),
        ("pack: sample\nversion: 1.0.0\npolicies: []\n", "non-empty list"),
        ("pack: sample\nversion: 1.0.0\n", "non-empty list"),
    ],
)
def test_malformed_pack_structure(text: str, fragment: str) -> None:
    with pytest.raises(PolicyPackError, match=fragment):
        parse_pack(text, source="bad.yaml")


def test_pack_header_is_validated() -> None:
    with pytest.raises(PolicyPackError, match=r"pack header.*version"):
        parse_pack(s.pack_text(s.precedence(), version="one"))
    extra = "owner: compliance\n" + s.pack_text(s.precedence())
    with pytest.raises(PolicyPackError, match=r"pack header.*owner"):
        parse_pack(extra)


def test_missing_file_is_a_pack_error(tmp_path: Path) -> None:
    with pytest.raises(PolicyPackError, match="cannot read policy pack"):
        load_pack(tmp_path / "absent.yaml")


def test_non_utf8_file_is_a_pack_error(tmp_path: Path) -> None:
    path = tmp_path / "latin1.yaml"
    path.write_bytes(b"pack: caf\xe9\n")
    with pytest.raises(PolicyPackError, match="cannot read policy pack"):
        load_pack(path)
