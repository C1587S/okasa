"""Typeset a parsed formula into a measured box.

Every number comes from the bundled table (advances, ink boxes, italic
corrections and the constants of the font's MATH table). No font file is opened.
Coordinates have y pointing down and the baseline of the formula at ``y = 0``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from okasa.math import metrics
from okasa.math.parse import MathNode

__all__ = ["MathBox", "PlacedGlyph", "Rule", "typeset"]

MIN_SCRIPT_PX = 11.0  # legibility floor of every script level
STYLES = ("text", "script")
BAR_THICKNESS = 0.055  # em, the overline of an accent
BAR_GAP = 0.09  # em between the ink and the bar
ITALIC_SKEW = 0.08  # em, accents shift right on italic bases
ACCENT_ID = {"hat": 0x2C6, "tilde": 0x2DC}
UNDERSCORE = 0x5F
UNDERSCORE_WIDTH = 0.5  # em
UNDERSCORE_TOP = 0.075  # em below the baseline
UNDERSCORE_THICKNESS = 0.05  # em

# TeX inter-atom spacing in mu (18 mu to the em). Negative: only outside scripts.
_SPACING = {
    ("ord", "op"): 3, ("ord", "bin"): -4, ("ord", "rel"): -5,
    ("op", "ord"): 3, ("op", "op"): 3, ("op", "rel"): -5,
    ("bin", "ord"): -4, ("bin", "op"): -4, ("bin", "open"): -4,
    ("rel", "ord"): -5, ("rel", "op"): -5, ("rel", "open"): -5,
    ("close", "op"): 3, ("close", "bin"): -4, ("close", "rel"): -5,
    ("punct", "ord"): -3, ("punct", "op"): -3, ("punct", "rel"): -3,
    ("punct", "open"): -3, ("punct", "close"): -3, ("punct", "punct"): -3,
}  # fmt: skip


@dataclass(frozen=True)
class PlacedGlyph:
    """A glyph at a baseline point.

    Attributes
    ----------
    cp
        Code point in STIX Two Math.
    font
        ``math`` for every glyph of v0.3. ``text`` and ``italic`` are reserved for
        the ``text`` mode.
    x, y
        Origin of the glyph. ``y`` is the baseline, relative to the formula baseline.
    size
        Font size in px.
    tag
        The letter or command name of a variable, empty otherwise. Faces use it to
        find a tracked index.
    script
        True inside a subscript or a superscript.
    """

    cp: int
    font: str
    x: float
    y: float
    size: float
    tag: str = ""
    script: bool = False


@dataclass(frozen=True)
class Rule:
    """A filled bar, for an overline or a low line.

    ``x`` and ``y`` are the left end and the top edge. ``w`` is the length and
    ``thickness`` the height.
    """

    x: float
    y: float
    w: float
    thickness: float


@dataclass(frozen=True)
class MathBox:
    """A measured formula.

    Attributes
    ----------
    width, ascent, descent
        Size in px. ``ascent`` is the height above the baseline, ``descent`` the depth below.
    glyphs, rules
        Placed marks, relative to the baseline point of the box.
    source
        The notation text the box was made from.
    size
        The base size in px.
    """

    width: float
    ascent: float
    descent: float
    glyphs: tuple[PlacedGlyph, ...] = ()
    rules: tuple[Rule, ...] = ()
    source: str = ""
    size: float = 0.0


@dataclass
class _Box:
    w: float = 0.0
    asc: float = 0.0
    desc: float = 0.0
    glyphs: list[PlacedGlyph] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    italic: float = 0.0  # italic correction of the last glyph
    leans: bool = False  # the last glyph is a variable in italic

    def place(self, other: _Box, dx: float, dy: float, script: bool = False) -> None:
        for g in other.glyphs:
            self.glyphs.append(
                PlacedGlyph(g.cp, g.font, g.x + dx, g.y + dy, g.size, g.tag, g.script or script)
            )
        for r in other.rules:
            self.rules.append(Rule(r.x + dx, r.y + dy, r.w, r.thickness))
        self.asc = max(self.asc, other.asc - dy)
        self.desc = max(self.desc, other.desc + dy)


def _class_of(node: MathNode) -> str:
    return "ord" if node.kind == "accent" else node.cls


def _classes(nodes: tuple[MathNode, ...]) -> list[str]:
    """Return the classes of the non-space nodes, with binary signs read as unary."""
    raw = [_class_of(n) for n in nodes if n.kind != "space"]
    out: list[str] = []
    for i, cls in enumerate(raw):
        if cls == "bin":
            prev = out[-1] if out else None
            nxt = raw[i + 1] if i + 1 < len(raw) else None
            if prev in (None, "bin", "op", "rel", "open", "punct") or nxt in (
                "rel",
                "close",
                "punct",
                None,
            ):
                cls = "ord"
        out.append(cls)
    return out


def _script_size(size: float, script: bool) -> float:
    if script:
        return size  # second level stays at the first-level size
    scale = metrics.constant("ScriptPercentScaleDown")
    return min(size, max(size * scale, MIN_SCRIPT_PX))


def _row(nodes: tuple[MathNode, ...], size: float, script: bool) -> _Box:
    box = _Box()
    classes = _classes(nodes)
    mu = size / 18.0
    prev: str | None = None
    k = 0
    for node in nodes:
        if node.kind == "space":
            box.w += node.mu * mu
            continue
        cls = classes[k]
        k += 1
        if prev is not None:
            gap = _SPACING.get((prev, cls), 0)
            if gap > 0 or (gap < 0 and not script):
                box.w += abs(gap) * mu
        prev = cls
        _append(box, node, size, script)
    return box


def _append(box: _Box, node: MathNode, size: float, script: bool) -> None:
    if node.kind == "scripts":
        _scripts(box, node, size, script)
        return
    part = _nucleus(node, size, script)
    x0 = box.w
    box.place(part, x0, 0.0)
    box.w = x0 + part.w
    box.italic = part.italic
    box.leans = part.leans


def _nucleus(node: MathNode, size: float, script: bool) -> _Box:
    if node.kind == "glyph":
        return _glyph(node, size)
    if node.kind == "row":
        part = _row(node.children, size, script)
        if node.cls == "op":
            part.italic = 0.0
            part.leans = False
        return part
    if node.kind == "accent":
        return _accent(node, size, script)
    return _Box()


def _glyph(node: MathNode, size: float) -> _Box:
    if node.cp == UNDERSCORE:
        part = _Box(w=UNDERSCORE_WIDTH * size, desc=(UNDERSCORE_TOP + UNDERSCORE_THICKNESS) * size)
        part.rules.append(
            Rule(0.0, UNDERSCORE_TOP * size, UNDERSCORE_WIDTH * size, UNDERSCORE_THICKNESS * size)
        )
        return part
    g = metrics.glyph(node.cp)
    part = _Box(w=g.advance * size, asc=max(g.y1, 0.0) * size, desc=max(-g.y0, 0.0) * size)
    part.glyphs.append(PlacedGlyph(node.cp, "math", 0.0, 0.0, size, node.tag))
    part.italic = g.italic * size
    part.leans = node.italic
    return part


def _accent(node: MathNode, size: float, script: bool) -> _Box:
    assert node.base is not None
    body = node.base
    part = _row((body,), size, script) if body.kind != "row" else _row(body.children, size, script)
    skew = ITALIC_SKEW * size if part.leans else 0.0
    if node.accent == "bar":
        t = BAR_THICKNESS * size
        top = part.asc + BAR_GAP * size
        part.rules.append(Rule(0.06 * size + skew, -(top + t), max(part.w - 0.1 * size, 0.0), t))
        part.asc = top + t
    else:
        cp = ACCENT_ID[node.accent]
        a = metrics.glyph(cp)
        rise = max(part.asc - metrics.constant("AccentBaseHeight") * size, 0.0)
        centre = (a.x0 + a.x1) / 2 * size
        part.glyphs.append(
            PlacedGlyph(cp, "math", part.w / 2 - centre + skew, -rise, size, "", script)
        )
        part.asc = max(part.asc, a.y1 * size + rise)
    part.italic = 0.0
    part.leans = False
    return part


def _scripts(box: _Box, node: MathNode, size: float, script: bool) -> None:
    assert node.base is not None
    base = _nucleus(node.base, size, script)
    x0 = box.w
    box.place(base, x0, 0.0)
    ss = _script_size(size, script)
    sub = _row_of(node.sub, ss, True)
    sup = _row_of(node.sup, ss, True)
    up = down = 0.0
    if sup is not None:
        up = max(
            metrics.constant("SuperscriptShiftUp") * size,
            base.asc - metrics.constant("SuperscriptBaselineDropMax") * ss,
            sup.desc + metrics.constant("SuperscriptBottomMin") * size,
        )
    if sub is not None:
        down = max(
            metrics.constant("SubscriptShiftDown") * size,
            base.desc + metrics.constant("SubscriptBaselineDropMin") * ss,
            sub.asc - metrics.constant("SubscriptTopMax") * size,
        )
    if sub is not None and sup is not None:
        gap = (up - sup.desc) - (sub.asc - down)
        least = metrics.constant("SubSuperscriptGapMin") * size
        if gap < least:
            down += least - gap
    end = x0 + base.w
    if sup is not None:
        at = x0 + base.w + base.italic
        box.place(sup, at, -up, True)
        end = max(end, at + sup.w)
    if sub is not None:
        box.place(sub, x0 + base.w, down, True)
        end = max(end, x0 + base.w + sub.w)
    box.w = end + metrics.constant("SpaceAfterScript") * size
    box.italic = 0.0
    box.leans = False


def _row_of(node: MathNode | None, size: float, script: bool) -> _Box | None:
    if node is None:
        return None
    if node.kind == "row" and node.cls != "op":
        return _row(node.children, size, script)
    return _row((node,), size, script)


def typeset(node: MathNode, *, size: float, style: str = "text") -> MathBox:
    """Measure and place a parsed formula.

    Parameters
    ----------
    node
        The tree from :func:`okasa.math.parse`.
    size
        Font size in px of the base level. Scripts are ``max(0.70 * size, 11 px)``.
    style
        ``text`` for a formula on its own line. ``script`` sets it as if it stood
        in a script: medium and thick spaces are dropped.

    Returns
    -------
    MathBox
        Width, ascent, descent, placed glyphs and rules. Equal input gives equal output.
    """
    if size <= 0:
        raise ValueError(f"size must be positive, got {size}")
    if style not in STYLES:
        raise ValueError(f"unknown style {style!r}. Valid: {', '.join(STYLES)}")
    part = _row_of(node, size, style == "script") or _Box()
    return MathBox(
        width=part.w,
        ascent=part.asc,
        descent=part.desc,
        glyphs=tuple(part.glyphs),
        rules=tuple(part.rules),
        source=node.source,
        size=size,
    )
