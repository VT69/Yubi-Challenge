"""Immutable, id-keyed registry of a validated policy pack (DEC-19)."""

import hashlib
from collections.abc import Iterable, Iterator, Mapping
from types import MappingProxyType
from typing import NoReturn

from argus.domain.canonical import canonical_json
from argus.domain.enums import PolicyKind, Tier
from argus.errors import PolicyPackError
from argus.policies.schema import Policy, PolicyPack


class PolicyRegistry(Mapping[str, Policy]):
    """A read-only mapping from policy id to policy, iterated in sorted id order.

    `pack_hash` is the sha256 of the pack's canonical JSON, with policies sorted by id. It does
    not depend on YAML key order, policy order, comments or whitespace, and it changes when any
    value changes. Verdicts record it so a run can be tied to the exact pack that produced it.
    """

    __slots__ = ("_by_id", "_name", "_pack_hash", "_version")
    _by_id: MappingProxyType[str, Policy]
    _name: str
    _version: str
    _pack_hash: str

    def __init__(self, name: str, version: str, policies: Iterable[Policy]) -> None:
        by_id: dict[str, Policy] = {}
        for policy in policies:
            if policy.id in by_id:
                raise PolicyPackError(f"duplicate policy id {policy.id!r}")
            by_id[policy.id] = policy
        ordered = dict(sorted(by_id.items()))
        # Re-validating through PolicyPack also checks name and version.
        pack = PolicyPack(pack=name, version=version, policies=tuple(ordered.values()))
        object.__setattr__(self, "_by_id", MappingProxyType(ordered))
        object.__setattr__(self, "_name", pack.pack)
        object.__setattr__(self, "_version", pack.version)
        object.__setattr__(self, "_pack_hash", hashlib.sha256(canonical_json(pack)).hexdigest())

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError(f"PolicyRegistry is immutable; cannot set {name!r}")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError(f"PolicyRegistry is immutable; cannot delete {name!r}")

    def __getitem__(self, policy_id: str) -> Policy:
        try:
            return self._by_id[policy_id]
        except KeyError:
            raise KeyError(f"no policy {policy_id!r} in pack {self.pack_ref}") from None

    def __iter__(self) -> Iterator[str]:
        return iter(self._by_id)

    def __len__(self) -> int:
        return len(self._by_id)

    def __repr__(self) -> str:
        return f"PolicyRegistry({self.pack_ref}, {len(self)} policies, {self._pack_hash[:12]})"

    @property
    def name(self) -> str:
        return self._name

    @property
    def version(self) -> str:
        return self._version

    @property
    def pack_ref(self) -> str:
        """`pack@version`, e.g. lending@1.0.0."""
        return f"{self._name}@{self._version}"

    @property
    def pack_hash(self) -> str:
        return self._pack_hash

    def by_kind(self, kind: PolicyKind) -> tuple[Policy, ...]:
        """Policies of one kind, in id order."""
        return tuple(p for p in self._by_id.values() if p.kind == kind)

    def by_tier(self, tier: Tier) -> tuple[Policy, ...]:
        """Policies whose deciding tier is `tier`, in id order (see `_PolicyBase.tier`)."""
        return tuple(p for p in self._by_id.values() if p.tier is tier)
