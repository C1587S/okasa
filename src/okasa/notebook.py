"""Notebook display. Works in Jupyter and marimo without extra packages.

This module is internal.
"""

from __future__ import annotations

import html
from collections.abc import Mapping
from pathlib import Path

__all__ = ["Figure", "Grid", "svg_to_html"]


def svg_to_html(svg: str) -> str:
    """Wrap an SVG so that it scales down in a narrow cell and scrolls if needed."""
    return (
        '<div style="max-width:100%;overflow-x:auto;line-height:0">'
        + svg.replace("<svg ", '<svg style="max-width:100%;height:auto" ', 1)
        + "</div>"
    )


class Figure:
    """A rendered figure. It displays itself in a notebook.

    Attributes
    ----------
    svg
        The SVG text.
    """

    def __init__(self, svg: str) -> None:
        self.svg = svg

    def __str__(self) -> str:
        return self.svg

    def __repr__(self) -> str:
        return f"<okasa.Figure {len(self.svg):,} bytes of SVG>"

    def _repr_svg_(self) -> str:
        return self.svg

    def _repr_html_(self) -> str:
        return svg_to_html(self.svg)

    def save(self, path: str | Path) -> Path:
        """Write the SVG to a file and return its path."""
        path = Path(path)
        path.write_text(self.svg, encoding="utf-8")
        return path


class Grid:
    """Several figures side by side, each with a caption. It displays itself in a notebook.

    Parameters
    ----------
    figures
        Caption to SVG text, in display order.
    columns
        Number of columns on a wide screen. Narrow cells show fewer.
    """

    def __init__(self, figures: Mapping[str, str], columns: int = 2) -> None:
        self.figures = dict(figures)
        self.columns = max(1, int(columns))

    def __repr__(self) -> str:
        return f"<okasa.Grid of {len(self.figures)} figures: {', '.join(self.figures)}>"

    def __len__(self) -> int:
        return len(self.figures)

    def _repr_html_(self) -> str:
        minimum = max(240, 960 // self.columns)
        cells = []
        for caption, svg in self.figures.items():
            cells.append(
                '<figure style="margin:0">'
                + svg_to_html(svg)
                + '<figcaption style="font:12px sans-serif;padding:4px 0 12px">'
                + html.escape(caption)
                + "</figcaption></figure>"
            )
        style = (
            f"display:grid;gap:12px;grid-template-columns:"
            f"repeat(auto-fit,minmax({minimum}px,1fr));align-items:start"
        )
        return f'<div style="{style}">' + "".join(cells) + "</div>"
