"""Typed wrapper around pyahocorasick (DEC-33): the only module that touches the untyped API."""

from collections.abc import Iterator, Sequence

import ahocorasick


class PhraseAutomaton:
    """Multi-pattern matcher: one pass over a text finds every occurrence of every key,
    in O(len(text) + matches), however many keys there are."""

    def __init__(self, keys: Sequence[str]) -> None:
        self._lengths = [len(key) for key in keys]
        self._automaton = ahocorasick.Automaton() if keys else None
        if self._automaton is not None:
            for index, key in enumerate(keys):
                self._automaton.add_word(key, index)
            self._automaton.make_automaton()

    def find(self, text: str) -> Iterator[tuple[int, int, int]]:
        """(start, end, key index) for every occurrence, overlapping ones included."""
        if self._automaton is None or not text:
            return
        for last, index in self._automaton.iter(text):
            key_index = int(index)
            end = int(last) + 1
            yield end - self._lengths[key_index], end, key_index
