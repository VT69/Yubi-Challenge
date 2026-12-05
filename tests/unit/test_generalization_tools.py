"""DEC-71: lexicon-score features, the configurable featurizer and the C-only tuning guard."""

from pathlib import Path

import joblib
import numpy as np
import pytest
from typer.testing import CliRunner

from argus import cli
from argus.detectors.classifier.features import FeatureParams, LexiconScores, new_featurizer
from argus.detectors.classifier.tune import STAGES, Candidate, coordinate_descent
from argus.policies.loader import load_pack

pytestmark = pytest.mark.unit

PACK = Path("policies/lending_v1.yaml")
LEXICONS = tuple(cli._head_lexicons(PACK, load_pack(PACK)))


def _texts(*rows: tuple[str, str]) -> np.ndarray:  # type: ignore[type-arg]
    table = np.empty((len(rows), 2), dtype=object)
    for i, (agent, context) in enumerate(rows):
        table[i] = (agent, context)
    return table


def test_lexicon_scores_give_the_best_hit_per_lexicon_for_agent_and_context() -> None:
    scores = LexiconScores(tuple(sorted(LEXICONS, key=lambda lex: lex.lexicon)))
    names = list(scores.get_feature_names_out())
    x = scores.fit_transform(_texts(("you idiot", ""), ("thank you", "you idiot")))
    assert x.shape == (2, 2 * len(LEXICONS))
    assert x[0, names.index("agent_abuse")] == pytest.approx(0.9)
    assert x[0, names.index("context_abuse")] == 0.0
    assert x[1, names.index("agent_abuse")] == 0.0
    assert x[1, names.index("context_abuse")] == pytest.approx(0.9)


def test_negated_hits_are_downgraded_like_tier_1() -> None:
    scores = LexiconScores(tuple(sorted(LEXICONS, key=lambda lex: lex.lexicon)))
    names = list(scores.get_feature_names_out())
    plain, negated = scores.transform(_texts(("the police will come", ""),
                                             ("no police verification is needed", "")))  # fmt: skip
    i = names.index("agent_threat")
    assert 0.0 < negated[i] < plain[i]


def test_featurizer_with_lexicons_round_trips_through_joblib(tmp_path: Path) -> None:
    """The model artifact is a joblib file, so the lexicon block must survive it exactly."""
    featurizer = new_featurizer(FeatureParams(min_df=1, lexicon_weight=3.0), LEXICONS)
    x = _texts(("pay now you idiot", "hello"), ("we will inform your employer", "no"))
    featurizer.fit(x)
    joblib.dump(featurizer, tmp_path / "f.joblib")
    loaded = joblib.load(tmp_path / "f.joblib")
    assert np.array_equal(featurizer.transform(x), loaded.transform(x))


def test_default_featurizer_has_no_lexicon_block_or_weights() -> None:
    """The shipped model's featurizer is the pre-DEC-71 one, so its artifact is unchanged."""
    featurizer = new_featurizer()
    assert featurizer.transformer_weights is None
    assert [name for name, _, _ in featurizer.transformers] == [
        "agent_word", "agent_char", "context_word", "context_char"]  # fmt: skip


def test_tuning_refuses_a_plan_that_contains_the_held_out_family(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(cli.TUNING_PLAN, "selection", (("C", "D"), 2500))
    result = CliRunner().invoke(cli.app, ["tune", "--out", str(tmp_path), "--n", "100"])
    assert result.exit_code != 0 and "held-out family D" in result.output


def test_the_shipped_tuning_plan_never_uses_the_held_out_family() -> None:
    assert all("D" not in families for families, _ in cli.TUNING_PLAN.values())
    assert cli.TUNING_PLAN["selection"][0] == ("C",)


def test_coordinate_descent_keeps_the_best_feasible_value_per_stage() -> None:
    """Pure search logic with a fake evaluator: feasibility first, then the objective."""

    def evaluate(c: Candidate) -> dict[str, object]:
        lex, cost = c.params.lexicon_weight, abs(c.logistic_c - 0.3)
        return {"feasible": lex != 10.0, "objective": -lex + cost}

    best, trials = coordinate_descent(evaluate, Candidate(FeatureParams()))
    assert best.params.lexicon_weight == 3.0  # 10.0 scores better but is infeasible
    assert best.logistic_c == 0.3
    assert len(trials) == sum(len(values) for _, values, _ in STAGES)
