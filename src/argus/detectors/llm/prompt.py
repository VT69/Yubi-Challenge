"""Render the judge prompt from its template file (kept out of code so it can be reviewed and
versioned on its own)."""

from importlib.resources import files

from argus.detectors.llm.port import JudgeRequest

PROMPT_VERSION = "judge_v1"
_TEMPLATE = (files("argus.detectors.llm") / "prompts" / f"{PROMPT_VERSION}.txt").read_text(
    encoding="utf-8"
)


def render(request: JudgeRequest) -> str:
    transcript = "\n".join(f"[{t.idx}] {t.speaker.upper()}: {t.text}" for t in request.window)
    return _TEMPLATE.format(
        policy_id=request.policy_id,
        policy_version=request.policy_version,
        question=request.question,
        transcript=transcript,
    )
