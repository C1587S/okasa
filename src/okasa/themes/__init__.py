"""Themes: visual tokens, the defaults of the other choices, and the role map.
Submodules are internal. Import from this package.

A theme is a small YAML file. It holds colours, type, strokes, radii and
spacing, one style per semantic role, and what the theme prefers for the other
presentation choices: a layout, a face, an icon pack and layout options.
Layouts read tokens from a :class:`Theme`. They never hard-code colours.

A v0.2 theme file still loads. Every key added in v0.3 has a default derived
from the v0.2 keys. Unknown keys are errors.
"""

from __future__ import annotations

import re
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal, TypeGuard

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from okasa.faces import FACES, _unknown_face
from okasa.roles import ROLES, Role, default_role_map

__all__ = [
    "FAMILIES",
    "MARKS",
    "PRESETS",
    "ROLES",
    "Colors",
    "Fonts",
    "Marks",
    "Prefers",
    "Radius",
    "RampColors",
    "Role",
    "RoleStyle",
    "Space",
    "StatusColors",
    "Strokes",
    "Theme",
    "TypeMap",
    "available_themes",
    "default_role_map",
    "load_theme",
    "theme_schema",
]

_HEX = r"^#[0-9A-Fa-f]{6}$"
_IS_HEX = re.compile(_HEX)

Family = Literal["paper", "schema", "math", "terminal", "patent", "blueprint"]
Preset = Literal["sans", "mono", "math"]

#: Drawing grammars a renderer can follow.
FAMILIES: tuple[str, ...] = ("paper", "schema", "math", "terminal", "patent", "blueprint")
#: Font presets a class of text can use.
PRESETS: tuple[str, ...] = ("sans", "mono", "math")
#: Keys of the reader's marks.
MARKS: tuple[str, ...] = ("m1", "m2", "m3", "m4")

#: Built-in themes in the order they are listed. Other files follow by name.
_ORDER = (
    "paper",
    "print",
    "dark",
    "schema",
    "math",
    "terminal-bricks",
    "terminal-tui",
    "terminal-scope",
    "blueprint",
    "patent",
)


def _is_hex(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(_IS_HEX.match(value))


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _not_required(*names: str) -> Any:
    """Return a schema hook that lists keys as optional. The loader derives them."""

    def hook(schema: dict[str, Any]) -> None:
        required = [k for k in schema.get("required", []) if k not in names]
        if required:
            schema["required"] = required
        else:
            schema.pop("required", None)

    return hook


class _Tokens(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Colors(_Tokens):
    """Neutral colours of a theme.

    ``chip_ink`` and ``track`` are new in v0.3. Without them, ``chip_ink`` is
    ``card`` on a light theme and ``canvas`` on a dark one, and ``track`` is
    ``ink``: a theme without an accent tracks with ink, as ``print`` does.
    """

    model_config = ConfigDict(json_schema_extra=_not_required("chip_ink", "track"))

    canvas: str = Field(pattern=_HEX)
    card: str = Field(pattern=_HEX)
    ink: str = Field(pattern=_HEX)
    muted: str = Field(pattern=_HEX)
    hair: str = Field(pattern=_HEX)
    faint: str = Field(pattern=_HEX)
    grid: str = Field(pattern=_HEX)
    edge: str = Field(pattern=_HEX)
    select: str = Field(pattern=_HEX)
    code_bg: str = Field(pattern=_HEX)
    code_ink: str = Field(pattern=_HEX)
    chip_ink: str = Field(pattern=_HEX, description="text on a filled role chip")
    track: str = Field(pattern=_HEX, description="tracked paths. The one accent")

    @model_validator(mode="before")
    @classmethod
    def _v02_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        ink, card, canvas = out.get("ink"), out.get("card"), out.get("canvas")
        if "track" not in out and _is_hex(ink):
            out["track"] = ink
        if "chip_ink" not in out and _is_hex(ink) and _is_hex(card) and _is_hex(canvas):
            out["chip_ink"] = card if _luminance(ink) < _luminance(card) else canvas
        return out


class StatusColors(_Tokens):
    """Fills of the status shapes. Shape and word carry the meaning, colour supports it."""

    ok: str = Field(pattern=_HEX)
    warn: str = Field(pattern=_HEX)
    fail: str = Field(pattern=_HEX)
    unknown: str = Field(pattern=_HEX)


class Marks(_Tokens):
    """Colours of the reader's marks ``m1`` to ``m4``. View only.

    A theme without mark hue sets all four to ``ink``. That is also the default.
    """

    m1: str = Field(pattern=_HEX)
    m2: str = Field(pattern=_HEX)
    m3: str = Field(pattern=_HEX)
    m4: str = Field(pattern=_HEX)


class ProvFills(_Tokens):
    """Fills of the PROV graph. Only the ``prov`` layout uses them.

    A theme without PROV hue sets all three to ``card``. That is also the default.
    """

    entity: str = Field(pattern=_HEX, description="fill of an entity, an oval")
    activity: str = Field(pattern=_HEX, description="fill of an activity, a rectangle")
    agent: str = Field(pattern=_HEX, description="fill of an agent, a house")


class MinardPaper(_Tokens):
    """Colours of the ``minard`` layout. Only ``minard`` reads them.

    A theme without the group gets ``paper`` = ``canvas``, ``band`` = ``faint`` and
    ``side`` = ``hair``. That is also the default.
    """

    paper: str = Field(pattern=_HEX, description="fill of the whole figure")
    band: str = Field(pattern=_HEX, description="fill of the spine band")
    side: str = Field(pattern=_HEX, description="fill of a side band")


class RupestrePaint(_Tokens):
    """Colours of the ``rupestre`` layout (experimental). Only ``rupestre`` reads them.

    A theme without the group gets ``stone`` = ``canvas``, ``pigment`` = ``ink``,
    ``faded`` = ``grid``, ``ink`` = ``ink`` and ``muted`` = ``muted``. That is also
    the default, and gives a one-colour figure in the ink of the theme.
    """

    stone: str = Field(pattern=_HEX, description="fill of the panel")
    pigment: str = Field(pattern=_HEX, description="glyphs, lines, footprints, dots, dashed ring")
    faded: str = Field(pattern=_HEX, description="the faded glyph of a gap")
    ink: str = Field(pattern=_HEX, description="all text")
    muted: str = Field(pattern=_HEX, description="sub-labels, names, sentences")


class RampColors(_Tokens):
    """Ends of the shade scale of the ``worked-example`` layout. Only that layout reads them.

    Lightness (CIELAB L*) is linear in the value from ``low`` to ``high``. A theme
    without the group gets ``card`` and ``edge``. That is also the default.
    """

    low: str = Field(pattern=_HEX, description="shade of the lowest value")
    high: str = Field(pattern=_HEX, description="shade of the highest value")


def _fonts_schema(schema: dict[str, Any]) -> None:
    schema["properties"]["serif"] = {
        "type": "string",
        "title": "Serif",
        "description": "Old name of `math` (v0.2). Give one of the two",
        "deprecated": True,
    }
    schema["required"] = [k for k in schema["required"] if k != "math"]
    schema["oneOf"] = [{"required": ["math"]}, {"required": ["serif"]}]


class Fonts(_Tokens):
    """Font stacks of the three presets, and the smallest allowed text size.

    ``math`` was called ``serif`` in v0.2. A file may use either name. The old
    name stays readable as :attr:`serif`.
    """

    model_config = ConfigDict(json_schema_extra=_fonts_schema)

    sans: str
    mono: str
    math: str
    min_size: float = 11.0

    @model_validator(mode="before")
    @classmethod
    def _serif_is_math(cls, data: Any) -> Any:
        if not isinstance(data, dict) or "serif" not in data:
            return data
        if "math" in data:
            raise ValueError("give `fonts.math` or its old name `fonts.serif`, not both")
        out = dict(data)
        out["math"] = out.pop("serif")
        return out

    @property
    def serif(self) -> str:
        """The ``math`` stack under its v0.2 name. Read only."""
        return self.math


class TypeMap(_Tokens):
    """Which preset each class of text uses: ``sans``, ``mono`` or ``math``."""

    title: Preset = "sans"
    label: Preset = "sans"
    name: Preset = "mono"
    number: Preset = "mono"


class Strokes(_Tokens):
    """Stroke weights in pixels. Weight separates plain, dimmed, tracked and selected."""

    hair: float = Field(0.75, ge=0)
    outline: float = Field(1.0, ge=0)
    edge: float = Field(1.25, ge=0)
    op: float = Field(1.5, ge=0)
    lane: float = Field(3.0, ge=0)
    track: float = Field(2.5, ge=0)
    track_bar: float = Field(3.0, ge=0)
    select: float = Field(2.5, ge=0)
    mark: float = Field(2.0, ge=0)


class Radius(_Tokens):
    """Corner radii in pixels. 0 is a square, typeset or terminal look."""

    card: float = Field(2, ge=0)
    chip: float = Field(3, ge=0)
    panel: float = Field(4, ge=0)
    group: float = Field(6, ge=0)


class Space(_Tokens):
    """Spacing in pixels: grid unit, inner padding and the height of one row."""

    unit: float = Field(4, gt=0)
    pad: float = Field(8, ge=0)
    row: float = Field(20, gt=0)


class Prefers(_Tokens):
    """The theme's defaults for the other presentation choices.

    Attributes
    ----------
    layout
        Preferred layout, or ``None`` for the v0.2 default of the document kind.
    face
        Face the theme draws nodes with: ``card``, ``table``, ``notation`` or ``tui``.
    icons
        Preferred icon pack.
    options
        Options of the preferred layout. They apply only on that layout, and
        only for options the user did not set.
    """

    layout: str | None = None
    face: str = Field("card", json_schema_extra={"enum": list(FACES)})
    icons: str = Field("geometric", min_length=1)
    options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("face")
    @classmethod
    def _known_face(cls, value: str) -> str:
        if value not in FACES:
            raise ValueError(_unknown_face(value))
        return value


class RoleStyle(_Tokens):
    """Style of one semantic role.

    Attributes
    ----------
    color
        Main hue. Safe for text on the canvas and on cards. ``ink`` when the
        theme has no role hue.
    shades
        Members of the family for several dimensions of one role, ordered from
        strongest to weakest against the canvas. The first equals ``color``.
        Empty in a theme without role hue.
    dash
        SVG dash pattern, drawn on role lines of two periods or more. Empty means solid.
    initial
        One letter that marks the role without colour.
    """

    color: str = Field(pattern=_HEX)
    shades: tuple[str, ...] = ()
    dash: str = ""
    initial: str = ""

    @field_validator("shades")
    @classmethod
    def _hex_shades(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for shade in value:
            if not _is_hex(shade):
                raise ValueError(f"shade {shade!r} is not a #RRGGBB colour")
        return value

    def shade(self, index: int) -> str:
        """Return the shade for the n-th dimension of this role."""
        if not self.shades:
            return self.color
        return self.shades[index % len(self.shades)]


class Theme(_Tokens):
    """A complete set of visual tokens and the defaults of the other choices."""

    model_config = ConfigDict(
        json_schema_extra=_not_required("marks", "prov", "minard", "rupestre", "ramp")
    )

    name: str
    family: Family = "paper"
    description: str = ""
    role_hue: bool = True
    aliases: tuple[str, ...] = ()
    prefers: Prefers = Field(default_factory=Prefers)
    colors: Colors
    status: StatusColors
    marks: Marks
    prov: ProvFills
    minard: MinardPaper
    rupestre: RupestrePaint
    ramp: RampColors
    fonts: Fonts
    type: TypeMap = Field(default_factory=TypeMap)
    strokes: Strokes = Field(default_factory=Strokes)
    radius: Radius = Field(default_factory=Radius)
    space: Space = Field(default_factory=Space)
    roles: dict[Role, RoleStyle]

    @model_validator(mode="before")
    @classmethod
    def _v02_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        colors = data.get("colors")
        get = (lambda k: getattr(colors, k)) if isinstance(colors, Colors) else (colors or {}).get
        if "marks" not in out and _is_hex(get("ink")):
            out["marks"] = dict.fromkeys(MARKS, get("ink"))
        if "prov" not in out and _is_hex(get("card")):
            out["prov"] = dict.fromkeys(("entity", "activity", "agent"), get("card"))
        if "minard" not in out and all(_is_hex(get(k)) for k in ("canvas", "faint", "hair")):
            out["minard"] = {"paper": get("canvas"), "band": get("faint"), "side": get("hair")}
        if "rupestre" not in out and all(
            _is_hex(get(k)) for k in ("canvas", "ink", "grid", "muted")
        ):
            out["rupestre"] = {
                "stone": get("canvas"),
                "pigment": get("ink"),
                "faded": get("grid"),
                "ink": get("ink"),
                "muted": get("muted"),
            }
        if "ramp" not in out and all(_is_hex(get(k)) for k in ("card", "edge")):
            out["ramp"] = {"low": get("card"), "high": get("edge")}
        return out

    @field_validator("roles")
    @classmethod
    def _all_roles(cls, value: dict[str, RoleStyle]) -> dict[str, RoleStyle]:
        missing = [role for role in ROLES if role not in value]
        if missing:
            raise ValueError(f"theme has no style for roles: {', '.join(missing)}")
        return value

    @model_validator(mode="after")
    def _no_hue_means_ink(self) -> Theme:
        if self.role_hue:
            return self
        ink = self.colors.ink.upper()
        differ = [r for r in ROLES if self.roles[r].color.upper() != ink]  # type: ignore[index]
        if differ:
            raise ValueError(
                f"role_hue is false, so every role colour must equal ink {self.colors.ink}. "
                f"Roles that differ: {', '.join(differ)}"
            )
        return self

    def role(self, role: str) -> RoleStyle:
        """Return the style of a role. Unknown roles fall back to ``other``."""
        return self.roles.get(role, self.roles["other"])  # type: ignore[call-overload,no-any-return]


def theme_schema() -> dict[str, Any]:
    """Return the JSON Schema of a theme file."""
    schema = Theme.model_json_schema()
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": "okasa theme file. New keys of v0.3 are optional.",
        **schema,
        "title": "Okasa theme",
    }


@cache
def _theme_files() -> dict[str, str]:
    files: dict[str, str] = {}
    for entry in resources.files(__package__).iterdir():
        name = entry.name
        if name.endswith(".yaml"):
            files[name[: -len(".yaml")]] = name
    order = {name: i for i, name in enumerate(_ORDER)}
    return dict(sorted(files.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0])))


def available_themes() -> list[str]:
    """Return the names of the built-in themes. Aliases such as ``light`` are not listed."""
    return list(_theme_files())


@cache
def _load_file(name: str) -> Theme:
    text = resources.files(__package__).joinpath(_theme_files()[name]).read_text(encoding="utf-8")
    return Theme.model_validate(yaml.safe_load(text))


@cache
def _aliases() -> dict[str, str]:
    out: dict[str, str] = {}
    for name in _theme_files():
        for alias in _load_file(name).aliases:
            out.setdefault(alias, name)
    return out


@cache
def _load_builtin(name: str) -> Theme:
    files = _theme_files()
    if name in files:
        return _load_file(name)
    aliases = _aliases()
    if name in aliases:
        return _load_file(aliases[name])
    known = ", ".join(files)
    also = f". Aliases: {', '.join(sorted(aliases))}" if aliases else ""
    raise ValueError(f"unknown theme {name!r}. Built-in themes: {known}{also}")


def load_theme(theme: str | Path | Theme = "paper") -> Theme:
    """Load a theme.

    Parameters
    ----------
    theme
        A built-in name or alias (see :func:`available_themes`), a path to a
        theme YAML file, or a :class:`Theme`. ``light`` is an alias of ``paper``.
    """
    if isinstance(theme, Theme):
        return theme
    if isinstance(theme, Path) or str(theme).endswith((".yaml", ".yml")):
        text = Path(theme).read_text(encoding="utf-8")
        return Theme.model_validate(yaml.safe_load(text))
    return _load_builtin(str(theme))
