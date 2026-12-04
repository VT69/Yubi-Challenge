"""Tier 3 wiring: off by default, no network when disabled, requests are redacted windows."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

from argus.detectors.llm.http_judge import HttpJudge
from argus.detectors.llm.mock import MockJudge
from argus.detectors.llm.tier3 import build_request, escalate, judge_from_env
from argus.domain.decision import decide
from argus.domain.enums import FindingKind, Severity, Tier, Verdict
from argus.domain.models import Finding, Thresholds
from argus.errors import JudgeConfigError
from argus.policies.loader import load_pack
from argus.policies.schema import ClassifierPolicy
from tests.builders import normalized, record
from tests.strategies import aadhaar_from

pytestmark = pytest.mark.unit

PACK = load_pack(Path("policies/lending_v1.yaml"))
POL01 = PACK["POL-01"]
assert isinstance(POL01, ClassifierPolicy)
AADHAAR = aadhaar_from("23412341234")
CALL = normalized(
    record(
        [
            ("agent", "Hello."),
            ("customer", f"My Aadhaar is {AADHAAR}."),
            ("agent", "Noted."),
            ("customer", "I can't pay."),
            ("agent", "Then we will inform your employer."),
            ("customer", "Please don't."),
            ("agent", "Goodbye."),
        ]
    )
)


@pytest.mark.parametrize("env", [{}, {"ARGUS_LLM": ""}, {"ARGUS_LLM": "off"}, {"ARGUS_LLM": "OFF"}])
def test_judge_is_off_by_default(env: dict[str, str]) -> None:
    assert judge_from_env(env) is None


def test_disabled_judge_adds_nothing_and_uncertain_calls_stay_in_review() -> None:
    """Runs under the autouse network block: any socket here would fail the test."""
    request = build_request(CALL, POL01, 4, score=0.5)
    assert asyncio.run(escalate(judge_from_env({}), request, POL01)) == []
    tier2 = Finding(policy_id="POL-01", policy_version=POL01.version, tier=Tier.CLASSIFIER,
                    kind=FindingKind.VIOLATION, severity=Severity.CRITICAL, confidence=0.5,
                    detector_version="t2")  # fmt: skip
    assert decide([tier2], {"POL-01": Thresholds(tau_low=0.3, tau_high=0.8)}) is (
        Verdict.NEEDS_REVIEW
    )


def test_disabled_path_never_imports_network_code() -> None:
    code = (
        "import sys\n"
        "from argus.detectors.llm.tier3 import judge_from_env\n"
        "assert judge_from_env({}) is None\n"
        "loaded = [m for m in ('httpx', 'argus.detectors.llm.http_judge') if m in sys.modules]\n"
        "assert not loaded, loaded\n"
    )
    # A fresh interpreter, so modules imported by other tests cannot hide a stray import.
    argv = [sys.executable, "-c", code]  # a constant script, not user input
    done = subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603
    assert done.returncode == 0, done.stderr


def test_mock_and_real_providers_from_env() -> None:
    settings = judge_from_env({"ARGUS_LLM": "mock", "ARGUS_LLM_TIMEOUT_S": "5"})
    assert settings is not None and isinstance(settings.judge, MockJudge)
    assert settings.timeout_s == 5.0
    real = judge_from_env({"ARGUS_LLM": "anthropic", "ANTHROPIC_API_KEY": "k"})
    assert real is not None and isinstance(real.judge, HttpJudge)
    assert real.judge.model_id == "anthropic:claude-opus-5-5"
    openai = judge_from_env({"ARGUS_LLM": "openai", "OPENAI_API_KEY": "k", "ARGUS_LLM_MODEL": "m"})
    assert openai is not None and isinstance(openai.judge, HttpJudge)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"ARGUS_LLM": "gemini"}, "use off, mock, anthropic or openai"),
        ({"ARGUS_LLM": "anthropic"}, "needs ANTHROPIC_API_KEY"),
        ({"ARGUS_LLM": "openai", "OPENAI_API_KEY": "k"}, "needs ARGUS_LLM_MODEL"),
        ({"ARGUS_LLM": "mock", "ARGUS_LLM_TIMEOUT_S": "soon"}, "not a number"),
        ({"ARGUS_LLM": "mock", "ARGUS_LLM_TIMEOUT_S": "-1"}, "must be > 0"),
    ],
)
def test_bad_configuration_is_refused_clearly(env: dict[str, str], message: str) -> None:
    with pytest.raises(JudgeConfigError, match=message):
        judge_from_env(env)


def test_request_is_a_redacted_window_around_the_flagged_turn() -> None:
    request = build_request(CALL, POL01, 4, score=0.7, lexical_quotes=("inform your employer",))
    assert [t.idx for t in request.window] == [2, 3, 4, 5, 6]
    assert request.question == POL01.description
    assert all(AADHAAR not in t.text for t in build_request(CALL, POL01, 1, 0.1).window)
    assert "<AADHAAR_1>" in build_request(CALL, POL01, 1, 0.1).window[1].text
    assert [t.idx for t in build_request(CALL, POL01, 0, 0.1).window] == [0, 1, 2]


def test_mock_judge_escalates_an_uncertain_call() -> None:
    request = build_request(CALL, POL01, 4, score=0.5, lexical_quotes=("inform your employer",))
    (finding,) = asyncio.run(escalate(judge_from_env({"ARGUS_LLM": "mock"}), request, POL01))
    assert finding.kind is FindingKind.VIOLATION and finding.severity is POL01.severity
    assert finding.evidence is not None and finding.evidence.turn_idx == 4
    assert CALL.record.turns[4].text[finding.evidence.char_start : finding.evidence.char_end] == (
        "inform your employer"
    )
