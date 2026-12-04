"""Tier 1 latency per call on data/sample (ARCHITECTURE §4.3 budget: ~1-3 ms per call).

Run with `uv run pytest -m bench tests/benchmarks/test_lexical_latency.py -s`.
"""

import statistics
import time
from pathlib import Path

import pytest

from argus.detectors.tier1 import Tier1Detector
from argus.normalize.enrich import enrich
from argus.policies.lexicons import load_lexicons
from argus.policies.loader import load_pack
from argus.simulate.io import read_calls
from argus.simulate.metadata import ZONES

pytestmark = pytest.mark.bench


def test_lexical_tier_p95_latency_on_the_sample() -> None:
    pack_path = Path("policies/lending_v1.yaml")
    pack = load_pack(pack_path)
    detector = Tier1Detector(pack, load_lexicons(pack_path, pack))  # built once, like the engine
    calls = [enrich(c, ZONES) for c in read_calls(Path("data/sample/calls.jsonl"))]
    for call in calls[:20]:
        detector.scan(call)  # warm-up
    timings = []
    for _ in range(5):
        for call in calls:
            started = time.perf_counter()
            detector.scan(call)
            timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    p95 = timings[int(0.95 * len(timings)) - 1]
    print(f"\nTier 1 per call over {len(timings)} scans: p50 {statistics.median(timings):.3f} ms, "
          f"p95 {p95:.3f} ms, max {timings[-1]:.3f} ms")  # fmt: skip
    assert p95 < 5.0
