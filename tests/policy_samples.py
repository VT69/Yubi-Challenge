"""Builders for minimal, valid policy entries and packs, for policy tests to mutate."""

from pathlib import Path
from typing import Any

import yaml

LENDING_PACK = Path(__file__).resolve().parents[1] / "policies" / "lending_v1.yaml"


def _common(policy_id: str, kind: str) -> dict[str, Any]:
    return {
        "id": policy_id,
        "name": f"sample_{kind}",
        "version": "1.0.0",
        "severity": "HIGH",
        "kind": kind,
        "description": "sample policy",
    }


def calling_window(start: Any = "08:00", end: Any = "19:00", **extra: Any) -> dict[str, Any]:
    return {
        **_common("INV-01", "structural"),
        "check": "calling_window",
        "params": {"start": start, "end": end},
        **extra,
    }


def precedence(**extra: Any) -> dict[str, Any]:
    return {
        **_common("INV-05", "temporal"),
        "pattern": "precedence",
        "cause": "event.identity_verified",
        "effect": "event.debt_disclosed",
        **extra,
    }


def classifier(**extra: Any) -> dict[str, Any]:
    return {
        **_common("POL-01", "classifier"),
        "head": "threat",
        "alpha": 0.05,
        "review_budget": 0.004,
        **extra,
    }


def hybrid(**extra: Any) -> dict[str, Any]:
    return {
        **_common("INV-08", "hybrid"),
        "triggers": ["signal.hardship_cue"],
        "response": "event.transfer_offered",
        "within_turns": 2,
        **extra,
    }


def pack_text(*policies: dict[str, Any], pack: str = "sample", version: str = "1.0.0") -> str:
    """Dump a pack as YAML, keeping the given key order."""
    data = {"pack": pack, "version": version, "policies": list(policies)}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
