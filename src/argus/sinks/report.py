"""The static HTML audit report (D6): Jinja2, inline CSS and inline SVG, no scripts, no CDN.

The report only presents numbers computed elsewhere (the audit summary, the evaluation, the
store); it computes nothing that could disagree with metrics.json. Evidence quotes come from
redacted text, and PII tokens such as <PAN_1> are highlighted, not resolved.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from argus.sinks import svg

TEMPLATES = Path(__file__).parent / "templates"
_TOKEN = re.compile(r"<[A-Z]+_\d+>")

# ARCHITECTURE §7: invariant -> (statement, test file).
INVARIANTS: tuple[tuple[str, str, str], ...] = (
    ("S1", "Conservation: one terminal state per ingested call", "test_conservation.py"),
    ("S2", "Fail closed: an error or timeout never yields PASS", "test_fail_closed.py"),
    ("S3", "Monotonicity: adding a finding never improves the verdict", "test_monotonicity.py"),
    ("S4", "Tier 0 violations cannot be cleared by ML or LLM", "test_tier_precedence.py"),
    ("S5", "Determinism: same input and versions, byte-identical verdict", "test_determinism.py"),
    ("S6", "Idempotency: replays leave the store unchanged", "test_idempotency.py"),
    ("S7", "Evidence spans exist verbatim in the redacted transcript", "test_evidence.py"),
    ("S8", "No PII at rest", "test_no_pii_at_rest.py"),
    ("S9", "Audit chain integrity: any edit is detected", "test_audit_chain.py"),
    ("S10", "Recall floor on the held-out set (Wilson lower bound)", "test_recall_floor.py"),
)


@dataclass(frozen=True, slots=True)
class ReportInput:
    summary: Mapping[str, Any]
    evaluation: Mapping[str, Any]
    policies: Sequence[Mapping[str, Any]]  # id, name, severity, kind
    review: Sequence[Mapping[str, Any]]  # call_id, priority, top_policy, evidence[]
    chain: Mapping[str, Any]  # ok, entries, first_bad_seq, reason
    environment: Mapping[str, Any]
    invariants: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    curves: Mapping[str, Any] = field(default_factory=dict)  # from the model's thresholds.json


def highlight(quote: str) -> Markup:
    """Escape a redacted quote and mark its PII tokens."""
    pieces, last = [], 0
    for match in _TOKEN.finditer(quote):
        pieces.append(escape(quote[last : match.start()]))
        pieces.append(Markup('<span class="pii">{}</span>').format(match.group()))
        last = match.end()
    pieces.append(escape(quote[last:]))
    return Markup("").join(pieces)


_RANK = {"passed": 0, "skipped": 1, "failed": 2}


def invariant_status(*junits: Path | None) -> list[dict[str, Any]]:
    """S1-S10 status from pytest JUnit XML files (DEC-05), e.g. `make test` (fast) and
    `make test-invariants` (adds the slow S10). A test in several files counts once, with its
    worst outcome. Without any file: "not run"."""
    cases: dict[tuple[str, str], str] = {}
    for junit in junits:
        if junit is None or not junit.is_file():
            continue
        # Our own pytest output, not untrusted input.
        root = ElementTree.parse(junit).getroot()  # noqa: S314
        for case in root.iter("testcase"):
            key = (case.get("classname", ""), case.get("name", ""))
            failed = any(child.tag in {"failure", "error"} for child in case)
            skipped = any(child.tag == "skipped" for child in case)
            outcome = "failed" if failed else "skipped" if skipped else "passed"
            cases[key] = max(cases.get(key, "passed"), outcome, key=_RANK.__getitem__)
    results: dict[str, list[str]] = {}
    for (classname, _), outcome in sorted(cases.items()):
        module = classname.rsplit(".", 1)[-1] + ".py"
        results.setdefault(module, []).append(outcome)
    rows = []
    for inv_id, statement, filename in INVARIANTS:
        outcomes = results.get(filename, [])
        if not outcomes:
            status = "not run"
        elif "failed" in outcomes:
            status = "failed"
        elif all(o == "skipped" for o in outcomes):
            status = "skipped"
        else:
            status = "passed"
        rows.append({"id": inv_id, "statement": statement, "file": filename, "status": status,
                     "tests": len(outcomes)})  # fmt: skip
    return rows


def _fmt(value: float | None, digits: int = 2) -> str:
    return "\u2013" if value is None else f"{value:.{digits}f}"


def _ci(ci: Sequence[float] | None) -> str:
    return "" if ci is None else f"[{ci[0]:.2f}, {ci[1]:.2f}]"


def _trusted_svg(text: str) -> Markup:
    """The svg module builds markup from numbers and escapes every label itself."""
    return Markup(text)  # noqa: S704


def render(data: ReportInput) -> str:
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters.update(fmt=_fmt, ci=_ci, highlight=highlight)
    groups = [g for g in ("in-distribution", "held-out") if g in data.evaluation]
    verdict_rows = {g: data.evaluation[g]["verdicts"] for g in ["all", *groups]
                    if g in data.evaluation}  # fmt: skip
    recall_rows = [
        (p["id"], {g: (data.evaluation[g]["policies"][p["id"]]["caught"]["recall"],
                       data.evaluation[g]["policies"][p["id"]]["caught"]["recall_ci"])
                   for g in groups})
        for p in data.policies
    ]  # fmt: skip
    charts = {
        "verdicts": _trusted_svg(svg.stacked_verdicts(verdict_rows)),
        "recall": _trusted_svg(svg.interval_dots(recall_rows, "Recall (caught), Wilson 95% CI")),
        "latency": _trusted_svg(svg.latency_bars(data.summary.get("latency_ms", {}))),
        "curves": _trusted_svg(svg.recall_review_curve(data.curves)) if data.curves else None,
    }
    template = env.get_template("report.html.j2")
    return template.render(d=data, groups=groups, charts=charts,
                           invariants=data.invariants or invariant_status(None))  # fmt: skip
