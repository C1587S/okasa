"""Badges of run records under the node cards of a figure.

A badge prints the recorded elapsed time and max RSS of one step in ``muted`` mono text
under its card, with no frame and no fill. A failed, cancelled or unstarted step also
gets a status shape and its word in ``ink``. The pass works on any layout that tags its
node groups with ``node=`` and ``role="node"``, as :func:`okasa.scene.diff.mark_diff` does.
It does not move any node. A layout that knows the plan reserves the band itself with
:func:`badge_band`, as ``mission`` does.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from okasa.provenance.model import PlanDocument
from okasa.provenance.runtext import RunRow, duration, memory, run_rows, run_status
from okasa.scene.parts import status_mark
from okasa.scene.primitives import Box, Group, Scene
from okasa.scene.text import text_width

__all__ = ["BADGE_KEY", "badge_band", "badge_rows", "mark_runs"]

_CAPTION = 11.0
_LINE = 14.0
_SHAPE_R = 5.0
#: The line under the figure, once.
BADGE_KEY = "Badges: recorded elapsed · max RSS."


def _numbers(row: RunRow) -> str:
    elapsed = duration(row.elapsed)
    text = f"{'span ' if row.array else ''}{elapsed} · {memory(row.rss)}"
    if row.array and row.tasks and not run_status(row)[1]:
        text += f" · {row.tasks} tasks"  # a status line gives ``n of 8`` already
    return text


def _wrap(text: str, width: float) -> list[str]:
    """Break at `` · `` so no part is split. A joint stays at the end of its line."""
    parts = text.split(" · ")
    lines: list[str] = []
    line = parts[0]
    for part in parts[1:]:
        if text_width(f"{line} · {part}", _CAPTION, "mono") <= width:
            line = f"{line} · {part}"
        else:
            lines.append(line + " ·")
            line = part
    return [*lines, line]


def _lines(row: RunRow, full: bool, width: float) -> list[tuple[str | None, str, bool]]:
    """Lines of one badge: (shape, text, is a status line)."""
    shape, word, numbers = run_status(row)
    out: list[tuple[str | None, str, bool]] = []
    if word:
        out.append((shape, word, True))
    if numbers and full:
        out += [(None, t, False) for t in _wrap(_numbers(row), width)]
    return out


def badge_rows(plan: PlanDocument | None) -> dict[str, RunRow]:
    """The run rows of the steps of a plan by step id. Empty without a plan or records."""
    if plan is None:
        return {}
    return {r.node: r for r in run_rows(plan) if r.node is not None}


def badge_band(row: RunRow | None, width: float, detail: str = "full") -> float:
    """The height a layout reserves under a card for its badge: a line each, and 3 px."""
    if row is None:
        return 0.0
    count = len(_lines(row, detail == "full", width))
    return _LINE * count + 3.0 if count else 0.0


def _node_groups(scene: Scene) -> list[tuple[Group, float, float]]:
    return [
        (item, dx, dy)
        for item, dx, dy in scene.walk()
        if isinstance(item, Group) and item.role == "node" and item.node
    ]


def mark_runs(scene: Scene, plan: PlanDocument, theme: Any, *, detail: str = "full") -> Scene:
    """Print a badge under the card of each step that has a Slurm record. Returns the scene, refit.

    Parameters
    ----------
    plan
        The bound plan. Rows come from its ``slurm.*`` step annotations.
    detail
        ``full`` prints numbers. ``minimal`` hides them and keeps the fail and warn lines.
    """
    rows = {r.node: r for r in run_rows(plan) if r.node is not None}
    if not rows:
        return scene
    c = theme.colors
    full = detail == "full"
    seen: set[str] = set()
    boxes: list[Box] = []
    for group, dx, dy in _node_groups(scene):
        node = group.node or ""
        row = rows.get(node)
        box = group.bbox()
        if row is None or node in seen or box is None:
            continue
        absolute = box.moved(dx, dy)
        if any(absolute.overlaps(b) for b in boxes):
            continue  # one block draws a step and its array: one badge
        seen.add(node)
        boxes.append(absolute)
        lines = _lines(row, full, absolute.w)
        if not lines:
            continue
        badge = scene.group(role="badge", node=node, title=f"{node}: Slurm record")
        for i, (shape, text, status) in enumerate(lines):
            base = absolute.y2 + _LINE * (i + 1)
            x = absolute.x
            if shape is not None:
                status_mark(badge, x + _SHAPE_R, base - 4.0, shape, theme, r=_SHAPE_R)
                x += 2 * _SHAPE_R + 4
            badge.text(
                x,
                base,
                text,
                size=_CAPTION,
                fill=c.ink if status else c.muted,
                family="mono",
            )
    if not seen:
        return scene
    _footer(scene, plan, rows, theme)
    return scene.fit()


def _footer(scene: Scene, plan: PlanDocument, rows: Mapping[Any, RunRow], theme: Any) -> None:
    starts = [r.start for r in run_rows(plan) if r.start is not None]
    day = min(starts).strftime("%Y-%m-%d") if starts else None
    lines = [BADGE_KEY + (f" Slurm records of {day}." if day else "")]
    if any(r.synthetic for r in rows.values()):
        lines.append("Synthetic run records.")
    box = scene.bbox() or Box(0, 0, 0, 0)
    key = scene.group(role="legend")
    y = box.y2 + 20
    for line in lines:
        key.text(box.x, y, line, size=_CAPTION, fill=theme.colors.ink)
        y += _CAPTION + 6
