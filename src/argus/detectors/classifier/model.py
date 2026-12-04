"""The trained model: a featurizer plus one calibrated head per policy, and its artifact files.

`classifier.joblib` is a pickle, and loading a pickle runs code. So the loader hashes the file
first and refuses it unless the sha256 matches the one recorded in `thresholds.json` at training
time (ModelIntegrityError). Only then is it unpickled.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from argus.detectors.classifier.features import Window, all_windows, as_matrix
from argus.errors import ModelIntegrityError
from argus.normalize.enrich import NormalizedCall

MODEL_FILE = "classifier.joblib"
THRESHOLDS_FILE = "thresholds.json"
CARD_FILE = "MODEL_CARD.md"
FORMAT = 1
FloatArray = np.ndarray[Any, np.dtype[np.float64]]


@dataclass(frozen=True, slots=True)
class CallScore:
    """A call's score for one head: the max over its windows (DEC-24), and where it was."""

    score: float
    turn_idx: int | None  # the agent turn of the best window; None if the call has none


@dataclass(frozen=True, slots=True)
class TrainedModel:
    featurizer: Any  # sklearn ColumnTransformer (untyped library, DEC-33)
    heads: Mapping[str, Any]  # policy id -> CalibratedClassifierCV

    def window_probabilities(
        self, calls: Sequence[NormalizedCall]
    ) -> tuple[list[Window], dict[str, FloatArray]]:
        windows = all_windows(calls)
        if not windows:
            return windows, {pid: np.zeros(0) for pid in self.heads}
        features = self.featurizer.transform(as_matrix(windows))
        return windows, {
            pid: np.asarray(head.predict_proba(features)[:, 1], dtype=np.float64)
            for pid, head in sorted(self.heads.items())
        }

    def call_scores(self, calls: Sequence[NormalizedCall]) -> list[dict[str, CallScore]]:
        """Batch inference: calibrated call-level scores per policy, in call order."""
        windows, probabilities = self.window_probabilities(calls)
        return best_per_call(len(calls), windows, probabilities)


def best_per_call(
    n_calls: int, windows: Sequence[Window], probabilities: Mapping[str, FloatArray]
) -> list[dict[str, CallScore]]:
    """Each call's highest window score per head (DEC-24); the first window wins ties."""
    best: list[dict[str, CallScore]] = [
        {pid: CallScore(0.0, None) for pid in probabilities} for _ in range(n_calls)
    ]
    for pid, column in probabilities.items():
        for window, value in zip(windows, column.tolist(), strict=True):
            current = best[window.call_index][pid]
            if current.turn_idx is None or value > current.score:
                best[window.call_index][pid] = CallScore(float(value), window.turn_idx)
    return best


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def save_model(model: TrainedModel, directory: Path) -> str:
    """Write classifier.joblib and return its sha256."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MODEL_FILE
    payload = {"format": FORMAT, "featurizer": model.featurizer, "heads": dict(model.heads)}
    joblib.dump(payload, path, compress=3)
    return sha256_of(path)


def read_thresholds(directory: Path) -> dict[str, Any]:
    try:
        data = json.loads((directory / THRESHOLDS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelIntegrityError(f"cannot read {directory / THRESHOLDS_FILE}: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelIntegrityError(f"{THRESHOLDS_FILE} must be a JSON object")
    return data


def load_model(directory: Path) -> tuple[TrainedModel, dict[str, Any]]:
    """Verify the artifact's sha256 against thresholds.json, then load it."""
    meta = read_thresholds(directory)
    path = directory / MODEL_FILE
    expected = meta.get("model_sha256")
    if not path.is_file():
        raise ModelIntegrityError(f"missing model artifact {path}: run `argus train`")
    actual = sha256_of(path)
    if actual != expected:
        raise ModelIntegrityError(
            f"{path} sha256 {actual[:12]}... does not match thresholds.json "
            f"({str(expected)[:12]}...): refusing to load it"
        )
    payload = joblib.load(path)
    if not isinstance(payload, dict) or payload.get("format") != FORMAT:
        raise ModelIntegrityError(f"{path} has an unknown format")
    return TrainedModel(payload["featurizer"], payload["heads"]), meta
