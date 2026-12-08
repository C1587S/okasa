"""The rendering pipeline: spec, semantic model, scene, output.
This module is internal.
Import ``build_scene``, ``render_svg`` and ``PresentationWarning`` from ``okasa``.

Each step is a plain function, so every stage can be used and tested alone.
:func:`choose` holds the choice rules: which layout, icon pack,
detail and layout options a figure gets from the user and from the theme.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from okasa.backends.svg import to_svg
from okasa.glyphs import expand_glyphs
from okasa.layouts import (
    DETAILS,
    NEEDS,
    Layout,
    get_layout,
    installed_layout,
    layouts_for,
    missing_needs,
)
from okasa.provenance.slurm import runs_from_plan
from okasa.scene.badges import mark_runs
from okasa.scene.parts import STATED_ROLES
from okasa.scene.primitives import Scene, Text
from okasa.scene.text import measured_as
from okasa.semantics.model import BoundData, Check, SemanticModel, VariantSetModel
from okasa.semantics.resolve import resolve, resolve_variants
from okasa.spec.execution import RunSet
from okasa.spec.models import FlowSpec, VariantSetSpec
from okasa.themes import Theme, load_theme

__all__ = [
    "DEFAULT_ICONS",
    "DEFAULT_LAYOUT",
    "Choice",
    "PresentationWarning",
    "build_scene",
    "choose",
    "measure_families",
    "render_svg",
    "resolve_document",
]

#: Layout used when neither the user nor the theme names one, by kind of document.
DEFAULT_LAYOUT: dict[str, str] = {
    "flow": "lanes",
    "variants": "plates",
    "worked-example": "worked-example",
}
#: Icon pack used when neither the user nor the theme names one.
DEFAULT_ICONS = "geometric"

Mode = Literal["concept", "inspect"]


class PresentationWarning(UserWarning):
    """A presentation choice of the theme could not be followed. A default is used."""


@dataclass(frozen=True)
class Choice:
    """The presentation choices of one figure, after the rules.

    Attributes
    ----------
    layout
        Name of the layout to build.
    theme
        The theme. It also sets the face of a layout that places faces.
    icons
        Icon pack id.
    detail
        ``full`` or ``minimal``.
    options
        Layout options: the user's, then the theme's ``prefers.options`` when
        the layout is the theme's preferred layout.
    preferred
        Whether the layout is the theme's preferred layout.
    icons_chosen
        Whether the caller or the theme named the icon pack. ``False`` when
        ``icons`` is only the fallback pack. A static figure draws icons only
        for a chosen pack, so figures made without one keep their look.
    """

    layout: str
    theme: Theme
    icons: str
    detail: str = "full"
    options: dict[str, Any] = field(default_factory=dict)
    preferred: bool = False
    icons_chosen: bool = False


def choose(
    kind: str,
    layout: str | None = None,
    *,
    theme: str | Path | Theme = "paper",
    icons: str | None = None,
    detail: str = "full",
    options: Mapping[str, Any] | None = None,
) -> Choice:
    """Apply the choice rules.

    Parameters
    ----------
    kind
        ``flow`` or ``variants``.
    layout, theme, icons, detail
        The user's choices. ``None`` for ``layout`` or ``icons`` means not chosen.
    options
        Layout options the user set.

    Notes
    -----
    - The layout is the user's choice, else the theme's ``prefers.layout``,
      else the v0.2 default of the kind: ``lanes`` for a flow, ``plates`` for a
      variant set. A preferred layout that is not installed falls back to the
      default with one :class:`PresentationWarning` that names both. A preferred
      layout that does not draw this kind of document falls back to the default.
    - ``prefers.options`` apply only on the preferred layout, and only for
      options the user did not set. An option the layout does not have is an
      error that names the theme and the option.
    - The icon pack is the user's choice, else ``prefers.icons``, else ``geometric``.
    """
    user = dict(options or {})
    if layout is not None:
        get_layout(layout)  # an unknown name fails before the theme is read
    tokens = load_theme(theme)
    preferred = tokens.prefers.layout
    name = layout or _preferred_layout(kind, tokens) or DEFAULT_LAYOUT[kind]
    if detail not in DETAILS:
        raise ValueError(f"unknown detail {detail!r}. Use one of: {', '.join(DETAILS)}")
    merged = user
    if name == preferred and tokens.prefers.options:
        cls = get_layout(name)
        accepted = cls.option_defaults()
        for key in tokens.prefers.options:
            if key not in accepted:
                raise ValueError(
                    f"theme {tokens.name!r} prefers option {key!r}, and layout {name!r} "
                    f"has no option {key!r}. Options: {', '.join(sorted(accepted))}"
                )
        theirs = {k: v for k, v in tokens.prefers.options.items() if k not in user}
        merged = {**theirs, **user}
    return Choice(
        layout=name,
        theme=tokens,
        icons=icons or tokens.prefers.icons or DEFAULT_ICONS,
        detail=detail,
        options=merged,
        preferred=name == preferred,
        icons_chosen=bool(icons) or "icons" in tokens.prefers.model_fields_set,
    )


def _preferred_layout(kind: str, theme: Theme) -> str | None:
    """The theme's preferred layout when it is installed and draws the kind, else ``None``."""
    name = theme.prefers.layout
    if name is None:
        return None
    cls: type[Layout] | None = installed_layout(name)
    if cls is None:
        warnings.warn(
            f"theme {theme.name!r} prefers layout {name!r}, which is not installed. "
            f"Using {DEFAULT_LAYOUT[kind]!r}",
            PresentationWarning,
            stacklevel=4,
        )
        return None
    return name if kind in cls.supports else None


def measure_families(theme: Theme) -> dict[str, str]:
    """Return the text families a theme draws with its mono stack, mapped to ``mono``.

    Text widths are estimated by family. A terminal theme draws ``sans`` and
    ``math`` with its mono stack, so their text is measured as mono.
    """
    fonts = theme.fonts
    return {key: "mono" for key in ("sans", "serif", "math") if getattr(fonts, key) == fonts.mono}


def resolve_document(
    spec: FlowSpec | VariantSetSpec,
    *,
    mode: Mode | None = None,
    bindings: Mapping[str, Any] | None = None,
    checks: Sequence[Check] = (),
    runs: RunSet | None = None,
    plan: Any = None,
    file_plan: Any = None,
) -> SemanticModel | VariantSetModel:
    """Resolve a flow or a variant set into its semantic model.

    ``runs`` attaches run records to a flow. ``plan`` attaches the plan of a
    run. A variant set takes neither.
    """
    if isinstance(spec, VariantSetSpec):
        if runs is not None:
            raise ValueError("run records attach to a flow, not to a variant set")
        if plan is not None:
            raise ValueError("a plan attaches to a flow, not to a variant set")
        return resolve_variants(spec, bindings, mode=mode)
    flat: Mapping[str, BoundData] | None = bindings
    return resolve(spec, flat, checks, mode=mode, runs=runs, plan=plan, file_plan=file_plan)


#: Layouts whose cards print the record themselves.
HPC_LAYOUTS = ("hpc-plan", "hpc-swimlanes", "timeline", "slurm-sequence", "slurm-states")


def _icon_pack(icons: str) -> str:
    """The pack id a layout gets as ``Layout.icons``.

    A folder is loaded with ``okasa.icons.load_pack`` and made active. A pack
    id stays as it is. A layout fills ``FaceContext.icons`` with
    ``okasa.icons.icon_resolver(model, self.icons)``.
    """
    from okasa.icons import activate

    return activate(icons)


def build_scene(
    spec: FlowSpec | VariantSetSpec,
    layout: str | None = None,
    *,
    detail: str = "full",
    mode: Mode | None = None,
    theme: str | Path | Theme = "paper",
    icons: str | None = None,
    width: float | None = None,
    bindings: Mapping[str, Any] | None = None,
    checks: Sequence[Check] = (),
    runs: RunSet | None = None,
    plan: Any = None,
    file_plan: Any = None,
    **options: Any,
) -> Scene:
    """Build the scene of a spec with one layout.

    Parameters
    ----------
    layout
        Name of a registered layout. By default the preferred layout of the
        theme, else ``lanes`` for flows and ``plates`` for variant sets.
    detail
        ``full`` or ``minimal``.
    mode
        ``concept`` or ``inspect``. By default inspect is used when data is bound.
    theme
        Theme name, theme file or theme object. Default: ``paper``.
    icons
        Icon pack id, or a pack folder, which is loaded and made active. By
        default the preferred pack of the theme, else ``geometric``.
    width
        Target width in pixels. ``None`` keeps the natural width of the layout.
    runs
        Run records of the flow, for layouts that draw them (timelines).
    plan
        The plan of a run (:class:`okasa.provenance.PlanDocument`), for layouts
        that draw steps, groups, levels and sizes in bytes.
    options
        Options of the layout. See ``okasa layouts``. On the theme's preferred
        layout the theme's ``prefers.options`` fill the options not set here.
    """
    kind = spec.kind
    user = {**options, **({"width": width} if width is not None else {})}
    choice = choose(kind, layout, theme=theme, icons=icons, detail=detail, options=user)
    name = choice.layout
    cls = get_layout(name)
    if kind not in cls.supports:
        fitting = ", ".join(layouts_for(kind))
        what = "a flow" if kind == "flow" else "a variant set"
        raise ValueError(f"layout {name!r} does not draw {what}. Layouts that do: {fitting}")
    if mode not in (None, "concept", "inspect"):
        raise ValueError(f"unknown mode {mode!r}. Use 'concept' or 'inspect'")
    if runs is None and plan is not None and name in HPC_LAYOUTS:
        runs = runs_from_plan(
            plan, spans=name == "timeline"
        )  # recorded times of the plan, not made up
    model = resolve_document(
        spec, mode=mode, bindings=bindings, checks=checks, runs=runs, plan=plan, file_plan=file_plan
    )
    missing = missing_needs(cls, model)
    if missing:
        own = getattr(cls, "needs_message", None)
        if own and missing == ["runs"]:  # a layout may say what it needs in its own words
            raise ValueError(own)
        words = {"exec": "execution or storage facts", "runs": "run records"}
        advice = ". ".join(NEEDS[need] for need in missing)
        raise ValueError(
            f"layout {name!r} needs {' and '.join(words[m] for m in missing)}, "
            f"and flow {spec.id!r} has none. {advice}"
        )
    chosen_width = choice.options.get("width")
    if chosen_width is not None and not chosen_width > 0:
        raise ValueError(f"width must be a positive number of pixels, not {chosen_width!r}")
    instance = cls(**{"width": None, **choice.options})
    instance.icons = _icon_pack(choice.icons)
    instance.icons_chosen = choice.icons_chosen
    stated = frozenset(n for n, d in (spec.dimensions or {}).items() if getattr(d, "role", None))
    token = STATED_ROLES.set(stated)
    try:
        with measured_as(measure_families(choice.theme)):
            scene = instance.build(model, detail=choice.detail, theme=choice.theme)  # type: ignore[arg-type]
            scene = expand_glyphs(scene)  # backends receive primitives only
            if plan is not None and name not in HPC_LAYOUTS and kind == "flow":
                scene = mark_runs(scene, plan, choice.theme, detail=choice.detail)
            stamp_synthetic(scene, spec, choice.theme)
    finally:
        STATED_ROLES.reset(token)
    scene.meta.setdefault("layout", name)
    scene.meta.setdefault("detail", detail)
    scene.meta.setdefault("mode", model.mode)
    scene.meta.setdefault("spec", spec.id)
    if not scene.title:
        scene.title = spec.title
    return scene


#: Left edge and size of the line a figure of synthetic data closes with.
_STAMP_X = 32.0
_STAMP_SIZE = 11.0


def stamp_synthetic(scene: Scene, spec: FlowSpec | VariantSetSpec, theme: Theme) -> None:
    """Close a figure with the subtitle when it says synthetic and the figure does not.

    A figure is often shown without its page. When the spec's subtitle says the data are
    synthetic, the figure says it too: a layout that prints no subtitle at its detail gets
    the subtitle as its last line, in the words of the spec.
    """
    words = (spec.subtitle or "").strip()
    if "synthetic" not in words.lower():
        return
    texts = [(item, dx, dy) for item, dx, dy in scene.walk() if isinstance(item, Text)]
    if any("synthetic" in t.plain.lower() for t, _, _ in texts):
        return
    low = max(texts, key=lambda item: item[0].y + item[2], default=None)  # the last footer line
    last = low[0].y + low[2] if low else scene.height - 16.0
    below = max(scene.height - last, 12.0)  # the bottom margin of the layout, kept
    y = last + 15.0  # one footer line lower, at its left edge and in its ink
    x = low[0].x + low[1] if low and low[0].anchor == "start" else _STAMP_X
    fill = low[0].fill if low else theme.colors.muted
    scene.text(x, y, words, size=_STAMP_SIZE, fill=fill)
    scene.height = y + 3.0 + below


def render_svg(spec: FlowSpec | VariantSetSpec, layout: str | None = None, **kwargs: Any) -> str:
    """Render a spec to an SVG string. Arguments are those of :func:`build_scene`."""
    id_prefix = kwargs.pop("id_prefix", None)
    return to_svg(build_scene(spec, layout, **kwargs), id_prefix=id_prefix)
