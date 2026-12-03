"""Load a policy pack from YAML into a PolicyRegistry.

Pack format:

    pack: lending
    version: 1.0.0
    policies:
      - id: INV-01
        ...

Every error is a PolicyPackError whose message names the file and, where it can, the policy id.
All invalid entries are reported at once, so a compliance edit is fixed in one round.
"""

from collections.abc import Hashable
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter, ValidationError

from argus.errors import PolicyPackError
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import PackHeader, Policy, PolicyEntry

_ENTRY = TypeAdapter[Policy](PolicyEntry)


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys.

    Plain PyYAML keeps the last value of a repeated key without warning, so a policy that sets
    `severity` twice would silently take the second one.
    """


def _construct_unique_mapping(
    loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Hashable, Any]:
    seen: set[Hashable] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if isinstance(key, Hashable):
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_pack(path: str | Path) -> PolicyRegistry:
    """Read, validate and register the policy pack at `path`."""
    pack_path = Path(path)
    try:
        text = pack_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PolicyPackError(f"{pack_path}: cannot read policy pack: {exc}") from exc
    return parse_pack(text, source=str(pack_path))


def parse_pack(text: str, source: str = "<string>") -> PolicyRegistry:
    """Validate pack YAML text. `source` names the origin in error messages."""
    try:
        # A SafeLoader subclass: it only adds the duplicate-key check, so it stays safe.
        data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506
    except yaml.YAMLError as exc:
        raise PolicyPackError(f"{source}: invalid YAML: {exc}") from exc

    if not isinstance(data, dict):
        raise PolicyPackError(f"{source}: top level must be a mapping with pack, version, policies")
    raw_policies = data.get("policies")
    if not isinstance(raw_policies, list) or not raw_policies:
        raise PolicyPackError(f"{source}: 'policies' must be a non-empty list")

    header_data = {key: value for key, value in data.items() if key != "policies"}
    try:
        header = PackHeader.model_validate(header_data)
    except ValidationError as exc:
        raise PolicyPackError(f"{source}: pack header: {_describe(exc)}") from exc

    policies: list[Policy] = []
    errors: list[str] = []
    for index, raw in enumerate(raw_policies):
        try:
            policies.append(_ENTRY.validate_python(raw))
        except ValidationError as exc:
            errors.append(f"{source}: {_entry_label(raw, index)}: {_describe(exc)}")
    if errors:
        raise PolicyPackError("\n".join(errors))

    try:
        return PolicyRegistry(header.pack, header.version, policies)
    except PolicyPackError as exc:
        raise PolicyPackError(f"{source}: {exc}") from exc


def _entry_label(raw: object, index: int) -> str:
    policy_id = raw.get("id") if isinstance(raw, dict) else None
    if isinstance(policy_id, str) and policy_id:
        return f"policy {policy_id!r} (entry {index})"
    return f"policy entry {index} (no id)"


def _describe(exc: ValidationError) -> str:
    """One line per error: dotted field location, then the message."""
    parts = []
    for error in exc.errors(include_url=False):
        location = ".".join(str(part) for part in error["loc"]) or "<entry>"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)
