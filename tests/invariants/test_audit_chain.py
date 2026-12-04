"""S9 — Audit chain integrity: any edit, deletion or reordering of history is detected, and
verification names the first bad seq.

Deleting entries from the end leaves a shorter chain that still verifies; that case is caught
by the anchor the database keeps (each verdict's chain_seq), which is tested here too.
"""

import json
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from argus.audit.chain import GENESIS, AuditChain, verify
from argus.cli import app

pytestmark = pytest.mark.invariant

T0 = datetime(2026, 12, 1, tzinfo=UTC)
_DIRS = count()


def build_chain(root: Path, n: int) -> Path:
    path = root / f"chain-{next(_DIRS)}.jsonl"
    ticks = count()
    with AuditChain(path, now=lambda: T0 + timedelta(seconds=next(ticks))) as chain:
        for i in range(n):
            chain.append(f"call-{i}", f"{i:064x}")
    return path


def lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def write(path: Path, rows: list[str]) -> None:
    path.write_text("".join(r + "\n" for r in rows), encoding="utf-8")


def test_a_fresh_chain_verifies_and_links_to_genesis(tmp_path: Path) -> None:
    path = build_chain(tmp_path, 5)
    check = verify(path)
    assert check.ok and check.entries == 5 and check.first_bad_seq is None
    first = json.loads(lines(path)[0])
    assert first["seq"] == 1 and first["prev_hash"] == GENESIS
    assert check.head == json.loads(lines(path)[-1])["hash"]


@st.composite
def edits(draw: st.DrawFn) -> tuple[int, int, str, object]:
    n = draw(st.integers(1, 12))
    index = draw(st.integers(0, n - 1))
    field = draw(st.sampled_from(["seq", "ts", "call_id", "verdict_hash", "prev_hash", "hash"]))
    value: object = draw(
        st.integers(-5, 50) if field == "seq" else st.text(min_size=0, max_size=70)
    )
    return n, index, field, value


@given(case=edits())
def test_s9_editing_any_field_of_any_entry_is_detected_at_that_entry(
    tmp_path_factory: pytest.TempPathFactory, case: tuple[int, int, str, object]
) -> None:
    """S9: an edit to entry i fails verification at seq i + 1."""
    n, index, field, value = case
    path = build_chain(tmp_path_factory.mktemp("edit"), n)
    rows = lines(path)
    body = json.loads(rows[index])
    if body[field] == value:
        return  # not an edit
    body[field] = value
    rows[index] = json.dumps(body, separators=(",", ":"))
    write(path, rows)
    check = verify(path)
    assert not check.ok
    assert check.first_bad_seq == index + 1
    assert check.entries == index


@given(n=st.integers(2, 12), data=st.data())
def test_s9_deleting_an_entry_before_the_end_is_detected(
    tmp_path_factory: pytest.TempPathFactory, n: int, data: st.DataObject
) -> None:
    """S9: deleting entry i (not the last) fails at seq i + 1 (the next entry is out of place)."""
    index = data.draw(st.integers(0, n - 2))
    path = build_chain(tmp_path_factory.mktemp("delete"), n)
    rows = lines(path)
    del rows[index]
    write(path, rows)
    check = verify(path)
    assert not check.ok and check.first_bad_seq == index + 1


@given(n=st.integers(2, 12), data=st.data())
def test_s9_reordering_two_entries_is_detected_at_the_first_moved_one(
    tmp_path_factory: pytest.TempPathFactory, n: int, data: st.DataObject
) -> None:
    i = data.draw(st.integers(0, n - 2))
    j = data.draw(st.integers(i + 1, n - 1))
    path = build_chain(tmp_path_factory.mktemp("swap"), n)
    rows = lines(path)
    rows[i], rows[j] = rows[j], rows[i]
    write(path, rows)
    check = verify(path)
    assert not check.ok and check.first_bad_seq == i + 1


def test_s9_a_rewritten_entry_with_a_recomputed_hash_still_breaks_the_next_link(
    tmp_path: Path,
) -> None:
    """Recomputing an edited entry's own hash is not enough: the next entry's prev_hash no
    longer matches, so the forgery must rewrite the whole tail, which the external anchor
    (the head hash, chain_seq in the database) exposes."""
    from argus.audit.chain import entry_hash

    path = build_chain(tmp_path, 4)
    rows = lines(path)
    body = json.loads(rows[1])
    body["verdict_hash"] = "f" * 64
    body["hash"] = entry_hash(body)
    rows[1] = json.dumps(body, separators=(",", ":"))
    write(path, rows)
    check = verify(path)
    assert not check.ok and check.first_bad_seq == 3
    assert "prev_hash" in check.reason


def test_truncating_the_tail_verifies_but_falls_short_of_the_anchor(tmp_path: Path) -> None:
    path = build_chain(tmp_path, 5)
    anchor = verify(path)
    write(path, lines(path)[:3])
    check = verify(path)
    assert check.ok and check.entries == 3
    assert check.entries < anchor.entries and check.head != anchor.head


def test_appending_refuses_a_broken_chain_and_a_second_appender(tmp_path: Path) -> None:
    path = build_chain(tmp_path, 3)
    with AuditChain(path) as chain:
        with pytest.raises(RuntimeError, match="already has an appender"):
            AuditChain(path)
        assert chain.append("call-x", "0" * 64) == 4
    rows = lines(path)
    rows[0] = rows[0].replace("call-0", "call-Z")
    write(path, rows)
    with pytest.raises(ValueError, match="broken chain: seq 1"):
        AuditChain(path)


def test_cli_verify_chain_reports_ok_and_the_first_bad_seq(tmp_path: Path) -> None:
    path = build_chain(tmp_path, 4)
    runner = CliRunner()
    ok = runner.invoke(app, ["verify-chain", str(path)])
    assert ok.exit_code == 0 and "OK: 4 entries" in ok.output
    rows = lines(path)
    rows[2] = rows[2].replace("call-2", "call-9")
    write(path, rows)
    bad = runner.invoke(app, ["verify-chain", str(path)])
    assert bad.exit_code == 1 and "BROKEN at seq 3" in bad.output
    missing = runner.invoke(app, ["verify-chain", str(tmp_path / "nope.jsonl")])
    assert missing.exit_code == 2
