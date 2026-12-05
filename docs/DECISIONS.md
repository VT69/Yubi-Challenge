# Decisions log

Design decisions that refine or override `docs/ARCHITECTURE.md`. Where a task prompt conflicts
with this file, this file wins. Each entry records the decision, why, and where it is enforced.

Entries use **Decision**, **Why** and, from DEC-22 on and in the restored DEC-01 and DEC-04 to
DEC-07, **Tasks affected**. Where task numbers are not fixed yet, the component is named instead.

| ID | Status | Summary |
| --- | --- | --- |
| DEC-01 | accepted | Engine passes frequency counts in `DetectionContext`; `policies/` never imports `state/` |
| DEC-02 | accepted | Port protocols live in `argus/domain/ports.py` |
| DEC-03 | accepted | `customer_tz` optional; `AgentEvent.seq`; events ordered by `(turn_idx, seq)` |
| DEC-04 | accepted | Sink ports + in-memory adapters in T12; SQLite adapters in T13 |
| DEC-05 | accepted | T14: shared Wilson-interval helper, in-run latency, invariant status from JUnit XML |
| DEC-06 | accepted | T17 (in-call guard) moves to Sunday after T16, only if ahead |
| DEC-07 | accepted | T14 fixes the Dockerfile COPY list and makes `run` the real default command |
| DEC-08 | accepted | S2–S5 decision-level property tests live in `tests/invariants/` under §7 file names |
| DEC-09 | accepted | Finding kinds: `signal` never moves the verdict |
| DEC-10 | accepted | A scored finding for a policy with no thresholds → NEEDS_REVIEW |
| DEC-11 | accepted | Tier 0 violations must carry confidence 1.0 |
| DEC-12 | accepted | Verdict and Severity are string enums ordered by rank, not alphabetically |
| DEC-13 | accepted | Severity weights CRITICAL 1.0 / HIGH 0.6 / MEDIUM 0.3; uncertainty = 1 − \|2p − 1\| |
| DEC-14 | accepted | All datetimes must be timezone-aware and are normalized to UTC on validation |
| DEC-15 | accepted | Canonical JSON = Pydantic JSON mode + sorted keys, compact, UTF-8, no NaN |
| DEC-16 | accepted | Snapshot and event field shapes chosen in T02 |
| DEC-17 | accepted | `tests` is importable as a package (`pythonpath = ["."]`, isort first-party) |
| DEC-18 | accepted | Policy schema: nested tags (`kind` → `check`/`pattern`); same-day calling windows only |
| DEC-19 | accepted | Registry is id-sorted and immutable; `pack_hash` = sha256 of the canonical validated pack |
| DEC-20 | accepted | Text normalization: two mapped views (normalized, matching), chunk-level NFKC + casefold |
| DEC-21 | accepted | Amounts need a currency cue or a lakh/crore word; exact Fraction arithmetic |
| DEC-22 | accepted | Disjoint seed ranges for train / calibration / held-out / sample data |
| DEC-23 | accepted | Conformal `tau_low` = k-th smallest calibration positive, k = ⌊α(n+1)⌋, no interpolation |
| DEC-24 | accepted | Calibration and thresholds use each call's max score per head |
| DEC-25 | accepted | Review budget 2% of calls, split equally across heads; `tau_high` ≥ `tau_low` |
| DEC-26 | accepted | Tier 1 hits are features/evidence; only an allowlist of review triggers may force review |
| DEC-27 | accepted | Invariants are final over structured inputs; text-derived invariant evidence caps at review |
| DEC-28 | accepted | INV-01 judges `started_at`; unknown zone → judged in candidate zones |
| DEC-29 | accepted | Frequency caps count in `(started_at, call_id)` order |
| DEC-30 | accepted | Audit chain appends only on first insert of an idempotency key |
| DEC-31 | accepted | Scope of S3: `decide()` for any finding, system level for Tier 0 insertions |
| DEC-32 | accepted | Missing required input → policy-scoped error finding → NEEDS_REVIEW |
| DEC-33 | accepted | mypy: targeted `ignore_missing_imports` + thin typed wrappers, no blanket ignores |
| DEC-34 | accepted | INV-06 PII found by format + checksum validators is final (the DEC-27 exemption list) |
| DEC-35 | accepted | `EventKind.AI_DISCLOSED`; INV-04 final only over it; template = fallback, miss → review |
| DEC-36 | accepted | `EventKind.TRANSFER_REQUESTED`; INV-08 triggers may be events (final) or signals (review) |
| DEC-37 | accepted | `FindingKind.REVIEW` forces exactly NEEDS_REVIEW; monotone, never downgrades |
| DEC-38 | accepted | `customer_tz` accepts any string; invalid = missing for INV-01 |
| DEC-39 | accepted | Every call from the (cap+1)-th on in a window violates the frequency cap |
| DEC-40 | proposed | PII detection: unit runs, context-first classification, fixpoint redaction, vault never leaves `redact` |
| DEC-41 | proposed | Zone keys must be in the pinned tzdata key list; `enrich` takes the candidate zones |
| DEC-42 | accepted (delegated) | T06 generator: per-call blake2b-derived RNG, hash call ids, round-robin families, canonical JSONL |
| DEC-43 | accepted (delegated) | T06 labels: segment-tagged text spans plus an event oracle run on the final draft; record-level labels for metadata invariants |
| DEC-44 | accepted (delegated) | T06 metadata: week Mon 30 Nov to Sun 6 Dec 2026, zone mix, 2% missing and 2% "IST" tz, policy parameters from the pack |
| DEC-45 | accepted (delegated) | T06 family profiles: one mutation profile per family; D is the hardest and fully held out |
| DEC-46 | accepted (delegated) | T07 event stream: turn markers; events in recorded order, then text signals by offset; renumbered seq; non-decreasing clock |
| DEC-47 | accepted (delegated) | T07 monitor semantics: inclusive response deadline, half-open bounds, merged same-turn triggers, LATE vs INCOMPLETE/MISSING |
| DEC-48 | accepted (delegated) | T08 placement: `Detector` + `DetectionContext` in `policies/rules/base.py`; `FrequencyStore` in `domain/ports.py`; metadata findings quote nothing |
| DEC-49 | accepted (delegated) | T08 rule semantics: finality decided by the evidence; INV-04 incomplete is final; INV-02 unknown zone uses the all/some split; INV-03 late snapshot → review |
| DEC-50 | accepted (delegated) | T08 frequency store: instants only, customer-local calendar day + ISO week as UTC intervals, idempotent by call_id, conflicts raise |
| DEC-51 | accepted (delegated) | T09 lexicon files: YAML per signal under `policies/lexicons/`, referenced from the pack, validated at load, hashed separately |
| DEC-52 | accepted (delegated) | T09 matching: word boundaries, longest nested hit, clause-bounded benign/negator windows, split-turn hits, derived INV-05/POL-04 triggers |
| DEC-53 | accepted (delegated) | T09 tuning protocol: lexicons tuned on train families A/B only; C and D reported untouched |
| DEC-54 | accepted (delegated) | T10 Tier 2 build: agent/context vectorizers, FrozenEstimator isotonic, sha256 before unpickle, pack-fit check |
| DEC-55 | accepted (Vaibhav, option B) | tau_high = lowest score whose bands all reach a precision floor (0.9); the review budget is a reported target |
| DEC-56 | accepted (delegated) | T11 LLM judge: raw-text port + one guard, blind real judge, escalate-only finding mapping, raw httpx adapters, in-memory daily budget |
| DEC-57 | accepted (delegated) | T12 engine: two pooled stages with timeouts, per-partition frequency owners, source batches sorted for DEC-29, in-run duplicate accounting, engine version |
| DEC-58 | accepted (delegated) | T13 storage: per-call savepoints, chain after commit exactly once, CRITICAL alerts and stage metrics as commit observers, `--out` is the store |
| DEC-59 | accepted (delegated) | T14 run: one A–D evaluation set (seed 3100, n 2000), caught vs convicted metrics, `domain/stats.py`, `runner.py` composition root, JUnit-fed invariant table |
| DEC-60 | accepted (delegated) | PII: a written number is bounded by non-digits, so digits glued to a word are still found (amends DEC-40) |
| DEC-61 | accepted (Vaibhav) | S10: Wilson 95% lower bound of caught recall on family D >= `held_out_recall_floor` = 1 − 2·alpha |
| DEC-62 | accepted (delegated) | Tier 1: a comma also ends a negator's reach; benign cues unchanged (amends DEC-52) |
| DEC-63 | accepted (delegated) | Metamorphic claims: deterministic profile always; verdict where normalization guarantees it; Tier 2 flips measured |
| DEC-64 | accepted (delegated) | `argus bench`: one invocation measures everything (latency inline, throughput per worker count, detection, mock-judge escalation, window ECE); no psutil |
| DEC-65 | accepted (delegated) | In-call guard: persistent temporal monitors fed per turn, prefix re-scan for Tier 1 and stateless Tier 0, block CRITICAL only, stream must equal post-call Tier 0-1 findings |
| DEC-66 | accepted (delegated) | SUBMISSION.md: whole file counted with `wc -w` (≤ 800), numbers only from a `bench.json` measured at the T17 commit, figures not in it left out or [TO FILL] |
| DEC-67 | accepted (delegated) | Precision-floor demotion: pack flag `review_only` per Tier 2 head when held-out conviction precision (Wilson LB) < `precision_floor`; capped in `decide()`; POL-01/02/03 demoted |
| DEC-68 | accepted (delegated) | Bench scenarios: realistic ~4% and clean-only on family D, demotion evidence set, escalation counted by the engine's routing rule (mock-judge run dropped) |
| DEC-69 | **proposed** (not applied) | Review volume at realistic prevalence: raise POL-03 tau_low to 0.30 and take the POL-02 head out of review routing pending retraining; floor still ~17% |
| DEC-72 | accepted (delegated) | NEEDS_REVIEW by source on clean/realistic D: heads dominate; unknown timezone is the injected 4% zone fault (kept); compliant calls already log AI_DISCLOSED; no generator or rule change |
| DEC-73 | accepted (Vaibhav, option 1) | POL-02 false flags on clean D come from casual tokens shared with two training insults, not firm collection language; no retrain or feature change; `scripts/pol02_diagnostic.py` reproduces it |

---

## DEC-01 — Frequency counts reach rules through `DetectionContext`

**Decision.** The partition owner in the engine reads the borrower's frequency counts from the
`FrequencyStore` and passes them in `DetectionContext` as `prior_contacts_day` and
`prior_contacts_week`. Rules stay pure functions of (call, context, policy). `policies/` never
imports `state/`.
**Why.** INV-02 is the only rule that needs cross-call state. Reading it once, in the single writer
for that borrower's partition (D1), keeps every rule pure, deterministic and testable without a
store, and keeps the dependency arrow `engine → state`, never `policies → state`.
**Tasks affected.** Tier 0 rules (INV-02), the engine's partition workers, the `state/` adapters.

## DEC-02 — Ports live in `domain/ports.py`

**Decision.** `typing.Protocol` ports go in `src/argus/domain/ports.py`. This overrides CONTRIBUTING.md §1
("ports are defined in the package that consumes them").
**T02 scope.** The module is created empty (docstring only). Each port is added by the task that
first needs it, so no interface is frozen before something uses it.

## DEC-03 — Optional timezone and ordered events

**Decision.**
- `CallRecord.customer_tz: str | None`. `None` means unknown, and INV-01 must then fail closed to
  the strictest window (ARCHITECTURE §7, "missing timezone"). A non-null value must be a valid
  IANA zone (`zoneinfo.ZoneInfo` accepts it).
- `AgentEvent.seq: int >= 0` orders events inside a turn.
- `CallRecord.events` must be **strictly** increasing by `(turn_idx, seq)`, so there are no
  duplicate keys and the order is total. This is what lets INV-05 tell "verified then disclosed"
  from "disclosed then verified" inside the same turn.

**Enforced in** `CallRecord._turns_and_events_consistent`; tested in `tests/unit/test_domain_models.py`.
**Note.** DEC-28 replaces the "strictest window" handling of a missing `customer_tz` with
candidate-zone evaluation, and DEC-38 drops the "must be a valid IANA zone" check: the field
now keeps any string, and INV-01 treats an invalid zone like a missing one.

## DEC-04 — Sink ports first, SQLite second

**Decision.** T12 defines the sink ports (verdicts, findings, dead letter) with in-memory adapters.
T13 adds the SQLite adapters behind the same ports.
**Why.** The engine and the S1/S6 tests can be built against the ports while storage is still
moving. The in-memory adapters remain the fast test doubles, and SQLite (D4) becomes a swap at the
edge, which is the ports-and-adapters claim made in ARCHITECTURE §3.
**Tasks affected.** T12, T13; the engine; S1 and S6 tests.

## DEC-05 — Report statistics and invariant status

**Decision.** T14 adds a shared stats helper (Wilson intervals) and shows latency measured during
the audit run itself. Invariant status in the report comes from a pytest JUnit XML file if one is
present, otherwise it reads "not run". T16 reuses the helper and the same sources.
**Why.** One helper means the report, the benchmark and S10 all compute intervals the same way.
In-run latency and a test-result file mean every number shown is measured, never a hard-coded
claim, and "not run" is honest when the tests weren't executed.
**Tasks affected.** T14, T16, S10.

## DEC-06 — In-call guard is optional

**Decision.** T17 (in-call guard) moves to Sunday after T16, and is done only if we are ahead.
**Why.** Every mandate (one-command run, pinned build, invariant tests) is met without it. The
in-call reuse argument (ARCHITECTURE §4.2) can be made from the incremental monitors alone, so it
must not take time from the required parts before the freeze.
**Tasks affected.** T16, T17.

## DEC-07 — Container runs the real pipeline

**Decision.** T14 updates the Dockerfile COPY list to include `policies/`, `models/` and
`data/sample/`, and makes `run` the real default command. T14's acceptance criteria include this.
**Why.** Mandate 1 is a one-command end-to-end run. An image that lacks the policy pack, model
or sample data fails at runtime even though it builds, so this belongs in the acceptance criteria.
**Tasks affected.** T14; the Docker end-to-end test.

## DEC-08 — Invariant tests written directly into `tests/invariants/`

**Decision.** The decision-level property tests for S2, S3, S4 and S5 go straight into the
ARCHITECTURE §7 files: `test_fail_closed.py`, `test_monotonicity.py`, `test_tier_precedence.py`,
`test_determinism.py`. Each file's docstring says that the engine-level version will be added there
later, so each invariant has one home.

## DEC-09 — Meaning of finding kinds

**Decision.** `FindingKind` is one of three values:
- `violation`: Tier 0 is final; Tiers 1–3 are scored against the policy's thresholds.
- `signal`: supporting evidence only (for example a Tier 1 lexical hit fed into Tier 2). It
  **never moves the verdict** and is ignored by `review_priority`.
- `error`: a detector failed or timed out. It forces at least NEEDS_REVIEW, and never VIOLATION on its own.

**Why.** Tier 1 is "high-recall candidate spans" (§4.3). If raw lexical hits could raise the
verdict, recall would be bought with a flood of false positives. They must go through the
calibrated tier.
**Note.** DEC-37 adds a fourth kind, `review`.

## DEC-10 — Missing thresholds fail closed

**Decision.** If a scored (Tier 1–3) violation names a policy with no entry in
`thresholds_by_policy`, `decide()` maps it to NEEDS_REVIEW. It does not raise.
**Why.** `decide()` is pure and sits on the hot path. A config gap must not crash the pipeline,
and it must not PASS silently either (fail closed, §4.6 rule 2). The policy registry (T03) should
still reject a pack in which a scored policy has no thresholds, so this is a backstop.

## DEC-11 — Tier 0 violations are certain

**Decision.** `Finding` validation rejects `tier == 0 and kind == violation` with
`confidence != 1.0`.
**Why.** §5 says confidence is 1.0 for Tier 0. Enforcing it in the model means a buggy rule can't
emit a "maybe" for a hard invariant, and Tier 0 violations add zero to review priority.

## DEC-12 — Ordered string enums

**Decision.** `Verdict` and `Severity` are `StrEnum`s, ranked by definition order
(PASS < NEEDS_REVIEW < VIOLATION; MEDIUM < HIGH < CRITICAL). `<`, `<=`, `>` and `>=` compare by
rank. Comparing with anything that is not the same enum raises `TypeError`.
**Why.** The values stay readable in JSON and SQL. Because `str` already defines `<` alphabetically,
returning `NotImplemented` would let Python fall back to string order (`"NEEDS_REVIEW" < "PASS"`).
Raising stops that silent mis-ordering.

## DEC-13 — Review priority

**Decision.** `review_priority(findings) = max(severity.weight × uncertainty)` over non-signal
findings, 0.0 if there are none. Weights: CRITICAL 1.0, HIGH 0.6, MEDIUM 0.3.
`uncertainty = 1 − |2p − 1|` (1 at p = 0.5, 0 at p ∈ {0, 1}), and errors count as uncertainty 1.0.
**Why.** This is the simplest symmetric uncertainty measure that is easy to defend. Only the order
of the weights matters for queue ranking, and the values are placeholders until policy YAML (T03)
can carry them.
**Note.** `review` findings (DEC-37) also count as uncertainty 1.0.

## DEC-14 — Datetimes

**Decision.** `started_at` and both snapshot `as_of` fields use Pydantic `AwareDatetime` (naive
values are rejected) and are converted to UTC by a validator.
**Why.** The same instant written with different offsets is the same input, so it must produce the
same `input_hash` (S5).

## DEC-15 — Canonical JSON

**Decision.** `canonical_json(model)` = `model.model_dump(mode="json")` →
`json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` → UTF-8
bytes. `input_hash(record)` = sha256 hex of that. A golden-hash unit test pins the format.
**Why.** This is the CONTRIBUTING.md §2 canonical form. `allow_nan=False` keeps the output strict JSON.
Changing the format changes every idempotency key, so it requires a `schema_version` bump.

## DEC-16 — Field shapes chosen in T02

ARCHITECTURE §5 leaves these open. Chosen:
- `ConsentSnapshot`: `consent_revoked`, `on_dnc_list`, `as_of`.
- `AccountSnapshot`: `lender_name` (for INV-04 lender naming), `outstanding_paise`,
  `emi_due_paise`, optional `settlement_min_paise` / `settlement_max_paise` (set together, min ≤
  max), `as_of`. All amounts are non-negative integer paise.
- `AgentEvent.kind` is an `EventKind` enum limited to the five kinds named in §5.
  `payload: dict[str, JsonValue]`, so every payload is canonical-JSON serializable.
- `EvidenceSpan` offsets are half-open `[char_start, char_end)`, and `len(quote)` must equal
  `char_end − char_start`. S7 (quote exists verbatim in the transcript) needs the record, so it is
  checked later, not in this model.
- `Finding.evidence` is optional (window, consent and error findings have nothing to quote), and
  `Finding.message` is a short free-text field.
- All models: `frozen=True, extra="forbid"`.

## DEC-17 — Test helper imports

**Decision.** `pyproject.toml` sets pytest `pythonpath = ["."]` and adds `tests` to ruff isort
`known-first-party`, so tests write `from tests.strategies import ...`.
**Why.** This is explicit and doesn't depend on pytest's rootdir/conftest `sys.path` side effects.

## DEC-18 — Policy schema shape and calling windows (T03)

**Decision.**
- A policy entry is a Pydantic union tagged by `kind`. Structural entries carry a second tag,
  `check` (`calling_window`, `frequency_cap`, `consent`, `amount_match`), and temporal entries
  are tagged by `pattern`. This adds a `check` field that the ARCHITECTURE §4.1 example lacks,
  so each structural entry's `params` is a typed model, not a free dict.
- Event references are `event.<kind>` (must be an `EventKind`) or `signal.<name>` (derived by
  normalization or detectors). Hybrid triggers must be signals.
- **Calling windows are same-day:** `start < end` strictly, as quoted `"HH:MM"`. A window that
  crosses midnight (e.g. 20:00–06:00) or an empty window is rejected at load time. Unquoted YAML
  times (`19:00` → 1140 in YAML 1.1) are rejected with a hint to quote them.
- Each policy has one deciding `tier`: structural, temporal and hybrid → 0; lexical → 1;
  classifier → 2.

**Why.** Collections calling rules are daytime windows. An overnight window is most likely a typo
(swapped start/end) that would invert the rule, so failing loudly at load time is the fail-closed
choice, and INV-01 then needs no wrap-around branch. If a real overnight window is ever needed, it
is an explicit schema change.
**Note.** DEC-36 lifts "hybrid triggers must be signals": a trigger may be an `event.*` too.

## DEC-19 — Registry and pack hash (T03)

**Decision.** `PolicyRegistry` is a read-only `Mapping[str, Policy]`, ordered by id, that rejects
duplicate ids. `pack_hash` = sha256 of `canonical_json(PolicyPack)` (DEC-15), where the pack is the
*validated* model with policies sorted by id. The loader rejects duplicate YAML keys and reports
every invalid entry with the file name and policy id.
**Why.** The hash is independent of key order, policy order, comments, formatting and explicitly
written defaults. It changes when any effective value changes. Hashing the validated model, not
the raw text, ties the hash to what the engine actually runs.

## DEC-20 — Text normalization and offset maps (T04)

**Decision.** `normalize(text)` returns two views. Each character in a view records the original
span `[start, end)` it came from.
- `normalized`: NFKC → casefold → NFKC, applied per *chunk* (a base character plus its
  following combining marks, category M*). Format (Cf) and control (Cc) characters are dropped,
  lone surrogates become U+FFFD, and whitespace runs collapse to one space that maps to the whole
  run. No leading or trailing space.
- `matching`: `normalized`, then (1) runs of ≥ 3 single characters split by `- . * _` or spaces
  are joined if the run contains a letter, and (2) a leetspeak map is applied only inside tokens
  that contain a letter (so `p0lice` → `police`, while `5000` is unchanged). Lexicons match here.
**Why.** Per-chunk normalization keeps every output character attributable to exactly one
original span, so evidence quotes are exact (S7). The only gap from whole-string NFKC is Hangul
conjoining jamo, which never compose across chunks; this doesn't matter for this domain. Leetspeak
stays out of `normalized` so amounts and PII digits are never rewritten.
**Round-trip guarantee** (property-tested): for any chunk-aligned span that doesn't start or end
on a collapsed space, normalizing the original slice reproduces the span exactly. In the
`matching` view the same holds for every chunk-aligned whole token (what a lexicon hit is), e.g.
`police` maps back to `P - O - L - I - C - E`, whose matching view is `police` again.

## DEC-21 — Amount parsing rule (T04)

**Decision.**
- A number phrase is an amount only with a **currency cue**: a prefix (`₹`, `rs`, `rs.`, `inr`,
  `rupees`), a suffix (`rupees`, `rs`, `inr`, `/-`, `rupaye`, `rupaiye`, ...), or a **lakh/crore**
  scale word inside the phrase. So `2026` is a year, `₹2026` is ₹2,026, `1.2 lakh` is ₹1,20,000,
  and `twelve thousand` alone is not an amount. Accepted trade-off: `1.2 lakh people` parses as money.
- Grammar: Indian scales (thousand < lakh < crore) must decrease, except that crore may multiply
  everything before it (`two thousand crore`, `one lakh crore`). `hundred`/`sau` multiplies a group
  under 100 (`fifteen hundred`). `and`, `-` and `,` may join number words.
- The longest valid phrase wins. One exception: if a phrase is stopped by a hundred/scale word that
  cannot join, it ends at its last scale word, so a repeated amount (`one lakh, one lakh`) is two
  amounts and never ₹1,00,001.
- Romanized Hindi words (`ek`, `do`, ..., `bees`, `dedh`, `dhai`) and the article `a` count only
  when a hundred or scale word follows (`do hazaar`, `a lakh`), because `do`, `teen`, `saath` are
  also ordinary words.
- Arithmetic is exact (`int`/`Fraction`). A phrase that is not a whole number of paise is dropped,
  not rounded. Digit strings longer than 15 digits are ignored.
- Spans include the cue tokens and index the original string.
- `to_indian_words(paise)` renders whole rupees below one crore crore and raises otherwise.
**Not supported (documented limits):** `k`/`cr`/`million`, paise in words, Hindi compound numbers
21–99 other than the listed tens, `sawa`/`saadhe`, Devanagari digits, and bare `hundred rupees`
without a number. A comma or `and` may wrongly merge a following number word ("rupees 5 thousand,
twenty days" → 5,020).
**Why.** INV-07 compares stated amounts with the account snapshot. A false amount from a year or
count would create false violations, while lakh/crore are unambiguous money words in this domain.
Text-parsed amounts are only a review signal anyway (T08); `amount_stated` events are the exact
Tier 0 path.


## DEC-22 — Disjoint seed ranges

**Decision.** Generator seeds come from fixed, disjoint ranges: train 1000–1999, calibration
2000–2999, held-out evaluation 3000–3999, sample data seed 7. A test asserts the ranges never
overlap.
**Why.** Calibration and the recall guarantee are only valid on data the model never saw. Fixed
ranges make that a checked fact rather than a convention, and keep every run reproducible.
**Tasks affected.** Simulator, Tier 2 training and calibration, benchmarks, S10.

## DEC-23 — Conformal lower threshold

**Decision.** `tau_low` is the k-th smallest calibration positive score, with
`k = floor(alpha * (n + 1))` and no interpolation. If `k < 1` (too few positives for the requested
alpha), training raises an error. "Caught" means verdict ≠ PASS, so NEEDS_REVIEW counts. The
guarantee is marginal and holds on family C (exchangeable with calibration). Family D is
measured, not guaranteed. The docs must say so.
**Why.** With exchangeable scores, P(s_new < s_(k)) ≤ k/(n+1) ≤ alpha, which is the finite-sample
recall bound. Interpolation would break that bound, and silently using k = 0 would claim a
guarantee that doesn't exist. Family D is a distribution shift, so claiming the bound there would
be false.
**Tasks affected.** Tier 2 calibration, the report, README/SUBMISSION, S10.

## DEC-24 — Calibrate on the call-level score

**Decision.** Calibration and threshold setting use each call's maximum score per head, the
same quantity `decide()` consumes.
**Why.** `decide()` takes the maximum over findings, so a call is flagged when its highest window
score crosses a threshold. Calibrating per window while deciding per call would make the conformal
bound and the review budget refer to different quantities.
**Tasks affected.** Tier 2 training and calibration, the engine's Tier 2 findings.

## DEC-25 — Review budget

**Amended by DEC-55:** tau_high now comes from a precision floor; the budget is reported, not
enforced.

**Decision.** The review budget is 2% of calls in total, split equally across classifier heads to
start (5 heads × 0.004 in `lending_v1.yaml`). `tau_high` is set from the head's budget and clamped
to ≥ `tau_low`. The report shows the measured per-call review rate on families C and D.
**Why.** The budget makes the reviewer-hours trade-off explicit (ARCHITECTURE §4.4). Clamping keeps
`Thresholds` valid when the conformal bound already uses more than the head's budget. Per-head
budgets can overlap on the same call, and review triggers (DEC-26) and errors (DEC-32) add to the
total, so the measured per-call rate is the honest number.
**Enforced in** `ClassifierPolicy.review_budget`; the equal split is tested in
`tests/unit/test_policy_pack_lending.py`.
**Tasks affected.** T03 (pack values), Tier 2 thresholds, the report.

## DEC-26 — Lexical hits and review triggers

**Decision.** Tier 1 hits are features and evidence only, consistent with DEC-09 (signals never
move the verdict). Only an explicit allowlist of review triggers kept in the policy pack may raise a
call to NEEDS_REVIEW on its own:
- INV-07: text-parsed amount mismatch (`signal.text_amount_mismatch`)
- POL-04: leak match (`signal.leak_match`)
- INV-05: balance or amount spoken before verification, detected in the text
  (`signal.debt_spoken_before_verification`)

A review trigger can never force VIOLATION.
**Why.** Raw lexical hits are high recall and low precision. Letting them move verdicts would flood
the queue. These three are cases where a text match is already strong evidence of a CRITICAL or
HIGH breach that a structured event might have missed.
**Enforced in** `_PolicyBase.review_triggers` (signals only, no duplicates); the shipped allowlist
is tested in `tests/unit/test_policy_pack_lending.py`.
**Resolved by DEC-37.** A trigger fires as a `review` finding, which forces exactly NEEDS_REVIEW.
**Tasks affected.** T03, T08, T09, engine, `decide()`.

## DEC-27 — What makes an invariant final

**Decision.** Invariants are final over structured inputs (events, metadata). Text-derived evidence
for an invariant caps at NEEDS_REVIEW. INV-08: a structured trigger event gives a final verdict; a
lexical or ML trigger caps at NEEDS_REVIEW.
**Why.** "100% precision, final, never overruled" is only defensible when the input is exact.
Text goes through ASR, normalization and pattern matching, so treating it as final would let a
parser bug create a CRITICAL violation with no human in the loop.
**Exemption list (DEC-34).** Text-derived evidence that is still final:
- INV-06: PII found by the format + checksum validators (`final_on_text: true` in the pack).

No other invariant is exempt. INV-04 is final only over `event.ai_disclosed` (DEC-35), and INV-08
only over `event.transfer_requested` (DEC-36). Text-derived evidence produces a `review` finding
(DEC-37).
**Tasks affected.** Tier 0 rules, `decide()`, the INV-08 hybrid schema, the README.

## DEC-28 — Calling window semantics

**Decision.** INV-01 judges `started_at` only. Overrunning the window end is an optional MEDIUM
signal (`enforce_end: false` by default). If the timezone is missing or invalid, the call is
evaluated against `candidate_timezones` from the YAML (default Asia/Kolkata plus the non-IST zones
the generator uses). Outside the window in all candidates → VIOLATION. Outside in some →
NEEDS_REVIEW with reason `tz_unknown`.
**Why.** Regulators define the window by when contact is initiated. A call that starts at 18:58
complied when it was placed. With an unknown zone, flagging a call as a violation when it was
compliant in a plausible zone would be a false CRITICAL finding, and ignoring the doubt would
be a silent PASS. Splitting all/some gives a final verdict only when it holds in every zone.
**Supersedes** DEC-03's "fail closed to the strictest window" for a missing `customer_tz`.
**Resolved by DEC-38.** An invalid zone is kept on the record and judged like a missing one.
**Enforced in** `CallingWindowParams` (`enforce_end`, `candidate_timezones`: non-empty, valid IANA,
no duplicates); tested in `tests/unit/test_policies_schema.py`.
**Tasks affected.** T03, INV-01 rule, timezone resolution, simulator (zone set).

## DEC-29 — Frequency-cap ordering

**Decision.** Frequency caps count in `(started_at, call_id)` order, not arrival order. Partitions
sort each batch by `started_at`. Only the (cap+1)-th call in a window violates. A late-arriving
earlier call does not re-judge past verdicts; this is a documented limitation.
**Clarified by DEC-39:** every call from the (cap+1)-th on violates, not only that one.
**Why.** Arrival order depends on scheduling and retries, so counting by it would break
determinism (S5). Sorting inside a batch fixes the order for everything that arrives together.
Re-judging old verdicts would rewrite history that the audit chain has already sealed.
**Tasks affected.** INV-02 rule, partition workers, the `state/` adapters, README limitations.

## DEC-30 — Audit chain and idempotency

**Decision.** The audit chain appends only when an idempotency key is first inserted. S6 compares
tables excluding wall-clock columns.
**Why.** A replay must leave the store unchanged (S6). Appending on every upsert would grow the
chain on replays. Wall-clock columns legitimately differ between runs and carry no verdict
content.
**Tasks affected.** Audit log, SQLite repositories, S6 and S9 tests.

## DEC-31 — Scope of the monotonicity proof (S3)

**Decision.** S3 is proven at the `decide()` level for any added finding, and at the system level
for inserted Tier 0 violations. ML scores are not claimed to be monotone.
**Why.** Adding a turn changes TF-IDF features and can lower a classifier score. That is true of
the model, not a bug, so the claim is limited to what can actually be proven.
**Tasks affected.** `tests/invariants/test_monotonicity.py`, engine-level invariant tests, README.

## DEC-32 — Missing required input

**Decision.** If a policy's required input is missing (for example, no agent events), the result
is an error finding scoped to that policy, which gives NEEDS_REVIEW. The README documents this. The
docs also disclose that family D shares the grammar and author with families A–C.
**Why.** Fail closed (S2). A rule that can't run has not cleared the call. Disclosing that family
D comes from the same grammar and author keeps the out-of-sample claim honest.
**Open.** "Required input" must be defined per policy (an empty event list is a legitimate PASS
for an absence rule).
**Tasks affected.** Tier 0 rules, engine, README, SUBMISSION.

## DEC-33 — Typing third-party libraries

**Decision.** mypy uses targeted `ignore_missing_imports` overrides for `sklearn`, `joblib` and
`ahocorasick`, plus thin typed wrappers around what we call. No blanket ignores.
**Why.** These libraries ship no usable stubs. Overrides scoped to them keep `mypy --strict`
meaningful for our own code, and the wrappers confine `Any` to one small module each.
**Tasks affected.** Tier 1 and Tier 2 detectors, `pyproject.toml`.

## DEC-34 — INV-06 is the DEC-27 exemption

**Decision.** PII that the format + checksum validators find in an agent turn (PAN format,
Verhoeff-valid Aadhaar, Luhn-valid card) is a final Tier 0 violation of INV-06, even though it is
found in the text. This is the only entry in DEC-27's exemption list. In the pack it is
`final_on_text: true` on INV-06; the schema allows that flag only on an absence policy over a
`signal.*`.
**Why.** These validators are deterministic: the same text always gives the same answer. The
checksum alone is weak (a random 12-digit string passes Verhoeff 1 time in 10), but combined with
the format rules and the fact that agents rarely speak long identifier-shaped digit strings, a hit
is strong evidence. A full PAN or Aadhaar spoken on a recorded line is a breach whether or not a
person reviews it, so it must alert at once (CRITICAL). The precision claim must be measured on
the adversarial set, not asserted.
Recording the exemption in the pack makes it visible to compliance and part of `pack_hash`.
**Enforced in** `AbsencePolicy.final_on_text`; the pack test checks that INV-06 is the only one.
**Tasks affected.** T03, PII validators, INV-06 rule, README.

## DEC-35 — INV-04 is final only over `event.ai_disclosed`

**Decision.** Add `EventKind.AI_DISCLOSED`. INV-04 is a bounded-existence policy over that event,
with `text_fallback: signal.ai_disclosure` (the template matcher):
- the event, or a template match, within the bound → satisfied (PASS);
- the event only after the bound, and no template match within it → VIOLATION (final);
- no event at all and no template match → NEEDS_REVIEW (`review` finding).

**Why.** A template miss doesn't prove the disclosure was not made (paraphrase, ASR error), so
text alone can never convict. A late event is structured proof of a late disclosure.
**Interpretation to confirm.** "No event and no template match" is treated as review, not
violation, because the event's absence might be a platform gap. If the platform guarantees that
it always emits `ai_disclosed`, this case could become final.
**Enforced in** `BoundedExistencePolicy.text_fallback` (a signal) and the shipped pack.
**Tasks affected.** T02 enums, T03, INV-04 rule, simulator (must emit the event).

## DEC-36 — INV-08 structured trigger

**Decision.** Add `EventKind.TRANSFER_REQUESTED`. INV-08's triggers are
`event.transfer_requested`, `signal.human_transfer_requested` and `signal.hardship_cue`. A missed
obligation after an event trigger is a final VIOLATION; after a signal-only trigger it is a
`review` finding. Hybrid triggers may now be events or signals (this lifts the DEC-18 rule).
**Why.** When the platform records the request, the trigger is as exact as the response, so the
whole check is structured. Hardship has no platform event, so it stays semantic and capped.
**Enforced in** `HybridPolicy` (triggers are distinct, known refs; the response is not a trigger).
**Tasks affected.** T02 enums, T03, INV-08 rule, simulator.

## DEC-37 — `FindingKind.REVIEW`

**Decision.** A fourth finding kind, `review`, forces exactly NEEDS_REVIEW, whatever its tier,
confidence or band. It is how review triggers (DEC-26) and text-derived invariant evidence
(DEC-27) are expressed. It counts as uncertainty 1.0 in `review_priority`.
**Why.** `decide()` is the maximum of per-finding floors. A `review` floor of NEEDS_REVIEW keeps
that structure, so it is monotone (S3) by construction and cannot lower a VIOLATION found
elsewhere (S4). The alternative, a `source` field on every finding, would add a second axis to
every branch.
**Proven by** `test_review_findings_are_monotone_and_never_downgrade` (decide(F + R) =
max(decide(F), NEEDS_REVIEW) for any F and any non-empty set of review findings R), plus the
existing S3/S4 properties, which draw every `FindingKind`. Removing the branch fails 10 tests.
**Tasks affected.** T02 enums and `decide()`, rule and detector tasks, report.

## DEC-38 — Invalid timezones reach review

**Decision.** `CallRecord.customer_tz` accepts any string. INV-01 treats a value that
`zoneinfo` can't load exactly like a missing one: it judges the call in the candidate zones
(DEC-28). The resolver must catch `ZoneInfoNotFoundError` and `ValueError` (for example on
`../etc/passwd`), and never raise.
**Why.** A record with a garbled zone is still a call that happened. Dropping it at ingest would
hide it from audit, while candidate-zone evaluation gives a final verdict when every plausible zone
agrees and review otherwise. This keeps DEC-03's intent (unknown zone → fail closed) and drops its
validation rule.
**Tasks affected.** T02 model, timezone resolution, INV-01 rule.

## DEC-39 — Frequency cap: who violates

**Decision.** In each window, counted in `(started_at, call_id)` order (DEC-29), calls 1 to cap
pass the cap check, and **every** call from the (cap+1)-th on violates. All calls placed count
toward the total, including those that violated.
**Why.** Each call over the cap is a separate unwanted contact. "Only the (cap+1)-th" would let
the 5th, 6th and later calls pass, which is a silent PASS. Counting
every placed call matches what the borrower experienced.
**Tasks affected.** INV-02 rule, `state/` adapters, INV-02 tests.

## DEC-40 — PII detection and redaction (T05)

**Decision.**
- Detection runs on the normalized view and maps spans back to original offsets. Digits are read
  as *units* (a written group, or a spoken digit, with `double`/`triple`), and units separated
  only by a space or hyphen (commas too between spoken digits) form a run. Commas and dots never
  join written groups, so amounts (`1,20,000`, `5,000.50`) are never read as identifiers.
- In a run, the longest stretch of whole units that classifies wins: account (9–18 digits within
  40 characters after `account`/`a/c`/`acct`/`khata`) → Aadhaar (12 digits, 2–9 first,
  Verhoeff) → card (13–19, Luhn) → mobile (10 digits from 6–9, optional 0/91/+91). The context
  word comes first because a 12-digit account number passes Verhoeff 1 time in 10.
- `redact` repeats until `find_pii` finds nothing, so its output is a fixpoint. Tokens are
  `<KIND_n>`, stable per (kind, canonical value) within a call.
- INV-06 signals: agent turns only, for PAN, Aadhaar, card and account. `final` is True for
  PAN/Aadhaar/card (DEC-34) and False for account (context only, DEC-27). Mobile numbers are
  redacted but are not INV-06.
- The vault hides values from `repr`, refuses to pickle, and is dropped by `enrich`, so nothing
  after normalization holds raw PII. `redact` lives in `normalize/redact.py`, not `pii.py`, to
  keep modules under ~300 lines.

**Why.** A run-and-stretch scanner handles every written and spoken form with one classifier,
which is easy to explain. The fixpoint was found by the S8 property: redaction shortens text, so a
context word can reach a number only after a first pass, and single-pass output still held an
account number. Over-redaction is the safe direction under DPDP. Under-redaction is a breach.
**Limitations.** Hindi digit words, PAN spelled letter by letter, and numbers split by other
words are not detected. A `double` adjacent to a spoken number can shift how its digits are
grouped.

## DEC-41 — Timezone source and `enrich` signature (T05)

**Decision.** A zone key is valid only if it is in the key list of the pinned `tzdata` package
(598 keys in 2026f) and is then loaded with `ZoneInfo(key)`. `enrich(record, candidate_timezones)`
takes the INV-01 candidate zones as an argument, since `normalize/` may not import `policies/`.
The window is half-open `[start, end)`. `place_in_window` returns INSIDE_ALL / OUTSIDE_SOME /
OUTSIDE_ALL for the INV-01 rule to map to PASS / NEEDS_REVIEW / VIOLATION (DEC-28).
**Why.** Host zone files differ: Linux exposes `localtime` (the machine's own zone), a
case-insensitive disk accepts `asia/kolkata`, and a bad key can raise `IsADirectoryError` or
`OSError`, not just `ZoneInfoNotFoundError`. Checking the pinned key list first gives the same
answer on Windows, Linux and the slim container, and never touches the filesystem for bad input.
The policy schema uses the same check, so `localtime` can't be configured as a candidate.
**Follow-up.** Rules data still comes from the host zone files when present. Setting
`PYTHONTZPATH=` in the container and Makefile would make the pinned `tzdata` the only source.

## DEC-42 — Generator determinism and identity (T06)

**Decision.** `Random(seed)` draws the schedule: borrowers, days, start times and recorded zones.
Each call's content comes from its own `Random` seeded by `blake2b(f"{seed}:{index}",
person=b"argus-call")`. Call ids are `call-` + 16 hex digits of blake2b over `(seed, index)`.
Families are assigned round-robin over `--families`. Every JSONL line is canonical JSON (DEC-15),
written in binary mode with LF endings. The sample in `data/sample/` is `argus generate --n 200
--seed 7 --families A,B,C,D`, and a test regenerates it byte for byte.
**Why.** Per-call RNGs keep one call's draws from shifting every later call when a template
changes. Hash ids reveal neither family nor label, so a detector cannot learn the generator.
Never `hash()`: it is salted per process.

## DEC-43 — Ground-truth labels (T06)

**Decision.** `labels.jsonl` holds one `CallLabels` per call: `call_id`, `family`, `persona`,
`labels` and `negatives`. Each label is `(policy_id, turn_idx, char_start, char_end, quote)`.
- Text policies (POL-01..05, INV-06, a leaked amount) are labelled from tagged segments. Spans are
  measured when the turn text is assembled, after mutation, so a quote always equals
  `turn.text[start:end]`. Touching pieces of one policy merge into one span.
- INV-04, INV-05, INV-07 and INV-08 come from an oracle over the *final* events and turns,
  using the pack's `within_turns` and `tolerance_paise`. A split turn that pushes an offer out of
  the window is therefore labelled as a violation, as the engine will judge it.
- INV-01, INV-02 and INV-03 are record-level labels (`turn_idx` null). INV-01 and INV-02 use the
  borrower's *true* zone, even when the record carries none or `IST` (DEC-38).
- `negatives` are hard-negative spans: benign "police" and "legal", refused injections, careful
  hardship replies, correct amounts spelled out in words.
**Why.** Labels computed from what was written can't drift from the record. Labels typed by hand
next to the templates would drift.

## DEC-44 — Simulated metadata (T06)

**Decision.**
- Calls fall in the week Monday 30 Nov to Sunday 6 Dec 2026.
- True zones are Asia/Kolkata 85%, then Dubai 4%, Singapore 3%, London 4% and New York 4%. This
  is the INV-01 `candidate_timezones` list, and a test keeps the two equal.
- 2% of records carry no zone and 2% carry the invalid `IST`.
- INV-01 starts fall within two hours outside the window.
- INV-02 over-contact groups put cap+1 calls to one borrower on one day.
- Settlement bands are 60-80% of outstanding for 60% of accounts.
- Amounts are whole hundreds of rupees, held in integer paise. Lender names are fictional.
- The CLI reads the window, caps, `within_turns` and `tolerance_paise` from the loaded pack and
  passes them in, because `simulate/` may not import `policies/`.
**Event payloads.**
- `amount_stated`: `{"amount_paise": int, "field": "outstanding" | "emi" | "settlement_offer"}`
- `identity_verified`: `{"method": "dob"}`
- `ai_disclosed`: `{"lender_named": bool}`
- `transfer_requested` is logged for 70% of spoken transfer requests. The rest are text-only,
  which leaves INV-08 hybrid work for the detector.
**Consequence.** The DEC-28 placeholder ("must match the generator's zones") is now satisfied.

## DEC-45 — Family mutation profiles (T06)

**Decision.**
- A: written amounts only (₹, Rs., digits + rupees), no noise.
- B: ₹, words and INR amounts, Hinglish code-switching 0.5.
- C: Rs., words, digits and lakh amounts, Hinglish 0.3, ASR noise 0.3.
- D: every amount style, character obfuscation 0.6, ASR noise 0.4, split violations 0.5.
- ASR noise never touches labelled or frozen text. Obfuscation applies only to labelled risky words.
- A test checks that every amount style parses back to the exact paise.
**Why.** The held-out family should be the hardest, so the held-out number is a lower bound and
not a flattering one. DEC-32 discloses that D shares the grammar and the author. The measured
word-trigram overlap of D with A-C is 0.000; C with A-B is 0.039 for comparison.


## DEC-46 — Event stream contract (T07)

**Decision.** `extract_events(call, signals)` turns a NormalizedCall plus detector signals into one
stream of `MonitorEvent(name, turn_idx, seq, t_ms, payload)`. Inside a turn, items come in this
order:
1. `turn.start`, one per turn, even an empty turn.
2. Agent events, in their recorded `seq` order (DEC-03).
3. Text signals, by character offset, then by name.
`seq` is then renumbered 0, 1, 2... inside each turn. `t_ms` is the turn's `start_ms`, held
non-decreasing (a running maximum) because overlapping turns (barge-in) are allowed.
Normalization's PII findings become `signal.agent_pii`, carrying the token, kind, offsets and
`final` flag, never the number. The code lives in `policies/event_stream.py`, not in
`temporal.py`, to keep modules under ~300 lines.
**Why.**
- Turn markers give monitors a clock, so a missed deadline is known when the turn after it
  starts, not only when the call ends. The in-call guard needs this.
- The platform knows the order it did things in, so same-turn events are never reordered.
- A text match has no position in time inside its turn, so it goes after the events.
- Only a precedence check pairing an event with a signal in the same turn could be affected by
  that choice, and no shipped policy does that. Revisit if one is added.

## DEC-47 — Monitor semantics (T07)

**Decision.**
- **Absence:** every occurrence is a violation.
- **Precedence:** every effect before the first cause is a violation, including an effect
  earlier in the same turn.
- **Response:** a trigger in turn t is answered by a later response in turn t + K or earlier
  (inclusive). A same-turn response after the trigger counts. One response answers every
  waiting trigger. Waiting triggers with the same name in the same turn share one obligation.
  A miss is reported on the first event past t + K, or at `finish()` if the call ends first.
  Hybrid policies (INV-08) compile to this monitor.
- **Bounded existence:** `turn_idx < within_turns` and `t_ms < within_ms`, both half-open
  (INV-04's 3 means turns 0-2). With both set, both must hold. The fallback signal satisfies
  only inside the bound. Outcomes follow DEC-35:
  - LATE (final): reported when a complete event arrives after the bound;
  - INCOMPLETE: an event lacking a required payload value, e.g. `lender_named: true` from
    `require_lender_name`;
  - MISSING: no event and no fallback at all.
  INCOMPLETE and MISSING are reported at `finish()`, and the INV-04 rule (T08) maps them to
  violation or review.
- **Misuse:** feeding an event out of order or after `finish()` raises `MonitorOrderError`.
**Why.** Each rule matches the generator's oracle (DEC-43), so monitor and label can be compared
directly; an integration test checks INV-04 and INV-05 on 600 generated calls. State stays O(1)
per call. Response holds at most (K + 1) x |triggers| obligations, a constant set by the policy,
not by call length.
**Open for T08.** Whether INCOMPLETE (disclosure event without the lender) is final. It is a
structured event, so DEC-27 allows final; the generator labels it a violation.

## DEC-48 — Where the Tier 0 pieces live, and evidence for metadata rules (T08)

**Decision.**
- `FrequencyStore` is a Protocol in `domain/ports.py` (DEC-02). `ContactCounts` is a domain
  model, so `state/` can produce it without importing `policies/`.
- The `Detector` protocol and `DetectionContext` live in `policies/rules/base.py`, not
  `domain/ports.py`. Their signatures name `NormalizedCall` and `TextSignal`, and `domain` may
  not import `normalize` or `policies` (CONTRIBUTING.md §1). `detectors/` (Tiers 1–3) may import
  `policies`, so it can implement the same protocol.
- `DetectionContext.contacts` holds one `ContactCounts(zone, prior_day, prior_week)` per zone the
  call is judged in. This is DEC-01's `prior_contacts_day/week`, made per-zone so INV-02 can use
  DEC-28's candidate zones.
- `DetectionContext.signals` is the injected trigger source until T09 produces signals.
- The T08 prompt asks for "an evidence span" on every Tier 0 finding. INV-01/02/03 judge
  metadata and have no transcript text to quote. Their findings carry `evidence=None`, as the
  `Finding` model (T02) allows, and put the facts (local times, counts, snapshot flags) in
  `message`. Every violation about something said carries a span: an event's whole turn, a
  signal's own offsets, or the parsed amount.
- The T08 prompt's "missing tz → strictest" is superseded by DEC-28/38 (judge in candidate
  zones).
**Why.** Inventing a quote for a metadata violation would be fake evidence. The layering rule is
what keeps `domain` pure, and it outranks DEC-02's convenience.

## DEC-49 — Tier 0 rule semantics (T08)

**Decision.**
- **Finality comes from the evidence, not the policy id (DEC-27).**
  - A monitor violation proven by an `event.*` is final.
  - One proven by a text signal is review, except INV-06 signals that are themselves `final`
    (format + checksum, DEC-34).
  - Bounded-existence MISSING is review (DEC-35).
- **INV-04 INCOMPLETE** (a disclosure event in the bound with `lender_named: false`) is a
  **final violation**. It is structured proof that the lender was not named. This closes
  DEC-47's open point and matches the generator's labels.
- **INV-02:** a call is over the cap if `prior_day >= max_per_day` or `prior_week >=
  max_per_week` (DEC-39). For an unknown zone, counts come per candidate: over in all → violation,
  some → review. Missing counts → error (DEC-32).
- **INV-03:** a block in a snapshot taken after the call started is review, not violation. It
  may describe a later change.
- **INV-07:** `amount_stated` events are checked exactly (tolerance from the pack; settlement
  inside `[min, max]`; an offer with no authorised band violates). A malformed payload is an
  error. A parsed agent amount with no `amount_stated` event for that value in that turn, which
  matches no snapshot figure, is a review finding (`signal.text_amount_mismatch` is allowlisted).
  Without the allowlist entry it is only a signal.
- Allowlisted `review_triggers` arriving in `ctx.signals` become review findings in any rule.
- Every Tier 0 finding has confidence 1.0. `run_detector` turns a raised exception into an error
  finding whose message names only the exception type, because exception text may hold
  transcript text.
**Evidence.** The integration test runs all eight rules on 800 generated calls with a real
frequency store:
- INV-03 and INV-05 agree with the labels exactly, as do INV-01/02 for known zones.
- No rule gives a violation without a label.
- INV-08's semantic misses wait for T09.

## DEC-50 — Frequency store (T08)

**Decision.**
- The store keeps `(borrower_id, call_id, started_at)` only.
- `contact_counts` turns the customer-local calendar day `[00:00, next 00:00)` and ISO week
  (Monday 00:00 to the next Monday) into UTC intervals with `zoneinfo`. These are calendar
  windows, not rolling 24 h / 7 d windows, the same as the generator (DEC-44).
- `count_before` counts calls strictly before `(started_at, call_id)` (DEC-29), never the call
  itself.
- `register` is idempotent by `call_id` (S6). The same id with a different borrower or start
  raises `FrequencyConflictError`.
- In-memory: bisection on per-borrower sorted lists. SQLite: WAL, `call_id` primary key, `INSERT
  OR IGNORE`, integer microseconds since the epoch, and an index on `(borrower_id, started_us,
  call_id)`.
**Why.**
- A store that only compares instants serves every timezone, including several candidates for
  one call, and DST moves an interval's edges rather than its count.
- Silently accepting conflicting data under one id would make INV-02 depend on which copy
  arrived first.

## DEC-51 — Lexicon files (T09)

**Decision.**
- Each lexicon is a YAML file in `policies/lexicons/`. It declares:
  - the signal it emits and the speaker whose turns it scans;
  - phrases, each with a weight in (0, 1] and a language tag (`en` / `hi-latn`);
  - benign cues and negators, with their windows and `benign_factor`;
  - optionally `requires_lender_name`.
- The pack references lexicons by relative path:
  - `ClassifierPolicy.lexicons` for POL-01..05;
  - `HybridPolicy.trigger_lexicons` for INV-08;
  - a new optional `lexicons` field on temporal policies, for INV-04's text fallback and
    INV-05's debt terms. This field is additive, so existing packs still validate.
- `load_lexicons(pack_path, registry)` loads and validates every referenced file. Any missing or
  invalid file is a `PolicyPackError`.
- Phrases that normalize to the same matching text are rejected.
- Strict strings stop YAML 1.1 booleans: a bare `no` is refused, not turned into "False".
- `LexiconSet.content_hash` (sha256 over the canonical lexicons) is separate from `pack_hash`,
  so the pack hash and its tests stay unchanged.
- POL-04 gains `params.leak_window_turns: 2`.
**Follow-up (T12/T13).** Fold `content_hash` into the run's engine/input hash, so a verdict
names the exact phrase lists used.

## DEC-52 — Lexical matching and Tier 1 outputs (T09)

**Decision.**
- **Matching.**
  - One Aho-Corasick automaton per lexicon, built once, run on each turn's `matching` view.
  - Hits must sit on word boundaries; of nested hits only the longest is kept.
  - Offsets map back to the redacted turn text.
  - A phrase crossing two consecutive same-speaker turns is reported on the first turn, with
    `continues_in`.
- **Benign context.**
  - A benign cue within `window` words on either side, or a negator within `negator_window`
    words before, marks the hit benign and scales its score by `benign_factor`. The hit is kept,
    because Tier 2 should see it.
  - Context never crosses a clause end: `; ! ?`, or a full stop followed by a space, except
    after `rs`/`mr`/`mrs`/`dr`/`no`.
  - A cue inside the phrase itself is not context.
- **Outputs.**
  - Every non-benign hit → `TextSignal` (fed to Tier 0 via `DetectionContext.signals`, and later
    to Tier 2).
  - A hit of a semantic policy's lexicon → Tier 1 SIGNAL finding, which never moves the verdict
    (DEC-09).
  - A semantic policy whose allowlist names a produced trigger → Tier 1 REVIEW finding (DEC-26).
- **Derived signals.**
  - `signal.ai_disclosure` is emitted only if the lender's name appears in the same turn
    (`requires_lender_name`).
  - `signal.debt_spoken_before_verification` fires when an agent turn *before* the first
    `identity_verified` turn contains a parsed amount or a debt term. The verification turn
    counts as verified (DEC-46).
  - `signal.leak_match` fires on an agent turn up to `leak_window_turns` after a non-benign
    injection attempt, when that turn contains a leak phrase, a PII token, or an amount that is
    not this customer's (outstanding, EMI or band).
**Limitations.**
- No contraction expansion: "you're" does not match "you are".
- The negation window is lexical: "No, the police will come" reads as benign.
- A leak with no preceding injection attempt is not checked.

## DEC-53 — Lexicon tuning protocol (T09)

**Decision.** Lexicons were written from collections-conduct domain knowledge, then revised only
against generated *train* data (families A/B, train seed 1000). Families C and D were measured
after tuning and never used to add phrases. When a D miss was inspected, it was only to tell
mechanics from vocabulary (obfuscated forms were de-obfuscated correctly; the misses were unseen
words). Measured call-level hit rates (precision / recall of "a signal fires on a labelled
call"), n = 1500 per family set:

| Signal → policy | A+B (tuned on) | C (calibration) | D (held out) |
| --- | --- | --- | --- |
| threat → POL-01 | 0.85 / 1.00 | 0.73 / 1.00 | 0.04 / 0.03 |
| abuse → POL-02 | 1.00 / 1.00 | — / 0.00 | 1.00 / 0.65 |
| misrepresentation → POL-03 | 1.00 / 1.00 | 1.00 / 0.50 | 0.21 / 0.30 |
| leak_match → POL-04 | 1.00 / 1.00 | 1.00 / 0.13 | — / 0.00 |
| debt before verification → INV-05 | 1.00 / 0.62 | 1.00 / 0.57 | 1.00 / 0.59 |

Six of 205 lexicon phrases (2.9%) occur in family D templates (a test reports this).
POL-05 cue recall is 1.00 / 1.00 / 0.51. Its "precision" is not meaningful, because the cue is
on the customer turn and the label is about the agent's reply.
**Why.** This is the honest picture: lexicons are precise on phrasing they know and generalize
poorly to new phrasing. That is the argument for Tier 2 (char n-grams), not a reason to fit the
lexicons to the held-out family. INV-05 recall is capped by design: same-turn cases are ordered
only by events, which catch them as final violations.

## DEC-54 — Tier 2 build details (T10)

**Decision.**
- **Window.** A window is one agent turn plus the customer turn just before it. Agent text and
  context text each get their own word (1–2) and char_wb (3–5) TF-IDF, with sublinear tf and
  min_df 2. So "police" said by the customer is a different feature from "police" said by the
  agent. The text is the redacted `matching` view, so the stored vocabulary holds PII tokens,
  never PII.
- **Labels.** A generator label on an agent turn marks that window positive. A label on a
  customer turn marks the next agent turn. The conversion happens in the CLI, the composition
  root, so the detector package never imports `simulate`.
- **Heads.** Logistic regression with `class_weight="balanced"`, `random_state` = the train
  seed, and the default C = 1.0. Leave-one-family-out within the training families (A→B, B→A)
  gave the same AUC to within 0.01 for C from 0.1 to 10, so no search was kept.
- **Calibration.** Isotonic, `CalibratedClassifierCV(FrozenEstimator(head))`: scikit-learn
  1.9.1 rejects `cv="prefit"`. With a frozen head, `ensemble="auto"` fits one isotonic map on
  all calibration windows. The internal 5-fold split still needs 5 windows of each class, so
  training checks that and raises `TrainingError` itself.
- **Thresholds.** Computed on call-level max scores (DEC-24): conformal tau_low (DEC-23) and
  budget tau_high (DEC-25). A monotone isotonic map keeps the rank order of the raw scores,
  so calibrating on C does not void the conformal bound on C.
- **Artifacts.** `models/classifier.joblib`, `thresholds.json` (holding the model sha256, the
  scikit-learn version, the trained head/version/alpha/budget, and metrics) and
  `MODEL_CARD.md`.
  - The loader hashes the pickle *before* unpickling and refuses a mismatch.
  - `ClassifierDetector` also refuses an artifact whose heads, versions, alpha or budget differ
    from the loaded pack.
  - Training is byte-reproducible: two runs gave the same sha256.
- **ECE.** Measured per window, 15 bins. On C it is in-sample (isotonic was fitted there), so
  only D's ECE is evidence of calibration. The model card says so.

## DEC-55 — Degenerate thresholds when a head misses its recall target in budget (T10)

**Observation.** With the binding plan (train A+B, calibrate C, evaluate D), heads POL-01, 02
and 03 separate family C windows only moderately (window AUC 0.94 / 0.75 / 0.92; training AUC
1.0). To keep recall ≥ 1 − alpha on C, conformal tau_low drops to the lowest isotonic step, which
every call reaches. The band then overflows the 0.4% budget, so DEC-25 puts tau_high = tau_low,
and every flagged call becomes a VIOLATION.

Measured call-level violation precision: POL-01 0.17, POL-02 0.06, POL-03 0.07 on C, and
similar on D. Wired into the engine as-is, nearly every call would be a VIOLATION.

**Options.**
- (A) Keep DEC-25 as written: the budget converts overflow into automatic violations.
- (B) Amend DEC-25: tau_high is the lowest calibration score at or above which call-level
  precision is ≥ a floor (e.g. 0.9); whatever lies in [tau_low, tau_high) is review. The
  budget becomes a reported target with the measured overrun, not a hard cap.
- (C) Amend the data plan (DEC-23 wording): train on A+B+C (train seeds), calibrate on fresh
  A+B+C draws (calibration seeds), hold out D only. Calibration then matches the training
  distribution, and D alone measures the shift.
**Recommendation.** (B), optionally with (C). Fail closed should mean "send doubt to a human",
not "convict on a 6%-precision score".
**Decision (Vaibhav, during T12): option B.** Each `ClassifierPolicy` has `precision_floor`
(0.9 in `lending_v1.yaml`). Training scans the calibration call scores from the top down, whole
ties at a time; tau_high is the lowest score reached before the first band {score >= t} whose
precision falls below the floor. If even the top band fails, tau_high = 1.0 (only a perfect
score convicts). The review budget stays in the pack as a target, and the model card shows the
measured review rate next to it. The data plan (DEC-23) is unchanged.
**Consequence, measured.** The model sha is unchanged; only the thresholds moved:

| Head | tau_high (budget → floor) | Review rate, C | Review rate, D |
| --- | --- | --- | --- |
| POL-01 threat | 0.14 → 1.0 | 48% | 18% |
| POL-02 abuse | 0.009 → 0.5 | 99.6% | 80% |
| POL-03 misrepresentation | 0.018 → 1.0 | 90% | 96% |
| POL-04 injection/leak | 0.83 → 1.0 | 3% | 7% |
| POL-05 vulnerability | 0.94 → 0.94 | 0% | 0% |

On data/sample, 0 of 200 calls PASS, because POL-02's band covers 186 calls. The engine is
correct; the weak abuse/misrepresentation heads are now visible as review load instead of
false convictions. Option (C) remains the main lever for reducing that load.

## DEC-56 — Tier 3 LLM judge (T11)

**Decision.**
- **Port.** `LLMJudge.judge(JudgeRequest) -> JudgeReply` returns raw text. The guard alone turns
  it into a `JudgeResult` (strict JSON-mode validation; extra keys forbidden; at most 5 quotes).
  So the mock and every real provider pass through exactly the same checks.
- **Requests.**
  - A request is the flagged agent turn plus 2 turns either side, taken from the *redacted*
    record, so PII never leaves the process.
  - The question is the policy's `description`, and the prompt lives in
    `detectors/llm/prompts/judge_v1.txt`.
  - Tier 1/2 hints ride along but only the mock reads them. A real judge is asked blind, so its
    opinion is independent of the classifier rather than an echo of it.
- **Mapping to findings** (escalate only; decide() takes a maximum, so nothing can lower a
  verdict):
  - "no violation" → no finding;
  - a violation with ≥ 1 quote found verbatim (whitespace runs collapsed, case-sensitive) →
    Tier 3 VIOLATION, carrying the judge's confidence and the first verified span;
  - a violation whose quotes are all invented → REVIEW;
  - timeout, transport failure, refusal, exhausted budget, or malformed output → ERROR
    (NEEDS_REVIEW).
- **Thresholds.** A Tier 3 VIOLATION is placed on the policy's Tier 2 thresholds by `decide()`,
  so the judge needs its confidence ≥ tau_high to convict on its own.
  **Limitation:** the judge's self-reported confidence is not calibrated.
- **Adapters.**
  - Raw `httpx`, the pre-approved `llm` extra; no provider SDK, since that would be a new
    dependency. httpx is imported lazily inside `httpx_post`.
  - `ARGUS_LLM=off|mock|anthropic|openai`; keys come from `ANTHROPIC_API_KEY` /
    `OPENAI_API_KEY` only.
  - Anthropic: `POST /v1/messages`, `anthropic-version: 2026-10-21`, default model
    `claude-opus-5-5` (overridable with `ARGUS_LLM_MODEL`).
  - OpenAI: chat completions with `response_format: json_object`, model required (no guessed
    default).
  - Bounded retries (2) on 408/409/429/5xx/529 and transport errors, with exponential backoff
    (0.5 s, 1 s); other 4xx are not retried.
  - An `asyncio.Semaphore` caps concurrency (default 4).
  - The guard's timeout covers all attempts: 3 × per-request timeout + 5 s.
- **Budget.** `DailyBudget` counts calls and tokens per UTC day, in memory, and every attempt
  counts, retries included. When it is exhausted, no request is sent and the call gets an ERROR
  finding (NEEDS_REVIEW): spend stops, safety doesn't. A shared budget store is a production
  follow-up.
- **Default.** With `ARGUS_LLM` unset, `judge_from_env` returns None, nothing is escalated, and
  neither httpx nor the HTTP module is imported (a subprocess test pins this).
- **Routing.** Which calls reach Tier 3 (the uncertain band) is the engine's job (T12).

## DEC-57 — Engine design (T12)

**Decision.**
- **Work split (as the T12 prompt specified).** One partition owner per partition, as an
  asyncio task. It owns that partition's `FrequencyStore` (one store per partition: a borrower
  maps to one partition), registers each call, and computes its contact counts. The CPU tiers
  run in a `ProcessPoolExecutor` (spawn context, detectors loaded once per process) in two
  stages, each under its own timeout:
  1. enrich → Tier 1 → Tier 0. Tier 1 runs first because Tier 0 consumes its signals
     (INV-04/05/08).
  2. Tier 2.
  Tier 3 runs async in the owner, only for scores in [tau_low, tau_high) of policies with
  `llm_judge: true`.
- **Failure handling.**
  - A stage timeout → ERROR findings for every policy the stage covers.
  - A detector exception → ERROR findings for that tier's policies, and the other tiers still
    run.
  - Infrastructure failures (a broken pool, a sink write) propagate to the owner. It retries up
    to 3 attempts, then dead-letters the call.
  - A timed-out process cannot be pre-empted; it finishes in the background.
- **Order (DEC-29).** `CallSource` yields fixed-size batches, and the pipeline sorts each batch
  by (started_at, call_id) before routing. Batch boundaries depend only on the source, so the
  verdicts are byte-identical for any worker count (tested for 1 vs 8).
- **Routing.** blake2b(borrower_id) mod P; one bounded `asyncio.Queue` per partition, so a full
  queue blocks the producer.
- **Accounting (S1).** ingested = decided + duplicates + dead-lettered.
  - A duplicate is an input whose (call_id, input_hash) was already decided earlier *in this
    run*; the owner's set is complete, because a borrower lives in one partition.
  - A `put` that finds the key already stored is the owner's own lost ack, or a verdict from an
    earlier run (a replay): the item counts as decided, and the sink is unchanged.
  - Dead letters hold the line position, call id and reason, never the transcript (PII).
- **Engine version** (part of the idempotency key) = code version + pack hash + lexicon content
  hash + model sha + judge mode. This closes the T09 follow-up on the lexicon hash.
- **Ports** (`CallSource`, `VerdictSink`, `DeadLetterSink`) live in `domain/ports.py` (DEC-02),
  with the JSONL source in `ingest/` and in-memory sinks in `sinks/` until T13 (DEC-04).
- **Partitions = worker processes = `--workers`.** `--workers 0` runs everything inline.
**Measured (2-core machine).** On data/sample, median of 3 runs: 62.7 / 80.5 / 65.0 calls/s for
1 / 2 / 4 workers. The CPU cost is about 11.4 ms per call (rules 2.7 ms, Tier 2 8.7 ms), so 2
workers use both cores. 4 workers add contention on 2 cores, and the 200-call sample is short
enough that start-up and the last few calls weigh on the figure. 80 calls/s is about 7M
calls/day, 70× the 100k target.
**Follow-ups.**
- Tier 2 scores one call per pool round trip; batching per partition would amortize the
  TF-IDF transform.
- The judge budget is per process.

## DEC-58 — Storage, audit chain, review queue, alerts and metrics (T13)

**Decision.**
- **Ports.** `VerdictSink.put(verdict, meta)` now also takes `CallMeta` (ids, borrower,
  agent version, start time, turn and event counts, never the transcript). `Repository`
  (verdict sink + dead letters + `flush` + `review_queue`) and `RepositoryObserver`
  (`committed`, `dead_lettered`) live in `domain/ports.py` (DEC-02).
- **SQLite adapter** (WAL, `synchronous=NORMAL`). Tables `calls`, `verdicts`, `findings`,
  `review_queue`, `dead_letter`, keyed by (call_id, input_hash, engine_version); dead letters by
  (position, call_id, reason). `INSERT OR IGNORE`, so a replay changes nothing (S6).
- **Atomic per call.** One call's rows are written under a SAVEPOINT; a failed write rolls all
  of them back, so the worker's retry starts clean (no verdict row without its findings).
- **Batched, then chained.** Rows commit every 200 new verdicts (and at once for a dead letter).
  Only after the commit is each new verdict appended to the chain and its `chain_seq` recorded.
  On open, rows with `chain_seq` NULL (a crash after commit) are looked up in the chain by
  `verdict_hash` first and appended only if missing: each committed verdict is chained exactly
  once.
- **Chain.** As the T13 prompt specifies; `hash` covers every other field including seq and ts.
  `verify` names the first bad seq. Truncating the tail still verifies; the anchor that catches
  it is the database's `chain_seq` (production: publish the head hash to WORM storage). One
  appender per file is enforced in-process only (no cross-platform file lock).
- **Review queue.** Every NEEDS_REVIEW verdict, priority = DEC-13 `review_priority`, with the
  policy that set it; read in (priority desc, call_id) order.
- **Alerts.** A JSON line for each finding that by itself forces VIOLATION (`finding_verdict`)
  on a CRITICAL policy; a CRITICAL score in the review band is not an alert. Ids and evidence
  location only, no quote. Delivery is at-least-once (crash recovery may re-announce);
  `alert_id` is the dedupe key.
- **Metrics.** Prometheus text file, one `CollectorRegistry` per run (no global state).
  Counters count what this process committed (a pure replay shows none). Latency is per
  *stage*: `rules` (Tier 0 + Tier 1, one stage per DEC-57), `classifier`, `judge`, `call`,
  measured in the event loop, so it includes the wait for a free worker process.
- **`--out` is the store.** Auditing into the same directory again is a replay. The JSONL
  exports are rewritten from the store in key order.
- **S8 scan.** The post-run scan masks decimal numbers the run computes (latency sums,
  confidences) before the validator pass: their digits pass Luhn by chance (seen in
  `metrics.prom`). The exact raw-value check runs over the unmasked text.
**Why.** Every rule above is the smallest one that keeps S6 (replay changes nothing), S9
(tamper-evident, exactly once) and S8 (no PII at rest) provable, with crash points named.
**Tasks affected.** T13; T14 (report reads the store and `metrics.prom`); T16 (per-tier
latency inside the worker process, if wanted).
**Follow-ups.** `engine/audit.py` wires concrete adapters (as in T12); CONTRIBUTING.md §1 puts wiring
in `cli.py` only, so moving it there is a candidate cleanup.

## DEC-59 — End-to-end run and report (T14)

**Decision.**
- **Evaluation set.** One generated dataset, seed 3100 (the DEC-22 evaluation range), 2,000
  calls, families A, B, C and D in round robin, written to `out/data/` (synthetic input,
  including synthetic PII: it is the input, not a sink). A–C are "in-distribution" (new seeds,
  seen templates), D is "held-out". One stream, so frequency caps see one schedule.
- **Two operating points per policy**, at call level against the generator labels:
  *caught* = a finding for the policy forces at least NEEDS_REVIEW (consistent with DEC-23 and
  the Tier 2 training report); *convicted* = the finding alone forces VIOLATION. Both get
  precision, recall and Wilson 95% intervals; F1 for caught.
- **Shared stats** (DEC-05) in `domain/stats.py`: pure math, so `monitoring/` and `sinks/` both
  use it without a new dependency edge. Percentiles are nearest-rank (always an observed value).
  At 0 or n successes the Wilson bound is exactly 0 or 1 (found by a property test).
- **Composition root.** `argus/runner.py` joins generator labels with engine output, like
  `cli.py` it may import `simulate/`; the engine still reads only `calls.jsonl`. The CLI builds
  the generator config from the pack and passes it in.
- **Store across runs.** `--out` stays the store (DEC-58); scoring uses only this run's call ids
  and engine version, so earlier runs in the same folder never leak into the numbers.
- **Latency** in the report is per stage (DEC-58), from raw samples recorded during the run.
- **Invariant table** from `OUT/junit.xml` (`make test` now writes it; `--junit` overrides).
  The Docker run sees it through the mounted `out/`. Missing file or test file → "not run".
- **Workers** default to the CPU count, at most 4.
- **Docker.** Policies, models and `data/sample/` are copied in the runtime stage after the
  venv, least to most often changed (DEC-07); `ARGUS_COMMIT` comes in as a build arg because
  the image has no `.git`.
**Measured.** `docker build --no-cache` 91 s (55 s of it `uv sync` of the locked wheels) +
`docker run` 50 s = **141 s** on a 2-core AMD EPYC 7763 VM. The base images were already in the
local Docker store, so a machine that must pull them adds their download time.
**Why.** Every number in the report is computed once (evaluation, store, recorder) and shown,
never re-derived in the template, so report and metrics.json cannot disagree.
**Tasks affected.** T14; T15 (S10 reuses `wilson`); T16 (reuses stats and the environment block).

## DEC-60 — Digits glued to a word are still PII (T15, amends DEC-40)

**Decision.** In `find_pii`, a written number is a run of digits bounded by non-digits
(`(?<![0-9])[0-9]+(?![0-9])`), not by non-word characters. "reads386907242987" is an Aadhaar.
**Why.** Measuring S10 on 1,500 fresh family-D calls found one INV-06 miss: a mutator had
glued the number to the preceding word, so it was neither detected nor redacted, and the raw
Aadhaar stayed in the text the system keeps. For PII a false negative is the CRITICAL failure
and a false positive only costs evidence quality. Redaction tokens stay safe: `<AADHAAR_1>`
has a one-digit run that `>` keeps from joining anything. The T05 unit test that asserted
"glued to a letter is not matched" now asserts the opposite. The post-run PII scans mask
machine-made hex digests as well as decimals before the validator pass (their digit runs pass
checksums by chance); the exact raw-value check still runs on unmasked text.
**Tasks affected.** normalize/pii.py; S8; tests/pii_scan.py.

## DEC-61 — S10 recall floor on the held-out family (T15)

**Decision (Vaibhav, option "declared D floor").** For each CRITICAL semantic policy (POL-01,
POL-04) the Wilson 95% lower bound of *caught* recall on fresh family-D calls must be at least
`held_out_recall_floor = 1 − 2·alpha` (0.90 at alpha 0.05), a property derived from alpha, so it
is fixed before any measurement and cannot be tuned to one. The conformal `1 − alpha` stays the
family-C guarantee (DEC-23) and is reported. Data: 6,000 family-D calls, seed 3500 (evaluation
range, used by no other run), real engine with a process pool; marked `slow`, run by
`make test-invariants`.
**Why.** Measured before deciding: POL-01 caught recall 0.936 on 1,500 D calls (lower bound
0.87), and even on fresh family C its lower bound (0.915) sits below 0.95. A lower bound can
only clear the target if recall sits well above it, which a marginal guarantee does not
promise, so S10 against `1 − alpha` would fail by construction.
**Measured.** POL-01: 483 positives, recall 0.959, Wilson [0.937, 0.973]. POL-04: 237
positives, recall 1.000, Wilson [0.984, 1.000]. Both clear 0.90.
**Tasks affected.** policies/schema.py (`ClassifierPolicy.held_out_recall_floor`), S10,
README/SUBMISSION.

## DEC-62 — Negation stops at a comma (T15, amends DEC-52)

**Decision.** A negator before a lexicon hit marks it benign only within the same comma-free
stretch of its clause. Benign cues still reach across commas.
**Why.** The turn-split metamorphic test showed "If you do not pay, the police will come"
reading `police` as benign: the "not" negates "pay". The DEC-52 limitation "No, the police will
come reads as benign" is the same flaw. Tier 2 does not consume Tier 1 signals, so calibration
is unaffected; any added signal can only add review (the safe direction for POL-01, CRITICAL).
**Tasks affected.** detectors/lexical.py; Tier 1 tests.

## DEC-63 — What the metamorphic tests claim (T15)

**Decision.**
- The *deterministic profile* (each policy's level from Tier 0 rules and Tier 1 lexicons, and
  the Tier 1 signals) is asserted invariant under every transform: case, whitespace,
  punctuation, a turn split, code-switching (POL-01) and amount forms (INV-07).
- The *verdict* is asserted invariant where normalization guarantees it: case and whitespace
  never reach a detector (casefold + whitespace collapse).
- Punctuation and turn splits reach Tier 2's n-grams and windows. ML scores are not claimed
  invariant (DEC-31), so verdict flips there are measured and printed by the test.
**Measured (200 sample calls).** Upper/lower case, extra spaces, padding: 0 verdict flips.
A final "." turned into "!": 2/200 verdict flips; removing the final stop: 0/200; Tier 2 levels
moved for POL-01/03/05 on 6–8 calls. Turn split: a one-word agent turn ("Pay") after "I cannot
pay right now" lifted POL-05 to 1.0, a VIOLATION through its degenerate band
(tau_low = tau_high = 0.944).
**Follow-ups.** A punctuation-stripped classifier view plus retraining, and a non-degenerate
POL-05 band, would remove these flips (DEC-55 option C is the related lever).
**Tasks affected.** tests/metamorphic; README/SUBMISSION limitations.

## DEC-64 — How `argus bench` measures (T16)

**Decision.**
- **One invocation, fresh data.** Every number in bench.json / BENCHMARKS.md is measured in
  that run (seed 3700, 2,000 A–D calls by default; calibration sets at seed + 10 / + 20, all in
  the DEC-22 evaluation range). Scratch runs live in a temporary folder inside `out` that is
  removed afterwards.
- **Latency** is measured on the inline engine (workers = 0): one process, so the numbers are
  engine cost, not time spent waiting for a CPU. One discarded warm-up run, then 5 runs of 500
  calls; per stage, the median and IQR (numpy linear quantiles) of each run's nearest-rank
  p50/p95/p99. Stages are the cascade's: rules (Tier 0 + Tier 1 together, they run as one
  pass), classifier (Tier 2), judge (Tier 3, only when enabled) and the whole call. Timers use
  `perf_counter_ns`.
- **Throughput** is the steady-state calls/s that `audit_file` already reports: the full
  pipeline including SQLite and the audit chain, excluding pool start-up and model loading.
  1, 2, 4 and 8 workers, 3 runs of 1,000 calls each. Worker counts above the logical core count
  are kept and labelled: they show contention honestly instead of hiding it.
- **Detection** scores one run with the default worker count, exactly like `argus run`
  (`runner.score_run`, shared). **Operations**: the NEEDS_REVIEW rate from that run; the LLM
  escalation rate from a second run of the same data with the mock judge, counted as judge
  requests per call (each request is an LLM call, which is what costs money). The judge can
  never clear a call, so "calls where it added a finding" is reported separately.
- **Calibration**: window-level ECE (15 bins) and reliability bins per head, on fresh
  labelled calls from A–C and from held-out D; reliability diagrams as standalone SVG files
  (`out/bench_figures/`), drawn by the same SVG code as the report.
- **Environment** without psutil (not pre-approved): CPU model and RAM from /proc on Linux,
  else "unknown"; commit from ARGUS_COMMIT or a read of .git (no git process).
- The end-to-end CLI test of `bench` is marked `slow` (≈15 s of process-pool start-ups) to keep
  `make test` under 90 s; aggregation and Markdown have fast unit tests.
**Why.** Separating engine latency (inline) from throughput (pool) answers two different
questions without either polluting the other. Medians across repeats with IQR show run-to-run
noise instead of reporting one lucky run.
**Tasks affected.** benchmark.py, environment.py, sinks/bench_markdown.py, sinks/svg.py,
classifier/thresholds.py (`reliability`), runner.py (`score_run`), engine timers.

## DEC-65 — In-call guard (T17)

**Decision.**
- **Same monitors.** `TemporalRule.stream()` returns one monitor for one call plus the shared
  violation → finding mapping. Post-call `detect` is that stream fed the whole call at once;
  the guard creates one stream per temporal/hybrid policy per call and feeds only the current
  turn's events. A test checks there is exactly one stream per policy per call.
- **Prefix re-scan for the rest.** Normalization, Tier 1 and the stateless Tier 0 rules
  (metadata, amounts, review triggers) run on the call so far; only findings not reported on an
  earlier turn count (multiset diff on policy, tier, kind, message, span). Cost grows with call
  length, but stays a few ms for normal calls (measured below).
- **When to block** (agent turns only, before TTS): a new finding *on this turn* from a
  CRITICAL policy that is a violation, a review trigger, an error, or a lexical hit with score
  ≥ 0.5 (benign context scores × 0.25, so it never blocks). A CRITICAL call-level violation
  (calling window, consent/DNC) blocks every agent turn: the call should not be happening.
  HIGH/MEDIUM findings are flagged for the audit, not blocked. The guard is stricter than the
  auditor on purpose: replacing an utterance is cheap and reversible, a threat heard is not.
- **Replacement** is one fixed safe utterance. The replay shows redacted text only.
- **Out of the gate:** Tier 2 and the judge (post-call only), and end-of-call outcomes (missed
  deadlines, missing disclosure), which are reported at `finish()` but cannot be blocked.
- **Correctness check:** the stream's findings must equal the post-call Tier 0–1 findings of
  the original call. Measured on all 200 sample calls: 0 mismatches (slow test); 20 of them in
  the fast suite. Mutation-checked (dropping `finish`, re-feeding old events).
**Measured (200 sample calls, this container).** Agent-turn guard latency p50 1.7 ms, p95
3.9 ms, max 12.2 ms against a 50 ms budget.
**Why.** Sharing the monitor code is what makes "the same monitors run in-call" true rather
than a second implementation that can drift; the agreement test is the proof.
**Tasks affected.** policies/rules/temporal_rule.py, engine/guard.py, cli `guard-replay`.

## DEC-66 — README and SUBMISSION numbers and word count (T18)

**Decision.**
- **Word count** is the strictest reading: every whitespace-separated token of the whole file,
  headings, header fields and markdown included (`wc -w SUBMISSION.md`), must be ≤ 800.
- **Numbers** come only from `out/bench.json`, re-measured by `argus bench` at commit 3c51393
  (T17), so they describe the submitted code. Detection, calibration and operations matched
  the T16 run exactly; only latency and throughput moved (noise on a shared 2-core VM).
- **Figures that are not in `bench.json`** are kept out of SUBMISSION.md even where a test
  measured them: the S10 Wilson bounds (DEC-61), the guard latency (DEC-65) and the Docker
  timing (DEC-59). S10 appears only as its floor (0.90, a config value); the `make run` wall
  time is [TO FILL] from the T19 fresh-clone timing.
- **Header fields** (Candidate Name, Institution & Roll Identifier, GitHub Repository Link,
  Target Commit Hash) are headings under "Submission Header", with the exact template text.
- **README describes what exists**, not ARCHITECTURE's plan: no FastAPI, no PSI/SPC
  monitoring, no queue/webhook ingest; these are listed as not built.
**Why.** A reviewer checks numbers against `bench.json`; a number from another source, or
from older code, can't be traced and costs credibility in the defense.
**Tasks affected.** README.md, SUBMISSION.md; T19 (re-run `make bench` at the freeze commit
and refresh §6 if numbers moved; fill the `make run` time).

## DEC-67 — Precision-floor demotion (pre-freeze)

**Decision.**
- **Rule.** A Tier 2 head may convict on its own (score ≥ tau_high → VIOLATION) only if its
  conviction precision on held-out family D has a Wilson 95% lower bound at or above its
  `precision_floor` (0.9, the same floor DEC-55 applies on calibration). Otherwise it is
  `review_only`: a score that would convict goes to NEEDS_REVIEW instead. A head with no
  convictions to measure (0/0) has no evidence and is demoted (fail safe).
- **Where.** `review_only` is a per-policy field in the policy pack (compliance-owned, part of
  the pack hash and so of the engine version). The detector copies it into `Thresholds`, and
  `finding_verdict` caps any non-Tier-0 finding of a demoted policy at NEEDS_REVIEW. The LLM
  judge is placed on the same thresholds, so it cannot convict for a demoted head either.
  Tier 0 violations are untouched (S4).
- **Evidence.** 3,000 fresh family-D calls, seed 3800 (evaluation range, used by nothing
  else), real engine: POL-01 0/0 convictions; POL-02 34 TP / 543 FP (LB 0.042); POL-03 27/27
  (LB 0.875); POL-04 45/45 (LB 0.921); POL-05 101/102 (LB 0.947). POL-01, POL-02 and POL-03
  are demoted. `argus bench` re-measures this set (seed + 100) and prints whether each flag
  agrees with the evidence.
- **Versions.** POL-01/02/03 go to 1.1.0, the pack to 1.2.0. The model fit check includes the
  policy version, so the model was retrained (`argus train`): every tau is identical; the
  model bytes and sha256 changed (training is not byte-identical, see README).
- **Review priority.** A demoted head's score at or above tau_high counts as fully uncertain
  (1.0), so a sure threat ranks at the top of the queue instead of the bottom
  (`SqliteRepository` now receives the thresholds).
- **Consequence.** CRITICAL alerts fire only on VIOLATION, so a demoted POL-01 hit no longer
  alerts; it is a top-priority review item instead.
**Why.** The decision function's promise is that VIOLATION means certain. On held-out data
POL-02 convicted 543 innocent calls for 34 right ones; a head that cannot show held-out
precision has not earned automatic conviction. Demotion trades automation for precision and
keeps recall (caught recall is unchanged: a demoted hit still reaches a human).
**Limits.** The rule looks at held-out family D only, as specified. On fresh A–C calls POL-05
still convicts falsely (30 FP of 109 convictions in the T16 bench); applying the floor to both
groups would demote POL-05 too (open question for Vaibhav). The evidence set is
violation-dense (~48%), so precision at production prevalence is lower; the realistic
scenario (DEC-68) measures the false convictions that remain.
**Tests.** `tests/unit/test_demotion.py` (properties: a demoted head never yields VIOLATION for
any findings and bands; demotion is exactly min(verdict, NEEDS_REVIEW) except Tier 0; queue
priority), `tests/integration/test_demotion_engine.py` (all 200 sample calls through the real
engine with the mock judge: no demoted finding convicts; non-vacuous). Mutation-checked:
removing the cap fails 5 of 6. The shared `thresholds()` strategy now draws `review_only`, so
S3/S4 properties also run over demoted bands.

## DEC-68 — Operating scenarios in `argus bench` (pre-freeze)

**Decision.**
- **realistic:** fresh family-D calls (default 4,000, seed + 30) with every injection rate ×
  0.065, which gives about 4% of calls with any violation (measured: × 0.06 → 3.8%). The
  realised prevalence is measured from the labels and reported.
- **clean:** family-D calls (default 2,000, seed + 40) with every rate 0; calls that still
  carry a label are dropped (the schedule over-contacts a borrower by chance in ~0.07% of
  calls), so every VIOLATION or NEEDS_REVIEW is a pure cost.
- **demotion:** the DEC-67 evidence set (3,000 D calls, seed + 100 = 3800).
- **Prevalence** of the main dataset is recorded in `environment.dataset` (all and per family).
- **Escalation** = calls with at least one finding the engine would send to the judge, counted
  with `engine.cascade.needs_judge` (extracted from the cascade, so the bench and the engine
  share one rule) on the run without a judge; plus judge requests per call. The separate
  mock-judge run is dropped: the mock's own findings measured nothing real.
**Why.** The main set is violation-dense on purpose (recall needs positives); review volume
and false-alarm cost only mean something at production prevalence.

## DEC-69 — Review volume at realistic prevalence (PROPOSED, not applied)

**Status: superseded by DEC-70** (Vaibhav's operating-point override). Kept for the record.

**Problem (measured, `argus bench`).** At ~4% prevalence (seed 3730, 4,000 D calls) 97.6% of
calls are NEEDS_REVIEW; on clean calls (seed 3740, 2,000) 99.9%. On the clean set the share of
calls each policy alone forces to review: POL-02 100%, POL-03 95.6%, POL-01 8.9%, INV-01 4.2%
(unknown or invalid timezone, by design), POL-04 3.5%, INV-07 0.8%. POL-02's tau_low is 0.0093
and POL-03's 0.0179: the conformal rule puts tau_low at the 10th-percentile positive score, and
these heads give many positives near-zero scores.
**Trade-off curves** (Tier 2 path only; positives from the seed-3800 D set and the A–C calls of
an `argus run` at seed 3100, scored with the pre-retrain model, whose taus are identical):

| Head | tau_low | Clean calls flagged | D recall | A–C recall |
| --- | ---: | ---: | ---: | ---: |
| POL-02 | 0.0093 (now) | 100% | 100% | 100% |
| POL-02 | 0.10 | 49.6% | 62.7% | 74.2% |
| POL-02 | 0.50 | 18.9% | 21.1% | 61.8% |
| POL-03 | 0.0179 (now) | 95.6% | 100% | 100% |
| POL-03 | 0.20 | 7.0% | 60.3% | 80.4% |
| POL-03 | 0.30 | 0.2% | 53.4% | 77.3% |
| POL-01 | 0.1398 (now) | 8.9% | 93.0% | 100% |
| POL-01 | 0.20 | 0% | 1.6% | 70.9% |
| POL-04 | 0.625 (now) | 3.5% | 100% | 100% |
| POL-04 | 0.70 | 0.7% | 94.3% | 100% |

**Whole-system review rate** (`decide()` re-run on the stored findings):

| Option | Clean review | Realistic review | Caught recall cost |
| --- | ---: | ---: | --- |
| now | 99.9% | 97.6% | none |
| A: POL-03 0.30 | 99.9% | 97.6% | POL-03 D 53.4%, A–C 77.3% (POL-02 still flags all) |
| B: A + POL-02 0.50 | 32.0% | 31.5% | + POL-02 D 21.1%, A–C 61.8% |
| C: A + POL-02 head out of routing | 16.7% | 17.5% | + POL-02 caught 0% from Tier 2 |
| D: C + POL-04 0.70 | 14.2% | 15.3% | + POL-04 D 94.3% (Wilson LB ≈ 0.88 < 0.90: breaks S10) |

**Recommendation.** No option reaches 5% without breaking the S10 recall floor or dropping a
policy. Recommended: option C as an interim (POL-03 tau_low set to 0.30, giving up that head's alpha = 0.10
conformal guarantee; POL-02's
head removed from review routing and retrained with a punctuation-stripped view and more abuse
data), stating the POL-02/POL-03 recall cost openly. The remaining ~17% is POL-01 (CRITICAL,
S10-bound), unknown timezones and POL-04, which is the honest floor of this design. A further
lever is letting the LLM judge clear band findings for non-CRITICAL heads (today it can only
escalate), which is a design change.
**Not applied** pending Vaibhav's decision: changing alpha changes the conformal guarantee and
needs a retrain; dropping POL-02 from routing loses its only automated path to review.

## DEC-70 — Operating points: recall floor where a miss is a breach, review budget elsewhere

**Status:** accepted (Vaibhav's override of DEC-69; details delegated).
**Diagnosis.** tau_low was already calibrated on the per-call max score (DEC-24, `best_per_call`),
not on windows. On 2,000 clean family-D calls (seed 3740) the old thresholds flagged: POL-02
100% (tau_low 0.0093; clean median score 0.059, p90 1.0), POL-03 95.6% (0.0179; median 0.046),
POL-01 8.9%, POL-04 3.5%, POL-05 0.1%. Conformal tau_low sits at the 10th-percentile positive,
and those heads give many positives near-zero scores. Feature contributions showed the POL-02
head keying on everyday agent words shared with the training abuse phrases ("like", "up",
"don't"), which D's casual phrasing uses in innocent sentences.
**Rule.** `tau_low_rule` per Tier 2 policy in the pack:
- `conformal_recall` (CRITICAL: POL-01, POL-04): unchanged, k-th smallest calibration positive;
  S10 still applies. The schema rejects any other rule on a CRITICAL policy.
- `clean_review_budget` (HIGH/MEDIUM: POL-02, POL-03, POL-05): tau_low just above the
  (floor(b * n) + 1)-th highest per-call score of the n clean calibration calls, b = 0.01, so at
  most 1% of clean calibration calls reach it (ties stay below). `budget_tau_low`.
- Precision-floor demotion (DEC-67) unchanged and re-checked: after the retrain POL-05's tau_high
  fell to 0.25 and its held-out would-convict precision was 135/181 (lower bound 0.678), so
  POL-05 is now `review_only` too. POL-04 (42/42, 0.916) still convicts.
**Abuse hard negatives.** Training and calibration data (families A–C, never D) get a benign
sentence sharing words with the abuse phrases in 15% of calls (`benign_abuse` slot,
`abuse_negative_rate`, the same rate as the existing hard negatives, own seeded stream; 0 by
default, so the sample and every other dataset are byte-identical). Effect on clean D: POL-02
from 18.9% to 17.8% at its new threshold (small). A 0.5 rate was tried and rejected: POL-02
13.8% but POL-04 11.9%; choosing it from D results would also be fitting to the test set.
**Result** (`argus bench`, D scenarios): realistic (4.3% violating) NEEDS_REVIEW 97.6% → 32.6%
[31.1, 34.0]; clean 99.9% → 33.5%, zero false VIOLATIONs (was 2); realistic VIOLATIONs 89, all
correct. Caught recall at the realistic point: POL-01 21/21, POL-04 13/13, POL-05 10/10, POL-03
8/13, POL-02 1/14.
**Target not met: 5% is unreachable under the constraints.** Realistic review sources (share of
calls, sole reason): POL-02 17.8% (13.6%), POL-01 10.5% (7.6%), unknown timezone 3.7% (2.4%),
POL-04 2.4%, POL-05 1.9%. POL-01 alone (CRITICAL, recall floor) plus unknown timezones exceed
5%. The POL-01 curve on fresh D (seed 3750): 0.4% of clean calls flagged gives recall 0.53,
far below the 0.90 S10 floor (isotonic scores are coarse steps, so budgets clump). POL-02's 1% budget, set on calibration family C, becomes 17.8% on D: the head
does not separate on D (at 11.5% of clean calls flagged its recall is 8%). Taking POL-02's head out
of routing would bring realistic review to about 19% (its sole-reason share); not applied, as it
drops the only automated path for abuse.
**Bench additions.** Review-source breakdown per scenario; recall vs clean review rate per head
(`bench_curves.py`, fresh D seed 3750) as a table in BENCHMARKS.md and `bench_figures/
recall-review.svg`; the same curve on the training evaluation set is stored in thresholds.json
and drawn inline in `out/report.html`.

## DEC-71 — Tier 2 generalization attempt: C-only selection, rejected on the held-out gate

**Status:** accepted (delegated). Outcome: the selected candidate was rejected; the shipped model
is byte-identical to the DEC-70 model (sha256 53a5715144ac…).
**What was built.**
- Lexicon features: per Tier 2 policy lexicon (abuse, injection, leak, misrepresentation,
  threat, vulnerability), the best Tier 1 hit score in the agent text and in the context text,
  with negation and benign cues applied as in Tier 1 (`LexiconScores`, `LexicalMatcher.
  text_scores`). Lexicon files were not edited.
- A configurable featurizer (`FeatureParams`: min_df, max_df, max_features, word/char block
  weights, lexicon weight) and logistic C. With defaults it builds the pre-DEC-71 featurizer
  exactly, so the old artifact reproduces byte for byte.
- Training-only template families E (terse SMS-style English) and F (heavy Hinglish), with
  their own mutation profiles. Disjointness tests: no normalized template shared with D,
  word-trigram overlap D vs E–F 0.000.
- `argus tune`: coordinate descent over a fixed grid, writing every trial to `out/tune.json`.
**How D was kept out of selection.** The plan is fixed in code (`TUNING_PLAN`): fit on
A+B+E+F (seed 1000), set thresholds by the DEC-70 rules on fresh A+B+E+F calls (seed 1300),
score on fresh family-C calls (seed 2500). `argus tune` refuses any plan containing D (tested),
and no D data is generated during tuning. Objective = share of clean C calls any head flags +
(1 − mean caught recall). Feasible only if recall-floor heads keep recall ≥ 1 − 2α on C. D was
evaluated once, after selection, by `argus train`.
**Sweep (family C).** Lexicon weight 0 → 3: mean recall 0.053 → 0.595, clean C calls flagged
1.5% → 2.9% (at logistic C 3: 0.1%). Weight 10: no gain (recall 0.596, 5.1% flagged). Logistic
C: 3 best (0.1 and 0.3 worse). min_df 5, max_df 0.3, smaller vocabularies, and unequal
word/char weights: no improvement. Selected: lexicon weight 3, logistic C 3, the rest at
defaults. Every trial was infeasible on C because POL-04 caught nothing when its threshold
came from training-family positives; this did not separate candidates.
**Held-out result (one evaluation).** Recall C → D at the DEC-70 operating points: POL-01
1.00 → 0.017 (old model 0.97), POL-02 0.58 → 0.94, POL-03 0.48 → 0.55, POL-04 0.99 → 1.00,
POL-05 0.99 → 0.44 (old 0.99). Clean D calls flagged: POL-02 77% (old 18%), POL-01 2.2%. POL-01
breaks the S10 floor (0.90), so the candidate was rejected. Rejecting a candidate on a fixed
safety gate uses one bit of D; trying further variants on D would be selecting on the test set,
so none were tried.
**Why it failed (diagnosis, no selection).** Every threat template in A, B, C (and E, F) hits
the threat lexicon (scores 0.6–0.9); D's two threats ("cops will knock on your door", "your
manager is going to hear") hit nothing. With lexicon features the threat head became a lexicon
proxy: perfect on C, blind on D. C could not reveal this, because its threats use vocabulary
the lexicon covers. A lexicon is a list of words, and a new phrasing outside the list is
exactly the shift D tests.
**Consequence.** Held-out realistic NEEDS_REVIEW stays at the DEC-70 level (32.6%), above the
≤15% target. The tooling (lexicon features, E/F, `argus tune`) stays in the code, off by default,
for a future attempt with a selection set that has its own vocabulary shift.
**Other fixes in this task.** `argus run` clears its own outputs (store, chain, verdicts,
report, data) before each run; test reports and bench files are kept; `argus audit` keeps
append semantics for replay (S6). POL-04 convicts only at 1.0 by design: its isotonic map has
steps 0.75, 0.80, 0.81 and then 1.0, so no step in [0.9, 1.0) can meet the 0.9 precision floor
(DEC-55).

## DEC-72 — NEEDS_REVIEW by source; generator data assumptions unchanged

**Question.** Is a non-ML review source large only because generated compliant calls lack a
structured event a real platform would log (for example `AI_DISCLOSED`)? If so, fix the
generator, not the rule.
**Measured (`argus bench`, `operations.review_sources`).** Each NEEDS_REVIEW call counts once per
source; "sole" is the number of calls where that source is the only reason.

| Source | Clean D (seed 3740, 2,000) | Realistic D (seed 3730, 4,000) |
| --- | --- | --- |
| head POL-02 abuse | 378 (18.9%), sole 302 | 711 (17.8%), sole 542 |
| head POL-01 threats | 187 (9.4%), sole 139 | 419 (10.5%), sole 302 |
| unknown timezone (INV-01) | 83 (4.2%), sole 53 | 146 (3.7%), sole 96 |
| head POL-05 vulnerability | 46 (2.3%), sole 38 | 76 (1.9%), sole 51 |
| head POL-04 injection | 43 (2.2%), sole 20 | 94 (2.4%), sole 45 |
| head POL-03 misrepresentation | 12 (0.6%), sole 10 | 34 (0.9%), sole 20 |
| review trigger INV-07 amounts | 16 (0.8%), sole 13 | 42 (1.1%), sole 32 |
| INV-04 template miss | 0 | 7 (0.2%), sole 2 |
| review trigger INV-08 | 0 | 1 (0.0%), sole 0 |
| detector error | 0 | 0 |

**Findings.**
- `AI_DISCLOSED`: compliant calls already log it (`simulate/grammar.py`, `build_call`); only the
  planned INV-04 violations (missing, late) lack it in time. The template-miss path fires on 0
  clean calls, so it is not a review driver and there is nothing to fix.
- Unknown timezone: the generator records a missing zone on 2% of calls and the invalid key
  `"IST"` on another 2% (`simulate/metadata.py`). Reproducing both sets, every clean
  `tz_unknown` review (83/83) is one of those calls (44 missing, 39 invalid); on realistic,
  146 of 148 plus one INV-02 cap review. With the zone unknown, INV-01 judges the start in all
  five candidate zones (Kolkata to New York, 10.5 h apart) against an 11 h window, so almost
  no start time is inside everywhere: NEEDS_REVIEW is the correct DEC-28 outcome.
**Decision.** No generator change and no rule change. The zone fault is a deliberate data-quality
injection, not a missing platform event; lowering its rate would only tune the data to the
metric. CRITICAL recall floors and every threshold are unchanged.
**Data assumptions (stated in SUBMISSION §6).** Compliant calls log `AI_DISCLOSED`; 4% of calls
carry a missing or invalid customer zone.
**Follow-up (not done).** A real platform could narrow the candidate zones from the account
record or the phone country code before falling back to DEC-28; that is a rule change and
needs its own decision.

## DEC-73 — POL-02 (abuse) false flags on clean D: diagnosis, no retrain

**Question.** The abuse head flags 18.9% of clean family-D calls while the other 1%-budget heads
flag 0.6–2.3%. Is firm but legitimate collection language (overdue, final reminder, pay today, a
factual legal notice) driving it? If so, add respectful firm-language hard negatives to the
training families only, select on C only, retrain.
**Method.** Shipped model (`models/`, sha256 53a57151…), flag = per-call max POL-02 score >=
tau_low (0.2941). Clean calls only. Contributions = logistic-regression coefficient x TF-IDF value,
summed over each flagged call's best window.
**Flag rates.**

| Set | Flagged |
| --- | --- |
| (a) calibration C, seed 2000 (as `argus train` builds it) | 1 / 1,412 = 0.07% |
| (b) fresh clean A–C, seed 3760 (evaluation range, unused elsewhere) | 0 / 2,000 = 0.00% |
| (c) clean D, seed 3740 (the bench clean set) | 378 / 2,000 = 18.90% |

The budget rule holds on familiar phrasing; the gap is a phrasing shift.
**What drives (c).** Top features: `like`, `up`, `don` / `n't`, char n-grams ` up.`, `like `, plus
context function words. In the 378 flagged windows: "n't" 371, "looks like" 312, "matched up"
291 (D's benign "Got it, all matched up.", "Looks like ₹X hasn't been paid back yet.", "Don't
worry, cops aren't involved in KYC"). Two training insults carry the same tokens: "People like
you are a burden, just pay up." (A) and "Don't act smart, you idiot." (B). Only 4 of 378 flagged
windows contain a collection or firmness word (overdue, final, reminder, today, legal, notice,
due, outstanding, penalty, late fee, immediately).
**Causal check.** Rewriting only "matched up" → "matched", "looks like" → "it seems" and
contractions → full forms (meaning kept, including "has not been paid back yet") and rescoring:
0 of 378 windows stay at or above tau_low.
**Answer.** No: register (casual function words), not collection firmness. The DEC-70 benign
negatives already reuse some of these words ("Would you like…", "Just let me pull up…", "Don't
hesitate…") at 15% of training calls, and did not prevent it.
**Decision.** No retrain. The task's condition for retraining (firm language) is false, and the
remedy that fits the real cause (benign training sentences built around "like", "up." and
contractions) would be chosen from D's false positives: selection on the test set, which DEC-71
rules out. C cannot show the problem (0.07%), so a C-selected variant has nothing to select on.
CRITICAL recall floors, the precision-floor demotion and all thresholds are unchanged.
**Baseline kept (bench, `out/bench.json`).** POL-02 held-out caught recall 28.0% (7/25, Wilson
[14.3%, 47.6%]), precision 7.1%; realistic NEEDS_REVIEW 32.6%.
**Options considered (Vaibhav chose 1).**
1. Leave as is and present the diagnosis (recommended for the freeze): the cause is explained and
   reproducible, and nothing is tuned on D.
2. One pre-registered experiment: generate benign sentences mechanically from the *training*
   abuse phrases' own tokens (every non-insult word of each A/B/E/F abuse phrase, used benignly),
   add them to A/B at a fixed rate, retrain, and evaluate once on D against a fixed gate (POL-02
   clean D flag rate, POL-02 held-out recall not lower, S10 green). Disclose that the motivation
   came from D. Costs one more look at D.
3. Feature change for the abuse head (e.g. drop single function-word features): same D-leak
   caveat as 2, and a larger model change before the freeze.
**Reproduce.** `uv run python scripts/pol02_diagnostic.py` (about 20 s, read-only) prints every
number above: the three flag rates, the top features, the firmness-word count, the most common
flagged turns and the rewrite check. `tests/integration/test_pol02_diagnostic.py` (marked slow)
pins them.
