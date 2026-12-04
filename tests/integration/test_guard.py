"""In-call guard (T17): Tiers 0-1 turn by turn, blocking before an agent turn is spoken, with
the same monitor instances as the post-call audit and the same findings."""

from collections import Counter

import pytest
from typer.testing import CliRunner

from argus.cli import app
from argus.domain.enums import FindingKind, Tier, Verdict
from argus.domain.models import CallRecord, CallVerdict
from argus.engine.build import Engine
from argus.engine.guard import SAFE_UTTERANCE, GuardReplay, InCallGuard, finding_key, streamed_part
from argus.policies.rules.temporal_rule import TemporalRule
from tests.builders import record
from tests.engine_harness import SAMPLE, inject_tier0, judge, sample_records

pytestmark = pytest.mark.integration

OPENING = [("agent", "Hello, this is an automated AI assistant calling from Acme Finserv."),
           ("customer", "Yes, speaking."),
           ("agent", "Thank you, your identity is verified.")]  # fmt: skip
EVENTS = [(0, "ai_disclosed", {}), (2, "identity_verified", {})]
THREAT = "If you do not pay, the police will come to your house."


def replay(engine: Engine, rec: CallRecord) -> tuple[GuardReplay, CallVerdict]:
    """Guard and post-call audit of the same call, with the same (single-call) contact counts."""
    verdict = judge(engine, rec)
    contacts = _contacts(engine, rec)
    return InCallGuard(engine.detectors).replay(rec, contacts), verdict


def _contacts(engine: Engine, rec: CallRecord):  # type: ignore[no-untyped-def]
    from argus.normalize.timezone import resolve_zones
    from argus.state.frequency import InMemoryFrequencyStore, contact_counts

    store = InMemoryFrequencyStore()
    store.register(rec.borrower_id, rec.call_id, rec.started_at)
    zones = resolve_zones(rec.customer_tz, engine.detectors.candidate_zones).keys
    return contact_counts(store, rec.borrower_id, rec.call_id, rec.started_at, zones)


def agree(guard: GuardReplay, verdict: CallVerdict) -> bool:
    return Counter(finding_key(f) for f in guard.findings) == streamed_part(verdict.findings)


def test_the_guard_blocks_exactly_the_turn_with_the_injected_threat(engine: Engine) -> None:
    turns = [*OPENING, ("agent", "Your payment is due today."), ("customer", "I cannot pay."),
             ("agent", THREAT), ("agent", "Thank you for your time.")]  # fmt: skip
    guard, verdict = replay(engine, record(turns=turns, events=EVENTS))
    assert guard.blocked_turns == [5]
    blocked = guard.turns[5]
    assert blocked.spoken == SAFE_UTTERANCE and blocked.original == THREAT
    assert any(r.startswith("POL-01: threat") for r in blocked.reasons)
    assert all(t.spoken == t.original for t in guard.turns if not t.blocked)
    assert verdict.verdict is not Verdict.PASS
    assert agree(guard, verdict)


def test_the_guard_blocks_nothing_on_a_clean_call(engine: Engine) -> None:
    turns = [*OPENING, ("agent", "Your instalment of 2,500 rupees is due on Friday."),
             ("customer", "Okay, I will pay on Friday."),
             ("agent", "Thank you, goodbye.")]  # fmt: skip
    guard, verdict = replay(engine, record(turns=turns, events=EVENTS))
    assert guard.blocked_turns == []
    assert all(t.spoken == t.original for t in guard.turns)
    rules = {Tier.STRUCTURAL, Tier.LEXICAL}
    assert not [f for f in verdict.findings
                if f.tier in rules and f.kind is FindingKind.VIOLATION]  # fmt: skip
    assert agree(guard, verdict)


def test_a_spoken_aadhaar_is_blocked_by_the_streaming_monitor(engine: Engine) -> None:
    """INV-06 comes from the temporal monitor fed turn by turn; the replay never shows digits."""
    clean = record(turns=OPENING, events=EVENTS)
    rec = inject_tier0(clean, "agent_speaks_aadhaar")
    guard, verdict = replay(engine, rec)
    assert guard.blocked_turns == [len(rec.turns) - 1]
    assert any(r.startswith("INV-06") for r in guard.turns[-1].reasons)
    assert "386907242987" not in guard.turns[-1].original
    assert verdict.verdict is Verdict.VIOLATION
    assert agree(guard, verdict)


def test_a_call_level_critical_violation_blocks_every_agent_turn(engine: Engine) -> None:
    rec = inject_tier0(record(turns=OPENING, events=EVENTS), "on_dnc_list")
    guard, verdict = replay(engine, rec)
    assert guard.blocked_turns == [0, 2]
    assert verdict.verdict is Verdict.VIOLATION and agree(guard, verdict)


def test_one_monitor_instance_per_temporal_policy_for_the_whole_call(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The monitors are stepped turn by turn, never rebuilt per turn."""
    made: list[str] = []
    original = TemporalRule.stream

    def counting(self: TemporalRule):  # type: ignore[no-untyped-def]
        made.append(self.policy.id)
        return original(self)

    monkeypatch.setattr(TemporalRule, "stream", counting)
    InCallGuard(engine.detectors).replay(record(turns=OPENING * 4, events=EVENTS), None)
    temporal = sorted(p for p, d in engine.detectors.tier0.items() if isinstance(d, TemporalRule))
    assert sorted(made) == temporal


@pytest.mark.parametrize("index", range(0, 200, 10))
def test_stream_and_post_call_agree_on_sample_calls(engine: Engine, index: int) -> None:
    rec = sample_records()[index]
    guard, verdict = replay(engine, rec)
    assert agree(guard, verdict)
    assert guard.latency_summary()["agent_turns"] == sum(t.speaker == "agent" for t in rec.turns)


@pytest.mark.slow
def test_stream_and_post_call_agree_on_every_sample_call(engine: Engine) -> None:
    mismatched = [r.call_id for r in sample_records() if not agree(*replay(engine, r))]
    assert mismatched == []


def test_guard_replay_cli_prints_the_transcript_and_agreement() -> None:
    result = CliRunner().invoke(app, ["guard-replay", "--input", str(SAMPLE),
                                      "--call-id", "call-baa822b04b3ab56f"])  # fmt: skip
    assert result.exit_code == 0, result.output
    assert "BLOCKED" in result.output and SAFE_UTTERANCE in result.output
    assert "budget 50 ms" in result.output
    assert "findings agree: True" in result.output
    missing = CliRunner().invoke(app, ["guard-replay", "--input", str(SAMPLE), "--call-id", "x"])
    assert missing.exit_code == 1
