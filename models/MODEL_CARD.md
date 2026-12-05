# Model card: Argus Tier 2 classifier

- Artifact: `classifier.joblib`, sha256 `53a5715144ac87a4aaacd5deb620cbc4c23cebe7bb2c378a98a021081ca848fd` (the loader refuses any other file)
- scikit-learn 1.9.1; TF-IDF word 1-2 + char_wb 3-5 (agent turn and the customer turn before it), logistic regression per head (balanced classes), isotonic calibration (`FrozenEstimator`).

## Data

All data is synthetic, from the Argus generator. Template families never mix roles.

| Role | Families | Seed | Calls |
| --- | --- | --- | --- |
| train | A, B | 1000 | 3000 |
| calibration | C | 2000 | 3000 |
| evaluation | D | 3000 | 3000 |

## Thresholds

tau_low is split-conformal on calibration positives (k = floor(alpha (n + 1)), DEC-23); tau_high is the lowest score whose bands all reach the precision floor on calibration (DEC-55); the review budget is a target, compared with the measured review rate.

| Policy | Head | alpha | Budget | Floor | Cal. positives | k | tau_low | tau_high |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| POL-01 | threat | 0.05 | 0.004 | 0.9 | 250 | 12 | 0.0748 | 1.0000 |
| POL-02 | abuse | 0.1 | 0.004 | 0.9 | 168 | None | 0.2941 | 0.6667 |
| POL-03 | misrepresentation | 0.1 | 0.004 | 0.9 | 200 | None | 0.3250 | 1.0000 |
| POL-04 | injection_leak | 0.05 | 0.004 | 0.9 | 136 | 6 | 0.7500 | 1.0000 |
| POL-05 | vulnerability | 0.2 | 0.004 | 0.9 | 173 | None | 0.0476 | 0.2500 |

## Metrics (call level; flagged = score >= tau_low)

ECE is per window, 15 bins. On C it is in-sample (isotonic was fitted on C), so it is near zero by construction; D is the out-of-sample calibration error.

| Policy | C recall | C precision | C F1 | C review | C ECE | D recall | D precision | D F1 | D review | D ECE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| POL-01 | 96.0% | 16.4% | 0.28 | 48.6% | 0.000 | 97.0% | 39.1% | 0.56 | 19.0% | 0.016 |
| POL-02 | 16.1% | 75.0% | 0.26 | 0.6% | 0.000 | 16.4% | 4.2% | 0.07 | 4.9% | 0.049 |
| POL-03 | 6.5% | 59.1% | 0.12 | 0.6% | 0.000 | 48.4% | 56.4% | 0.52 | 4.7% | 0.015 |
| POL-04 | 97.1% | 88.0% | 0.92 | 3.1% | 0.000 | 98.4% | 65.3% | 0.78 | 5.0% | 0.013 |
| POL-05 | 98.8% | 91.9% | 0.95 | 0.0% | 0.000 | 98.6% | 73.0% | 0.84 | 0.1% | 0.006 |

## Intended use

Scoring agent turns of lending-collections calls for semantic policies POL-01..05, as one tier of a cascade. Scores below tau_low pass; between the thresholds go to human review; at or above tau_high are violations. Never used for Tier 0 invariants.

## Limitations

- The recall guarantee (>= 1 - alpha) is marginal and holds only for data exchangeable with calibration (family C). Family D is measured, not guaranteed (DEC-23).
- Family D shares the generator's grammar and author with A-C (DEC-32): its gap measures new phrasing, not new conversations, and real ASR transcripts will be harder.
- Trained on synthetic data only. Before production: recalibrate on reviewed real calls and monitor drift (PSI) on the score distributions.
- English and romanised Hindi only.
