"""Write and read generated datasets. Calls and labels go to SEPARATE files: the engine reads
calls.jsonl only and never sees labels.jsonl (ARCHITECTURE §8).

Each line is canonical JSON (DEC-15), so the same seed gives byte-identical files.
"""

from collections.abc import Iterable, Sequence
from pathlib import Path

from argus.domain.canonical import canonical_json
from argus.domain.models import CallRecord
from argus.simulate.generator import GeneratedCall
from argus.simulate.model import CallLabels

CALLS_FILE = "calls.jsonl"
LABELS_FILE = "labels.jsonl"


def write_dataset(calls: Sequence[GeneratedCall], out_dir: Path) -> tuple[Path, Path]:
    """Write calls.jsonl and labels.jsonl under `out_dir`, creating it if needed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    calls_path, labels_path = out_dir / CALLS_FILE, out_dir / LABELS_FILE
    _write_lines(calls_path, (canonical_json(call.record) for call in calls))
    _write_lines(labels_path, (canonical_json(call.labels) for call in calls))
    return calls_path, labels_path


def read_calls(path: Path) -> list[CallRecord]:
    return [CallRecord.model_validate_json(line) for line in _lines(path)]


def read_labels(path: Path) -> list[CallLabels]:
    return [CallLabels.model_validate_json(line) for line in _lines(path)]


def _write_lines(path: Path, lines: Iterable[bytes]) -> None:
    # Binary mode: "\n" endings on every OS (LF everywhere, enforced by .gitattributes).
    with path.open("wb") as handle:
        for line in lines:
            handle.write(line + b"\n")


def _lines(path: Path) -> list[str]:
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
