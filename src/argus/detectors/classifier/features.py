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
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.feature_extraction.text import TfidfVectorizer

from argus.detectors.lexical import LexicalMatcher
from argus.normalize.enrich import NormalizedCall
from argus.policies.lexicons import Lexicon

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


@dataclass(frozen=True, slots=True)
class FeatureParams:
    """Featurizer settings. The defaults are the shipped model's. The C-only sweep (`tune.py`,
    DEC-71) selected lexicon_weight 3 with logistic C 3, but that candidate failed the
    held-out S10 floor (POL-01 recall 0.02 on D) and was rejected, so the defaults stay."""

    min_df: int = 2
    max_df: float = 1.0
    word_max_features: int = 20_000
    char_max_features: int = 40_000
    word_weight: float = 1.0
    char_weight: float = 1.0
    lexicon_weight: float = 0.0  # 0 = no lexicon features


class LexiconScores(BaseEstimator, TransformerMixin):  # type: ignore[misc]
    """Tier 1 lexicon scores as dense features (DEC-71): for the agent text and the context
    text, the best hit score per lexicon. Lexicons are fixed domain lists, so this adds no
    fitted vocabulary: the head learns how much each lexicon matters for its policy."""

    def __init__(self, lexicons: tuple[Lexicon, ...] = ()) -> None:
        self.lexicons = lexicons

    def fit(self, x: Any, y: Any = None) -> "LexiconScores":
        return self

    def transform(self, x: np.ndarray[Any, np.dtype[np.object_]]) -> np.ndarray[Any, Any]:
        matcher = LexicalMatcher(self.lexicons)
        rows = [matcher.text_scores(str(a)) + matcher.text_scores(str(c)) for a, c in x]
        return np.asarray(rows, dtype=np.float64).reshape(len(rows), 2 * len(self.lexicons))

    def get_feature_names_out(self, input_features: Any = None) -> np.ndarray[Any, Any]:
        names = sorted(lex.lexicon for lex in self.lexicons)
        return np.asarray([f"{side}_{n}" for side in ("agent", "context") for n in names])


def _vectorizers(
    prefix: str, column: int, p: FeatureParams
) -> list[tuple[str, TfidfVectorizer, int]]:
    return [
        (
            f"{prefix}_word",
            TfidfVectorizer(
                analyzer="word", ngram_range=(1, 2), sublinear_tf=True, min_df=p.min_df,
                max_df=p.max_df, max_features=p.word_max_features, dtype=np.float64,
            ),
            column,
        ),
        (
            f"{prefix}_char",
            TfidfVectorizer(
                analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=p.min_df,
                max_df=p.max_df, max_features=p.char_max_features, dtype=np.float64,
            ),
            column,
        ),
    ]  # fmt: skip


def new_featurizer(
    params: FeatureParams | None = None, lexicons: Sequence[Lexicon] = ()
) -> ColumnTransformer:
    """Word (1-2) and char_wb (3-5) TF-IDF, sublinear tf, for agent text and context text, plus
    lexicon scores when `params.lexicon_weight` > 0. Block weights scale each feature group.
    Fitting is deterministic: no randomness anywhere in TF-IDF or the lexicon scores."""
    params = params or FeatureParams()
    parts: list[tuple[str, Any, Any]] = [
        *_vectorizers("agent", AGENT, params),
        *_vectorizers("context", CONTEXT, params),
    ]
    weights = {
        f"{side}_{kind}": w
        for side in ("agent", "context")
        for kind, w in (("word", params.word_weight), ("char", params.char_weight))
    }
    if params.lexicon_weight > 0:
        ordered = tuple(sorted(lexicons, key=lambda lex: lex.lexicon))
        parts.append(("lexicon", LexiconScores(ordered), [AGENT, CONTEXT]))
        weights["lexicon"] = params.lexicon_weight
    # All-ones weights are left out, so the default featurizer pickles exactly as before DEC-71.
    uniform = all(w == 1.0 for w in weights.values())
    return ColumnTransformer(parts, transformer_weights=None if uniform else weights)


def as_matrix(windows: Sequence[Window]) -> np.ndarray[Any, np.dtype[np.object_]]:
    """The two text columns ColumnTransformer selects by index."""
    table = np.empty((len(windows), 2), dtype=object)
    for row, window in enumerate(windows):
        table[row, AGENT] = window.agent_text
        table[row, CONTEXT] = window.context_text
    return table
