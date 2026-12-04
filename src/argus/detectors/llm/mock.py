"""A deterministic judge for tests and the Docker run: no network, no randomness.

It answers from the Tier 1/2 hints: a violation when the classifier score is at least 0.5 or a
lexical phrase was hit, quoting the lexical hits (which exist verbatim in the transcript). Its
reply is JSON text, so it passes through the same guard as a real provider.
"""

import json

from argus.detectors.llm.port import JudgeReply, JudgeRequest

MOCK_MODEL_ID = "mock-judge/1"


class MockJudge:
    async def judge(self, request: JudgeRequest) -> JudgeReply:
        hints = request.hints
        violation = hints.score >= 0.5 or bool(hints.lexical_quotes)
        confidence = max(hints.score, 0.9 if hints.lexical_quotes else 0.0)
        body = {
            "violation": violation,
            "confidence": round(confidence if violation else 1.0 - hints.score, 4),
            "evidence_quotes": list(hints.lexical_quotes[:5]) if violation else [],
            "rationale": "mock: derived from Tier 1/2 hints",
        }
        return JudgeReply(text=json.dumps(body, sort_keys=True), model_id=MOCK_MODEL_ID)
