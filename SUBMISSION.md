# Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification

### Candidate Name
Vaibhav Tiwari

### Institution & Roll Identifier
Vellore Institute of Technology | 23BAI10108

### GitHub Repository Link
https://github.com/VT69/Yubi-Challenge

### Target Commit Hash
[TO FILL]

## 1. Problem Definition

Lending voice agents make about 100,000 calls a day; each needs one auditable verdict (PASS,
VIOLATION or NEEDS_REVIEW) with evidence. Some rules are hard facts (calling hours, consent,
verification before disclosure); others need language understanding (threats, abuse).

## 2. Solution Approach with usecase

What a compliance officer gets:

1. Policies in a versioned YAML pack they own; every finding cites policy@version.
2. Hard invariants checked on structured events, final: no model overrules them.
3. Semantic policies scored and calibrated; doubtful calls queued by severity × uncertainty;
   a detector error never passes a call.
4. CRITICAL alerts quoting the turn, e.g. a balance disclosed to a spouse before
   verification.
5. Every verdict hash-chained, so later edits are detectable.

**Trade-off:** a missed threat is a breach, but a flood of reviews makes auditing useless. So
CRITICAL heads keep a recall guarantee, others a review budget; ML convicts only where
held-out precision is proven.

## 3. User Interface Design wherever applicable

`make run` writes a self-contained `out/report.html`: verdicts, per-policy precision/recall,
latency, ranked review queue, invariant test status, chain check. The CLI also audits,
benchmarks, tunes and verifies chains.

## 4. System Architecture & Technical Approach

JSONL → validation → normalization (PII redaction, spoken amounts,
timezones) → partition by borrower → cascade: Tier 0 rules and temporal monitors, Tier 1
lexicons, Tier 2 TF-IDF + logistic regression with isotonic calibration, optional
escalate-only LLM judge → SQLite, idempotent.

CRITICAL heads: τ_low = s₍ₖ₎, the k-th smallest calibration-positive score, k = ⌊α(n+1)⌋, so
P(s ≥ τ_low) ≥ 1 − α. Others: τ_low just above the (⌊0.01·n⌋+1)-th highest clean score.
Verdict = max over findings in the order PASS < NEEDS_REVIEW < VIOLATION, so adding a finding
never lowers it.

## 5. Invariants, Concurrency & Edge Conditions

Property-based tests prove S1–S10: conservation under faults, fail-closed, monotonicity,
invariants over ML, determinism across worker counts, replay idempotency, verbatim evidence,
no PII at rest, tamper-evident chain, held-out recall floor (Wilson bound ≥ 0.90).
Concurrency: one writer per partition, bounded queues, timeouts, retries, dead letters. Edge
tests: window boundaries, unknown zones, invalid UTF-8, injection.

## 6. Empirical Benchmarks & Performance Metrics

One `argus bench` run (`out/bench.json`), 2-core AMD EPYC 7763, Python 3.12.3. Main set: seed
3700, 2,000 calls (A–C plus held-out D), 50.9% violating.

- **Latency per call:** p50 10.6 ms, p95 21.3 ms, p99 33.3 ms.
- **Throughput** (with storage): 63.5 calls/s on 1 worker, 79.9 on 2: 55× the 1.16/s average,
  5× a ~12/s peak.
- **Invariants:** INV-01…07 caught recall 100%, in-distribution and held-out; hybrid INV-08
  65.8% → 22.5%; zero false VIOLATIONs.
- **Semantic held-out gap:** POL-01 100% → 97.2%, POL-02 76.8% → 28.0%, POL-03 61.9% → 39.4%;
  ECE 0.002–0.050.
- **Realistic held-out** (seed 3730, 4,000 D calls, 4.3% violating): NEEDS_REVIEW 32.6%
  [31.1, 34.0]; 89 VIOLATIONs, all correct; 17 of 171 violating calls passed (abuse 13,
  misrepresentation 3, INV-08 1).
- **Realistic familiar** (seed 3735, A–C, 4.6%): NEEDS_REVIEW 34.6%; 4 of 183 passed.
- **Clean** (seed 3740, 2,000 D calls): NEEDS_REVIEW 33.5%, zero false VIOLATIONs.
- `make run` wall time: [TO FILL].

## 7. Trade-Off Analysis & Scalability Limits

Operating-point rule: a recall floor where a miss is a breach (threats, injection leaks), a
review budget elsewhere (≤1% of clean calibration calls per head). It cut realistic review
from 97.6% to 32.6%, at the recall cost shown above.

Review stays high: the threat head flags 10.5% under its recall floor; the abuse head's 1%
budget becomes 17.8% on unseen phrasing. Lexicon features chosen on family C alone made the
threat head a lexicon proxy (recall 1.00 on C, 0.02 on D): rejected, not tuned on D. Heads
below the held-out precision floor never convict. Data is synthetic; at 10× load the limits
are reviewers, LLM spend and the single SQLite writer.

## 8. AI Assistance Audit Log

- **Tools:** Claude Code (Anthropic) assisted in writing the code and tests, working from my task prompts under rules I set (read-only git, decisions logged in `docs/DECISIONS.md`).
- **My role:** architecture, policy design, the binding decisions (the precision floor for
  automatic conviction, the held-out recall floor), reviewing every diff, committing.
- **One error in depth:** measuring held-out recall, one call kept a valid Aadhaar in its
  "redacted" text ("reads386907242987"). The PII finder bounded numbers by non-word
  characters, so digits glued to a word were invisible. Numbers are now bounded by non-digits,
  with a regression test.
- **Others caught:** a bad byte crashing an audit, a lost ack counted as a duplicate, Wilson bounds off at 0 and n, ECE measured on calibration data.
