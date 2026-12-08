"""PNG and PDF export of a rendered SVG figure. Needs the ``export`` extra.

Two small tools do the work. Neither needs a system library or a browser:

- ``resvg-py`` draws the SVG into a PNG.
- ``typst`` places the SVG on a page of the same size and writes a PDF. The PDF
  stays vector. Text stays text, with the fonts embedded.

Both tools read the fonts of the machine. okasa embeds no fonts in its SVG, so
a missing font changes the look slightly, as it does in a browser.

A PNG for a document or a slide carries a caption and a link line under the
figure. :func:`with_caption` draws them into the scene, in the
theme, before the SVG is written. So equal input gives equal bytes.
"""

from __future__ import annotations

import math
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from okasa.scene.text import wrap

if TYPE_CHECKING:
    from okasa.scene.primitives import Scene

__all__ = ["caption_text", "link_line", "svg_size", "svg_to_pdf", "svg_to_png", "with_caption"]

_EXTRA = 'needs the "export" extra. Install it with: pip install "okasa[export]"'
_SIZE = re.compile(r"<svg\b[^>]*?\bwidth=\"([0-9.]+)\"[^>]*?\bheight=\"([0-9.]+)\"", re.S)

#: Left and right margin of the caption: the figure margin of the built-in layouts.
CAPTION_MARGIN = 32.0
#: The ``caption`` type step: 11 px text on a 14 px line.
CAPTION_SIZE = 11.0
CAPTION_LINE = 14.0
#: Baseline of a caption line below the top of its 14 px line.
_CAPTION_BASELINE = 11.0
#: Narrowest line the caption wraps to, for very narrow figures.
_CAPTION_MIN_WIDTH = 160.0
#: Words of the link line before the URL.
LINK_WORDS = "Interactive view:"


def caption_text(title: str, *, schematic: bool, caption: str | None = None) -> str:
    """Return the caption of a PNG.

    Parameters
    ----------
    title
        Title of the spec. It is the caption when ``caption`` is ``None``.
    schematic
        Whether the spec is schematic. Then the caption ends with
        "Schematic.", unless it already names the word.
    caption
        The caption to draw. ``""`` draws none, so the result is ``""``.
    """
    if caption == "":
        return ""
    text = " ".join((title if caption is None else caption).split())
    if schematic and "schematic" not in text.lower():
        if text and text[-1] not in ".!?":
            text += "."
        text = f"{text} Schematic." if text else "Schematic."
    return text


def link_line(link: str | None) -> str | None:
    """Return the link line of a PNG, ``Interactive view: <URL>``, or ``None`` without a link.

    Raises
    ------
    ValueError
        When the link is not one web address that starts with ``https://`` or ``http://``.
    """
    if not link:
        return None
    url = link.strip()
    if not url.startswith(("https://", "http://")) or any(ch.isspace() for ch in url):
        raise ValueError(
            f"link {link!r} is not a web address. Give one URL that starts with "
            "https:// or http://, for example https://example.org/figure/"
        )
    return f"{LINK_WORDS} {url}"


def with_caption(scene: Scene, caption: str, link: str | None = None) -> Scene:
    """Return a copy of the scene with a caption and a link line under the figure.

    The lines are left aligned at the figure margin and wrap to the figure
    width. They use the ``caption`` step of the type scale, the title font of
    the theme, ``ink`` for the caption and ``muted`` for the link line. An
    empty caption and no link give the scene unchanged.

    Parameters
    ----------
    scene
        The scene of the static figure.
    caption
        Text of the caption, for example from :func:`caption_text`.
    link
        A web address. The line reads ``Interactive view: <URL>``.
    """
    from okasa.scene.primitives import Group, Text

    line = link_line(link)
    if not caption and line is None:
        return scene
    theme = scene.theme
    # The title font and ink for the caption, muted for the link line.
    preset = theme.type.title
    measured = "mono" if getattr(theme.fonts, preset) == theme.fonts.mono else preset
    room = max(_CAPTION_MIN_WIDTH, scene.width - 2 * CAPTION_MARGIN)
    painted = [(text, theme.colors.ink) for text in wrap(caption, room, CAPTION_SIZE, measured)]
    if line is not None:
        painted += [(text, theme.colors.muted) for text in wrap(line, room, CAPTION_SIZE, measured)]
    top = scene.height + theme.space.pad
    texts: list[Text] = [
        Text(
            x=CAPTION_MARGIN,
            y=top + _CAPTION_BASELINE + index * CAPTION_LINE,
            text=text,
            size=CAPTION_SIZE,
            fill=fill,
            family=preset,
        )
        for index, (text, fill) in enumerate(painted)
    ]
    height = math.ceil(top + len(texts) * CAPTION_LINE + 2 * theme.space.pad)
    width = max(scene.width, math.ceil(CAPTION_MARGIN * 2 + room))
    group = Group(children=list(texts), role="caption")
    return replace(scene, children=[*scene.children, group], width=width, height=height)


def svg_size(svg: str) -> tuple[float, float]:
    """Return the width and height of an SVG figure in pixels."""
    match = _SIZE.search(svg)
    if not match:
        raise ValueError("the SVG has no width and height in pixels on its root element")
    return float(match.group(1)), float(match.group(2))


def svg_to_png(svg: str, *, scale: float = 2.0) -> bytes:
    """Draw an SVG figure into a PNG image.

    Parameters
    ----------
    svg
        The figure, as returned by ``to_svg``.
    scale
        Pixels per SVG pixel. ``2.0`` gives a sharp image for screens and slides.
    """
    if not 0.1 <= scale <= 16:
        raise ValueError(f"scale must be between 0.1 and 16, not {scale}")
    try:
        import resvg_py
    except ImportError as error:  # pragma: no cover - exercised without the extra
        raise ImportError(f"PNG export {_EXTRA}") from error
    svg_size(svg)  # fail early with a clear message
    return bytes(resvg_py.svg_to_bytes(svg_string=svg, zoom=float(scale)))


def svg_to_pdf(svg: str, *, title: str | None = None) -> bytes:
    """Place an SVG figure on a PDF page of the same size. The result stays vector.

    Parameters
    ----------
    svg
        The figure, as returned by ``to_svg``.
    title
        Title in the metadata of the PDF.

    Notes
    -----
    One SVG pixel becomes one PDF point. The file holds no creation date, so
    equal input gives equal bytes.
    """
    try:
        import typst
    except ImportError as error:  # pragma: no cover - exercised without the extra
        raise ImportError(f"PDF export {_EXTRA}") from error
    width, height = svg_size(svg)
    head = "#set document(date: none)\n"
    if title:
        head = f"#set document(title: {_typst_string(title)}, date: none)\n"
    source = (
        f"{head}#set page(width: {width}pt, height: {height}pt, margin: 0pt)\n"
        f'#image("figure.svg", width: {width}pt, height: {height}pt)\n'
    )
    with tempfile.TemporaryDirectory(prefix="okasa-pdf-") as folder:
        root = Path(folder)
        (root / "figure.svg").write_text(svg, encoding="utf-8")
        (root / "main.typ").write_text(source, encoding="utf-8")
        return bytes(typst.compile(str(root / "main.typ"), root=str(root), format="pdf"))


def _typst_string(text: str) -> str:
    """Return text as a Typst string literal."""
    clean = "".join(ch if ch >= " " else " " for ch in text)
    return '"' + clean.replace("\\", "\\\\").replace('"', '\\"') + '"'
