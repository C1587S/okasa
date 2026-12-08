"""Brand chrome of the pages: the favicon and the small mark. Never part of a figure."""

from __future__ import annotations

import re
from importlib import resources
from urllib.parse import quote

__all__ = ["favicon_link", "is_dark", "mark_path"]


def _read(name: str) -> str:
    return (
        resources.files("okasa")
        .joinpath("_static")
        .joinpath("brand")
        .joinpath(name)
        .read_text(encoding="utf-8")
    )


def favicon_link() -> str:
    """Return the ``<link rel="icon">`` element with the icon inlined as a data URI."""
    svg = _read("favicon.svg").strip()
    uri = "data:image/svg+xml," + quote(svg, safe="/:=,;-_.!~*'()")
    return f'<link rel="icon" type="image/svg+xml" href="{uri}">'


def mark_path() -> str:
    """Return the path data of the small mark."""
    found = re.search(r' d="([^"]+)"', _read("mark-small.svg"))
    assert found is not None
    return found.group(1)


def is_dark(canvas: str) -> bool:
    """Whether a ``#rrggbb`` ground is dark enough for the gold mark. Other forms count as light."""
    found = re.fullmatch(r"#([0-9a-fA-F]{6})", canvas.strip())
    if found is None:
        return False
    n = int(found.group(1), 16)

    def lin(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    lum = 0.2126 * lin(n >> 16 & 255) + 0.7152 * lin(n >> 8 & 255) + 0.0722 * lin(n & 255)
    return lum < 0.18
