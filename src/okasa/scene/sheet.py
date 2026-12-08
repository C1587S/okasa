"""The title block of a sheet: title, spec, sheet number, data and revision.

``mission`` drew it first. It lives here so that other layouts can draw the same
block. The blueprint family sets the
labels and the words of the title in capitals through ``caps``. A symbol, a name
or any token with ``_``, ``.``, ``/`` or a digit keeps its case.

The block reads the model and its plan only. It prints no date.
"""

from __future__ import annotations

import re
from typing import Any

from okasa.scene.parts import SIZE
from okasa.scene.primitives import Canvas
from okasa.scene.text import wrap
from okasa.themes import Theme

__all__ = ["TB_W", "capitalise", "draw", "height", "place"]

TB_W = 360.0
CELL_H = 44.0
UNKNOWN = "?"

_PLAIN = re.compile(r"[A-Za-z]{2,}")
_KEEP = re.compile(r"[_./\d]")


def capitalise(text: str) -> str:
    """Set the words of a text in capitals. Symbols and names keep their case.

    A token of one letter is a symbol. A token with ``_``, ``.``, ``/`` or a digit is a
    name. Both stay as they are.
    """
    out = []
    for token in text.split(" "):
        word = token.strip("(),:;·.")
        if _PLAIN.fullmatch(word) and not _KEEP.search(word):
            out.append(token.upper())
        else:
            out.append(token)
    return " ".join(out)


def _revision(model: Any, plan: Any) -> str:
    spec = model.spec
    meta = spec.meta if isinstance(spec.meta, dict) else {}
    rev = meta.get("revision")
    if rev:
        return str(rev)
    version = str(getattr(getattr(plan, "tool", None), "version", "") or "")
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", version):
        return version[:7]
    return UNKNOWN


def _data_text(model: Any, plan: Any) -> str:
    if plan is None:
        text = "concept"
    elif plan.mode == "inspect":
        files: list[str] = []
        for step in plan.steps:
            for o in step.outputs:
                if o.file:
                    name = o.file.replace("\\", "/").rsplit("/", 1)[-1]
                    if name not in files:
                        files.append(name)
        text = "inspect of " + (", ".join(files) if files else UNKNOWN)
    elif plan.tool.adapter != "spec":
        name = plan.config.path.replace("\\", "/").rsplit("/", 1)[-1]
        text = f"plan of {name}"
    else:
        text = "concept"
    spec = model.spec
    pool = [spec.title, spec.subtitle or "", *spec.notes, *spec.caveats]
    if any("synthetic" in str(t).lower() for t in pool):
        text += " · synthetic"
    return text


def _version(model: Any) -> str:
    spec = model.spec
    meta = spec.meta if isinstance(spec.meta, dict) else {}
    return str(meta.get("version") or spec.schema_version)


def cells(
    model: Any, plan: Any, width: float, *, caps: bool = False
) -> list[list[tuple[str, list[str], float, int]]]:
    """The rows of the block: (label, lines, width, weight) per cell."""
    half = width / 2
    shout = capitalise if caps else str
    title_lines = wrap(shout(model.title), width - 16, SIZE["heading"], "sans", 600) or [""]
    tool = getattr(plan, "tool", None)
    spec_id = str(model.spec.id)
    if tool is not None and tool.adapter != "spec" and tool.name:
        spec_id = str(tool.name)
    spec = [f"{spec_id} {_version(model)}"]
    spec_lines = wrap(spec[0], half - 16, SIZE["label"]) or [""]
    data = wrap(shout(_data_text(model, plan)), half - 16, SIZE["label"]) or [""]
    rev = wrap(_revision(model, plan), half - 16, SIZE["label"]) or [""]
    return [
        [("title", title_lines, width, 600)],
        [("spec", spec_lines, half, 400), ("sheet", ["1 of 1"], half, 400)],
        [("data", data, half, 400), ("revision", rev, half, 400)],
    ]


def height(model: Any, plan: Any, width: float, *, caps: bool = False) -> float:
    """Height of the block at a width."""
    total = 0.0
    for row in cells(model, plan, width, caps=caps):
        total += max(CELL_H + (len(lines) - 1) * 16 for _, lines, _, _ in row)
    return total


def draw(
    canvas: Canvas,
    theme: Theme,
    model: Any,
    plan: Any,
    x: float,
    y: float,
    width: float,
    *,
    caps: bool = False,
) -> None:
    """Draw the block with its top left corner at (x, y)."""
    c = theme.colors
    g = canvas.group(role="title-block")
    rows = cells(model, plan, width, caps=caps)
    heights = [max(CELL_H + (len(lines) - 1) * 16 for _, lines, _, _ in row) for row in rows]
    total = sum(heights)
    g.rect(x, y, width, total, fill=c.card, stroke=c.edge, sw=1.0)
    cy = y
    for row, h in zip(rows, heights, strict=True):
        cx = x
        for k, (label, lines, w, weight) in enumerate(row):
            if k:
                g.line(cx, cy, cx, cy + h, stroke=c.hair, sw=theme.strokes.hair)
            g.text(
                cx + 8, cy + 14, label.upper() if caps else label, size=SIZE["small"], fill=c.muted
            )
            for n, line in enumerate(lines):
                g.text(
                    cx + 8,
                    cy + 34 + 16 * n,
                    line,
                    size=SIZE["heading"] if weight == 600 else SIZE["label"],
                    fill=c.ink,
                    weight=weight,
                )
            cx += w
        cy += h
        if cy < y + total - 0.5:
            g.line(x, cy, x + width, cy, stroke=c.hair, sw=theme.strokes.hair)


def place(
    canvas: Canvas,
    theme: Theme,
    model: Any,
    plan: Any,
    x: float,
    y: float,
    width: float,
    *,
    caps: bool = True,
) -> float:
    """Draw the block at the right of a column that starts at ``x`` and is ``width`` wide.

    ``plan`` may be ``None``, as for a variant set. Return the y below the block.
    """
    block = min(TB_W, width)
    top = y + 12.0
    draw(canvas, theme, model, plan, x + width - block, top, block, caps=caps)
    return top + height(model, plan, block, caps=caps)
