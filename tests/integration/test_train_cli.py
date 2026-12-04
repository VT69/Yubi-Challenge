"""`argus train` fails clearly, without writing artifacts, when calibration is too small."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app

pytestmark = pytest.mark.integration


def test_train_refuses_a_calibration_set_too_small_for_alpha(tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["train", "--out", str(tmp_path / "m"), "--n", "300"])
    assert result.exit_code == 1
    assert "conformal threshold needs at least" in result.output
    assert not (tmp_path / "m").exists()
