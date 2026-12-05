"""Generator: determinism, valid records, truthful labels, coverage and label isolation."""

import re
import time
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from argus.domain.enums import EventKind
from argus.domain.models import CallRecord
from argus.policies.loader import load_pack
from argus.simulate.generator import GeneratedCall, GeneratorConfig, generate
from argus.simulate.io import read_calls, read_labels, write_dataset
from argus.simulate.metadata import ZONES

pytestmark = pytest.mark.unit

PACK = Path("policies/lending_v1.yaml")


@cache
def dataset(n: int = 2000, seed: int = 42) -> tuple[GeneratedCall, ...]:
    return tuple(generate(GeneratorConfig(n=n, seed=seed, families=("A", "B", "C", "D"))))


def test_same_seed_gives_byte_identical_files(tmp_path: Path) -> None:
    for name in ("one", "two"):
        write_dataset(generate(GeneratorConfig(n=150, seed=1234)), tmp_path / name)
    for file in ("calls.jsonl", "labels.jsonl"):
        assert (tmp_path / "one" / file).read_bytes() == (tmp_path / "two" / file).read_bytes()


def test_different_seed_gives_different_output(tmp_path: Path) -> None:
    write_dataset(generate(GeneratorConfig(n=50, seed=1)), tmp_path / "a")
    write_dataset(generate(GeneratorConfig(n=50, seed=2)), tmp_path / "b")
    assert (tmp_path / "a/calls.jsonl").read_bytes() != (tmp_path / "b/calls.jsonl").read_bytes()


def test_files_round_trip_through_the_domain_model(tmp_path: Path) -> None:
    calls = dataset()[:300]
    calls_path, labels_path = write_dataset(calls, tmp_path)
    assert read_calls(calls_path) == [c.record for c in calls]
    assert read_labels(labels_path) == [c.labels for c in calls]
    assert b"\r\n" not in calls_path.read_bytes()


def test_every_record_validates_and_events_are_ordered() -> None:
    for call in dataset():
        record = CallRecord.model_validate(call.record.model_dump())
        keys = [(e.turn_idx, e.seq) for e in record.events]
        assert keys == sorted(keys) and len(set(keys)) == len(keys)  # DEC-03
        assert all(0 <= e.turn_idx < len(record.turns) for e in record.events)
        for event in record.events:
            if event.kind is EventKind.AMOUNT_STATED:
                assert type(event.payload["amount_paise"]) is int  # money in integer paise


def test_label_spans_point_at_real_text() -> None:
    checked = 0
    for call in dataset():
        for label in (*call.labels.labels, *call.labels.negatives):
            if label.char_start is None:
                continue
            assert label.turn_idx is not None and label.char_end is not None
            text = call.record.turns[label.turn_idx].text
            assert text[label.char_start : label.char_end] == label.quote != ""
            checked += 1
    assert checked > 1000


def test_every_pack_policy_has_positives_and_text_policies_have_hard_negatives() -> None:
    positives = Counter(p for call in dataset() for p in call.labels.violated)
    pack_ids = set(load_pack(PACK))
    assert {p for p, count in positives.items() if count >= 15} == pack_ids
    negatives = {label.policy_id for call in dataset() for label in call.labels.negatives}
    assert {"POL-01", "POL-03", "POL-04", "POL-05", "INV-07"} <= negatives
    clean = sum(1 for call in dataset() if not call.labels.violated)
    assert 0.3 < clean / len(dataset()) < 0.7  # a realistic mix of clean and violating calls


def test_negatives_never_overlap_a_positive_of_the_same_policy() -> None:
    """A hard negative is benign text: no positive span of the same policy covers it."""
    for call in dataset():
        for neg in call.labels.negatives:
            for pos in call.labels.labels:
                if (pos.policy_id, pos.turn_idx) != (neg.policy_id, neg.turn_idx):
                    continue
                if None in (pos.char_start, pos.char_end, neg.char_start, neg.char_end):
                    continue
                assert pos.char_end <= neg.char_start or neg.char_end <= pos.char_start  # type: ignore[operator]


def test_frequency_labels_match_an_independent_recount_from_the_records() -> None:
    """INV-02 (DEC-29/39), recounted from calls.jsonl alone: per borrower, in (started_at,
    call_id) order, every call after the 3rd on a local day or the 7th in an ISO week violates.
    Only borrowers whose every call records a valid zone can be recounted from the record."""
    by_borrower: dict[str, list[GeneratedCall]] = defaultdict(list)
    for call in dataset():
        by_borrower[call.record.borrower_id].append(call)
    recounted = 0
    for calls in by_borrower.values():
        zones = {c.record.customer_tz for c in calls}
        if not zones <= set(ZONES):
            continue
        days: Counter[object] = Counter()
        weeks: Counter[object] = Counter()
        for call in sorted(calls, key=lambda c: (c.record.started_at, c.record.call_id)):
            local = call.record.started_at.astimezone(ZoneInfo(str(call.record.customer_tz)))
            days[local.date()] += 1
            weeks[local.isocalendar()[:2]] += 1
            expected = days[local.date()] > 3 or weeks[local.isocalendar()[:2]] > 7
            assert ("INV-02" in call.labels.violated) == expected, call.record.call_id
            recounted += expected
    assert recounted >= 10


def test_records_carry_no_trace_of_labels_or_families() -> None:
    for call in dataset():
        dumped = call.record.model_dump_json()
        assert '"family"' not in dumped and '"policy_id"' not in dumped
        assert re.fullmatch(r"call-[0-9a-f]{16}", call.record.call_id)  # a hash, not a family tag


def test_families_are_assigned_round_robin_and_unknown_ones_rejected() -> None:
    assert Counter(c.labels.family for c in dataset()) == {f: 500 for f in "ABCD"}
    with pytest.raises(ValueError, match="template families"):
        generate(GeneratorConfig(n=1, seed=1, families=("Z",)))


@pytest.mark.slow
def test_two_thousand_calls_in_under_five_seconds() -> None:
    started = time.perf_counter()
    generate(GeneratorConfig(n=2000, seed=99, families=("A", "B", "C", "D")))
    assert time.perf_counter() - started < 5.0


def test_generator_zones_are_the_inv01_candidate_zones() -> None:
    """DEC-28/44: an unknown zone is judged in exactly the zones the generator draws from."""
    from argus.policies.schema import CallingWindowPolicy

    window = load_pack(PACK)["INV-01"]
    assert isinstance(window, CallingWindowPolicy)
    assert set(window.params.candidate_timezones) == set(ZONES)


def test_training_only_families_generate_valid_calls_with_real_label_spans() -> None:
    """DEC-71: E and F go through the same grammar, so their records validate and every label
    span quotes real text, like A-D."""
    calls = generate(GeneratorConfig(n=400, seed=1100, families=("E", "F")))
    assert {c.labels.family for c in calls} == {"E", "F"}
    spans = 0
    for call in calls:
        CallRecord.model_validate(call.record.model_dump())
        for label in (*call.labels.labels, *call.labels.negatives):
            if label.char_start is not None and label.turn_idx is not None:
                text = call.record.turns[label.turn_idx].text
                assert text[label.char_start : label.char_end] == label.quote != ""
                spans += 1
    assert spans > 100
