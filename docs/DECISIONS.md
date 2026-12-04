# Decisions log

Design decisions that refine or override `docs/ARCHITECTURE.md`. Where a task prompt conflicts
with this file, this file wins. Each entry records the decision, why, and where it is enforced.

> DEC-01 and DEC-04 to DEC-07 were referenced before this file existed, but their text was never
> written down here. They are reserved; fill them in rather than reusing the numbers.

| ID | Status | Summary |
| --- | --- | --- |
| DEC-01 | reserved | *(text not recorded)* |
| DEC-02 | accepted | Port protocols live in `argus/domain/ports.py` |
| DEC-03 | accepted | `customer_tz` optional; `AgentEvent.seq`; events ordered by `(turn_idx, seq)` |
| DEC-04 – DEC-07 | reserved | *(text not recorded)* |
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
| DEC-18 | proposed | Policy schema: nested tags (`kind` → `check`/`pattern`); same-day calling windows only |
| DEC-19 | proposed | Registry is id-sorted and immutable; `pack_hash` = sha256 of the canonical validated pack |
| DEC-20 | proposed | Text normalization: two mapped views (normalized, matching), chunk-level NFKC + casefold |
| DEC-21 | proposed | Amounts need a currency cue or a lakh/crore word; exact Fraction arithmetic |

---

## DEC-02 — Ports live in `domain/ports.py`

**Decision.** `typing.Protocol` ports go in `src/argus/domain/ports.py`. This overrides CLAUDE.md §4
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

## DEC-14 — Datetimes

**Decision.** `started_at` and both snapshot `as_of` fields use Pydantic `AwareDatetime` (naive
values are rejected) and are converted to UTC by a validator.
**Why.** The same instant written with different offsets is the same input, so it must produce the
same `input_hash` (S5).

## DEC-15 — Canonical JSON

**Decision.** `canonical_json(model)` = `model.model_dump(mode="json")` →
`json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)` → UTF-8
bytes. `input_hash(record)` = sha256 hex of that. A golden-hash unit test pins the format.
**Why.** This is the CLAUDE.md §5 canonical form. `allow_nan=False` keeps the output strict JSON.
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

