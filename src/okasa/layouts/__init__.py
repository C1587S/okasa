"""Layouts: interchangeable renderers of one spec.
Submodules are internal. Import from this package.

A layout is one class with a ``build`` method that turns a resolved model into
a scene. Register it with :func:`register`::

    from okasa.layouts import Layout, register
    from okasa.scene import Scene

    @register("my-layout")
    class MyLayout(Layout):
        \"\"\"One line on what this layout is for.\"\"\"

        supports = {"flow"}
        options = {"spacing": 120}

        def build(self, model, *, detail, theme):
            scene = Scene(theme=theme, title=model.title)
            ...
            return scene.fit()

A layout that places faces declares ``faces``, for example
``faces = {"table", "tui"}``, and gets the option ``face``. A layout that draws
tracks declares ``tracks = True`` and gets the option ``track``.

Third-party packages register layouts through the entry point group
``okasa.layouts``. No layout may import another layout. Shared drawing lives in
``okasa.scene``, ``okasa.faces`` and ``okasa.glyphs``.
"""

from __future__ import annotations

import warnings
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import wraps
from importlib import import_module
from importlib.metadata import entry_points
from typing import Any, ClassVar, Literal, TypeVar

from okasa.faces import FACES, _unknown_face
from okasa.scene.primitives import Scene
from okasa.themes import FAMILIES, Theme, available_themes, load_theme

__all__ = [
    "DETAILS",
    "LEVELS",
    "NEEDS",
    "TRACK_KINDS",
    "Detail",
    "Layout",
    "Support",
    "available_layouts",
    "get_layout",
    "installed_layout",
    "layouts_for",
    "missing_needs",
    "register",
    "support",
    "support_matrix",
]

Detail = Literal["full", "minimal"]
DETAILS: tuple[str, ...] = ("full", "minimal")

#: Built-in layouts, in the order they are listed. Each module registers itself.
#: ``tables``, ``notation`` and ``bricks`` are listed before they exist. A listed
#: module that is not installed is skipped.
_BUILTIN: dict[str, str] = {
    "lanes": "okasa.layouts.lanes",
    "graph": "okasa.layouts.graph",
    "tables": "okasa.layouts.tables",
    "notation": "okasa.layouts.notation",
    "bricks": "okasa.layouts.bricks",
    "editorial": "okasa.layouts.editorial",
    "blocks": "okasa.layouts.blocks",
    "compute": "okasa.layouts.compute",
    "plates": "okasa.layouts.plates",
    "tensor-network": "okasa.layouts.tensor_network",
    "cube": "okasa.layouts.cube",
    "method-panels": "okasa.layouts.method_panels",
    "method-anatomy": "okasa.layouts.method_anatomy",
    "method-steps": "okasa.layouts.method_steps",
    "hpc-plan": "okasa.layouts.hpc_plan",
    "hpc-swimlanes": "okasa.layouts.hpc_swimlanes",
    "timeline": "okasa.layouts.timeline",
    "mission": "okasa.layouts.mission",
    "n2": "okasa.layouts.n2",
    "reductions": "okasa.layouts.reductions",
    "sankey": "okasa.layouts.sankey",
    "prov": "okasa.layouts.prov",
    "metro": "okasa.layouts.metro",
    "datasheet": "okasa.layouts.datasheet",
    "minard": "okasa.layouts.minard",
    "strings": "okasa.layouts.strings",
    "worked-example": "okasa.layouts.worked_example",
    "slurm-sequence": "okasa.layouts.slurm_sequence",
    "slurm-states": "okasa.layouts.slurm_states",
    "rupestre": "okasa.layouts.rupestre",
}

_KINDS = {"flow", "variants", "worked-example"}

#: What a layout may need from a flow beyond nodes and edges, with the advice to print.
NEEDS: dict[str, str] = {
    "exec": "Add `exec:` to its operations or `storage:` to its data nodes",
    "runs": "Attach run records with `flow.bind_runs(...)` or `okasa render --runs FILE`",
}

#: Kinds of a track id ``<kind>:<name>``.
TRACK_KINDS: tuple[str, ...] = ("dim", "var", "labels", "config")
#: Tracks a static figure shows at most.
MAX_TRACKS = 2

#: Faces a layout can place. ``card`` is drawn by ``graph`` itself, so it is not one.
_PLACEABLE = tuple(face for face in FACES if face != "card")

_REGISTRY: dict[str, type[Layout]] = {}
_MISSING: set[str] = set()  # built-in modules that are not installed
_entry_points_loaded = False


def _track_ids(value: Any) -> tuple[str, ...]:
    """Check the ``track`` option and return it as a tuple of unique ids."""
    if value is None:
        return ()
    items = [value] if isinstance(value, str) else list(value)
    out: list[str] = []
    for item in items:
        kind, sep, name = str(item).partition(":")
        if not isinstance(item, str) or not sep or not name or kind not in TRACK_KINDS:
            raise ValueError(
                f"track {item!r} is not '<kind>:<name>'. Kinds: {', '.join(TRACK_KINDS)}"
            )
        if item not in out:
            out.append(item)
    if len(out) > MAX_TRACKS:
        raise ValueError(
            f"a static figure shows at most {MAX_TRACKS} tracks, not {len(out)}: {', '.join(out)}"
        )
    return tuple(out)


class Layout(ABC):
    """Base class of every layout.

    Class attributes
    ----------------
    supports
        What the layout draws: ``{"flow"}``, ``{"variants"}`` or both.
    options
        Option names with their defaults. Unknown options are rejected.
    needs
        What the layout cannot draw without: ``"exec"`` (execution or storage
        facts on some node) or ``"runs"`` (run records). Empty for most layouts.
        A model that lacks them is refused with a message that says what to add.
    faces
        Faces the layout can place: ``table``, ``notation``, ``tui``. Empty means
        the layout draws its own nodes. A layout with faces accepts the option
        ``face``: a face name, or ``None`` for the face of the theme.
    families
        Theme families the layout draws in their own grammar, for example
        ``frozenset({"patent"})``. Each value is in :data:`okasa.themes.FAMILIES`.
        A theme of such a family is ``native`` on the layout.
    tracks
        Whether the layout draws tracks. Such a layout accepts the option
        ``track``: one track id or a list of at most two, for example
        ``["dim:GID_1"]``.
    draws_nodes
        Whether the figure shows every node and dimension of the flow. ``False``
        for a figure derived from the flow, such as the lattice of dimension
        sets of ``reductions``. Its own tests say what it must show.

    Every layout also accepts ``width``: the target width in pixels, or ``None``
    for the natural width. A layout must keep text at the minimum size of the
    theme and reflow (for example top to bottom) to respect the width.

    Attributes
    ----------
    icons
        Icon pack chosen for the figure. The renderer sets it before
        ``build``. Resolving an icon is ``okasa.icons``.
    icons_chosen
        Whether the caller or the theme named that pack. ``False`` when it is
        only the fallback. A layout draws icons only when this is true.
    """

    name: ClassVar[str] = ""
    supports: ClassVar[set[str] | frozenset[str]] = frozenset({"flow"})
    options: ClassVar[dict[str, Any]] = {}
    needs: ClassVar[set[str] | frozenset[str]] = frozenset()
    faces: ClassVar[set[str] | frozenset[str]] = frozenset()
    families: ClassVar[set[str] | frozenset[str]] = frozenset()
    tracks: ClassVar[bool] = False
    draws_nodes: ClassVar[bool] = True

    def __init__(self, **options: Any) -> None:
        defaults = type(self).option_defaults()
        unknown = sorted(set(options) - set(defaults))
        if unknown:
            known = ", ".join(sorted(defaults))
            raise ValueError(
                f"layout {self.name!r} has no option {', '.join(map(repr, unknown))}. "
                f"Options: {known}"
            )
        self.opt: dict[str, Any] = {**defaults, **options}
        self.icons: str = "geometric"
        self.icons_chosen: bool = False
        face = self.opt.get("face")
        if self.faces and face is not None:
            if face not in FACES:
                raise ValueError(_unknown_face(str(face)))
            if face not in self.faces:
                placed = ", ".join(f for f in FACES if f in self.faces)
                raise ValueError(
                    f"layout {self.name!r} cannot place face {face!r}. Faces: {placed}"
                )
        if self.tracks:
            self.opt["track"] = _track_ids(self.opt.get("track"))

    def icon_resolver(self, model: Any) -> Any:
        """Return the resolver a face gets as ``FaceContext.icons``, or ``None``.

        ``None`` when no pack was chosen: the figure then draws no icon. Else a
        function from a node to its icon in the chosen pack, or to ``None``
        when the node has none (``okasa.icons.icon_resolver``).
        """
        if not self.icons_chosen:
            return None
        from okasa.icons import icon_resolver

        return icon_resolver(model, self.icons)

    @classmethod
    def option_defaults(cls) -> dict[str, Any]:
        """Return every option the layout accepts, with its default.

        ``width`` always, ``face`` with ``faces``, ``track`` with ``tracks``,
        then the options of the layout.
        """
        defaults: dict[str, Any] = {"width": None}
        if cls.faces:
            defaults["face"] = None
        if cls.tracks:
            defaults["track"] = ()
        return {**defaults, **cls.options}

    @property
    def width(self) -> float | None:
        """Target width in pixels, or None for the natural width."""
        value = self.opt.get("width")
        return float(value) if value else None

    @property
    def track_ids(self) -> tuple[str, ...]:
        """Ids of the tracks to draw, in the order given. Empty without ``tracks``."""
        return tuple(self.opt.get("track") or ()) if self.tracks else ()

    def face_name(self, theme: Theme) -> str | None:
        """Return the face this layout places with a theme.

        The ``face`` option, else the face of the theme when the layout places
        it, else the first face of the layout in the order of
        :data:`okasa.faces.FACES`. ``None`` for a layout that draws its own nodes.
        """
        if not self.faces:
            return None
        chosen = self.opt.get("face")
        if chosen is not None:
            return str(chosen)
        if theme.prefers.face in self.faces:
            return theme.prefers.face
        return next(f for f in FACES if f in self.faces)

    @classmethod
    def describe(cls) -> str:
        """First line of the docstring: what the layout is for."""
        return (cls.__doc__ or "").strip().splitlines()[0] if cls.__doc__ else ""

    @abstractmethod
    def build(self, model: Any, *, detail: Detail, theme: Theme) -> Scene:
        """Build the scene.

        Parameters
        ----------
        model
            A :class:`~okasa.semantics.SemanticModel` for flow layouts, or a
            :class:`~okasa.semantics.VariantSetModel` for comparison layouts.
            ``model.mode`` says whether data is bound (``inspect``) or not.
        detail
            ``full`` or ``minimal``. Minimal keeps the content with fewer words.
        theme
            Visual tokens.

        Notes
        -----
        Draw every node inside ``scene.group(node=<id>, role="node")``. Flow
        layouts use the node id. Comparison layouts use ``"<variant id>/<node id>"``,
        the same key as in :func:`okasa.semantics.export.model_payload`.
        """


L = TypeVar("L", bound=type[Layout])


#: Layouts that draw one box, row or node for each step. For a plan read from a document a
#: guard (a step of kind ``check``) is no such mark: the layout gets the model without it and
#: the footer prints the guards in one line.
_GUARDS_AS_LINES = frozenset(
    {
        "lanes",
        "tables",
        "notation",
        "editorial",
        "blocks",
        "compute",
        "method-panels",
        "method-anatomy",
        "mission",
        "n2",
        "metro",
        "rupestre",
    }
)


def _document_view(build: Callable[..., Any], guardless: bool) -> Callable[..., Any]:
    """Give a layout the document rules once, for all.

    For a plan read from a document: an operation without notation draws no ``ƒ``, and a layout
    that draws one mark for each step gets the model without its guards."""

    @wraps(build)
    def wrapped(self: Any, model: Any, *args: Any, **kwargs: Any) -> Any:
        from okasa.provenance.doctext import is_document
        from okasa.scene.parts import without_guards
        from okasa.semantics.model import BARE_OPS

        if not (hasattr(model, "nodes") and hasattr(model, "groups")):
            return build(self, model, *args, **kwargs)
        if not is_document(getattr(model, "plan", None)):
            return build(self, model, *args, **kwargs)
        if guardless:
            model = without_guards(model)
        token = BARE_OPS.set(True)
        try:
            return build(self, model, *args, **kwargs)
        finally:
            BARE_OPS.reset(token)

    wrapped._document_view = True  # type: ignore[attr-defined]
    return wrapped


def register(name: str) -> Callable[[L], L]:
    """Class decorator that registers a layout under a name."""

    def decorator(cls: L) -> L:
        if not (isinstance(cls, type) and issubclass(cls, Layout)):
            raise TypeError(f"layout {name!r} must be a subclass of okasa.layouts.Layout")
        if not cls.describe():
            raise ValueError(
                f"layout {name!r} needs a docstring. Its first line is the description"
            )
        supports = frozenset(cls.supports)
        if not supports or not supports <= _KINDS:
            raise ValueError(f"layout {name!r}: supports must be a subset of {sorted(_KINDS)}")
        needs = frozenset(cls.needs)
        if not needs <= set(NEEDS):
            raise ValueError(f"layout {name!r}: needs must be a subset of {sorted(NEEDS)}")
        if needs and supports != {"flow"}:
            raise ValueError(f"layout {name!r}: only flow layouts may declare needs")
        faces = frozenset(cls.faces)
        if not faces <= set(_PLACEABLE):
            raise ValueError(f"layout {name!r}: faces must be a subset of {list(_PLACEABLE)}")
        families = frozenset(cls.families)
        if not families <= set(FAMILIES):
            raise ValueError(f"layout {name!r}: families must be a subset of {list(FAMILIES)}")
        if not isinstance(cls.tracks, bool):
            raise ValueError(f"layout {name!r}: tracks must be True or False")
        existing = _REGISTRY.get(name)
        same = existing is not None and (existing.__module__, existing.__qualname__) == (
            cls.__module__,
            cls.__qualname__,
        )
        if existing is not None and not same:
            raise ValueError(f"layout name {name!r} is already registered by {existing.__name__}")
        if "flow" in supports and not getattr(cls.build, "_document_view", False):
            cls.build = _document_view(cls.build, name in _GUARDS_AS_LINES)  # type: ignore[method-assign]
        cls.name = name
        cls.supports = supports
        cls.needs = needs
        cls.faces = faces
        cls.families = families
        _REGISTRY[name] = cls
        return cls

    return decorator


def _load_builtin(name: str) -> None:
    """Import the module of a built-in layout. A module that is not installed is skipped."""
    module = _BUILTIN[name]
    if module in _MISSING:
        return
    try:
        import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:  # the module exists and an import inside it failed
            raise
        _MISSING.add(module)


def _load_entry_points() -> None:
    global _entry_points_loaded
    if _entry_points_loaded:
        return
    _entry_points_loaded = True
    for entry in sorted(entry_points(group="okasa.layouts"), key=lambda e: e.name):
        try:
            entry.load()
        except Exception as error:  # a broken plugin must not break the registry
            warnings.warn(
                f"layout plugin {entry.name!r} could not be loaded: {error}",
                RuntimeWarning,
                stacklevel=2,
            )


def available_layouts() -> dict[str, type[Layout]]:
    """Return every registered layout. Built-in layouts come first."""
    for name in _BUILTIN:
        if name not in _REGISTRY:
            _load_builtin(name)
    _load_entry_points()
    builtin = [n for n in _BUILTIN if n in _REGISTRY]
    others = sorted(n for n in _REGISTRY if n not in _BUILTIN)
    return {name: _REGISTRY[name] for name in [*builtin, *others]}


def installed_layout(name: str) -> type[Layout] | None:
    """Return the layout class registered under a name, or ``None`` when there is none."""
    if name not in _REGISTRY and name in _BUILTIN:
        _load_builtin(name)
    if name not in _REGISTRY:
        _load_entry_points()
    return _REGISTRY.get(name)


def get_layout(name: str) -> type[Layout]:
    """Return the layout class registered under a name."""
    cls = installed_layout(name)
    if cls is None:
        known = ", ".join(available_layouts())
        raise ValueError(f"unknown layout {name!r}. Registered layouts: {known}")
    return cls


def missing_needs(layout: type[Layout], model: Any) -> list[str]:
    """Return what a layout needs and the model lacks, in a fixed order.

    ``model`` is a resolved flow or variant set. An empty list means the layout
    can draw it.
    """
    have = {
        "exec": bool(getattr(model, "has_exec", False)),
        "runs": getattr(model, "runs", None) is not None,
    }
    return [need for need in NEEDS if need in layout.needs and not have[need]]


def layouts_for(kind: str, model: Any = None) -> list[str]:
    """Return the names of the layouts that draw a kind (``flow`` or ``variants``).

    With a resolved ``model`` the list holds only the layouts whose needs it meets.
    Without one, layouts that need execution facts or run records are left out.
    """
    out = []
    for name, cls in available_layouts().items():
        if kind not in cls.supports:
            continue
        if missing_needs(cls, model) if model is not None else cls.needs:
            continue
        out.append(name)
    return out


# ------------------------------------------------------------------ support

Level = Literal["native", "face", "tokens"]
#: Support levels of a layout and theme pair, best first.
LEVELS: tuple[str, ...] = ("native", "face", "tokens")
#: Layouts a theme without a preferred layout uses: the v0.2 defaults.
_DEFAULTS = ("lanes", "plates")


@dataclass(frozen=True)
class Support:
    """How well a layout draws a theme.

    Attributes
    ----------
    layout, theme
        Names of the pair.
    level
        ``native``: the theme's preferred layout. A theme that prefers none
        (the paper family) is native on the v0.2 defaults ``lanes`` and ``plates``.
        ``face``: the layout places the theme's face. The ``card`` face is the
        v0.2 drawing, so every layout that draws its own nodes places it.
        ``tokens``: the theme gives colour and type only.
    note
        One line that says why.
    """

    layout: str
    theme: str
    level: Level
    note: str


def support(layout: str | type[Layout], theme: str | Theme) -> Support:
    """Return the support level of one layout and theme pair."""
    cls = get_layout(layout) if isinstance(layout, str) else layout
    tokens = load_theme(theme)
    face = tokens.prefers.face
    preferred = tokens.prefers.layout
    if preferred == cls.name:
        return Support(cls.name, tokens.name, "native", "preferred layout of the theme")
    if preferred is None and cls.name in _DEFAULTS:
        return Support(cls.name, tokens.name, "native", "default layout. The theme prefers none")
    if tokens.family in cls.families:
        return Support(cls.name, tokens.name, "native", f"draws the {tokens.family} family")
    if face in cls.faces:
        return Support(cls.name, tokens.name, "face", f"places the {face} face")
    if face == "card" and not cls.faces:
        return Support(cls.name, tokens.name, "face", "draws its own v0.2 nodes, the card face")
    if cls.faces:
        placed = ", ".join(f for f in FACES if f in cls.faces)
        note = f"places {placed}, not {face}. The theme gives colour and type only"
    else:
        note = "draws its own nodes. The theme gives colour and type only"
    return Support(cls.name, tokens.name, "tokens", note)


def support_matrix(
    layouts: Iterable[str] | None = None, themes: Iterable[str | Theme] | None = None
) -> list[Support]:
    """Return one :class:`Support` per layout and theme pair.

    By default every registered layout and every built-in theme, layouts in
    their listed order and themes in theirs.
    """
    names = list(layouts) if layouts is not None else list(available_layouts())
    chosen = list(themes) if themes is not None else list(available_themes())
    return [support(name, theme) for name in names for theme in chosen]
