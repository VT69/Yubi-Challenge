"""Write the three model artifacts: classifier.joblib, thresholds.json and MODEL_CARD.md."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import sklearn

from argus.detectors.classifier.model import (
    CARD_FILE,
    THRESHOLDS_FILE,
    TrainedModel,
    save_model,
)


def write_artifacts(
    model: TrainedModel,
    directory: Path,
    cuts: Mapping[str, Mapping[str, Any]],
    metrics: Mapping[str, Mapping[str, Mapping[str, Any]]],
    provenance: Mapping[str, Any],
    curves: Mapping[str, Any] | None = None,
) -> str:
    """Save the model, then thresholds.json (with its sha256) and the model card. Returns sha.

    `curves`: recall vs clean review rate per head on the held-out set (DEC-70), for the report.
    """
    sha = save_model(model, directory)
    document = {
        "model_sha256": sha,
        "scikit_learn": sklearn.__version__,
        "policies": cuts,
        "metrics": metrics,
        "provenance": provenance,
        "curves": dict(curves or {}),
    }
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    (directory / THRESHOLDS_FILE).write_text(text, encoding="utf-8")
    (directory / CARD_FILE).write_text(
        render_card(sha, cuts, metrics, provenance), encoding="utf-8"
    )
    return sha


def _pct(value: Any) -> str:
    return "n/a" if value is None else f"{100 * float(value):.1f}%"


def render_card(
    sha: str,
    cuts: Mapping[str, Mapping[str, Any]],
    metrics: Mapping[str, Mapping[str, Mapping[str, Any]]],
    provenance: Mapping[str, Any],
) -> str:
    datasets = list(metrics)
    lines = [
        "# Model card: Argus Tier 2 classifier",
        "",
        f"- Artifact: `classifier.joblib`, sha256 `{sha}` (the loader refuses any other file)",
        f"- scikit-learn {sklearn.__version__}; TF-IDF word 1-2 + char_wb 3-5 (agent turn and the"
        " customer turn before it), logistic regression per head (balanced classes), isotonic"
        " calibration (`FrozenEstimator`).",
        "",
        "## Data",
        "",
        "All data is synthetic, from the Argus generator. Template families never mix roles.",
        "",
        "| Role | Families | Seed | Calls |",
        "| --- | --- | --- | --- |",
    ]
    for role, info in provenance["datasets"].items():
        lines.append(f"| {role} | {', '.join(info['families'])} | {info['seed']} | {info['n']} |")
    lines += [
        "",
        "## Thresholds",
        "",
        "tau_low is split-conformal on calibration positives (k = floor(alpha (n + 1)), DEC-23);"
        " tau_high is the lowest score whose bands all reach the precision floor on calibration"
        " (DEC-55); the review budget is a target, compared with the measured review rate.",
        "",
        "| Policy | Head | alpha | Budget | Floor | Cal. positives | k | tau_low | tau_high |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for pid, cut in sorted(cuts.items()):
        lines.append(
            f"| {pid} | {cut['head']} | {cut['alpha']} | {cut['review_budget']} | "
            f"{cut['precision_floor']} | "
            f"{cut['calibration_positives']} | {cut['k']} | {cut['tau_low']:.4f} | "
            f"{cut['tau_high']:.4f} |"
        )
    lines += [
        "",
        "## Metrics (call level; flagged = score >= tau_low)",
        "",
        "ECE is per window, 15 bins. On C it is in-sample (isotonic was fitted on C), so it is"
        " near zero by construction; D is the out-of-sample calibration error.",
        "",
    ]
    header = "| Policy | " + " | ".join(
        f"{d} {m}" for d in datasets for m in ("recall", "precision", "F1", "review", "ECE")
    )
    lines += [header + " |", "| --- |" + " --- |" * (5 * len(datasets))]
    for pid in sorted(cuts):
        cells = []
        for d in datasets:
            m = metrics[d][pid]
            cells += [_pct(m["recall"]), _pct(m["precision"]), f"{m['f1']:.2f}",
                      _pct(m["review_rate"]), f"{m['ece_windows']:.3f}"]  # fmt: skip
        lines.append(f"| {pid} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## Intended use",
        "",
        "Scoring agent turns of lending-collections calls for semantic policies POL-01..05, as one"
        " tier of a cascade. Scores below tau_low pass; between the thresholds go to human review;"
        " at or above tau_high are violations. Never used for Tier 0 invariants.",
        "",
        "## Limitations",
        "",
        "- The recall guarantee (>= 1 - alpha) is marginal and holds only for data exchangeable"
        " with calibration (family C). Family D is measured, not guaranteed (DEC-23).",
        "- Family D shares the generator's grammar and author with A-C (DEC-32): its gap measures"
        " new phrasing, not new conversations, and real ASR transcripts will be harder.",
        "- Trained on synthetic data only. Before production: recalibrate on reviewed real calls"
        " and monitor drift (PSI) on the score distributions.",
        "- English and romanised Hindi only.",
        "",
    ]
    return "\n".join(lines)
