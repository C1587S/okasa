"""Faces: how one node is drawn and where its ports are.
This package is internal.

A face measures one node, draws it into a group and names its ports. Layouts
that declare ``faces`` place them. A theme names its face in
``prefers.face``. The face is not a user choice of its own: ``-O face=...``
overrides it on a layout that places faces.

The face list is closed in v0.3, because each face needs viewer code:
``card``, ``table``, ``notation`` and ``tui``. ``card`` is the v0.2 card, drawn
by the ``graph`` layout itself. It is a face in name only and has no class here.

A face module registers its class with :func:`register`. Built-in faces live
in ``okasa.faces.<name>`` and load on first use::

    from okasa.faces import Face, FaceContext, FaceGeometry, register
    from okasa.scene import Port

    @register("table")
    class TableFace(Face):
        \"\"\"A header, then one row per dimension and variable.\"\"\"

        def measure(self, node, ctx):
            h = 22.0 * (1 + len(node.dims or ()))
            ports = [Port(0, 11, node.id, None, "in", "left")]
            return FaceGeometry(160, h, ports={p.id: p for p in ports})

        def draw(self, group, node, geometry, ctx):
            group.rect(0, 0, geometry.w, geometry.h, fill=ctx.theme.colors.card)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from typing import TYPE_CHECKING, Any, ClassVar, Literal, TypeVar

if TYPE_CHECKING:
    from okasa.scene.primitives import Box, Group, Port
    from okasa.semantics.model import NodeView
    from okasa.themes import Theme

__all__ = [
    "FACES",
    "Face",
    "FaceContext",
    "FaceGeometry",
    "IconResolver",
    "available_faces",
    "get_face",
    "register",
]

#: Every face name of v0.3, in the order. The list is closed.
FACES: tuple[str, ...] = ("card", "table", "notation", "tui")

#: Faces with a class, and the module that registers each. They load on first use.
_BUILTIN: dict[str, str] = {
    "table": "okasa.faces.table",
    "notation": "okasa.faces.notation",
    "tui": "okasa.faces.tui",
}

_REGISTRY: dict[str, type[Face]] = {}

#: Returns the icon of a node, or ``None``. Resolving an icon is ``okasa.icons``.
IconResolver = Callable[["NodeView"], Any]


def _unknown_face(name: str) -> str:
    """Return the message for a face name outside :data:`FACES`."""
    return f"unknown face {name!r}. Faces: {', '.join(FACES)}"


@dataclass(frozen=True)
class FaceGeometry:
    """The measured size of one node, its row boxes and its ports.

    Every coordinate is relative to the node origin, the top-left corner.

    Attributes
    ----------
    w, h
        Size of the node.
    rows
        Row id to the box of that row.
    ports
        Port id (``<end>:<row id or node id>``) to the port.
    """

    w: float
    h: float
    rows: Mapping[str, Box] = field(default_factory=dict)
    ports: Mapping[str, Port] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.w < 0 or self.h < 0:
            raise ValueError(f"a face has a size of at least zero, not {self.w} x {self.h}")
        for key, port in self.ports.items():
            if key != port.id:
                raise ValueError(f"port {port.id!r} is filed under {key!r}. Use its id")


@dataclass(frozen=True)
class FaceContext:
    """What a face needs to know besides the node.

    Attributes
    ----------
    theme
        Visual tokens.
    detail
        ``full`` or ``minimal``.
    direction
        Direction of flow: ``LR`` or ``TB``.
    icons
        Returns the icon of a node, or ``None``. ``None`` means no icons.
    tracked
        Ids of the tracked rows.
    """

    theme: Theme
    detail: Literal["full", "minimal"] = "full"
    direction: Literal["LR", "TB"] = "LR"
    icons: IconResolver | None = None
    tracked: frozenset[str] = frozenset()

    def icon(self, node: NodeView) -> Any:
        """Return the icon of a node, or ``None`` when there is no resolver or no icon."""
        return self.icons(node) if self.icons is not None else None


class Face(ABC):
    """Base class of a face.

    A face draws data, operation and external nodes. Operations are never
    tables. The first line of the class docstring describes the face.
    """

    name: ClassVar[str] = ""

    @abstractmethod
    def measure(self, node: NodeView, ctx: FaceContext) -> FaceGeometry:
        """Return the size, the row boxes and the ports of a node."""

    @abstractmethod
    def draw(self, group: Group, node: NodeView, geometry: FaceGeometry, ctx: FaceContext) -> None:
        """Draw the node into ``group``, with its origin at the node origin.

        The layout positions the group. Draw each row as
        ``Group(role="row", data={"row": id})``. The ports of ``geometry`` are
        not drawn. The layout adds them to the group.
        """

    @classmethod
    def describe(cls) -> str:
        """First line of the docstring: what the face draws."""
        return (cls.__doc__ or "").strip().splitlines()[0] if cls.__doc__ else ""


F = TypeVar("F", bound=type[Face])


def register(name: str) -> Callable[[F], F]:
    """Class decorator that registers a face under one of the names of :data:`FACES`."""

    def decorator(cls: F) -> F:
        if name not in FACES:
            raise ValueError(f"{_unknown_face(name)}. The face list is closed in v0.3")
        if name == "card":
            raise ValueError("face 'card' is drawn by the layout 'graph' itself. It has no class")
        if not (isinstance(cls, type) and issubclass(cls, Face)):
            raise TypeError(f"face {name!r} must be a subclass of okasa.faces.Face")
        if not cls.describe():
            raise ValueError(f"face {name!r} needs a docstring. Its first line is the description")
        existing = _REGISTRY.get(name)
        same = existing is not None and (existing.__module__, existing.__qualname__) == (
            cls.__module__,
            cls.__qualname__,
        )
        if existing is not None and not same:
            raise ValueError(f"face name {name!r} is already registered by {existing.__name__}")
        cls.name = name
        _REGISTRY[name] = cls
        return cls

    return decorator


def _load_builtin(name: str) -> None:
    module = _BUILTIN.get(name)
    if module is None or name in _REGISTRY:
        return
    try:
        import_module(module)
    except ModuleNotFoundError as error:
        if error.name != module:  # the module exists and an import inside it failed
            raise


def available_faces() -> list[str]:
    """Return the names of the faces with an installed class, in the order of :data:`FACES`.

    ``card`` is not listed: the ``graph`` layout draws it.
    """
    for name in _BUILTIN:
        _load_builtin(name)
    return [name for name in FACES if name in _REGISTRY]


def get_face(name: str) -> type[Face]:
    """Return the face class registered under a name.

    Raises
    ------
    ValueError
        When the name is not a face, names ``card``, or names a face whose
        module is not installed yet.
    """
    if name not in FACES:
        raise ValueError(_unknown_face(name))
    if name == "card":
        raise ValueError("face 'card' is drawn by the layout 'graph' itself. It has no class")
    _load_builtin(name)
    if name not in _REGISTRY:
        installed = ", ".join(available_faces()) or "none"
        raise ValueError(f"face {name!r} is not installed. Installed faces: {installed}")
    return _REGISTRY[name]
