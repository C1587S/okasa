"""Glyphs: small parametric drawings of scientific objects.
Submodules are internal. Import from this package.

A glyph is a function that draws into a group, inside a box with its origin at
(0, 0). Register one with :func:`register_glyph`. Layouts place glyphs by name
with ``canvas.glyph("tensor", x, y, w, h, dims=...)``.

Glyphs are schematic. They never encode a size by area or by depth.
"""

from __future__ import annotations

import copy
import warnings
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from importlib.metadata import entry_points
from typing import Any

from okasa.scene.primitives import Glyph, Group, Item, Scene, Viewport
from okasa.semantics.model import Dim
from okasa.themes import Theme

__all__ = [
    "GlyphContext",
    "available_glyphs",
    "dim_color",
    "draw_glyph",
    "expand_glyphs",
    "register_glyph",
    "register_svg_glyph",
]


@dataclass(frozen=True)
class GlyphContext:
    """What a glyph may read while drawing.

    Attributes
    ----------
    theme
        Tokens to use. Never hard-code colours.
    dims
        Dimensions of the object, in order. May be empty.
    params
        Other parameters passed by the layout.
    """

    theme: Theme
    dims: tuple[Dim, ...] = ()
    params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def unknown(self) -> bool:
        """True when a size is unknown. Glyphs then use a dashed outline."""
        return any(d.size is None for d in self.dims)


GlyphFn = Callable[[Group, float, float, GlyphContext], None]

_REGISTRY: dict[str, GlyphFn] = {}
_BUILTIN_MODULES = (
    "okasa.glyphs.basic",
    "okasa.glyphs.science",
    "okasa.glyphs.computing",
    "okasa.glyphs.geo",
)
_loaded = False


def register_glyph(name: str, *, replace: bool = False) -> Callable[[GlyphFn], GlyphFn]:
    """Register a glyph function under a name.

    The function receives ``(group, width, height, context)`` and draws inside
    the box from (0, 0) to (width, height). A taken name is an error unless
    ``replace`` is set.
    """

    def decorator(fn: GlyphFn) -> GlyphFn:
        if not (fn.__doc__ or "").strip():
            raise ValueError(f"glyph {name!r} needs a docstring. Its first line is the description")
        existing = _REGISTRY.get(name)
        same = existing is not None and (existing.__module__, existing.__qualname__) == (
            fn.__module__,
            fn.__qualname__,
        )
        if existing is not None and not same and not replace:
            raise ValueError(
                f"glyph name {name!r} is already registered. Pass replace=True to override it"
            )
        _REGISTRY[name] = fn
        return fn

    return decorator


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    for module in _BUILTIN_MODULES:
        try:
            import_module(module)
        except ModuleNotFoundError as error:
            if error.name != module:
                raise
    for entry in sorted(entry_points(group="okasa.glyphs"), key=lambda e: e.name):
        try:
            entry.load()
        except Exception as error:  # a broken plugin must not break the registry
            warnings.warn(
                f"glyph plugin {entry.name!r} could not be loaded: {error}",
                RuntimeWarning,
                stacklevel=2,
            )


def available_glyphs() -> dict[str, str]:
    """Return glyph names with their one-line descriptions."""
    _load()
    return {
        name: (fn.__doc__ or "").strip().splitlines()[0] for name, fn in sorted(_REGISTRY.items())
    }


def dim_color(theme: Theme, dim: Dim) -> str:
    """Return the fill colour of a dimension: its role family and its shade."""
    return theme.role(dim.role).shade(dim.shade)


def draw_glyph(kind: str, w: float, h: float, theme: Theme, **params: Any) -> Group:
    """Draw a glyph into a new group with its origin at (0, 0).

    Unknown names fall back to the plain ``box`` glyph.
    """
    _load()
    fn = _REGISTRY.get(kind) or _REGISTRY["box"]
    dims = tuple(params.pop("dims", None) or ())
    group = Group(role="glyph", data={"glyph": kind})
    fn(group, w, h, GlyphContext(theme=theme, dims=dims, params=params))
    return group


def _expand(items: list[Item], theme: Theme) -> list[Item]:
    out: list[Item] = []
    for item in items:
        if isinstance(item, Glyph):
            group = draw_glyph(item.kind, item.w, item.h, theme, **dict(item.params))
            group.dx, group.dy = item.x, item.y
            out.append(group)
        elif isinstance(item, (Group, Viewport)):
            clone = copy.copy(item)
            clone.children = _expand(item.children, theme)
            out.append(clone)
        else:
            out.append(item)
    return out


def expand_glyphs(scene: Scene) -> Scene:
    """Return a copy of the scene with every glyph reference drawn as primitives."""
    clone = copy.copy(scene)
    clone.children = _expand(scene.children, scene.theme)
    return clone


from okasa.glyphs.custom import register_svg_glyph  # noqa: E402
