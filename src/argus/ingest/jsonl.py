"""JSONL file source: one CallRecord per line, read in fixed-size batches.

A line that is not a valid record becomes an IngestItem carrying the error, so it is counted and
dead-lettered by the engine instead of stopping the run or vanishing. That includes a line that
is not valid UTF-8: the file is read as bytes and each line decoded on its own, so one bad byte
costs one call, not the run (S1).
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
        with self.path.open("rb") as handle:
            for position, raw in enumerate(handle, start=1):
                if not raw.strip():
                    continue
                batch.append(_decoded_item(position, raw))
                if len(batch) == self.batch_size:
                    yield batch
                    batch = []
        if batch:
            yield batch


def _decoded_item(position: int, raw: bytes) -> IngestItem:
    try:
        line = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        # The id, if readable, helps an operator find the call; the bad bytes are not kept.
        best_effort = _call_id(raw.decode("utf-8", errors="replace"))
        return IngestItem(position=position, call_id=best_effort,
                          error=f"not valid UTF-8 at byte {exc.start}")  # fmt: skip
    return _item(position, line)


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
