"""The seven formulas of the design comparison sheet, drawn with ``okasa.math``."""

from __future__ import annotations

from okasa.backends.svg import to_svg
from okasa.math import parse, to_items, typeset
from okasa.scene import Scene
from okasa.themes import load_theme

FORMULAS = [
    r"x \in \mathbb{R}^{r \times t \times b \times g \times \ldots}",
    r"y_{a,t,b,g,\ldots} = \sum_r W_{r,a}\, x_{r,t,b,g,\ldots}",
    r"\sum_a W_{r,a} = 1 \quad \forall r",
    r"z_{a,w,q,\ldots} = Q^{\omega}_{q;\,b,g}\, \bar{y}_{a,w,b,g,\ldots}",
    r"\mathrm{SCC} = \sum_{t \ge t_0} \delta_t\, M_t",
    r"W_{r,a} = P_{r,a} \,/\, \sum_{a'} P_{r,a'}",
    "y[a,…] = Σᵣ W[r,a] · x[r,…]",
]
WIDTH, ROW, SIZE = 760, 46, 16.0


def sheet_svg() -> str:
    """Return the comparison sheet as SVG text."""
    height = 40 + len(FORMULAS) * ROW
    scene = Scene(
        theme=load_theme("light"),
        width=WIDTH,
        height=height,
        title="Math comparison sheet",
        desc="Seven formulas typeset from bundled outlines. Synthetic.",
        background="#FFFFFF",
    )
    for i, source in enumerate(FORMULAS):
        box = typeset(parse(source), size=SIZE)
        scene.children.extend(to_items(box, 24.0, 40.0 + i * ROW, fill="#111111"))
    return to_svg(scene)
