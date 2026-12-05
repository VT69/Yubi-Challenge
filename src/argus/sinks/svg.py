"""Inline SVG charts drawn in Python for the static report (D6: no JS, no CDN).

Every function returns an SVG string built from numbers only; text labels go through
`html.escape`. Colours are fixed per meaning (verdicts, groups) so charts read as one system.
"""

import math
from collections.abc import Mapping, Sequence
from html import escape

VERDICT_COLOURS = {"PASS": "#3a8f5c", "NEEDS_REVIEW": "#d9a21b", "VIOLATION": "#c2410c"}
GROUP_COLOURS = {"in-distribution": "#2563eb", "held-out": "#9333ea"}
FONT = 'font-family="system-ui,sans-serif" font-size="12"'


def _text(x: float, y: float, label: str, anchor: str = "start", extra: str = "") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" {FONT} {extra}>'
            f"{escape(label)}</text>")  # fmt: skip


def stacked_verdicts(rows: Mapping[str, Mapping[str, int]], width: int = 640) -> str:
    """One horizontal 100% bar per group, split by verdict, with counts in the legend."""
    left, bar_h, gap = 130, 26, 14
    inner = width - left - 20
    height = 30 + len(rows) * (bar_h + gap) + 24
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'role="img" aria-label="Verdict distribution">']  # fmt: skip
    y = 20
    for group, counts in rows.items():
        total = sum(counts.values()) or 1
        parts.append(_text(left - 8, y + bar_h * 0.68, group, "end"))
        x = float(left)
        for verdict, colour in VERDICT_COLOURS.items():
            n = counts.get(verdict, 0)
            w = inner * n / total
            if w > 0:
                parts.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{bar_h}" '
                             f'fill="{colour}"><title>{escape(group)} {verdict}: {n}</title>'
                             "</rect>")  # fmt: skip
                if w > 34:
                    parts.append(_text(x + w / 2, y + bar_h * 0.68, f"{100 * n / total:.0f}%",
                                       "middle", 'fill="#fff"'))  # fmt: skip
            x += w
        y += bar_h + gap
    x = float(left)
    for verdict, colour in VERDICT_COLOURS.items():
        parts.append(f'<rect x="{x:.1f}" y="{y}" width="12" height="12" fill="{colour}"/>')
        parts.append(_text(x + 16, y + 10, verdict))
        x += 130
    parts.append("</svg>")
    return "".join(parts)


def interval_dots(
    rows: Sequence[tuple[str, Mapping[str, tuple[float | None, tuple[float, float] | None]]]],
    title: str,
    width: int = 640,
) -> str:
    """Per row (policy), one dot + Wilson 95% whisker per group, on a 0 to 1 axis."""
    left, row_h = 90, 30
    inner = width - left - 30
    height = 40 + len(rows) * row_h + 30
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'role="img" aria-label="{escape(title)}">']  # fmt: skip
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = left + inner * tick
        parts.append(f'<line x1="{x:.1f}" y1="24" x2="{x:.1f}" y2="{height - 30}" '
                     'stroke="#e5e7eb"/>')  # fmt: skip
        parts.append(_text(x, 16, f"{tick:.2f}", "middle", 'fill="#6b7280"'))
    y = 40
    for label, groups in rows:
        parts.append(_text(left - 8, y + 4, label, "end"))
        for offset, (group, (point, ci)) in zip((-6, 6), groups.items(), strict=False):
            colour = GROUP_COLOURS.get(group, "#374151")
            if ci is not None:
                x1, x2 = left + inner * ci[0], left + inner * ci[1]
                parts.append(f'<line x1="{x1:.1f}" y1="{y + offset}" x2="{x2:.1f}" '
                             f'y2="{y + offset}" stroke="{colour}" stroke-width="2"/>')  # fmt: skip
            if point is not None:
                cx = left + inner * point
                parts.append(f'<circle cx="{cx:.1f}" cy="{y + offset}" r="4" fill="{colour}">'
                             f"<title>{escape(label)} {escape(group)}: {point:.3f}</title>"
                             "</circle>")  # fmt: skip
        y += row_h
    x = float(left)
    for group, colour in GROUP_COLOURS.items():
        parts.append(f'<circle cx="{x + 6:.1f}" cy="{height - 14}" r="5" fill="{colour}"/>')
        parts.append(_text(x + 16, height - 10, group))
        x += 160
    parts.append("</svg>")
    return "".join(parts)


def latency_bars(rows: Mapping[str, Mapping[str, float | int | None]], width: int = 640) -> str:
    """Grouped horizontal bars: p50 / p95 / p99 in milliseconds per stage, log-free linear axis."""
    keys = ("p50", "p95", "p99")
    shades = {"p50": "#93c5fd", "p95": "#3b82f6", "p99": "#1e3a8a"}
    values = [float(v) for r in rows.values() for k in keys if (v := r.get(k)) is not None]
    top = max(values, default=1.0) or 1.0
    left, bar_h = 90, 10
    inner = width - left - 70
    height = 20 + len(rows) * (3 * bar_h + 14) + 24
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             'role="img" aria-label="Latency percentiles per stage">']  # fmt: skip
    y = 14
    for stage, row in rows.items():
        parts.append(_text(left - 8, y + 1.7 * bar_h, stage, "end"))
        for i, key in enumerate(keys):
            raw = row.get(key)
            if raw is None:
                continue
            value = float(raw)
            w = inner * value / top
            yy = y + i * bar_h
            parts.append(f'<rect x="{left}" y="{yy}" width="{w:.1f}" height="{bar_h - 1}" '
                         f'fill="{shades[key]}"><title>{escape(stage)} {key}: {value:.2f} ms'
                         "</title></rect>")  # fmt: skip
            parts.append(_text(left + w + 4, yy + bar_h - 1, f"{value:.1f}",
                               extra='font-size="10" fill="#374151"'))  # fmt: skip
        y += 3 * bar_h + 14
    x = float(left)
    for key, colour in shades.items():
        parts.append(f'<rect x="{x:.1f}" y="{height - 18}" width="12" height="12" '
                     f'fill="{colour}"/>')  # fmt: skip
        parts.append(_text(x + 16, height - 8, f"{key} (ms)"))
        x += 100
    parts.append("</svg>")
    return "".join(parts)


def reliability_diagram(
    groups: Mapping[str, Sequence[tuple[float, float, int]]], title: str, size: int = 300
) -> str:
    """Reliability diagram: per group, (mean confidence, positive rate) per bin, dot area by
    count (square root, so the crowded low bins don't hide the rest). The diagonal is perfect
    calibration."""
    pad, legend = 40, 22
    inner = size - 2 * pad
    height = size + legend
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{height}" '
             f'role="img" aria-label="{escape(title)}">',
             '<rect width="100%" height="100%" fill="#fff"/>',
             _text(size / 2, 16, title, "middle", 'font-weight="600"')]  # fmt: skip

    def xy(confidence: float, rate: float) -> tuple[float, float]:
        return pad + inner * confidence, pad + inner * (1 - rate)

    for tick in (0.0, 0.5, 1.0):
        x, y = xy(tick, tick)
        parts.append(_text(x, size - pad + 14, f"{tick:g}", "middle", 'fill="#6b7280"'))
        parts.append(_text(pad - 6, y + 4, f"{tick:g}", "end", 'fill="#6b7280"'))
    parts.append(f'<rect x="{pad}" y="{pad}" width="{inner}" height="{inner}" fill="none" '
                 'stroke="#d1d5db"/>')  # fmt: skip
    (x0, y0), (x1, y1) = xy(0, 0), xy(1, 1)
    parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x1}" y2="{y1}" stroke="#9ca3af" '
                 'stroke-dasharray="4 3"/>')  # fmt: skip
    parts.append(_text(size / 2, size - 8, "mean predicted probability", "middle"))
    biggest = max((n for rows in groups.values() for _, _, n in rows), default=1)
    for group, rows in groups.items():
        colour = GROUP_COLOURS.get(group, "#374151")
        points = [xy(c, r) for c, r, _ in rows]
        if len(points) > 1:
            path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
            parts.append(f'<polyline points="{path}" fill="none" stroke="{colour}" '
                         'stroke-opacity="0.5"/>')  # fmt: skip
        for (x, y), (c, r, n) in zip(points, rows, strict=True):
            radius = 2 + 6 * (n / biggest) ** 0.5
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}" fill="{colour}" '
                         f'fill-opacity="0.7"><title>{escape(group)}: confidence {c:.3f}, '
                         f"observed {r:.3f}, n={n}</title></circle>")  # fmt: skip
    x = float(pad)
    for group in groups:
        parts.append(f'<rect x="{x:.1f}" y="{size + 6}" width="10" height="10" '
                     f'fill="{GROUP_COLOURS.get(group, "#374151")}"/>')  # fmt: skip
        parts.append(_text(x + 14, size + 15, group))
        x += 130
    parts.append("</svg>")
    return "".join(parts)


HEAD_COLOURS = ("#2563eb", "#c2410c", "#16a34a", "#9333ea", "#ca8a04", "#0891b2")


def recall_review_curve(curves: Mapping[str, Mapping[str, object]], width: int = 640) -> str:
    """Per Tier 2 head: held-out recall (y) against the share of clean calls it flags (x, log
    scale from 0.1% to 100%). The ringed dot is the pack's operating point (DEC-70)."""
    left, right, top, bottom = 50, 150, 20, 40
    height = 300
    inner_w, inner_h = width - left - right, height - top - bottom
    low, high = -3.0, 0.0  # log10 of the x range

    def xy(rate: float, recall: float) -> tuple[float, float]:
        clipped = min(max(rate, 10**low), 1.0)
        fraction = (math.log10(clipped) - low) / (high - low)
        return left + inner_w * fraction, top + inner_h * (1 - recall)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             'role="img" aria-label="Recall against clean-call review rate per head">',
             '<rect width="100%" height="100%" fill="#fff"/>']  # fmt: skip
    for rate, label in ((0.001, "0.1%"), (0.01, "1%"), (0.05, "5%"), (0.1, "10%"), (1.0, "100%")):
        x, _ = xy(rate, 0)
        parts.append(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top + inner_h}" '
                     'stroke="#e5e7eb"/>')  # fmt: skip
        parts.append(_text(x, top + inner_h + 14, label, "middle", 'fill="#6b7280"'))
    for recall in (0.0, 0.5, 1.0):
        _, y = xy(1, recall)
        parts.append(_text(left - 6, y + 4, f"{recall:g}", "end", 'fill="#6b7280"'))
    parts.append(_text(left + inner_w / 2, height - 8, "clean calls flagged by the head",
                       "middle"))  # fmt: skip
    for i, (pid, curve) in enumerate(sorted(curves.items())):
        colour = HEAD_COLOURS[i % len(HEAD_COLOURS)]
        raw_points = curve.get("points")
        rows = raw_points if isinstance(raw_points, list) else []
        points = [xy(float(p["clean_flag_rate"]), float(p["recall"])) for p in rows
                  if None not in (p.get("clean_flag_rate"), p.get("recall"))]  # fmt: skip
        if len(points) > 1:
            path = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
            parts.append(f'<polyline points="{path}" fill="none" stroke="{colour}" '
                         'stroke-width="1.5"/>')  # fmt: skip
        operating = curve.get("operating_point")
        if isinstance(operating, Mapping) and operating.get("recall") is not None:
            rate, recall = float(operating["clean_flag_rate"]), float(operating["recall"])
            x, y = xy(rate, recall)
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#fff" '
                         f'stroke="{colour}" stroke-width="2.5"><title>{escape(pid)} operating '
                         f"point: flags {100 * rate:.1f}% of clean calls, recall {recall:.3f}"
                         "</title></circle>")  # fmt: skip
        ly = top + 14 + 18 * i
        parts.append(f'<rect x="{width - right + 12}" y="{ly - 10}" width="12" height="12" '
                     f'fill="{colour}"/>')  # fmt: skip
        rule = "budget" if curve.get("rule") == "clean_review_budget" else "recall floor"
        parts.append(_text(width - right + 30, ly, f"{pid} {rule}", extra='font-size="11"'))
    parts.append("</svg>")
    return "".join(parts)
