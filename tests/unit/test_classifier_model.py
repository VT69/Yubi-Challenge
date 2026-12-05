"""Tier 2 model: a small real training run, artifact integrity and the detector."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from argus.cli import _labelled
from argus.detectors.classifier.artifacts import write_artifacts
from argus.detectors.classifier.detector import ClassifierDetector
from argus.detectors.classifier.features import Window
from argus.detectors.classifier.model import (
    MODEL_FILE,
    THRESHOLDS_FILE,
    CallScore,
    TrainedModel,
    best_per_call,
    load_model,
)
from argus.detectors.classifier.train import HeadSpec, LabelledCall, evaluate, fit, predictions
from argus.detectors.classifier.train import thresholds as compute_thresholds
from argus.domain.enums import FindingKind, Tier
from argus.errors import ModelIntegrityError, TrainingError
from argus.policies.loader import load_pack
from argus.policies.registry import PolicyRegistry
from argus.policies.schema import ClassifierPolicy

pytestmark = pytest.mark.unit

PACK = load_pack(Path("policies/lending_v1.yaml"))


def loose_pack() -> PolicyRegistry:
    """The real pack with alpha = 0.25, so 300 calibration calls have enough positives."""
    policies = [
        p.model_copy(update={"alpha": 0.25}) if isinstance(p, ClassifierPolicy) else p
        for p in PACK.values()
    ]
    return PolicyRegistry(PACK.name, PACK.version, policies)


SMALL = loose_pack()
SPECS = [
    HeadSpec(
        p.id,
        p.version,
        p.head,
        p.alpha,
        p.review_budget,
        p.precision_floor,
        p.tau_low_rule,
        p.clean_review_budget,
    )
    for p in sorted(SMALL.values(), key=lambda p: p.id)
    if isinstance(p, ClassifierPolicy)
]


@pytest.fixture(scope="module")
def data() -> dict[str, list[LabelledCall]]:
    return {
        "train": _labelled(SMALL, 300, ("A", "B"), 1000),
        "calibration": _labelled(SMALL, 300, ("C",), 2000),
        "evaluation": _labelled(SMALL, 120, ("D",), 3000),
    }


@pytest.fixture(scope="module")
def model(data: dict[str, list[LabelledCall]]) -> TrainedModel:
    return fit(data["train"], data["calibration"], SPECS, seed=1000)


@pytest.fixture(scope="module")
def artifact_dir(
    tmp_path_factory: pytest.TempPathFactory,
    model: TrainedModel,
    data: dict[str, list[LabelledCall]],
) -> Path:
    directory = tmp_path_factory.mktemp("models")
    cuts = compute_thresholds(model, data["calibration"], SPECS)
    metrics = {"C": evaluate(model, data["calibration"], cuts)}
    write_artifacts(model, directory, cuts, metrics, {"datasets": {}})
    return directory


def test_thresholds_are_valid_for_every_head(
    model: TrainedModel, data: dict[str, list[LabelledCall]]
) -> None:
    cuts = compute_thresholds(model, data["calibration"], SPECS)
    assert sorted(cuts) == [s.policy_id for s in SPECS]
    for cut in cuts.values():
        assert 0.0 <= cut["tau_low"] <= cut["tau_high"] <= 1.0
        if cut["tau_low_rule"] == "conformal_recall":
            assert cut["k"] >= 1
        else:  # DEC-70: the budget holds on the clean calibration calls it was set on
            assert cut["k"] is None
            assert cut["calibration_clean_flag_rate"] <= cut["clean_review_budget"]
    assert {c["tau_low_rule"] for c in cuts.values()} == {"conformal_recall", "clean_review_budget"}


def test_calibration_maps_are_monotone(model: TrainedModel) -> None:
    grid = np.linspace(-20.0, 20.0, 2001)
    for pid, head in model.heads.items():
        (calibrated,) = head.calibrated_classifiers_
        (isotonic,) = calibrated.calibrators
        mapped = isotonic.predict(grid)
        assert np.all(np.diff(mapped) >= 0), pid
        assert mapped.min() >= 0.0 and mapped.max() <= 1.0


def test_retraining_with_the_same_seed_gives_identical_predictions(
    model: TrainedModel, data: dict[str, list[LabelledCall]]
) -> None:
    again = fit(data["train"], data["calibration"], SPECS, seed=1000)
    calls = [c.call for c in data["evaluation"]]
    assert np.array_equal(predictions(model, calls), predictions(again, calls))


def test_too_few_calibration_positives_is_a_clear_error(
    model: TrainedModel, data: dict[str, list[LabelledCall]]
) -> None:
    strict = [replace(s, alpha=0.001) for s in SPECS]
    with pytest.raises(TrainingError, match="POL-01: conformal threshold needs at least 999"):
        compute_thresholds(model, data["calibration"], strict)


def test_a_head_without_positives_cannot_be_trained(data: dict[str, list[LabelledCall]]) -> None:
    negatives = [LabelledCall(c.call, frozenset()) for c in data["train"]]
    with pytest.raises(TrainingError, match="training windows need at least 5 of each class"):
        fit(negatives, data["calibration"], SPECS[:1], seed=1000)


def test_artifact_loads_only_with_a_matching_sha256(artifact_dir: Path, tmp_path: Path) -> None:
    model, _ = load_model(artifact_dir)
    assert set(model.heads) == {s.policy_id for s in SPECS}
    for name in (MODEL_FILE, THRESHOLDS_FILE, "MODEL_CARD.md"):
        (tmp_path / name).write_bytes((artifact_dir / name).read_bytes())
    blob = bytearray((tmp_path / MODEL_FILE).read_bytes())
    blob[len(blob) // 2] ^= 0xFF  # one flipped byte
    (tmp_path / MODEL_FILE).write_bytes(bytes(blob))
    with pytest.raises(ModelIntegrityError, match="does not match"):
        load_model(tmp_path)
    (tmp_path / MODEL_FILE).unlink()
    with pytest.raises(ModelIntegrityError, match="missing model artifact"):
        load_model(tmp_path)


def test_detector_gives_one_scored_tier2_finding_per_head(
    artifact_dir: Path, data: dict[str, list[LabelledCall]]
) -> None:
    detector = ClassifierDetector.load(artifact_dir, SMALL)
    calls = [c.call for c in data["evaluation"][:20]]
    batches = detector.detect_batch(calls)
    assert len(batches) == len(calls)
    for call, findings in zip(calls, batches, strict=True):
        assert [f.policy_id for f in findings] == [s.policy_id for s in SPECS]
        for finding in findings:
            assert finding.tier is Tier.CLASSIFIER and finding.kind is FindingKind.VIOLATION
            assert 0.0 <= finding.confidence <= 1.0
            span = finding.evidence
            assert span is not None
            assert call.record.turns[span.turn_idx].speaker == "agent"
            assert call.record.turns[span.turn_idx].text == span.quote
    assert set(detector.thresholds) == {s.policy_id for s in SPECS}


def test_detector_refuses_an_artifact_trained_for_other_pack_values(artifact_dir: Path) -> None:
    with pytest.raises(ModelIntegrityError, match="trained for"):
        ClassifierDetector.load(artifact_dir, PACK)  # PACK's alphas differ from SMALL's
    meta = json.loads((artifact_dir / THRESHOLDS_FILE).read_text())
    assert meta["model_sha256"] and meta["scikit_learn"]


def test_a_call_scores_its_best_window_and_points_at_it() -> None:
    """DEC-24: decide() takes the max over findings, so the call-level score is the max window."""
    windows = [Window(0, 0, "", ""), Window(0, 2, "", ""), Window(0, 4, "", ""),
               Window(2, 1, "", "")]  # fmt: skip
    probabilities = {"POL-01": np.array([0.2, 0.9, 0.4, 0.3])}
    assert best_per_call(3, windows, probabilities) == [
        {"POL-01": CallScore(0.9, 2)},
        {"POL-01": CallScore(0.0, None)},  # a call with no agent turn scores 0, no evidence
        {"POL-01": CallScore(0.3, 1)},
    ]
