"""Standalone HTML backend. One self-contained file, no network, no build step.

The page holds the SVG, a JSON description of the model and a small vanilla
JavaScript viewer: pan, zoom, and a details panel for the clicked node. It works
from a local file without a server. It cannot call Python or read data files.
"""

from __future__ import annotations

import html
import json
from collections.abc import Mapping
from importlib import resources
from typing import Any

from okasa._chrome import favicon_link, is_dark, mark_path
from okasa.backends.svg import to_svg
from okasa.scene.primitives import Scene

__all__ = ["safe_json", "to_html"]


def safe_json(data: Any) -> str:
    """Serialize data for embedding inside a ``<script>`` element.

    The characters that could close the element or start markup are written as
    escapes, so no value can break out of the JSON block.
    """
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def _tokens(scene: Scene) -> str:
    theme = scene.theme
    c = theme.colors
    pairs = {
        "--canvas": c.canvas,
        "--card": c.card,
        "--ink": c.ink,
        "--muted": c.muted,
        "--hair": c.hair,
        "--select": c.select,
        "--sans": theme.fonts.sans,
        "--mono": theme.fonts.mono,
    }
    for role, style in theme.roles.items():
        pairs[f"--role-{role}"] = style.color
    for key, value in theme.status.model_dump().items():
        pairs[f"--status-{key}"] = str(value)
    for name, value in pairs.items():
        if any(ch in value for ch in "<>{};"):
            raise ValueError(f"theme token {name} holds characters that cannot go into CSS")
    return " ".join(f"{name}: {value};" for name, value in pairs.items())


def to_html(scene: Scene, payload: Mapping[str, Any]) -> str:
    """Render a scene and its model payload to one HTML document.

    Parameters
    ----------
    scene
        The scene to show.
    payload
        Output of :func:`okasa.semantics.export.model_payload`. It feeds the
        details panel that opens when a node is clicked.
    """
    template = resources.files(__package__).joinpath("viewer.html").read_text(encoding="utf-8")
    title = html.escape(scene.title or str(payload.get("title") or "Okasa figure"))
    parts = {
        "__FAVICON__": favicon_link(),
        "__TONE__": "gold" if is_dark(scene.theme.colors.canvas) else "ink",
        "__MARK__": mark_path(),
        "__TITLE__": title,
        "__TOKENS__": _tokens(scene),
        "__SVG__": to_svg(scene),
        "__PAYLOAD__": safe_json(payload),
    }
    out: list[str] = []
    rest = template
    # one pass, in template order, so inserted content is never scanned again
    while rest:
        positions = {key: rest.find(key) for key in parts}
        found = {key: pos for key, pos in positions.items() if pos >= 0}
        if not found:
            out.append(rest)
            break
        key = min(found, key=found.__getitem__)
        out.append(rest[: found[key]])
        out.append(parts[key])
        rest = rest[found[key] + len(key) :]
    return "".join(out)
