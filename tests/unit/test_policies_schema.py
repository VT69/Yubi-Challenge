"""Policy entry schema: the kind/check/pattern unions and their field validation."""

from datetime import time
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from argus.domain.enums import Tier
from argus.policies.schema import (
    AbsencePolicy,
    BoundedExistencePolicy,
    CallingWindowPolicy,
    ClassifierPolicy,
    ConsentPolicy,
    HybridPolicy,
    LexicalPolicy,
    Policy,
    PolicyEntry,
    PrecedencePolicy,
    ResponsePolicy,
)
from tests import policy_samples as s

pytestmark = pytest.mark.unit

ENTRY = TypeAdapter[Policy](PolicyEntry)


def validate(raw: dict[str, Any]) -> Policy:
    return ENTRY.validate_python(raw)


def rejects(raw: dict[str, Any], *fragments: str) -> None:
    with pytest.raises(ValidationError) as info:
        validate(raw)
    text = str(info.value)
    for fragment in fragments:
        assert fragment in text, text


# ------------------------------------------------------------------ the tagged union


def test_each_kind_validates_to_its_model() -> None:
    assert isinstance(validate(s.calling_window()), CallingWindowPolicy)
    assert isinstance(validate(s.precedence()), PrecedencePolicy)
    assert isinstance(validate(s.classifier()), ClassifierPolicy)
    assert isinstance(validate(s.hybrid()), HybridPolicy)
    lexical = {**s.classifier(), "kind": "lexical", "lexicons": ["lexicons/threat.yaml"]}
    for key in ("head", "alpha", "review_budget"):
        del lexical[key]
    assert isinstance(validate(lexical), LexicalPolicy)


def test_unknown_kind_is_rejected() -> None:
    rejects({**s.precedence(), "kind": "regex"}, "'regex'", "kind")


def test_unknown_temporal_pattern_is_rejected() -> None:
    rejects({**s.precedence(), "pattern": "eventually"}, "'eventually'", "pattern")


def test_missing_pattern_is_rejected() -> None:
    raw = s.precedence()
    del raw["pattern"]
    rejects(raw, "pattern")


def test_unknown_structural_check_is_rejected() -> None:
    rejects({**s.calling_window(), "check": "weekend_ban"}, "'weekend_ban'", "check")


def test_misspelled_field_is_rejected_not_ignored() -> None:
    rejects(s.precedence(severty="HIGH"), "severty", "Extra inputs are not permitted")


def test_tier_and_ref() -> None:
    assert validate(s.calling_window()).tier is Tier.STRUCTURAL
    assert validate(s.precedence()).tier is Tier.STRUCTURAL
    assert validate(s.hybrid()).tier is Tier.STRUCTURAL
    assert validate(s.classifier()).tier is Tier.CLASSIFIER
    assert validate(s.precedence(version="1.2.0")).ref == "INV-05@1.2.0"


def test_entries_are_frozen() -> None:
    policy = validate(s.precedence())
    with pytest.raises(ValidationError):
        policy.severity = "CRITICAL"  # type: ignore[assignment]


# ------------------------------------------------------------------ common fields


@pytest.mark.parametrize("version", ["1.0.0", "0.1.0", "10.20.30", "1.2.3-rc.1+build.5"])
def test_valid_semver(version: str) -> None:
    assert validate(s.precedence(version=version)).version == version


@pytest.mark.parametrize("version", ["1.0", "v1.0.0", "01.0.0", "1.0.0.0", "1.0.0-", ""])
def test_bad_semver_is_rejected(version: str) -> None:
    rejects(s.precedence(version=version), "semantic version")


def test_numeric_version_is_rejected() -> None:
    # YAML reads an unquoted 1.0 as a float; it must not be coerced to "1.0".
    rejects(s.precedence(version=1.0), "version")


@pytest.mark.parametrize("policy_id", ["inv-01", "INV01", "INV-1", "INV-01 ", ""])
def test_bad_id_is_rejected(policy_id: str) -> None:
    rejects(s.precedence(id=policy_id), "id")


def test_unknown_severity_is_rejected() -> None:
    rejects(s.precedence(severity="LOW"), "severity")


# ------------------------------------------------------------------ calling window (DEC-18)


def test_calling_window_parses_times() -> None:
    policy = validate(s.calling_window("08:00", "19:00"))
    assert isinstance(policy, CallingWindowPolicy)
    assert (policy.params.start, policy.params.end) == (time(8), time(19))
    assert policy.params.tz_source == "customer"


def test_calling_window_full_day_bounds_are_allowed() -> None:
    policy = validate(s.calling_window("00:00", "23:59"))
    assert isinstance(policy, CallingWindowPolicy)


def test_overnight_window_is_rejected() -> None:
    """A window that crosses midnight (20:00-06:00) is rejected, never wrapped (DEC-18)."""
    rejects(s.calling_window("20:00", "06:00"), "cross midnight")


def test_empty_window_is_rejected() -> None:
    rejects(s.calling_window("09:00", "09:00"), "must be before end")


def test_unquoted_yaml_time_gets_a_quoting_hint() -> None:
    # What yaml.safe_load produces for an unquoted 19:00.
    rejects(s.calling_window("08:00", 1140), "quote it")


@pytest.mark.parametrize("value", ["8:00", "24:00", "19:60", "19:00:00", "7pm", ""])
def test_malformed_time_is_rejected(value: str) -> None:
    rejects(s.calling_window(start=value), "HH:MM")


def test_calling_window_rejects_unknown_tz_source() -> None:
    raw = s.calling_window()
    raw["params"]["tz_source"] = "agent"
    rejects(raw, "tz_source")


def test_calling_window_defaults_judge_start_only_in_ist() -> None:
    """DEC-28: end overrun is off by default; with no zones listed, IST is the only candidate."""
    policy = validate(s.calling_window())
    assert isinstance(policy, CallingWindowPolicy)
    assert policy.params.enforce_end is False
    assert policy.params.candidate_timezones == ("Asia/Kolkata",)


def test_calling_window_accepts_end_flag_and_candidate_zones() -> None:
    raw = s.calling_window()
    raw["params"] |= {"enforce_end": True, "candidate_timezones": ["Asia/Kolkata", "Asia/Dubai"]}
    policy = validate(raw)
    assert isinstance(policy, CallingWindowPolicy)
    assert policy.params.enforce_end is True
    assert policy.params.candidate_timezones == ("Asia/Kolkata", "Asia/Dubai")


@pytest.mark.parametrize(
    ("zones", "fragment"),
    [
        (["Asia/Calcutta_Typo"], "not a valid IANA time zone"),
        (["../etc/passwd"], "not a valid IANA time zone"),
        (["localtime"], "not a valid IANA time zone"),  # the host's zone (DEC-41)
        ([""], "not a valid IANA time zone"),
        ([], "candidate_timezones"),
        (["Asia/Kolkata", "Asia/Kolkata"], "duplicate entries"),
        ("Asia/Kolkata", "candidate_timezones"),  # a bare string is not a list of zones
    ],
)
def test_calling_window_rejects_bad_candidate_zones(zones: object, fragment: str) -> None:
    raw = s.calling_window()
    raw["params"]["candidate_timezones"] = zones
    rejects(raw, fragment)


@pytest.mark.parametrize("flag", ["false", 0, 1, None])
def test_enforce_end_must_be_a_real_boolean(flag: object) -> None:
    raw = s.calling_window()
    raw["params"]["enforce_end"] = flag
    rejects(raw, "enforce_end")


def test_calling_window_requires_params() -> None:
    raw = s.calling_window()
    del raw["params"]
    rejects(raw, "params")


# ------------------------------------------------------------------ other structural checks


def test_frequency_cap_day_must_not_exceed_week() -> None:
    raw = {**s.calling_window(), "check": "frequency_cap"}
    raw["params"] = {"max_per_day": 3, "max_per_week": 7}
    assert validate(raw).tier is Tier.STRUCTURAL
    raw["params"] = {"max_per_day": 8, "max_per_week": 7}
    rejects(raw, "max_per_day 8 > max_per_week 7")
    raw["params"] = {"max_per_day": 0, "max_per_week": 7}
    rejects(raw, "max_per_day")


def test_consent_check_needs_no_params_and_accepts_none() -> None:
    raw = {**s.calling_window(), "check": "consent"}
    del raw["params"]
    assert isinstance(validate(raw), ConsentPolicy)
    rejects({**raw, "params": {"window": 1}}, "window")


# ------------------------------------------------------------------ temporal patterns


def test_event_references_are_checked() -> None:
    rejects(s.precedence(cause="event.identity_verifed"), "unknown platform event")
    rejects(s.precedence(cause="identity_verified"), "not an event reference")
    rejects(s.precedence(cause="signal.Bad-Name"), "not an event reference")


def test_precedence_cause_and_effect_must_differ() -> None:
    rejects(s.precedence(effect="event.identity_verified"), "both")


def test_absence_and_response_patterns() -> None:
    absence = {**s.precedence(), "pattern": "absence", "event": "signal.agent_pii"}
    del absence["cause"], absence["effect"]
    assert isinstance(validate(absence), AbsencePolicy)

    response = {
        **s.precedence(),
        "pattern": "response",
        "trigger": "signal.hardship_cue",
        "response": "event.transfer_offered",
        "within_turns": 2,
    }
    del response["cause"], response["effect"]
    assert isinstance(validate(response), ResponsePolicy)
    rejects({**response, "within_turns": 0}, "within_turns")
    rejects({**response, "response": "signal.hardship_cue"}, "both")


def test_absence_final_on_text_is_only_for_signals() -> None:
    """DEC-27 exemption: only a text signal can be marked final; events are final anyway."""
    raw = {**s.precedence(), "pattern": "absence", "event": "signal.agent_pii"}
    del raw["cause"], raw["effect"]
    policy = validate(raw)
    assert isinstance(policy, AbsencePolicy)
    assert policy.final_on_text is False
    exempt = validate({**raw, "final_on_text": True})
    assert isinstance(exempt, AbsencePolicy)
    assert exempt.final_on_text is True
    rejects({**raw, "event": "event.debt_disclosed", "final_on_text": True}, "final_on_text")
    rejects({**raw, "final_on_text": "yes"}, "final_on_text")


def test_bounded_existence_text_fallback_must_be_a_signal() -> None:
    raw = {**s.precedence(), "pattern": "bounded_existence", "event": "event.ai_disclosed"}
    del raw["cause"], raw["effect"]
    raw["within_turns"] = 3
    policy = validate({**raw, "text_fallback": "signal.ai_disclosure"})
    assert isinstance(policy, BoundedExistencePolicy)
    assert policy.text_fallback == "signal.ai_disclosure"
    without = validate(raw)
    assert isinstance(without, BoundedExistencePolicy)
    assert without.text_fallback is None
    rejects({**raw, "text_fallback": "event.ai_disclosed"}, "must be a signal.<name>")


def test_bounded_existence_needs_a_bound() -> None:
    raw = {**s.precedence(), "pattern": "bounded_existence", "event": "signal.ai_disclosure"}
    del raw["cause"], raw["effect"]
    rejects(raw, "needs within_turns")
    policy = validate({**raw, "within_turns": 3})
    assert isinstance(policy, BoundedExistencePolicy)
    assert policy.within_ms is None
    assert isinstance(validate({**raw, "within_ms": 30_000}), BoundedExistencePolicy)


# ------------------------------------------------------------------ classifier and hybrid


@pytest.mark.parametrize("alpha", [0.0, 1.0, -0.1, 1, float("nan")])
def test_classifier_alpha_must_be_an_open_fraction(alpha: float) -> None:
    rejects(s.classifier(alpha=alpha), "alpha")


def test_classifier_requires_threshold_spec() -> None:
    """A scored policy without alpha/review_budget cannot be loaded (DEC-10 backstop)."""
    for key in ("head", "alpha", "review_budget"):
        raw = s.classifier()
        del raw[key]
        rejects(raw, key)


@pytest.mark.parametrize(
    "path",
    ["/etc/lex.yaml", "../lex.yaml", "a/../../lex.yaml", "C:/lex.yaml", "a\\b.yaml", "x.txt"],
)
def test_lexicon_paths_stay_inside_the_pack(path: str) -> None:
    rejects(s.classifier(lexicons=[path]), "lexicon path")


def test_hybrid_triggers_may_be_events_or_signals() -> None:
    """DEC-27: an event trigger gives a final verdict, a signal trigger caps at review."""
    triggers = ["event.transfer_requested", "signal.hardship_cue"]
    policy = validate(s.hybrid(triggers=triggers))
    assert isinstance(policy, HybridPolicy)
    assert policy.triggers == tuple(triggers)


def test_hybrid_triggers_must_be_distinct_known_refs() -> None:
    rejects(s.hybrid(triggers=["event.transfer_requestd"]), "unknown platform event")
    rejects(s.hybrid(triggers=["signal.a", "signal.a"]), "duplicate triggers")
    rejects(s.hybrid(triggers=[]), "triggers")
    rejects(s.hybrid(response="signal.hardship_cue"), "also a trigger")


# ------------------------------------------------------------------ review triggers (DEC-26)


def test_review_triggers_default_to_none() -> None:
    assert validate(s.precedence()).review_triggers == ()


def test_review_triggers_on_any_kind() -> None:
    triggers = ["signal.leak_match"]
    for raw in (s.precedence(), s.classifier(), s.calling_window(), s.hybrid()):
        assert validate({**raw, "review_triggers": triggers}).review_triggers == tuple(triggers)


@pytest.mark.parametrize(
    ("triggers", "fragment"),
    [
        (["event.debt_disclosed"], "must be a signal.<name>"),
        (["leak_match"], "not an event reference"),
        (["signal.Leak"], "not an event reference"),
        (["signal.leak_match", "signal.leak_match"], "duplicate entries"),
    ],
)
def test_review_triggers_must_be_distinct_signals(triggers: list[str], fragment: str) -> None:
    rejects(s.precedence(review_triggers=triggers), fragment)
