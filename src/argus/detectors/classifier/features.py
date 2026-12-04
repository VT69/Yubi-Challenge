"""Turn windows and TF-IDF features.

A window is one agent turn plus the customer turn just before it: most semantic policies are
about what the agent said, but POL-04 (a reply to an injection) and POL-05 (a reply to a
vulnerability cue) are only visible with the customer's words as context. Agent and context
text get separate vectorizers, so "police" from the customer is a different feature from
"police" from the agent.

Text is the redacted `matching` view (DEC-20): de-obfuscated, lower-cased, and with PII already
replaced by tokens, so the vocabulary stored in the model artifact never contains PII (S8).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer

from argus.normalize.enrich import NormalizedCall

AGENT, CONTEXT = 0, 1


@dataclass(frozen=True, slots=True)
class Window:
    call_index: int
    turn_idx: int  # the agent turn this window scores
    agent_text: str
    context_text: str


def call_windows(call: NormalizedCall, call_index: int = 0) -> list[Window]:
    """One window per agent turn, in turn order."""
    windows = []
    previous_customer = ""
    for turn in call.turns:
        text = turn.text.matching.text
        if turn.turn.speaker == "customer":
            previous_customer = text
            continue
        windows.append(Window(call_index, turn.turn.idx, text, previous_customer))
        previous_customer = ""  # context is only the customer turn *just* before
    return windows


def all_windows(calls: Iterable[NormalizedCall]) -> list[Window]:
    return [w for index, call in enumerate(calls) for w in call_windows(call, index)]


def _vectorizers(prefix: str, column: int) -> list[tuple[str, TfidfVectorizer, int]]:
    return [
        (
            f"{prefix}_word",
            TfidfVectorizer(
                analyzer="word", ngram_range=(1, 2), sublinear_tf=True, min_df=2,
                max_features=20_000, dtype=np.float64,
            ),
            column,
        ),
        (
            f"{prefix}_char",
            TfidfVectorizer(
                analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2,
                max_features=40_000, dtype=np.float64,
            ),
            column,
        ),
    ]  # fmt: skip


def new_featurizer() -> ColumnTransformer:
    """Word (1-2) and char_wb (3-5) TF-IDF, sublinear tf, for agent text and context text.
    Fitting is deterministic: no randomness anywhere in TF-IDF."""
    return ColumnTransformer(_vectorizers("agent", AGENT) + _vectorizers("context", CONTEXT))


def as_matrix(windows: Sequence[Window]) -> np.ndarray[Any, np.dtype[np.object_]]:
    """The two text columns ColumnTransformer selects by index."""
    table = np.empty((len(windows), 2), dtype=object)
    for row, window in enumerate(windows):
        table[row, AGENT] = window.agent_text
        table[row, CONTEXT] = window.context_text
    return table
