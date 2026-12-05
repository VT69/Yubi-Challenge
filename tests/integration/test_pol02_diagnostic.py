"""scripts/pol02_diagnostic.py reproduces the DEC-73 numbers that SUBMISSION.md §7 cites."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slow]

ROOT = Path(__file__).resolve().parents[2]


def test_pol02_diagnostic_reproduces_the_documented_numbers() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/pol02_diagnostic.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
    )
    out = result.stdout
    assert "(a) calibration C, seed 2000: 1 / 1412 = 0.07%" in out
    assert "(b) fresh clean A-C, seed 3760: 0 / 2000 = 0.00%" in out
    assert "(c) clean D, seed 3740: 378 / 2000 = 18.90%" in out
    assert "windows with a collection/firmness word: 4 / 378" in out
    assert "still >= tau_low after rewriting: 0 / 378" in out
