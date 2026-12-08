"""Checks for rendered output. Use them in tests of your own layouts.

Example
-------
>>> from okasa.testing import check_scene, check_svg
>>> scene = flow.scene(layout="my-layout")      # doctest: +SKIP
>>> check_scene(scene)                          # doctest: +SKIP
>>> check_svg(flow.to_svg(layout="my-layout"))  # doctest: +SKIP
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from okasa.scene.primitives import Scene

__all__ = ["check_scene", "check_svg", "count_elements", "element_attributes", "text_overlaps"]

_SVG = "{http://www.w3.org/2000/svg}"
_XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
_EVENT = re.compile(r"\son[a-z]+\s*=", re.IGNORECASE)
_REMOTE = re.compile(r"(?:https?:)?//[^\s\"'<>]+", re.IGNORECASE)
#: The one kind of ``<use>`` a figure may hold.
_USE_RULE = '<use> needs href="#<id>" that names a <path> inside <defs> of the same figure'


def _check_uses(root: ET.Element) -> None:
    """Assert that every ``<use>`` places a ``<path>`` of the figure's own ``<defs>``."""
    for el in root.iter():
        assert el.get(_XLINK_HREF) is None, f"xlink:href is not allowed. {_USE_RULE}"
    defs = list(root.iter(f"{_SVG}defs"))
    targets = {str(p.get("id")) for d in defs for p in d.iter(f"{_SVG}path") if p.get("id")}
    nested = {id(u) for d in defs for u in d.iter(f"{_SVG}use")}
    for use in root.iter(f"{_SVG}use"):
        href = use.get("href")
        assert id(use) not in nested, f"<use> inside <defs> is not allowed. {_USE_RULE}"
        assert href is not None and href.startswith("#"), f"{_USE_RULE}, not href={href!r}"
        assert href[1:] in targets, f"{_USE_RULE}. No such <path> for href={href!r}"


def check_svg(svg: str) -> ET.Element:
    """Assert that an SVG string is safe and well formed. Return its root element.

    Checks: valid XML, an ``svg`` root with a size, a title and a description,
    unique ids, no scripts, no event handlers and no remote references. A
    ``<use>`` is allowed only with ``href="#<id>"`` that names a ``<path>``
    inside a ``<defs>`` of the same figure, as the outlines of notation are
    placed. ``xlink:href`` is never allowed.
    """
    root = ET.fromstring(svg)
    assert root.tag == f"{_SVG}svg", f"root element is {root.tag}, not svg"
    assert float(root.get("width", "0")) > 0 and float(root.get("height", "0")) > 0, "empty size"
    assert root.find(f"{_SVG}title") is not None, "no <title>"
    assert root.find(f"{_SVG}desc") is not None, "no <desc>"

    ids = [str(el.get("id")) for el in root.iter() if el.get("id")]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    assert not duplicates, f"duplicate ids: {duplicates}"

    tags = {el.tag.replace(_SVG, "") for el in root.iter()}
    for forbidden in ("script", "foreignObject", "iframe", "image", "a", "style"):
        assert forbidden not in tags, f"<{forbidden}> is not allowed in figures"
    _check_uses(root)
    assert not _EVENT.search(svg), "event handler attribute found"
    # A reference lives in an attribute, since <style> is refused above. Printed words such
    # as "gs://" in a note are text, not references.
    values = [v for el in root.iter() for k, v in el.attrib.items() if k != "xmlns"]
    remote = [u for v in values for u in _REMOTE.findall(v) if "www.w3.org/" not in u]
    assert not remote, f"remote references: {remote[:3]}"
    assert "javascript:" not in svg.lower(), "javascript: reference found"
    return root


def check_scene(scene: Scene, *, max_width: float | None = None) -> None:
    """Assert the layout rules that every scene must meet.

    Checks: a positive size, a title, no text below the minimum size of the
    theme, every text inside the canvas, and the optional width limit.
    """
    assert scene.width > 0 and scene.height > 0, "scene has no size. Call scene.fit()"
    assert scene.title, "scene has no title"
    minimum = scene.theme.fonts.min_size
    for text, box in scene.texts():
        assert text.size >= minimum - 1e-6, (
            f"text {text.plain!r} has size {text.size}, below the minimum {minimum}"
        )
        inside = (
            box.x >= -1 and box.y >= -1 and box.x2 <= scene.width + 1 and box.y2 <= scene.height + 1
        )
        assert inside, (
            f"text {text.plain!r} leaves the canvas "
            f"({box.x:.0f},{box.y:.0f} to {box.x2:.0f},{box.y2:.0f} in "
            f"{scene.width:.0f}x{scene.height:.0f})"
        )
    if max_width is not None:
        assert scene.width <= max_width + 1, (
            f"scene is {scene.width:.0f} px wide, wider than the target {max_width:.0f} px"
        )


def text_overlaps(scene: Scene, tolerance: float = 2.0) -> list[tuple[str, str]]:
    """Return pairs of texts whose boxes overlap. Useful as a clutter check.

    Text widths are estimates, so treat the result as a hint, not as a proof.
    """
    items = [(t.plain, b) for t, b in scene.texts() if t.plain.strip() and t.rotate is None]
    found: list[tuple[str, str]] = []
    for i, (a, box_a) in enumerate(items):
        for b, box_b in items[i + 1 :]:
            if box_a.overlaps(box_b, tolerance):
                found.append((a, b))
    return found


class _Counter(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.counts: dict[str, int] = {}
        self.attributes: dict[str, set[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.counts[tag] = self.counts.get(tag, 0) + 1
        self.attributes.setdefault(tag, set()).update(name for name, _ in attrs)


def _parse(html: str) -> _Counter:
    parser = _Counter()
    parser.feed(html)
    parser.close()
    return parser


def count_elements(html: str) -> dict[str, int]:
    """Parse an HTML page and return how many elements of each tag it holds.

    The page is parsed as a browser would read it. Text inside a ``script`` or
    ``style`` element is not markup, so a tag name inside code is not counted.
    Use it to check that no text of a figure became an element.
    """
    return _parse(html).counts


def element_attributes(html: str) -> dict[str, set[str]]:
    """Parse an HTML page and return the attribute names used on each tag.

    Use it to check that no element loads something, for example that no
    element has ``src`` or ``href``.
    """
    return _parse(html).attributes
