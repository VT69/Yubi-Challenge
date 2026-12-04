"""Lexicon files: phrase lists per policy, owned by compliance like the pack (ARCHITECTURE §4.1).

A lexicon names the signal its hits produce, the speaker whose turns it scans, and the context
cues that make a hit benign ("no police verification is needed": a negator before, a KYC word
after). Phrases are stored as written and matched in the normalized `matching` view (DEC-20),
so "P-O-L-I-C-E" and "p0lice" hit "police".

Lexicon content is hashed separately from the pack (`LexiconSet.content_hash`, DEC-51), so a
verdict can name the exact phrase lists that produced it.
"""

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from argus.domain.canonical import canonical_json
from argus.errors import PolicyPackError
from argus.normalize.text import normalize
from argus.policies.fields import SignalRef, SnakeName
from argus.policies.registry import PolicyRegistry


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Phrase(_Strict):
    text: str = Field(min_length=1)
    weight: float = Field(gt=0.0, le=1.0, allow_inf_nan=False)
    lang: Literal["en", "hi-latn"]

    @property
    def key(self) -> str:
        """The phrase as the matcher sees it: the `matching` view of its own text."""
        return normalize(self.text).matching.text


class Lexicon(_Strict):
    lexicon: SnakeName
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    signal: SignalRef
    speaker: Literal["agent", "customer"]
    description: str = ""
    phrases: tuple[Phrase, ...] = Field(min_length=1)
    benign: tuple[str, ...] = ()  # cues within `window` tokens on either side downgrade a hit
    negators: tuple[str, ...] = ()  # cues within `negator_window` tokens *before* downgrade it
    window: int = Field(default=6, ge=1, le=30)
    negator_window: int = Field(default=3, ge=1, le=10)
    benign_factor: float = Field(default=0.25, ge=0.0, lt=1.0)
    requires_lender_name: bool = False  # INV-04: a match counts only if the lender is named

    @field_validator("phrases")
    @classmethod
    def _unique_keys(cls, phrases: tuple[Phrase, ...]) -> tuple[Phrase, ...]:
        keys = [p.key for p in phrases]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            raise ValueError(f"phrases that normalize to the same text: {dupes}")
        if any(not k.strip() for k in keys):
            raise ValueError("a phrase normalizes to empty text")
        return phrases


@dataclass(frozen=True, slots=True)
class LexiconSet:
    """Every lexicon the pack references, by its pack-relative path."""

    by_path: Mapping[str, Lexicon]
    content_hash: str

    def for_paths(self, paths: Iterable[str]) -> tuple[Lexicon, ...]:
        return tuple(self.by_path[p] for p in paths)


def referenced_paths(registry: PolicyRegistry) -> tuple[str, ...]:
    paths: set[str] = set()
    for policy in registry.values():
        paths.update(getattr(policy, "lexicons", ()))
        paths.update(getattr(policy, "trigger_lexicons", ()))
    return tuple(sorted(paths))


def load_lexicons(pack_path: str | Path, registry: PolicyRegistry) -> LexiconSet:
    """Load and validate every lexicon the pack references; fail loudly on any problem."""
    base = Path(pack_path).parent
    lexicons: dict[str, Lexicon] = {}
    errors: list[str] = []
    for rel in referenced_paths(registry):
        source = base / rel
        try:
            data = yaml.safe_load(source.read_text(encoding="utf-8"))
            lexicons[rel] = Lexicon.model_validate(data)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            errors.append(f"{source}: cannot read lexicon: {exc}")
        except ValidationError as exc:
            errors.append(f"{source}: invalid lexicon: {exc.error_count()} error(s): {exc}")
    if errors:
        raise PolicyPackError("\n".join(errors))
    digest = hashlib.sha256()
    for rel in sorted(lexicons):
        digest.update(rel.encode() + b"\0" + canonical_json(lexicons[rel]) + b"\0")
    return LexiconSet(lexicons, digest.hexdigest())
