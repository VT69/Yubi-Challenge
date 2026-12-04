"""The tamper-evident audit chain (ARCHITECTURE §5): append-only JSONL, one entry per verdict.

    entry = {seq, ts, call_id, verdict_hash, prev_hash, hash}
    hash  = sha256(canonical JSON of every other field)

`prev_hash` links each entry to the one before (the first links to 64 zeros), and `hash` covers
seq and ts as well, so editing, deleting or reordering any entry breaks verification at that
entry. Deleting entries from the *end* leaves a shorter valid chain: catching that needs an
anchor kept elsewhere (the database records each verdict's chain_seq; production would publish
the head hash to WORM storage).

One appender per chain file: `AuditChain` refuses to open a file this process already has open
for appending. The engine appends from a single place (the repository, after commit).
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

GENESIS = "0" * 64
_FIELDS = ("seq", "ts", "call_id", "verdict_hash", "prev_hash", "hash")


def entry_hash(body: dict[str, Any]) -> str:
    """sha256 over the canonical JSON of the entry without its own hash."""
    payload = {k: body[k] for k in _FIELDS if k != "hash"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainCheck:
    ok: bool
    entries: int  # entries verified before the first problem (all of them if ok)
    head: str  # hash of the last good entry
    first_bad_seq: int | None = None  # the seq expected at the first bad position
    reason: str = ""


def verify(path: Path) -> ChainCheck:
    """Walk the chain from the start; stop at the first entry that does not fit."""
    expected, prev = 1, GENESIS
    if not path.exists():
        return ChainCheck(True, 0, GENESIS)
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            problem = _problem(line, expected, prev)
            if problem:
                return ChainCheck(False, expected - 1, prev, expected, problem)
            prev = json.loads(line)["hash"]
            expected += 1
    return ChainCheck(True, expected - 1, prev)


def _problem(line: str, expected: int, prev: str) -> str:
    try:
        body = json.loads(line)
    except ValueError:
        return "not valid JSON"
    if not isinstance(body, dict) or sorted(body) != sorted(_FIELDS):
        return "wrong fields"
    if body["seq"] != expected:
        return f"seq {body['seq']!r} where {expected} was expected (entry deleted or moved)"
    if body["prev_hash"] != prev:
        return "prev_hash does not match the previous entry"
    if body["hash"] != entry_hash(body):
        return "hash does not match the entry's content (entry edited)"
    return ""


class AuditChain:
    """The single appender for one chain file."""

    _open_paths: ClassVar[set[Path]] = set()

    def __init__(self, path: Path, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        resolved = path.resolve()
        if resolved in AuditChain._open_paths:
            raise RuntimeError(f"{path} already has an appender in this process")
        check = verify(path)
        if not check.ok:
            raise ValueError(f"refusing to append to a broken chain: seq {check.first_bad_seq}: "
                             f"{check.reason}")  # fmt: skip
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self._now = resolved, now
        self.seq, self.head = check.entries, check.head
        self._handle = path.open("a", encoding="utf-8")
        AuditChain._open_paths.add(resolved)

    def append(self, call_id: str, verdict_hash: str) -> int:
        """Append one entry, flushed to the OS before returning; returns its seq."""
        body: dict[str, Any] = {
            "seq": self.seq + 1,
            "ts": self._now().astimezone(UTC).isoformat(),
            "call_id": call_id,
            "verdict_hash": verdict_hash,
            "prev_hash": self.head,
        }
        body["hash"] = entry_hash({**body, "hash": ""})
        line = json.dumps({k: body[k] for k in _FIELDS}, separators=(",", ":"), ensure_ascii=False)
        self._handle.write(line + "\n")
        self._handle.flush()
        self.seq, self.head = body["seq"], body["hash"]
        return self.seq

    def seqs_by_verdict_hash(self) -> dict[str, int]:
        """verdict_hash -> seq for every entry, so crash recovery never chains a verdict twice.
        The chain was verified on open, so every line parses."""
        result: dict[str, int] = {}
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                body = json.loads(line)
                result.setdefault(body["verdict_hash"], body["seq"])
        return result

    def __enter__(self) -> "AuditChain":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.close()
        AuditChain._open_paths.discard(self.path)
