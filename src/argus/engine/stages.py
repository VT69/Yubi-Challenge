"""The CPU-bound cascade stages, run in worker processes (ARCHITECTURE §6).

Each worker process loads the detectors once (`init_worker`) and keeps them in a module global:
loading a pack, lexicons and a model per call would cost more than the call. That global lives
only in the engine's worker processes, never in domain code.

A stage never raises for a detector failure: it returns ERROR findings for the policies it
could not judge (fail closed). Only infrastructure failures (a broken process) propagate, and
the partition worker retries those.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from argus.detectors.classifier.detector import ClassifierDetector
from argus.detectors.tier1 import Tier1Detector
from argus.domain.enums import FindingKind, Tier
from argus.domain.models import CallRecord, ContactCounts, Finding
from argus.normalize.enrich import NormalizedCall, enrich
from argus.policies.event_stream import TextSignal
from argus.policies.lexicons import load_lexicons
from argus.policies.loader import load_pack
from argus.policies.registry import PolicyRegistry
from argus.policies.rules.base import DetectionContext, Detector, run_detector
from argus.policies.rules.registry import tier0_detectors
from argus.policies.schema import CallingWindowPolicy, ClassifierPolicy

STAGE_VERSION = "engine-stage/1.0.0"


@dataclass(frozen=True, slots=True)
class EngineConfig:
    pack_path: Path
    model_dir: Path


@dataclass(frozen=True, slots=True)
class Detectors:
    registry: PolicyRegistry
    tier0: dict[str, Detector]
    tier1: Tier1Detector
    classifier: ClassifierDetector
    candidate_zones: tuple[str, ...]
    lexicon_hash: str

    @property
    def classifier_ids(self) -> tuple[str, ...]:
        return tuple(p.id for p in self.registry.values() if isinstance(p, ClassifierPolicy))

    @property
    def rules_ids(self) -> tuple[str, ...]:
        """Policies the rules stage speaks for: Tier 0 rules and the Tier 1 lexicons."""
        return tuple(sorted(set(self.tier0) | set(self.classifier_ids)))


def load_detectors(config: EngineConfig) -> Detectors:
    registry = load_pack(config.pack_path)
    lexicons = load_lexicons(config.pack_path, registry)
    windows = [p for p in registry.values() if isinstance(p, CallingWindowPolicy)]
    zones = windows[0].params.candidate_timezones if windows else ("Asia/Kolkata",)
    return Detectors(
        registry=registry,
        tier0=tier0_detectors(registry),
        tier1=Tier1Detector(registry, lexicons),
        classifier=ClassifierDetector.load(config.model_dir, registry),
        candidate_zones=tuple(zones),
        lexicon_hash=lexicons.content_hash,
    )


_LOADED: Detectors | None = None


def init_worker(config: EngineConfig) -> None:
    global _LOADED  # one detector set per worker process, loaded once
    _LOADED = load_detectors(config)


def _detectors() -> Detectors:
    if _LOADED is None:
        raise RuntimeError("worker process was not initialised with init_worker")
    return _LOADED


def warm_up() -> bool:
    """A no-op that forces a worker process to start and load its detectors."""
    return _detectors() is not None


@dataclass(frozen=True, slots=True)
class RulesOutput:
    call: NormalizedCall | None  # None if normalization itself failed
    findings: tuple[Finding, ...]
    quotes: dict[str, tuple[str, ...]]  # policy id -> lexical evidence, for the judge


def run_rules(record: CallRecord, contacts: tuple[ContactCounts, ...]) -> RulesOutput:
    """enrich -> Tier 1 -> Tier 0. Tier 1 runs first because Tier 0 needs its text signals
    (INV-04/05/08); Tier 0 still runs if Tier 1 fails, and the failure is an ERROR finding."""
    loaded = _detectors()
    try:
        call = enrich(record, loaded.candidate_zones)
    except Exception as exc:  # fail closed: an unreadable call is judged by a human
        reason = f"normalization failed: {type(exc).__name__}"
        failed = errors(loaded.registry, loaded.rules_ids, Tier.STRUCTURAL, reason)
        return RulesOutput(None, tuple(failed), {})
    findings: list[Finding] = []
    quotes: dict[str, list[str]] = {}
    signals: tuple[TextSignal, ...] = ()
    try:
        tier1 = loaded.tier1.scan(call)
    except Exception as exc:  # fail closed, but keep the structural checks running
        reason = f"tier 1 failed: {type(exc).__name__}"
        findings += errors(loaded.registry, loaded.classifier_ids, Tier.LEXICAL, reason)
    else:
        signals = tier1.signals
        findings += tier1.findings
        for finding in tier1.findings:
            if finding.evidence is not None:
                quotes.setdefault(finding.policy_id, []).append(finding.evidence.quote)
    ctx = DetectionContext(contacts=contacts, signals=signals)
    for _, detector in sorted(loaded.tier0.items()):
        findings += run_detector(detector, call, ctx)
    return RulesOutput(call, tuple(findings), {k: tuple(v) for k, v in quotes.items()})


def run_classifier(call: NormalizedCall) -> tuple[Finding, ...]:
    loaded = _detectors()
    try:
        (findings,) = loaded.classifier.detect_batch([call])
    except Exception as exc:  # fail closed
        reason = f"tier 2 failed: {type(exc).__name__}"
        return tuple(errors(loaded.registry, loaded.classifier_ids, Tier.CLASSIFIER, reason))
    return tuple(findings)


def errors(
    registry: PolicyRegistry, policy_ids: Iterable[str], tier: Tier, message: str
) -> list[Finding]:
    """One ERROR finding per policy that could not be judged (-> NEEDS_REVIEW)."""
    return [
        Finding(
            policy_id=pid,
            policy_version=registry[pid].version,
            tier=tier,
            kind=FindingKind.ERROR,
            severity=registry[pid].severity,
            confidence=1.0,
            detector_version=STAGE_VERSION,
            message=message,
        )
        for pid in sorted(policy_ids)
    ]
