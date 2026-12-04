"""In-memory sinks (DEC-04): the engine's test doubles. `argus audit` uses the SQLite
repository (DEC-58)."""

from argus.domain.models import CallMeta, CallVerdict, DeadLetter


class InMemoryVerdictSink:
    def __init__(self) -> None:
        self._by_key: dict[tuple[str, str, str], CallVerdict] = {}

    def put(self, verdict: CallVerdict, meta: CallMeta) -> bool:
        key = (verdict.call_id, verdict.input_hash, verdict.engine_version)
        if key in self._by_key:
            return False
        self._by_key[key] = verdict
        return True

    def get(self, call_id: str, input_hash: str, engine_version: str) -> CallVerdict | None:
        return self._by_key.get((call_id, input_hash, engine_version))

    def verdicts(self) -> list[CallVerdict]:
        """Every stored verdict, sorted by call_id (insertion order depends on scheduling)."""
        return sorted(self._by_key.values(), key=lambda v: (v.call_id, v.input_hash))


class InMemoryDeadLetterSink:
    def __init__(self) -> None:
        self.letters: list[DeadLetter] = []

    def put(self, letter: DeadLetter) -> None:
        self.letters.append(letter)
