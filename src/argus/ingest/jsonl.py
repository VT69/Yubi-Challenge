"""JSONL file source: one CallRecord per line, read in fixed-size batches.

A line that is not a valid record becomes an IngestItem carrying the error, so it is counted and
dead-lettered by the engine instead of stopping the run or vanishing.
"""

import json
from collections.abc import Iterator
from pathlib import Path

from pydantic import ValidationError

from argus.domain.models import CallRecord, IngestItem


class JsonlCallSource:
    def __init__(self, path: Path, batch_size: int = 10_000) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        self.path, self.batch_size = path, batch_size

    def batches(self) -> Iterator[list[IngestItem]]:
        batch: list[IngestItem] = []
        with self.path.open(encoding="utf-8") as handle:
            for position, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                batch.append(_item(position, line))
                if len(batch) == self.batch_size:
                    yield batch
                    batch = []
        if batch:
            yield batch


def _item(position: int, line: str) -> IngestItem:
    try:
        return IngestItem(position=position, record=CallRecord.model_validate_json(line))
    except ValidationError as exc:
        return IngestItem(position=position, call_id=_call_id(line),
                          error=f"invalid record: {exc.error_count()} error(s)")  # fmt: skip


def _call_id(line: str) -> str | None:
    try:
        data = json.loads(line)
    except ValueError:
        return None
    value = data.get("call_id") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value else None
