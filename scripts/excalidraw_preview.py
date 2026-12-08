"""Draw an Excalidraw file as plain SVG, to check an export by eye.

A debugging aid, not a feature. It is not Excalidraw: no hand-drawn jitter, no
curve smoothing and no real fonts. Invisible containers show as faint dotted
boxes, so bindings can be checked. Usage: ``excalidraw_preview.py in.excalidraw out.svg``.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape, quoteattr

FONTS = {2: "Helvetica, Arial, sans-serif", 3: "Menlo, monospace", 5: "'Comic Sans MS', cursive"}
DASH = {"dashed": "8 6", "dotted": "2 4"}
ANCHOR = {"left": "start", "center": "middle", "right": "end"}


def _attrs(**kw: object) -> str:
    return "".join(f" {k.replace('_', '-')}={quoteattr(str(v))}" for k, v in kw.items())


def _paint(el: dict[str, Any]) -> str:
    dash = DASH.get(el["strokeStyle"])
    return _attrs(
        fill=el["backgroundColor"] if el["type"] != "arrow" else "none",
        stroke=el["strokeColor"],
        stroke_width=el["strokeWidth"],
        opacity=el["opacity"] / 100,
        **({"stroke_dasharray": dash} if dash else {}),
    )


def _is_container(el: dict[str, Any]) -> bool:
    data = el.get("customData", {}).get("okasa", {})
    return data.get("role") == "container"


def _arrow_head(pts: list[tuple[float, float]], color: str) -> str:
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    a = math.atan2(y1 - y0, x1 - x0)
    wing = [
        (x1 - 9 * math.cos(a) + s * 4 * math.sin(a), y1 - 9 * math.sin(a) - s * 4 * math.cos(a))
        for s in (1, -1)
    ]
    points = " ".join(f"{x:.2f},{y:.2f}" for x, y in [(x1, y1), *wing])
    return f"<polygon points={quoteattr(points)} fill={quoteattr(color)}/>"


def element(el: dict[str, Any]) -> str:
    kind, x, y, w, h = el["type"], el["x"], el["y"], el["width"], el["height"]
    turn = ""
    if el.get("angle"):
        deg = math.degrees(el["angle"])
        turn = f' transform="rotate({deg:.2f} {x + w / 2:.2f} {y + h / 2:.2f})"'
    if kind == "rectangle":
        if _is_container(el):  # faint dotted box
            style = _attrs(fill="none", stroke="#d02020", stroke_width=0.6, stroke_dasharray="1 3")
            return f'<rect x="{x}" y="{y}" width="{w}" height="{h}"{style}/>'
        value = (el.get("roundness") or {}).get("value", 0)
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{value}"{_paint(el)}{turn}/>'
    if kind == "ellipse":
        return (
            f'<ellipse cx="{x + w / 2}" cy="{y + h / 2}" rx="{w / 2}" ry="{h / 2}"'
            f"{_paint(el)}{turn}/>"
        )
    if kind in ("line", "arrow"):
        pts = [(x + px, y + py) for px, py in el["points"]]
        text = " ".join(f"{px},{py}" for px, py in pts)
        out = f"<polyline points={quoteattr(text)}{_paint(el)}{turn}/>"
        if kind == "arrow" and el.get("endArrowhead") and len(pts) > 1:
            out += _arrow_head(pts, el["strokeColor"])
        return out
    if kind == "text":
        align = el["textAlign"]
        tx = x + (w / 2 if align == "center" else w if align == "right" else 0)
        lines = el["text"].split("\n")
        spans = "".join(
            f'<tspan x="{tx}" dy="{0 if i == 0 else el["fontSize"] * el["lineHeight"]}">'
            f"{escape(line)}</tspan>"
            for i, line in enumerate(lines)
        )
        base = y + 0.95 * el["fontSize"]
        look = _attrs(
            font_size=el["fontSize"],
            font_family=FONTS.get(el["fontFamily"], "sans-serif"),
            fill=el["strokeColor"],
            text_anchor=ANCHOR[align],
            opacity=el["opacity"] / 100,
        )
        return f'<text x="{tx}" y="{base:.2f}"{look} xml:space="preserve"{turn}>{spans}</text>'
    return f"<!-- {kind} not drawn -->"


def preview(document: dict[str, Any]) -> str:
    """Return an SVG string that draws the elements of an Excalidraw document."""
    els = [e for e in document["elements"] if not e.get("isDeleted")]
    right = max((e["x"] + max(e["width"], 0) for e in els), default=0) + 24
    bottom = max((e["y"] + max(e["height"], 0) for e in els), default=0) + 24
    back = document["appState"].get("viewBackgroundColor", "#ffffff")
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{right:.0f}" height="{bottom:.0f}" '
        f'viewBox="0 0 {right:.0f} {bottom:.0f}">'
    )
    body = "\n".join(element(e) for e in els)
    return f'{head}\n<rect width="100%" height="100%" fill={quoteattr(back)}/>\n{body}\n</svg>\n'


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    document = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    Path(argv[2]).write_text(preview(document), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
