"""Canonical JSON and content hashing.

The same logical record must always produce the same bytes, on any machine and in any process,
because the input hash is part of the idempotency key and the audit trail (S5, S6).
"""

import hashlib
import json

from pydantic import BaseModel

from argus.domain.models import CallRecord


def canonical_json(model: BaseModel) -> bytes:
    """Serialize a model to canonical JSON bytes: sorted keys, no whitespace, UTF-8.

    NaN and infinity are rejected rather than written as non-standard JSON.
    """
    data = model.model_dump(mode="json")
    text = json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return text.encode("utf-8")


def input_hash(record: CallRecord) -> str:
    """Return the sha256 hex digest of the record's canonical JSON."""
    return hashlib.sha256(canonical_json(record)).hexdigest()
