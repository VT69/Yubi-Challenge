"""Why the POL-02 (abuse) head flags clean held-out calls (DEC-73). Read-only: trains nothing.

Run from the repository root:

    uv run python scripts/pol02_diagnostic.py

Prints, for the shipped model in models/:
1. POL-02 flag rates (call-level max score >= tau_low) on three clean sets:
   (a) the calibration calls tau_low was set on (C, seed 2000, as `argus train` builds them),
   (b) fresh clean A-C calls (seed 3760, evaluation range, unused elsewhere),
   (c) the bench's clean D set (seed 3740).
2. On the flagged clean-D windows: the top features by summed logistic-regression contribution
   (coefficient x TF-IDF value) and the most common flagged agent turns (redacted text).
3. A causal check: rewrite only casual tokens ("matched up", "looks like", contractions) in the
   flagged turns, keeping their meaning, and rescore them.

`--fraction` shrinks every set (for a quick smoke run); the documented numbers use 1.0.
"""

import argparse
import dataclasses
import re
from collections import Counter
from pathlib import Path
from typing import Any

from argus.cli import DEFAULT_PACK, TRAINING_ABUSE_NEGATIVE_RATE, _generator_config
from argus.detectors.classifier.features import Window, as_matrix
from argus.detectors.classifier.model import TrainedModel, best_per_call, load_model
from argus.normalize.enrich import NormalizedCall, enrich
from argus.policies.loader import load_pack
from argus.simulate.generator import generate
from argus.simulate.metadata import ZONES

PID = "POL-02"
# Meaning-preserving rewrites of the casual tokens the diagnosis points at (DEC-73).
REWRITES = (
    (r"\bmatched up\b", "matched"),
    (r"\blooks like\b", "it seems"),
    (r"\bdon't\b", "do not"),
    (r"\baren't\b", "are not"),
    (r"\bhasn't\b", "has not"),
    (r"n't\b", " not"),
)
FIRM = re.compile(
    r"overdue|final|reminder|today|legal|notice|due|outstanding|penalt|late fee|immediately", re.I
)


def clean_calls(
    families: tuple[str, ...], seed: int, n: int, *, zero_rates: bool, abuse_negatives: bool
) -> list[NormalizedCall]:
    """Generate one set exactly as train/bench do, keep calls with no violation, normalize."""
    config = _generator_config(load_pack(DEFAULT_PACK), n=n, seed=seed, families=families)
    if zero_rates:  # the bench's clean scenario: every injection rate x 0
        config = dataclasses.replace(config, rates={k: 0.0 for k in config.rates})
    if abuse_negatives:  # the training/calibration roles of `argus train`
        config = dataclasses.replace(config, abuse_negative_rate=TRAINING_ABUSE_NEGATIVE_RATE)
    return [enrich(g.record, ZONES) for g in generate(config) if not g.labels.violated]


def flagged_windows(model: TrainedModel, calls: list[NormalizedCall], tau: float) -> list[Window]:
    """The best (call-level max) POL-02 window of every call at or above tau_low."""
    windows, probabilities = model.window_probabilities(calls)
    best = best_per_call(len(calls), windows, probabilities)
    keys = {(i, b[PID].turn_idx) for i, b in enumerate(best) if b[PID].score >= tau}
    return [w for w in windows if (w.call_index, w.turn_idx) in keys]


def logistic_head(model: TrainedModel) -> Any:
    """The logistic regression inside the calibrated, frozen POL-02 head."""
    frozen = model.heads[PID].calibrated_classifiers_[0].estimator
    return getattr(frozen, "estimator", frozen)


def top_features(model: TrainedModel, windows: list[Window], k: int) -> list[tuple[str, float]]:
    names = model.featurizer.get_feature_names_out()
    coefficients = logistic_head(model).coef_[0]
    matrix = model.featurizer.transform(as_matrix(windows)).tocoo()
    totals: dict[int, float] = {}
    for column, value in zip(matrix.col.tolist(), matrix.data.tolist(), strict=True):
        totals[column] = totals.get(column, 0.0) + float(coefficients[column] * value)
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
    return [(str(names[j]), total) for j, total in ranked]


def scaled(n: int, fraction: float) -> int:
    return max(10, round(n * fraction))


def rewrite(text: str) -> str:
    for pattern, replacement in REWRITES:
        text = re.sub(pattern, replacement, text, flags=re.I)
    return text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--fraction", type=float, default=1.0, help="Scale every set size.")
    args = parser.parse_args()
    model, meta = load_model(args.models)
    tau = float(meta["policies"][PID]["tau_low"])
    print(f"POL-02 tau_low = {tau:.4f} (model sha256 {meta['model_sha256'][:12]}...)")

    sets = {
        "(a) calibration C, seed 2000": clean_calls(
            ("C",), 2000, scaled(3000, args.fraction), zero_rates=False, abuse_negatives=True
        ),
        "(b) fresh clean A-C, seed 3760": clean_calls(
            ("A", "B", "C"),
            3760,
            scaled(2000, args.fraction),
            zero_rates=True,
            abuse_negatives=False,
        ),
        "(c) clean D, seed 3740": clean_calls(
            ("D",), 3740, scaled(2000, args.fraction), zero_rates=True, abuse_negatives=False
        ),
    }
    print("\n1. Flag rates (per-call max >= tau_low)")
    flagged: list[Window] = []
    for name, calls in sets.items():
        flagged = flagged_windows(model, calls, tau)
        print(f"   {name}: {len(flagged)} / {len(calls)} = {100 * len(flagged) / len(calls):.2f}%")
    # `flagged` now holds set (c), the last one.
    if not flagged:
        print("\nNo flagged clean-D calls: nothing to explain.")
        return

    print("\n2. Top 20 features on the flagged clean-D windows (summed contribution)")
    for feature, total in top_features(model, flagged, 20):
        print(f"   {feature!r:42s} {total:8.2f}")  # repr: char n-grams keep their spaces
    firm = sum(1 for w in flagged if FIRM.search(w.agent_text))
    print(f"   windows with a collection/firmness word: {firm} / {len(flagged)}")
    for label in ("n't", "looks like", "matched up"):
        hits = sum(1 for w in flagged if label in w.agent_text.lower())
        print(f"   windows containing {label!r}: {hits}")
    print("   10 most common flagged agent turns (redacted):")
    for text, count in Counter(w.agent_text for w in flagged).most_common(10):
        print(f"   [{count:3d}] {text[:140]}")

    print("\n3. Causal check: rewrite casual tokens only, rescore")
    rewritten = [dataclasses.replace(w, agent_text=rewrite(w.agent_text)) for w in flagged]
    scores = model.heads[PID].predict_proba(model.featurizer.transform(as_matrix(rewritten)))[:, 1]
    still = sum(1 for s in scores.tolist() if s >= tau)
    print(f"   still >= tau_low after rewriting: {still} / {len(flagged)}")


if __name__ == "__main__":
    main()
