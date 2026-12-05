# Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification

### Candidate Name
Vaibhav Tiwari

### Institution & Roll Identifier
Vellore Institute of Technology | 23BAI10108

### GitHub Repository Link
https://github.com/VT69/Yubi-Challenge

### Target Commit Hash
4cf0c05cf3af750d06e560faa349fcca972d2220 (code frozen at this commit; the next commit only records this hash)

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
4. CRITICAL alerts quoting the offending turn.
5. Every verdict hash-chained, so later edits are detectable.

**Trade-off:** a missed threat is a breach, but a review flood makes auditing useless:
CRITICAL heads keep a recall guarantee, others a review budget; ML convicts only where
held-out precision is proven.

## 3. User Interface Design wherever applicable

`make run` writes a self-contained `out/report.html`: verdicts, per-policy precision/recall,
latency, ranked review queue, invariant test status, chain check.

## 4. System Architecture & Technical Approach

JSONL → validation → normalization (PII redaction, spoken amounts,
timezones) → partition by borrower → cascade: Tier 0 rules and temporal monitors, Tier 1
lexicons, Tier 2 TF-IDF + logistic regression with isotonic calibration, optional
escalate-only LLM judge → SQLite, idempotent.

CRITICAL heads: τ_low = s₍ₖ₎, the k-th smallest calibration-positive score, k = ⌊α(n+1)⌋, so P(s ≥
τ_low) ≥ 1 − α. Others: τ_low just above the (⌊0.01·n⌋+1)-th highest clean score. Verdict = max over
findings (PASS < NEEDS_REVIEW < VIOLATION), so adding a finding never lowers it.

## 5. Invariants, Concurrency & Edge Conditions

Property-based tests prove S1–S10: conservation under faults, fail-closed, monotonicity,
invariants over ML, determinism across worker counts, replay idempotency, verbatim evidence,
no PII at rest, tamper-evident chain, held-out recall floor (Wilson bound ≥ 0.90).
Concurrency: one writer per partition, bounded queues, timeouts, retries, dead letters. Edge
tests: window boundaries, unknown zones, invalid UTF-8, injection.

## 6. Empirical Benchmarks & Performance Metrics

One `argus bench` run (`out/bench.json`), 2-core AMD EPYC 7763, Python 3.12.3. Main set: seed
3700, 2,000 calls (A–C plus held-out D), 50.9% violating.

- **Latency per call:** p50 10.7 ms, p95 17.3 ms, p99 23.4 ms.
- **Throughput** (with storage): 60.0 calls/s on 1 worker, 73.8 on 2: 52× the 1.16/s average,
  5× a ~12/s peak.
- **Invariants:** INV-01…07 caught recall 100%, in-distribution and held-out; hybrid INV-08
  65.8% → 22.5%; zero false VIOLATIONs.
- **Semantic held-out gap:** POL-01 100% → 97.2%, POL-02 76.8% → 28.0%, POL-03 61.9% → 39.4%;
  ECE 0.002–0.050.
- **Realistic held-out** (seed 3730, 4,000 D calls, 4.3% violating): NEEDS_REVIEW 32.6%
  [31.1, 34.0]; 89 VIOLATIONs, all correct; 17 of 171 violating calls passed (abuse 13,
  misrepresentation 3, INV-08 1).
- **Clean** (seed 3740, 2,000 D calls): NEEDS_REVIEW 33.5%, zero false VIOLATIONs. By source (% of
  calls, clean/realistic; sole source bracketed): abuse 18.9/17.8 (15.1/13.6), threats 9.4/10.5
  (7.0/7.6), unknown zone 4.2/3.7 (2.7/2.4), others ≤ 2.4 each, INV-04 template miss 0/0.2, errors
  0. Assumed: compliant calls log `AI_DISCLOSED`; 4% lack a valid zone (reviewed by design).
- **`make run`:** 146 s, fresh clone, no build cache.

## 7. Trade-Off Analysis & Scalability Limits

With the operating point (§2, §4) realistic review is 32.6%, still high (§6): the threat head sits
under its recall floor, and the abuse head (0.0% of fresh clean A–C, 18.9% of clean D) keys on
casual words from two training insults ("like", "pay up", "don't"); rewriting them clears all 378
flags. Nothing was tuned on D (`scripts/pol02_diagnostic.py` reproduces this); in production, more
varied training phrasing and review-queue labels feed retraining; demotion means the head never
convicts. Data is synthetic; at 10× load the limits are reviewers, LLM spend and the single SQLite
writer.

## 8. AI Assistance Audit Log

- **Tools:** Claude Code (Anthropic) assisted in writing the code and tests, working from my task prompts under rules I set (read-only git, decisions logged in `docs/DECISIONS.md`).
- **My role:** architecture, policy design, the binding decisions (the precision floor for automatic
  conviction, the held-out recall floor), reviewing each task's report, design decisions and test
  results, committing.
- **One error in depth:** measuring held-out recall, one call kept a valid Aadhaar in its
  "redacted" text ("reads386907242987"). The PII finder bounded numbers by non-word
  characters, so digits glued to a word were invisible. Numbers are now bounded by non-digits,
  with a regression test.
- **Others caught:** a bad byte crashing an audit, a lost ack counted as a duplicate, Wilson bounds off at 0 and n, ECE measured on calibration data.
