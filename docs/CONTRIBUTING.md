# Contributing to Argus

Engineering standards for the codebase. The design itself is in `docs/ARCHITECTURE.md`, and
recorded decisions (including the exceptions to the rules below) are in `docs/DECISIONS.md`.

## 1. Architecture map and dependency rules

```
src/argus/
  domain/      pure models, enums, decision function, canonical hashing. Imports NOTHING from argus.
  normalize/   text, spoken numbers, PII redaction, timezone, enrichment.     -> domain
  policies/    YAML schema + loader, registry, temporal monitor DSL, Tier 0 rules -> domain, normalize
  detectors/   lexical (Tier 1), classifier (Tier 2), llm (Tier 3)            -> domain, normalize, policies
  state/       FrequencyStore port + in-memory / SQLite adapters              -> domain
  engine/      cascade orchestrator, router, workers, timeouts                -> everything above
  audit/       hash-chained log, evidence helpers                             -> domain
  sinks/       repositories, review queue, alerts, metrics, report            -> domain, audit
  ingest/      CallSource port + JSONL / queue adapters                       -> domain
  monitoring/  drift (PSI), SPC on violation rates                            -> domain
  simulate/    call grammar, template families, violation injection, mutators -> domain, normalize
  cli.py       Typer app; the only place that wires concrete adapters together
```

- Ports are `typing.Protocol` classes defined in the package that *consumes* them (exception:
  shared ports live in `domain/ports.py`, DEC-02).
- Adapters live at the edges. The engine depends on ports, never on SQLite or files directly.
- `simulate/` is test-data tooling: production code must never import it, and detectors must never
  see generator labels or template families.

## 2. Coding standards

- Full type hints; `mypy --strict` clean; `ruff check` + `ruff format` clean.
- Pydantic v2 models with `frozen=True` at boundaries; `@dataclass(frozen=True, slots=True)` is fine
  for internal hot-path structures.
- Domain code is pure: no I/O, no clocks, no global mutable state.
- Determinism: randomness only via an injected seeded `random.Random` or `numpy.random.Generator`.
  Sort wherever output order matters. Canonical JSON = `sort_keys=True, separators=(",", ":")`.
  Never use Python's built-in `hash()` for partitioning or ids (it is salted per process); use
  `hashlib.blake2b`.
- Time: timezone-aware UTC internally; `zoneinfo` for local time; never naive datetimes.
- Money: integer paise (or `Decimal`), never float.
- Errors: domain exceptions in `argus/errors.py`; no bare `except`; a detector failure becomes an
  error finding (fail closed), never a silent PASS.
- Logging: `structlog` JSON. Log `call_id`, never raw transcript text or PII.
- Line endings: LF everywhere (enforced by `.gitattributes`).
- Comments explain *why*, not *what*. Short Google-style docstrings. Keep modules under ~300 lines.
- Prefer boring, explicit code that can be explained line by line over clever abstractions.

## 3. Testing standards

- Layout: `tests/unit`, `tests/invariants`, `tests/metamorphic`, `tests/adversarial`,
  `tests/integration`, `tests/benchmarks`. Shared Hypothesis strategies in `tests/strategies.py`.
- Pytest markers: `unit`, `invariant`, `metamorphic`, `adversarial`, `integration`, `bench`, `slow`.
- Hypothesis profiles in `tests/conftest.py`: `dev` (fast, default) and `ci` (more examples),
  `derandomize=True` so runs are reproducible.
- `make test` (everything except `bench` and `slow`) must stay under ~90 s.
- Every rule or detector gets positive, negative and edge-case tests. Invariant tests name their ID
  (S1–S10, ARCHITECTURE §7) in the docstring.
- Tests never use the network (a fixture blocks sockets).
