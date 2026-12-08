"""Journal presets: lay a figure out at a journal size, with matching type and line weights.
This module is internal.

One SVG unit is one point. Type steps follow the body size ``b`` of the preset and
strokes follow ``b / 12``, clamped to the lines the guide allows.

Layouts hard-code most of their geometry and about 230 stroke widths in screen
pixels, so a layout cannot take its sizes from tokens alone. The layout runs at
the preset width over ``b / 12`` screen pixels. Its geometry then moves by
``b / 12``. Type and strokes do not follow that factor: they take the type steps
and the stroke table of the preset. The scene is then cropped to the 1 mm margin.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from okasa.scene.primitives import (
    Box,
    Circle,
    Group,
    Item,
    Line,
    Outline,
    Path,
    Polygon,
    Port,
    Rect,
    Scene,
    Style,
    Text,
    Viewport,
)
from okasa.themes import Theme

__all__ = [
    "FONT_SANS",
    "MM_PT",
    "PRESETS",
    "UNVERIFIED_WARNING",
    "Preset",
    "PresetError",
    "PresetFigure",
    "PresetTokens",
    "allowed_themes",
    "apply_preset",
    "get_preset",
    "legend_text",
    "preset_tokens",
    "stroke_map",
    "svg_units",
]

#: Points per millimetre.
MM_PT = 72.0 / 25.4
#: Font stack of the sans preset inside a journal preset.
FONT_SANS = "Inter, Helvetica, Arial, sans-serif"
UNVERIFIED_WARNING = "preset size not verified against the publisher's guide"
_NATURE = "https://www.nature.com/nature/for-authors/final-submission"
#: The AMS LaTeX documentation, the only AMS text with figure widths that could be read.
#: The official sizing page returned HTTP 403 to every fetch.
_AMS = (
    "https://ctan.math.washington.edu/tex-archive/obsolete/macros/latex/contrib/ametsoc/amsdocs.pdf"
)
#: One pica in mm. The AMS widths are given in picas.
_PICA_MM = 25.4 / 6.0


class PresetError(ValueError):
    """A preset cannot be used: an unknown name, a missing width or a figure that does not fit."""


@dataclass(frozen=True)
class Preset:
    """One row of the preset table.

    Attributes
    ----------
    width_mm, max_height_mm
        Column width and tallest figure. ``None`` when the guide could not be read.
    type_min, type_max, body, letter
        Text sizes in pt: the guide's floor and ceiling, the body size ``b`` and
        the size of the bold panel letters.
    line_min, line_max
        Allowed line weights in pt.
    verified
        Whether the numbers come from a guide that was read.
    source
        URL of the guide, or an empty string.
    width_range_mm
        Widths ``--width-mm`` may take, when the guide gives a range.
    """

    name: str
    width_mm: float | None
    max_height_mm: float | None
    type_min: float
    type_max: float
    body: float
    letter: float
    line_min: float
    line_max: float
    verified: bool
    source: str
    note: str = ""
    width_range_mm: tuple[float, float] | None = None

    @property
    def screen_themes_only(self) -> bool:
        """Whether this preset is a slide, the only one that allows dark themes."""
        return self.name.startswith("slide")


_NATURE_ROW: dict[str, Any] = {
    "max_height_mm": 170.0,
    "type_min": 5.0,
    "type_max": 7.0,
    "body": 7.0,
    "letter": 8.0,
    "line_min": 0.25,
    "line_max": 1.0,
    "verified": True,
    "source": _NATURE,
}
_KICKOFF_ROW: dict[str, Any] = {
    "width_mm": None,
    "max_height_mm": None,
    "type_min": 5.0,
    "type_max": 7.0,
    "body": 7.0,
    "letter": 8.0,
    "line_min": 0.25,
    "line_max": 1.0,
    "verified": False,
    "source": "",
    "note": "the guide returned HTTP 403 to every fetch. Sizes follow the kickoff rule",
}

_AMS_ROW: dict[str, Any] = {
    "max_height_mm": None,
    "type_min": 5.0,
    "type_max": 7.0,
    "body": 7.0,
    "letter": 8.0,
    "line_min": 0.25,
    "line_max": 1.0,
    "verified": False,
    "source": _AMS,
    "note": (
        "widths from the AMS LaTeX documentation (about 2014), a secondary source. "
        "The official sizing page returned HTTP 403. Type and lines follow the kickoff rule"
    ),
}


def _pica(value: float) -> float:
    """A width in picas, in mm to 0.1 mm."""
    return round(value * _PICA_MM, 1)


#: The registry. One table.
PRESETS: dict[str, Preset] = {
    p.name: p
    for p in (
        Preset(name="nature-1col", width_mm=89.0, **_NATURE_ROW),
        Preset(
            name="nature-1.5col",
            width_mm=120.0,
            width_range_mm=(120.0, 136.0),
            **_NATURE_ROW,
        ),
        Preset(name="nature-2col", width_mm=183.0, **_NATURE_ROW),
        Preset(name="science-1col", **_KICKOFF_ROW),
        Preset(name="science-2col", **_KICKOFF_ROW),
        Preset(name="agu", **_KICKOFF_ROW),
        Preset(name="ams-1col", width_mm=_pica(19), **_AMS_ROW),
        Preset(
            name="ams-wide",
            width_mm=_pica(33),
            width_range_mm=(_pica(27), _pica(33)),
            **_AMS_ROW,
        ),
        Preset(name="ams-2col", width_mm=_pica(39), **_AMS_ROW),
        Preset(
            name="slide-16x9",
            width_mm=338.67,
            max_height_mm=190.5,
            type_min=10.0,
            type_max=24.0,
            body=12.0,
            letter=14.0,
            line_min=0.5,
            line_max=2.0,
            verified=True,
            source="",
            note="no publisher. PowerPoint widescreen, 13.333 x 7.5 in. An okasa choice",
        ),
    )
}

#: Themes a journal preset allows. The slide preset adds the dark and terminal themes.
_PAPER_THEMES = ("print", "paper", "schema", "math", "patent")


def get_preset(name: str) -> Preset:
    """Return a preset by name, or raise :class:`PresetError` that lists the names."""
    try:
        return PRESETS[name]
    except KeyError:
        raise PresetError(f"unknown preset {name!r}. Presets: {', '.join(PRESETS)}") from None


def allowed_themes(preset: Preset, available: Sequence[str]) -> list[str]:
    """Themes the preset allows: paper, print, schema, math and patent. A slide allows all."""
    if preset.screen_themes_only:
        return list(available)
    return [t for t in _PAPER_THEMES if t in available]


def resolve_width_mm(preset: Preset, width_mm: float | None) -> float:
    """The width of the figure in mm. The unverified presets need ``--width-mm``."""
    if width_mm is None:
        if preset.width_mm is None:
            raise PresetError(f"preset {preset.name} needs --width-mm: its size is not verified")
        return preset.width_mm
    if not width_mm > 0:
        raise PresetError("--width-mm must be a positive number of millimetres")
    if (
        preset.width_range_mm
        and not preset.width_range_mm[0] <= width_mm <= preset.width_range_mm[1]
    ):
        low, high = preset.width_range_mm
        raise PresetError(
            f"{preset.name} is {low:g} to {high:g} mm wide. Got --width-mm {width_mm:g}"
        )
    return width_mm


# ---------------------------------------------------------------- tokens


def _half(value: float) -> float:
    return round(value * 2) / 2


@dataclass(frozen=True)
class PresetTokens:
    """Type steps, spacing and stroke weights of a preset, in pt."""

    preset: Preset
    k: float
    caption: float
    body: float
    heading: float
    formula: float
    symbol: float
    letter: float
    margin: float
    gap: float
    strokes: Mapping[str, float]
    dim_of: float

    @property
    def sizes(self) -> dict[str, float]:
        """The text sizes a figure in the preset may use."""
        return {
            "caption": self.caption,
            "body": self.body,
            "heading": self.heading,
            "formula": self.formula,
            "symbol": self.symbol,
            "letter": self.letter,
        }


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def stroke_map(theme: Theme, preset: Preset) -> dict[str, float]:
    """Stroke tokens of a theme in a preset: each times ``b / 12``, clamped, order kept.

    Clamping never inverts an order, and tokens that were equal stay equal. Where
    the theme draws tracks with at least twice the edge, ``track`` stays at least
    twice ``edge``: if the clamp breaks it, ``edge`` drops to ``track / 2``, never
    below the guide's minimum line, and every token that was at most ``edge``
    follows it down. A dimmed line (``hair``) stays at most two thirds of the lines
    it dims, where it was so on screen.
    """
    k = preset.body / 12.0
    original = theme.strokes.model_dump()
    out = {
        key: _clamp(value * k, preset.line_min, preset.line_max) for key, value in original.items()
    }
    edge, track = original["edge"], original["track"]
    if edge > 0 and track >= 2 * edge and out["track"] < 2 * out["edge"]:
        lowered = max(preset.line_min, out["track"] / 2)
        for key, value in original.items():
            if value <= edge:
                out[key] = min(out[key], lowered)
    for full in ("outline", "edge", "op"):
        if original["hair"] <= original[full] * 2 / 3 + 1e-9:
            out["hair"] = max(preset.line_min, min(out["hair"], out[full] * 2 / 3))
    # Floor, not round: a rounded dimmed line could pass two thirds of its full line.
    return {key: math.floor(value * 1e4 + 1e-9) / 1e4 for key, value in out.items()}


def preset_tokens(theme: Theme, preset: Preset) -> PresetTokens:
    """Derive the type steps, margins and strokes of a preset."""
    b = preset.body
    k = b / 12.0
    strokes = stroke_map(theme, preset)
    return PresetTokens(
        preset=preset,
        k=k,
        caption=max(preset.type_min, _half(b * 11 / 12)),
        body=b,
        heading=b,
        formula=min(preset.type_max, _half(b * 14 / 12)),
        symbol=min(preset.type_max, b * 16 / 12),
        letter=preset.letter,
        margin=MM_PT,
        gap=3 * MM_PT,
        strokes=strokes,
        dim_of=strokes["hair"],
    )


def preset_theme(theme: Theme, tokens: PresetTokens) -> Theme:
    """The theme of a figure in a preset: white canvas, journal font stacks, the preset floor.

    The patent family keeps its one serif, since the serif is its grammar.
    """
    colors = (
        theme.colors.model_copy(update={"canvas": "#FFFFFF"})
        if (theme.family != "terminal" and theme.name != "dark")
        else theme.colors
    )
    fonts = theme.fonts.model_copy(
        update={"sans": FONT_SANS, "min_size": tokens.preset.type_min}
        if theme.fonts.sans != theme.fonts.mono and theme.family != "patent"
        else {"min_size": tokens.preset.type_min}
    )
    return theme.model_copy(update={"colors": colors, "fonts": fonts})


# ---------------------------------------------------------------- the pass over a scene

_PATH_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
_PATH_TOKEN = re.compile(r"[A-Za-z]|-?\d*\.?\d+(?:e-?\d+)?")


def _num(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def scale_path(d: str, k: float) -> str:
    """Scale the coordinates of SVG path data by ``k``. Arc flags and angles stay."""
    out: list[str] = []
    command = ""
    position = 0
    for token in _PATH_TOKEN.findall(d):
        if token.isalpha():
            command, position = token.upper(), 0
            out.append(token)
            continue
        value = float(token)
        if command == "A":
            slot = position % 7
            if slot in (0, 1, 5, 6):
                value *= k
        else:
            value *= k
        position += 1
        out.append(("" if not out or out[-1].isalpha() else " ") + _num(value))
    return "".join(out)


def _dash(value: str | None, k: float) -> str | None:
    if not value:
        return value
    parts = [float(p) * k for p in re.split(r"[ ,]+", value.strip()) if p]
    return " ".join(_num(p) for p in parts)


class _Restyle:
    """Move a finished scene into the preset: geometry by ``k``, type and lines by the tables.

    The layout runs at ``width / k`` screen pixels. Geometry then moves by ``k``.
    Text takes the type steps of the preset, never ``size * k``. Strokes take the
    stroke table, never ``width * k``.
    """

    def __init__(self, theme: Theme, tokens: PresetTokens) -> None:
        self.tokens = tokens
        self.k = tokens.k
        self.strokes = {v: tokens.strokes[key] for key, v in theme.strokes.model_dump().items()}
        self.edge = theme.strokes.edge
        screen = _clamp(self.edge * self.k, tokens.preset.line_min, tokens.preset.line_max)
        # the clamp broke track >= 2 edge: lines up to the edge follow it down
        self.cap = tokens.strokes["edge"] if tokens.strokes["edge"] < screen - 1e-9 else None
        self.letters: list[str] = []

    def width(self, value: float) -> float:
        p = self.tokens.preset
        if value in self.strokes:
            return self.strokes[value]
        out = _clamp(value * self.k, p.line_min, p.line_max)
        if self.cap is not None and value <= self.edge:
            out = min(out, self.cap)
        return round(out, 4)

    def style(self, style: Style) -> Style:
        changes: dict[str, Any] = {}
        if style.stroke is not None and style.stroke != "none":
            changes["stroke_width"] = self.width(style.stroke_width)
        if style.dash:
            changes["dash"] = _dash(style.dash, self.k)
        return dataclasses.replace(style, **changes) if changes else style

    def size(self, size: float) -> float:
        t = self.tokens
        if size < 11.75:
            return t.caption
        if size < 13.25:
            return t.body
        if size < 14.75:
            return t.formula
        return t.symbol

    def glyph_scale(self, scale: float) -> float:
        """Pixels per font unit of a notation glyph in the preset.

        A glyph at 12 px or more is drawn at the ``formula`` size. A script, which the
        layout sets smaller, keeps its ratio to that size and never goes below the
        preset's smallest type.
        """
        from okasa.math import metrics

        t = self.tokens
        px = scale * metrics.table().units_per_em
        size = t.formula if px >= 11.75 else max(t.preset.type_min, px * t.formula / 14.0)
        return size / metrics.table().units_per_em

    def text(self, item: Text) -> Text:
        k = self.k
        plain = item.plain
        moved = dataclasses.replace(item, x=item.x * k, y=item.y * k)
        if len(plain) == 1 and plain.isalpha() and item.size >= 13 and item.weight >= 600:
            self.letters.append(plain)
            return dataclasses.replace(
                moved, text=plain.lower(), size=self.tokens.letter, weight=700
            )
        heading = item.size in (13.0, 13) and item.weight >= 600
        return dataclasses.replace(
            moved,
            size=self.tokens.heading if heading else self.size(item.size),
            weight=600 if item.weight > 600 else item.weight,
        )

    def item(self, item: Item) -> Item:
        k = self.k
        if isinstance(item, Text):
            return self.text(item)
        if isinstance(item, Group):
            item.children = [self.item(c) for c in item.children]
            item.dx, item.dy = item.dx * k, item.dy * k
            return item
        if isinstance(item, Viewport):
            item.children = list(item.children)  # its own coordinates stay
            item.x, item.y, item.w, item.h = item.x * k, item.y * k, item.w * k, item.h * k
            return item
        if isinstance(item, Rect):
            return Rect(
                item.x * k, item.y * k, item.w * k, item.h * k, item.rx * k, self.style(item.style)
            )
        if isinstance(item, Circle):
            return Circle(item.cx * k, item.cy * k, item.r * k, self.style(item.style))
        if isinstance(item, Line):
            return Line(item.x1 * k, item.y1 * k, item.x2 * k, item.y2 * k, self.style(item.style))
        if isinstance(item, Polygon):
            points = tuple((x * k, y * k) for x, y in item.points)
            return Polygon(points, item.closed, self.style(item.style))
        if isinstance(item, Path):
            return Path(scale_path(item.d, k), self.style(item.style))
        if isinstance(item, Outline):
            return Outline(
                item.cp,
                item.x * k,
                item.y * k,
                self.glyph_scale(item.scale),
                self.style(item.style),
            )
        if isinstance(item, Port):
            return Port(item.x * k, item.y * k, item.node, item.row, item.end, item.side)
        return item


@contextmanager
def _preset_build(hook: Any) -> Iterator[None]:
    """Keep the title and the source clause out of the figure while a scene is built."""
    from okasa.scene import parts

    token = parts.PRESET_HOOK.set(hook)
    try:
        yield
    finally:
        parts.PRESET_HOOK.reset(token)


@dataclass
class PresetFigure:
    """A figure laid out in a preset."""

    scene: Scene
    preset: Preset
    width_mm: float
    tokens: PresetTokens
    warnings: list[str]
    legend: str
    letters: list[str]

    @property
    def width_pt(self) -> float:
        return self.scene.width

    @property
    def height_pt(self) -> float:
        return self.scene.height


class NoticeHook:
    """Collects what a preset keeps out of the figure: title, subtitle, notice and plan line.

    Layouts reach it through ``okasa.scene.parts.PRESET_HOOK``.
    """

    def __init__(self, synthetic: bool = False, title: str = "", subtitle: str = "") -> None:
        self.title = title
        self.subtitle = subtitle
        self.mode = ""
        self.notice: list[str] = []
        self.moved: list[str] = []
        self.synthetic = synthetic

    def short(self, style: str) -> list[str]:
        """The notice lines the figure keeps: ``Schematic. <style sentence>``, then the data."""
        lines = [f"Schematic. {style}"]
        if self.synthetic:
            lines.append("Synthetic data.")
        return lines

    def source_clause(self, model: Any) -> list[str]:
        """The source clause of a concept figure. A plan figure holds it in the plan line."""
        from okasa.scene.parts import plan_sentence

        if plan_sentence(model):
            return []
        spec = model.spec
        clause = f"Source: spec {spec.id}"
        prov = spec.provenance
        if prov and prov.repository:
            clause += f", following {prov.repository}"
            clause += f" at {prov.commit[:7]}." if prov.commit else "."
        else:
            clause += "."
        return [clause]


def _crop(scene: Scene, tokens: PresetTokens) -> None:
    """Move the content to the 1 mm margin. A translation, never a scale."""
    box = scene.bbox()
    if box is None:
        return
    m = tokens.margin
    moved = Group(children=list(scene.children), dx=m - box.x, dy=m - box.y)
    scene.children = [moved]
    scene.width = round(box.w + 2 * m, 2)
    scene.height = round(box.h + 2 * m, 2)


def check_fit(figure: PresetFigure, width_mm: float) -> None:
    """Raise :class:`PresetError` with the note of section 1 when the figure does not fit."""
    p = figure.preset
    need_w = figure.width_pt / MM_PT
    need_h = figure.height_pt / MM_PT
    names = [
        n for n, q in PRESETS.items() if q.width_mm and q.width_mm > width_mm and "slide" not in n
    ]
    wider = f"{names[0]}, " if names and p.name.startswith("nature") else ""
    advice = f"Try {wider}--collapse 2.0 or --detail minimal."
    if need_w > width_mm + 0.004:
        raise PresetError(
            f"does not fit {p.name}: needs {need_w:.0f} mm wide, the width is {width_mm:g} mm. "
            + advice
        )
    if p.max_height_mm is not None and need_h > p.max_height_mm + 0.004:
        raise PresetError(
            f"does not fit {p.name}: needs {need_h:.0f} mm tall, the most is "
            f"{p.max_height_mm:g} mm. " + advice
        )


def apply_preset(
    build: Any,
    preset: Preset,
    theme: Theme,
    *,
    width_mm: float | None = None,
    synthetic: bool = False,
    title: str = "",
    subtitle: str = "",
    notice: Sequence[str] = (),
    check: bool = True,
) -> PresetFigure:
    """Build a figure at a journal size.

    Parameters
    ----------
    build
        A function ``build(theme, width_px) -> Scene`` that runs the layout with
        the theme and the width in screen pixels, which is the preset width over ``b / 12``.
    preset, theme
        The preset and the base theme. The theme must be allowed in the preset.
    width_mm
        The width. Required for the presets whose size is not verified.
    synthetic
        Adds ``Synthetic data.`` to the notice.
    title, subtitle, notice
        What the legend file holds when the layout does not report its own.
    check
        Refuse a figure that does not fit. ``False`` is for tests.
    """
    allowed = allowed_themes(preset, [theme.name])
    if theme.name not in allowed:
        raise PresetError(
            f"theme {theme.name!r} is for screens. "
            f"In {preset.name} use print, paper, schema, math or patent"
        )
    width = resolve_width_mm(preset, width_mm)
    tokens = preset_tokens(theme, preset)
    styled = preset_theme(theme, tokens)
    hook = NoticeHook(synthetic, title, subtitle)
    hook.notice = list(notice)
    with _preset_build(hook):
        # The caption step is rounded up from 11 k, so its text is a little wider than the
        # layout measured. The layout gets that much less width.
        room = min(1.0, 11 * tokens.k / tokens.caption) * 0.99
        scene = build(styled, width * MM_PT / tokens.k * room)
    restyle = _Restyle(theme, tokens)
    scene.children = [restyle.item(c) for c in scene.children]
    _crop(scene, tokens)
    scene.theme = styled
    scene.background = "#FFFFFF" if styled.colors.canvas.upper() == "#FFFFFF" else None
    warnings = [] if preset.verified else [UNVERIFIED_WARNING]
    figure = PresetFigure(scene, preset, width, tokens, warnings, "", restyle.letters)
    if check:
        check_fit(figure, width)
    figure.legend = legend_text(figure, hook, synthetic=synthetic)
    return figure


def spec_notice(spec: Any) -> tuple[str, str, list[str]]:
    """Title, subtitle and the full notice of a spec, for layouts that report none of them."""
    notice: list[str] = []
    if getattr(spec, "schematic", False):
        clause = f"Source: spec {spec.id}"
        prov = spec.provenance
        if prov and prov.repository:
            clause += f", following {prov.repository}"
            clause += f" at {prov.commit[:7]}." if prov.commit else "."
        else:
            clause += "."
        notice = [f"Schematic. {clause}", *spec.caveats, *spec.notes]
    return spec.title, spec.subtitle or "", notice


def legend_text(figure: PresetFigure, hook: NoticeHook, *, synthetic: bool = False) -> str:
    """The text of ``<out>.legend.txt``: what the journal prints outside the figure."""
    lines: list[str] = []
    if hook.title:
        lines.append(hook.title)
    if hook.subtitle:
        lines.append(hook.subtitle)
    lines.extend(getattr(hook, "panels", []))
    lines.extend(hook.notice)
    lines.extend(line for line in hook.moved if line not in lines)
    if synthetic and not any("Synthetic data." in line for line in lines):
        lines.append("Synthetic data.")
    if hook.mode:
        lines.append(hook.mode)
    lines.append(
        f"Preset {figure.preset.name}: {figure.width_pt / MM_PT:.1f} x "
        f"{figure.height_pt / MM_PT:.1f} mm, 1 SVG unit = 1 pt, text "
        f"{figure.tokens.caption:g} to {figure.tokens.body:g} pt."
    )
    lines.extend(figure.warnings)
    return "\n".join(lines) + "\n"


_ATTR = re.compile(r'(<svg\b[^>]*?)\bwidth="[^"]*"\s+height="[^"]*"')


def svg_units(svg: str, width_pt: float, height_pt: float, unit: str) -> str:
    """Write the width and height of the SVG in ``mm`` or ``pt``. The view box stays in pt."""
    if unit == "mm":
        w, h = f"{width_pt / MM_PT:.2f}mm", f"{height_pt / MM_PT:.2f}mm"
    else:
        w, h = f"{width_pt:g}", f"{height_pt:g}"
    out, n = _ATTR.subn(lambda m: f'{m.group(1)}width="{w}" height="{h}"', svg, count=1)
    if n != 1:  # pragma: no cover - to_svg always writes both
        raise PresetError("the SVG has no width and height to state in mm")
    return out


def figure_svgs(figure: PresetFigure) -> tuple[str, str]:
    """The SVG with its size in mm (the file) and in pt (the input of the PDF engine)."""
    from okasa.backends.svg import to_svg

    svg = to_svg(figure.scene)
    return (
        svg_units(svg, figure.width_pt, figure.height_pt, "mm"),
        svg_units(svg, figure.width_pt, figure.height_pt, "pt"),
    )


def box_of(figure: PresetFigure) -> Box:
    """The size of the figure as a box."""
    return Box(0, 0, figure.width_pt, figure.height_pt)
