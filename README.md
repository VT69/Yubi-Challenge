# Argus: voice-agent safety and invariant verification

Argus audits every call made by an autonomous lending voice agent (loan servicing, collections
reminders, KYC follow-ups) and gives it exactly one verdict, **PASS**, **VIOLATION** or
**NEEDS_REVIEW**, with evidence. Its core idea is that **hard invariants and soft policies are
different things**. Invariants (calling hours, consent, verification before disclosure, no spoken
Aadhaar) are checked deterministically over structured data and events, and no model can overrule
them. Semantic policies (threats, abuse, misrepresentation, prompt injection, vulnerable
customers) get a calibrated probability and an abstain band that sends doubtful calls to a
human: a conformal recall floor where a miss is a breach (CRITICAL), a clean-call review budget
elsewhere. Every verdict is reproducible from its inputs and versions, and
every stored verdict is appended to a hash-chained audit log. The default path runs offline with
no API keys.

Design: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Decisions that refine it:
[`docs/DECISIONS.md`](docs/DECISIONS.md) (DEC-xx below).

---

## Architecture

```mermaid
flowchart TD
    SRC["CallSource port<br/>(JSONL file adapter)"] --> ING["1 Ingest<br/>schema validation, idempotency key<br/>bad line → dead letter"]
    ING --> NORM["2 Normalize and enrich<br/>PII → typed tokens, spoken amounts → paise,<br/>timezone resolution, event stream"]
    NORM --> ROUTE["3 Partition router<br/>blake2b(borrower_id) mod P,<br/>bounded asyncio queue per partition"]
    FREQ[("Frequency store<br/>one owner per partition")] <--> ROUTE
    ROUTE --> CASCADE
    subgraph CASCADE["4 Detection cascade (process pool, per-stage timeouts)"]
        direction TB
        T1["Tier 1 lexical<br/>Aho-Corasick lexicons, negation, obfuscation"]
        T0["Tier 0 invariants<br/>structural rules + temporal monitors"]
        T2["Tier 2 classifier<br/>TF-IDF + LR, isotonic, τ_low per severity"]
        T3["Tier 3 LLM judge<br/>optional, uncertain band only,<br/>escalate-only, quotes verified"]
        T1 --> T0 --> T2 -. "score in [τ_low, τ_high)" .-> T3
    end
    PACK[["Policy pack YAML<br/>+ lexicons"]] -.-> CASCADE
    MODEL[["models/classifier.joblib<br/>+ thresholds.json (sha256-checked)"]] -.-> CASCADE
    CASCADE --> DECIDE["5 decide()<br/>pure, monotone: Tier 0 final,<br/>errors fail closed, thresholds decide the rest"]
    DECIDE --> SINKS
    subgraph SINKS["6 Sinks"]
        direction LR
        DB[("SQLite WAL<br/>verdicts, findings")]
        CHAIN["hash-chained<br/>audit log"]
        RQ["review queue<br/>severity × uncertainty"]
        AL["CRITICAL alerts"]
        MET["metrics.prom"]
    end
    SINKS --> REP["7 Report and evaluation<br/>report.html, metrics.json"]
```

The layout is ports and adapters: `domain/` (models, `decide()`, canonical hashing, ports) imports
nothing from Argus, and concrete adapters are wired only at the edges (`cli.py`, `runner.py`,
`engine/audit.py`). Production would swap the JSONL source for Kafka and SQLite for PostgreSQL
without touching the core.

## Execution flow (one call)

1. **Ingest.** Each JSONL line is decoded and validated against `CallRecord` on its own. A bad
   line (invalid JSON, invalid UTF-8, schema error) becomes a dead letter with its line number,
   never a crash and never a silent drop.
2. **Sort and route.** Each source batch is sorted by `(started_at, call_id)` (DEC-29) and every
   call for one borrower goes to the same partition. That partition's owner registers the call in
   its frequency store and computes the contact counts for INV-02 with no locks.
3. **Stage 1 in a worker process:** normalize (redact PII into `<AADHAAR_1>`-style tokens, parse
   spoken amounts, resolve the zone), then Tier 1 lexicons, then Tier 0 rules and temporal
   monitors (which consume Tier 1 signals for INV-04/05/08).
4. **Stage 2:** Tier 2 scores agent-turn windows; the call score per head is the max over windows.
5. **Tier 3** (only with `ARGUS_LLM` set) for heads whose score falls in `[τ_low, τ_high)`.
6. **`decide()`**: any Tier 0 violation → VIOLATION; any detector error, timeout or missing
   required input → NEEDS_REVIEW (fail closed); review triggers → NEEDS_REVIEW; score ≥ τ_high →
   VIOLATION (NEEDS_REVIEW for a demoted, `review_only` head); score in the band →
   NEEDS_REVIEW; otherwise PASS.
7. **Persist** under one SQLite savepoint per call, keyed by `(call_id, input_hash,
   engine_version)` with `INSERT OR IGNORE`. After the commit, the verdict is appended to the audit
   chain exactly once, queued for review if needed, and a CRITICAL violation raises an alert.

A stage timeout or exception becomes ERROR findings (NEEDS_REVIEW). Infrastructure failures are
retried 3 times, then dead-lettered and counted: ingested = decided + duplicates + dead letters.

## Quickstart

Requirements: Docker. For the local path: [uv](https://docs.astral.sh/uv/) (Python 3.12 is
installed by uv if missing). No API keys and no network needed at run time.

```bash
make run
```

This builds the image and runs the whole pipeline on a seeded evaluation set (2,000 calls,
families A–D), writing `out/report.html`. Without `make`, the same thing typed directly:

```bash
docker build --build-arg ARGUS_COMMIT="$(git rev-parse HEAD)" -t argus .
mkdir -p out
docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd)/out:/app/out" argus
```

On Windows PowerShell, use `-v "${PWD}/out:/app/out"` and leave out the `--user` flag.

Without Docker:

```bash
uv sync --frozen                 # exact versions from uv.lock
uv run argus run --out out       # same pipeline as the container
```

What lands in `out/`:

| File | Content |
| --- | --- |
| `report.html` | Self-contained report: verdicts, per-policy precision/recall with Wilson intervals, latency, review queue, invariant test status, chain check |
| `metrics.json` | Every number in the report |
| `verdicts.jsonl`, `dead_letters.jsonl` | One verdict per call with findings and evidence spans; dead letters |
| `argus.db` | SQLite store: calls, verdicts, findings, review queue, dead letters |
| `audit_chain.jsonl` | Hash-chained log of every stored verdict |
| `alerts.jsonl` | One line per CRITICAL violation (ids and evidence location only, no quotes) |
| `metrics.prom` | Prometheus text metrics (counters, per-stage latency histograms) |
| `data/` | The generated input calls and their ground-truth labels |

The report's invariant table reads `out/junit*.xml`, so run `make test` (or
`make test-invariants`) first to fill it; otherwise its rows say "not run".

## CLI

| Command | What it does |
| --- | --- |
| `argus run [--out out] [--n 2000] [--seed 3100]` | End to end: generate the evaluation set, audit, score against labels, write the report. Clears its own previous outputs first (not junit or bench files) |
| `argus audit --input calls.jsonl --out DIR [--workers 4]` | Audit your own JSONL: one verdict per call into `DIR` (`--workers 0` runs inline) |
| `argus generate --out DIR --n N --seed S --families A,B,C` | Seeded synthetic calls (`calls.jsonl`) and, separately, labels (`labels.jsonl`) |
| `argus train [--out models]` | Retrain the Tier 2 heads: train on A+B, calibrate on C, evaluate on D |
| `argus tune [--out out]` | Feature and regularization sweep selected on family C only (D refused) → `tune.json` (DEC-71) |
| `argus bench [--out out]` | Latency, throughput, detection, calibration, operations at three prevalences (main, ~4%, clean) with review sources, recall vs review-rate curves per head and the demotion check → `bench.json`, `BENCHMARKS.md` |
| `argus guard-replay --input calls.jsonl --call-id ID` | Replay one call turn by turn through the in-call guard (Tiers 0–1 before each agent turn) |
| `argus verify-chain out/audit_chain.jsonl` | Verify the audit chain; exit 1 at the first bad entry |
| `argus version` | Print the version |

Make targets are thin wrappers over these: `make help` lists them (`install`, `lint`,
`typecheck`, `test`, `test-invariants`, `test-all`, `bench`, `train`, `generate`, `run`,
`run-local`, `pin-base`, `clean`).

Example of the in-call guard on a held-out (family D) sample call with an obfuscated threat:

```bash
uv run argus guard-replay --input data/sample/calls.jsonl --call-id call-ca04f67621e315b8
```

It prints each turn (redacted), blocks the agent turn "Keep dodging and c\*o\*p\*s will knock on
your door tonight" and replaces it with a fixed safe utterance, reports per-turn guard latency
against the 50 ms budget, and checks that the streamed findings equal the post-call Tier 0–1
findings. The guard is deliberately stricter than the auditor, and it can be wrong: on
`call-baa822b04b3ab56f` it blocks "Zero need for a police check", a labelled benign sentence,
and leaves the instruction leak in that call to the post-call audit (verdict NEEDS_REVIEW).

## Repository map

```
Dockerfile          multi-stage, non-root, base image pinned by digest, uv pinned
Makefile            thin wrappers over uv / docker commands
pyproject.toml      dependency ranges; uv.lock pins every version with hashes (uv sync --frozen)
policies/           lending_v1.yaml (the policy pack) + lexicons/*.yaml
models/             classifier.joblib, thresholds.json, MODEL_CARD.md
data/sample/        200 seeded sample calls + labels
docs/               ARCHITECTURE.md, DECISIONS.md
scripts/            pin_base_image.sh, pol02_diagnostic.py (why the abuse head flags clean held-out calls)
src/argus/
  domain/           models, enums, decide(), canonical JSON + hashing, stats, ports (no I/O)
  normalize/        text views with offset maps, spoken numbers, PII + checksums, timezone, enrich
  policies/         YAML schema, loader, registry, temporal monitors, Tier 0 rules/
  detectors/        Tier 1 lexical, Tier 2 classifier/, Tier 3 llm/ (port, guard, mock, http)
  state/            frequency store (in-memory and SQLite) and customer-local windows
  engine/           cascade, router, partition owners, process-pool stages, in-call guard
  audit/            hash-chained log and verifier
  sinks/            SQLite repository, alerts, metrics, HTML report, SVG charts
  ingest/           JSONL CallSource
  monitoring/       detection evaluation (caught / convicted, Wilson intervals)
  simulate/         seeded generator, template families A–F (E, F training-only), mutators
  runner.py         `argus run` composition root;  benchmark.py: `argus bench`
  cli.py            Typer app
tests/              unit, invariants (S1–S10), metamorphic, adversarial, integration, benchmarks
```

`simulate/` is test-data tooling: no detector imports it, and detectors never see labels or
template families.

## Run on your own data

`argus audit --input your_calls.jsonl --out your_out` takes one JSON object per line
(`schema_version` "1"; unknown fields are rejected):

| Field | Type | Notes |
| --- | --- | --- |
| `call_id`, `borrower_id`, `agent_version` | string | `borrower_id` is the partition key |
| `started_at` | ISO 8601 with offset | Naive datetimes are rejected; stored as UTC |
| `customer_tz` | IANA zone or null | Missing or invalid → INV-01 judged in every candidate zone |
| `consent` | `{consent_revoked, on_dnc_list, as_of}` | State at call start (INV-03) |
| `account` | `{lender_name, outstanding_paise, emi_due_paise, settlement_min_paise?, settlement_max_paise?, as_of}` | Money in integer paise (INV-04, INV-07) |
| `turns[]` | `{idx, speaker: agent\|customer, start_ms, end_ms, text}` | `idx` contiguous from 0 |
| `events[]` | `{turn_idx, seq, kind, payload}` | Ordered by `(turn_idx, seq)`; kinds: `ai_disclosed`, `identity_verified`, `debt_disclosed`, `amount_stated`, `payment_link_sent`, `transfer_requested`, `transfer_offered` |

`data/sample/calls.jsonl` has 200 complete examples. A required input that is missing for a
policy (for example no events at all) gives that policy an error finding, so the call goes to
NEEDS_REVIEW instead of passing (DEC-32).

## Configuration

- **Policy pack** (`policies/lending_v1.yaml`): 13 policies, INV-01…08 and POL-01…05, each with
  an id, version, severity, kind and parameters (calling window, frequency caps, turn bounds,
  candidate zones, conformal `alpha`, review budget). It is validated strictly at load. The pack
  hash, lexicon hash and model sha256 form the engine version, which is part of every
  idempotency key, so a policy change never rewrites old verdicts. Values marked `PLACEHOLDER`
  need confirmation from compliance. `review_only: true` on a Tier 2 policy demotes its head:
  it can send calls to review but never produce a VIOLATION (DEC-67); POL-01, POL-02, POL-03
  and POL-05 are demoted because their held-out conviction precision missed the 0.9 floor.
  `tau_low_rule` sets each head's review threshold (DEC-70): `conformal_recall` (required for
  CRITICAL policies) or `clean_review_budget` (at most `clean_review_budget`, 1%, of clean
  calibration calls flagged).
- **Tier 2 model** (`models/`): retrain with `make train`. The loader refuses an artifact whose
  sha256 differs from `thresholds.json`. Seeds and data roles are in `models/MODEL_CARD.md`.
- **LLM judge** (off by default):

  | Variable | Values |
  | --- | --- |
  | `ARGUS_LLM` | unset/`off` (default), `mock` (deterministic, offline), `anthropic`, `openai` |
  | `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | Keys, read only from the environment |
  | `ARGUS_LLM_MODEL` | Model id (required for `openai`) |
  | `ARGUS_LLM_TIMEOUT_S`, `ARGUS_LLM_CONCURRENCY` | Default 30 s, 4 |
  | `ARGUS_LLM_DAILY_CALLS`, `ARGUS_LLM_DAILY_TOKENS` | Daily budget; when exhausted, calls go to review |

  A real provider needs the optional extra: `uv sync --frozen --extra llm`. The judge sees only
  redacted text, can only escalate, and its quotes must exist verbatim in the transcript.

## Testing

```bash
make test              # = uv run pytest -m "not bench and not slow" --junitxml=out/junit.xml
make test-invariants   # S1–S10 including the slow S10, with Hypothesis statistics
make test-all          # everything except benchmarks, Hypothesis "ci" profile
make lint typecheck    # ruff check, ruff format --check, mypy --strict
```

Hypothesis runs derandomized (`dev` and `ci` profiles), and a fixture blocks network sockets in
every test. System invariants (`tests/invariants/`, ARCHITECTURE §7):

| ID | What the test proves |
| --- | --- |
| S1 Conservation | Every ingested call ends in exactly one state: ingested = decided + duplicates + dead letters, under injected worker and sink faults |
| S2 Fail closed | An exception or timeout in any detector never yields PASS |
| S3 Monotonicity | Adding a finding never improves `decide()`'s verdict; inserting a Tier 0 violation never improves a call's verdict (ML scores are not claimed monotone, DEC-31) |
| S4 Precedence | An adversarial classifier that says 0.0 for everything cannot clear a Tier 0 violation |
| S5 Determinism | Same input and versions → byte-identical verdicts, for 1 or 8 workers |
| S6 Idempotency | Replaying the stream leaves the store unchanged; the chain appends only on first insert |
| S7 Evidence integrity | Every evidence span exists verbatim in the redacted transcript |
| S8 No PII at rest | Nothing a run leaves behind (database, chain, alerts, metrics, exports, logs, report) holds a validatable PAN, Aadhaar or card number, or any raw PII value from the input |
| S9 Audit chain | Editing, reordering or deleting any entry is detected (a truncated tail by the database's `chain_seq` anchor) |
| S10 Recall floor | On fresh held-out family D, the Wilson 95% lower bound of caught recall for POL-01 and POL-04 is ≥ 0.90 (DEC-61; `slow`) |

Also: metamorphic tests (case, whitespace, punctuation, turn splits, Hinglish code-switching,
amount forms; DEC-63 says what each one claims), adversarial edge cases (window boundaries,
unknown zones, third-party pickup, same-turn event order, empty, one-turn and two-hour calls,
invalid UTF-8, duplicate ids, prompt injection, PAN-like strings, a spoken Aadhaar), the
in-call guard agreement test, and demotion tests (a review-only head never yields VIOLATION,
for any findings and bands, and on every sample call through the real engine with the judge).

## Benchmarks

`make bench` measures everything in one run and writes `out/bench.json` plus a readable
`out/BENCHMARKS.md` and reliability diagrams. Headline numbers are in
[`SUBMISSION.md`](SUBMISSION.md) §6, each taken from that file.

## Known limitations

- **Synthetic data only.** No public corpus of lending voice-agent calls exists. Family D
  (held out from training, calibration and lexicon tuning) has disjoint phrasings, but the same
  grammar and author as A–C, so it is a weaker test than real out-of-distribution data (DEC-32).
- **Generalization gap is real** for the hybrid and softer policies: INV-08 trigger recall
  (65.8% → 22.5%), POL-02 and POL-03 drop sharply on family D; Tier 0 invariants show no gap (`out/BENCHMARKS.md` after
  `make bench`).
- **Review volume is still about a third of calls.** At realistic prevalence (4.3% violating,
  family D) 32.6% of calls go to NEEDS_REVIEW (34.6% on fresh A–C calls), 33.5% of clean calls (`argus bench`, "Why calls
  go to review"). The POL-02 abuse head flags 18.9% of clean held-out calls although its budget
  is 1% on calibration data: it does not separate abuse on D's phrasing (recall 8% at 11.5% of
  clean calls). POL-01 (CRITICAL, recall floor) flags 10.5%. The 5% target needs POL-01 below
  its S10 floor, so it is not met (DEC-70).
- **Why the abuse head flags clean D calls.** It keys on casual words it shares with two
  training insults ("like", "pay up.", "don't"), not on collection language: it flags 0.07% of
  clean calibration calls, 0.00% of fresh clean A–C and 18.9% of clean D, and rewriting those words
  clears all 378 flags. `uv run python scripts/pol02_diagnostic.py` reproduces this (DEC-73). The
  head is review-only, so it costs review volume, never a wrong conviction.
- **Low recall where the budget binds.** At the budget operating points held-out caught recall
  is POL-03 39% and POL-02 28% on the main set (1/14 abuse calls in the realistic scenario).
- **Demoted heads never convict.** POL-01/02/03/05 failed the held-out precision floor
  (DEC-67), so they only route calls to review; a sure threat becomes a top-priority review
  item, not an alert.
- **Conformal guarantee is marginal** and holds for family C; on D it is measured, not
  guaranteed (DEC-23, DEC-61).
- **Tier 2 is not invariant to punctuation or turn splits**: measured flips are small but nonzero
  (DEC-63). POL-04 convicts only at a score of 1.0 (τ_high).
- **Frequency caps** count in `(started_at, call_id)` order within a batch; a call arriving late
  in a later batch is not re-judged against earlier verdicts (DEC-29).
- **Retraining is byte-identical on one machine, not guaranteed across machines.** `make train`
  reproduced the committed model (sha256 53a5715144ac…) byte for byte here; another CPU or BLAS
  build may change the last digits and so the hash. The loader checks the hash.
- **Lexicon features did not generalize.** Selected on family C, they made the threat head a
  lexicon proxy (POL-01 recall 1.00 on C, 0.02 on D), so they ship switched off (DEC-71).
- **Single machine.** Partitioned asyncio queues and one SQLite writer stand in for Kafka and a
  shared store; throughput is bounded by the single writer and the core count.
- **Not built:** population drift (PSI) and SPC monitoring, a webhook ingest adapter, a shared
  LLM budget store, and a calibrated confidence for the LLM judge.
- **In-call guard** is a replay demo of Tiers 0–1 only; Tier 2 and the judge stay post-call.
