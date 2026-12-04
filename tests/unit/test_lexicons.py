"""Lexicon files: validation, hashing and overlap with the held-out template family."""

from pathlib import Path

import pytest

from argus.errors import PolicyPackError
from argus.normalize.text import normalize
from argus.policies.lexicons import Lexicon, load_lexicons, referenced_paths
from argus.policies.loader import load_pack, parse_pack
from argus.simulate.templates import FAMILIES

pytestmark = pytest.mark.unit

PACK_PATH = Path("policies/lending_v1.yaml")
PACK = load_pack(PACK_PATH)
LEXICONS = load_lexicons(PACK_PATH, PACK)


def test_every_referenced_lexicon_loads_and_every_file_is_referenced() -> None:
    on_disk = {f"lexicons/{p.name}" for p in Path("policies/lexicons").glob("*.yaml")}
    assert set(referenced_paths(PACK)) == set(LEXICONS.by_path) == on_disk
    assert len(LEXICONS.content_hash) == 64


def lexicon(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "lexicon": "demo", "version": "1.0.0", "signal": "signal.demo", "speaker": "agent",
        "phrases": [{"text": "police", "weight": 0.5, "lang": "en"}],
    }  # fmt: skip
    return base | overrides


def test_yaml_booleans_are_not_strings() -> None:
    """YAML 1.1 reads a bare `no` as False; the schema must refuse it, not match "False"."""
    with pytest.raises(ValueError, match="valid string"):
        Lexicon.model_validate(lexicon(negators=[False]))


def test_phrases_that_normalize_alike_are_duplicates() -> None:
    phrases = [{"text": t, "weight": 0.5, "lang": "en"} for t in ("Police", "p0lice")]
    with pytest.raises(ValueError, match="normalize to the same text"):
        Lexicon.model_validate(lexicon(phrases=phrases))


def test_missing_or_invalid_lexicon_fails_the_load(tmp_path: Path) -> None:
    text = PACK_PATH.read_text(encoding="utf-8").replace(
        "lexicons/abuse.yaml", "lexicons/nope.yaml"
    )
    pack_file = tmp_path / "pack.yaml"
    pack_file.write_text(text, encoding="utf-8")
    (tmp_path / "lexicons").mkdir()
    for path in LEXICONS.by_path:
        if path != "lexicons/abuse.yaml":
            (tmp_path / path).write_bytes((Path("policies") / path).read_bytes())
    with pytest.raises(PolicyPackError, match=r"nope\.yaml"):
        load_lexicons(pack_file, parse_pack(text))


def test_content_hash_changes_with_content(tmp_path: Path) -> None:
    for path in LEXICONS.by_path:
        target = tmp_path / path
        target.parent.mkdir(exist_ok=True)
        target.write_bytes((Path("policies") / path).read_bytes())
    pack_file = tmp_path / "pack.yaml"
    pack_file.write_bytes(PACK_PATH.read_bytes())
    assert load_lexicons(pack_file, PACK).content_hash == LEXICONS.content_hash
    abuse = tmp_path / "lexicons/abuse.yaml"
    abuse.write_text(abuse.read_text().replace("weight: 0.9", "weight: 0.8", 1))
    assert load_lexicons(pack_file, PACK).content_hash != LEXICONS.content_hash


def test_overlap_between_lexicon_phrases_and_held_out_templates_is_low(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report how many lexicon phrases occur verbatim (normalized) in family D's templates.
    Lexicons are written from domain knowledge, so D's phrasing is mostly unseen by them; a high
    number would mean the lexicons were fitted to the held-out data."""
    d_texts = [normalize(t).matching.text for ts in FAMILIES["D"].values() for t in ts]
    keys = [p.key for lex in LEXICONS.by_path.values() for p in lex.phrases]
    found = sorted({k for k in keys if any(f" {k} " in f" {t} " for t in d_texts)})
    share = len(found) / len(keys)
    with capsys.disabled():
        print(f"\nlexicon phrases found in family D templates: {len(found)}/{len(keys)} "
              f"({share:.1%}): {found}")  # fmt: skip
    assert share <= 0.10
