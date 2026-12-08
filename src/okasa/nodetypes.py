"""Node types: how a kind of node looks, declared in a spec or registered in Python.

A node type gives a label, a description, a shape, a glyph, the fields printed
on the node face, short badges and extra inspector sections. It never changes
the science of a node.

A ``storm`` node type in Python::

    import okasa as dt
    from okasa.nodetypes import register_node_type

    register_node_type(
        "storm",
        label="Storm",
        description="One synthetic tropical cyclone.",
        shape="hexagon",
        glyph="series",
        face=["Track=meta.track", "Peak wind=meta.vmax"],
        badges=["meta.basin"],
        inspector={"Storm": ["meta.track", "meta.vmax", "meta.basin"]},
    )

    flow = dt.Flow("Synthetic storm ensemble")
    flow.data("storms", dims=["storm", "time"], type="storm",
              meta={"track": "synthetic", "vmax": "65 m/s", "basin": "AL"})
    flow.to_html("storms.html", interactive=True)

The same type in a spec document, so it travels with the YAML::

    node_types:
      storm:
        label: Storm
        shape: hexagon
        glyph: series
        face: ["Track=meta.track", "Peak wind=meta.vmax"]
        badges: [meta.basin]

Where a type comes from, first match wins:

1. ``node_types:`` of the document.
2. Types registered in Python, including entry points of the group ``okasa.node_types``.
3. Built-in types (:data:`BUILTIN_TYPES`).

A node without ``type`` gets a built-in type from its execution fields:
``exec.array`` gives ``array``, ``exec`` gives ``job``, ``storage`` on a data
node gives ``storage``. Otherwise it has no type.

A node also gets an icon reference and at most one pictogram:
:meth:`Presentation.pictogram` chooses between the symbol of an operation,
the icon and the glyph.

This module imports only the spec and the vocabulary. Layouts and the view
builder may both use it.
"""

from __future__ import annotations

import json
import re
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Union, cast, get_args, get_origin

from pydantic import BaseModel

from okasa.shapes import SHAPES, Shape
from okasa.spec.io import SpecError
from okasa.spec.models import (
    DataNode,
    ExternalNode,
    FlowSpec,
    NodeTypeSpec,
    OpNode,
    VariantSetSpec,
)
from okasa.vocab import lookup, node_concept

if TYPE_CHECKING:
    from okasa.semantics.model import NodeView

__all__ = [
    "BUILTIN_TYPES",
    "DEFAULT_SYMBOL",
    "ENTRY_POINT_GROUP",
    "EXEC_FIELDS",
    "KIND_GLYPHS",
    "KIND_SHAPES",
    "STORAGE_FIELDS",
    "FieldValue",
    "Pictogram",
    "Presentation",
    "SectionRows",
    "UnknownNodeTypeError",
    "check_field",
    "check_types",
    "effective_glyph",
    "field_text",
    "node_types",
    "parse_field",
    "presentation",
    "register_node_type",
    "resolve_field",
]

Document = FlowSpec | VariantSetSpec
SpecNode = DataNode | OpNode | ExternalNode

#: Entry point group for node types of installed packages.
ENTRY_POINT_GROUP = "okasa.node_types"

#: Shape of a node whose type, and whose ``view``, state no shape.
KIND_SHAPES: dict[str, Shape] = {"data": "card", "op": "pill", "external": "document"}

#: Glyph of a node whose type, and whose ``view``, state no glyph. ``None`` draws no glyph.
KIND_GLYPHS: dict[str, str | None] = {"data": "tensor", "op": None, "external": None}

#: Symbol of an operation that states none and whose concept has none.
DEFAULT_SYMBOL = "ƒ"

#: Rows of the ``Execution`` inspector section. Added for every node with ``exec``.
EXEC_FIELDS: tuple[str, ...] = (
    "Engine=exec.engine",
    "Job name=exec.job",
    "Array=exec.array.text",
    "Array tasks=exec.array.size",
    "Over=exec.array.over",
    "Nodes=exec.resources.nodes",
    "Tasks=exec.resources.ntasks",
    "CPUs per task=exec.resources.cpus_per_task",
    "Memory=exec.resources.mem",
    "Memory per CPU=exec.resources.mem_per_cpu",
    "GRES=exec.resources.gres",
    "Time limit=exec.resources.time",
    "Partition=exec.resources.partition",
    "Account=exec.resources.account",
    "QOS=exec.resources.qos",
    "Runtime=exec.container.runtime",
    "Image=exec.container.image",
    "Binds=exec.container.binds",
    "Working directory=exec.workdir",
    "Command=exec.command",
    "Retries=exec.retries",
    "Checkpoint=exec.checkpoint",
    "Singleton=exec.singleton",
    "Note=exec.note",
)

#: Rows of the ``Storage`` inspector section. Added for every data node with ``storage``.
STORAGE_FIELDS: tuple[str, ...] = (
    "Tier=storage.tier",
    "Path=storage.path",
    "System=storage.system",
    "Retention=storage.retention",
)

#: Types that follow from the execution namespace. A document or Python may replace them.
# Built with model_construct: the field entries are checked by a test, and the
# validators of the spec import this module.
BUILTIN_TYPES: dict[str, NodeTypeSpec] = {
    "array": NodeTypeSpec.model_construct(
        label="Job array",
        description="A step that runs as a job array. Given to nodes with exec.array.",
        shape="stack",
        badges=["Array=exec.array.text"],
        face=["Over=exec.array.over"],
    ),
    "job": NodeTypeSpec.model_construct(
        label="Job",
        description="A step with a stated way to run. Given to nodes with exec and no array.",
        shape="folder",
    ),
    "storage": NodeTypeSpec.model_construct(
        label="Stored data",
        description="Data with a storage tier. Given to data nodes with storage.",
        shape="cylinder",
        badges=["Tier=storage.tier"],
        face=["Path=storage.path"],
    ),
}

# Types registered in Python. Filled by register_node_type and by entry points.
_REGISTRY: dict[str, NodeTypeSpec] = {}
_entry_points_loaded = False

_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_-]+)*$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _names_of(model: type[BaseModel]) -> set[str]:
    """Names a path may use on a model: its fields and its properties."""
    own = set(dir(BaseModel))
    props = {
        n for n in dir(model) if n not in own and isinstance(getattr(model, n, None), property)
    }
    return set(model.model_fields) | props


def _model_types(owner: type[BaseModel], name: str) -> list[type[BaseModel]]:
    """Pydantic models that the field ``name`` of ``owner`` may hold. Empty for anything else."""
    field = owner.model_fields.get(name)
    if field is None:
        return []
    found: list[type[BaseModel]] = []
    pending = [field.annotation]
    while pending:
        item = pending.pop()
        if get_origin(item) in (Union, type(int | str)):
            pending.extend(get_args(item))
        elif isinstance(item, type) and issubclass(item, BaseModel):
            found.append(item)
    return found


def _unknown_message(node: SpecNode, types: Mapping[str, NodeTypeSpec]) -> str:
    return (
        f"node {node.id!r} has unknown type {node.type!r}. "
        f"Known types: {', '.join(sorted(types))}. "
        f"Declare it under node_types: or register it with okasa.register_node_type"
    )


def _explicit_glyph(node: SpecNode, node_type: NodeTypeSpec | None) -> str | None:
    """First glyph that is stated: ``view.glyph``, own glyph, type glyph. ``None`` for none."""
    if node.view is not None and node.view.glyph:
        return node.view.glyph
    own = node.glyph if isinstance(node, DataNode) else None
    if own:
        return own
    if node_type is not None and node_type.glyph:
        return node_type.glyph
    return None


def _glyph_of(node: SpecNode, node_type: NodeTypeSpec | None) -> str | None:
    """First glyph that is set: ``view.glyph``, own glyph, type glyph, the kind default."""
    return _explicit_glyph(node, node_type) or KIND_GLYPHS[node.kind]


def _icon_of(node: SpecNode, node_type: NodeTypeSpec | None, concept: str | None) -> str | None:
    """The icon reference: ``view.icon``, the type's icon, the concept, none.

    An operation with a ``symbol`` shows the symbol, so it has no icon.
    """
    if isinstance(node, OpNode) and node.symbol:
        return None
    if node.view is not None and node.view.icon:
        return node.view.icon
    if node_type is not None and node_type.icon:
        return node_type.icon
    return concept


def effective_glyph(node: SpecNode, document: Document) -> str | None:
    """Return the glyph a node is drawn with, resolved in one place.

    The order is ``view.glyph``, the own ``glyph`` of a data node, the glyph of
    its type, then ``tensor`` for data nodes. Unknown types are ignored here.
    The error for them comes from :func:`check_types`.
    """
    _, node_type = _type_of(node, node_types(document), strict=False)
    return _glyph_of(node, node_type)


class UnknownNodeTypeError(SpecError):
    """A node names a type that no source declares.

    The message names the node and the type, and lists the known types, for example::

        node 'ike' has unknown type 'strom'. Known types: array, job, storage, storm.
        Declare it under node_types: or register it with okasa.register_node_type
    """


class FieldValue(NamedTuple):
    """One resolved field: the label to print and the value as text."""

    label: str
    text: str


@dataclass(frozen=True)
class SectionRows:
    """One extra inspector section: an id, a title and rows in display order.

    Attributes
    ----------
    id
        Stable id. ``<type>.<index>`` for sections of a type, ``execution``
        and ``storage`` for the sections from the execution namespace.
    """

    id: str
    title: str
    rows: tuple[FieldValue, ...]


class Pictogram(NamedTuple):
    """The one pictogram a node shows: a glyph, an icon or an operation symbol.

    Attributes
    ----------
    kind
        ``glyph``, ``icon`` or ``symbol``.
    name
        Glyph name, icon reference (``id`` or ``pack:id``) or symbol text.
    """

    kind: Literal["glyph", "icon", "symbol"]
    name: str


@dataclass(frozen=True)
class Presentation:
    """How one node looks. Plain data. The view builder and layouts read it.

    Attributes
    ----------
    type
        Name of the applied type, explicit or built-in. ``None`` for a plain node.
    shape
        One of ``okasa.shapes.SHAPES``.
    glyph
        Name of a glyph, or ``None`` for no glyph. An unregistered name draws as ``box``.
    badges
        Short markers. The view builder prints ``text`` and uses ``label`` as the tooltip.
    face
        Rows printed on the node below its label.
    sections
        Extra inspector sections: those of the type, then ``Execution``, then
        ``Storage``. Sections whose fields are all missing are left out.
    icon
        Icon reference, ``id`` or ``pack:id``, resolved later in the active
        pack by ``okasa.icons``. ``None`` for an operation with a ``symbol``.
    concept
        Vocabulary id of the node: its own ``concept`` when known, else the
        inferred one (:func:`okasa.vocab.node_concept`). ``None`` for none.
    symbol
        Operations only: ``symbol``, the concept's symbol, :data:`DEFAULT_SYMBOL`.
        ``None`` on data and external nodes.
    explicit_glyph
        Whether the glyph is stated (``view.glyph``, own ``glyph``, type
        glyph) rather than the kind default.
    """

    type: str | None
    shape: Shape
    glyph: str | None
    badges: tuple[FieldValue, ...] = ()
    face: tuple[FieldValue, ...] = ()
    sections: tuple[SectionRows, ...] = ()
    icon: str | None = None
    concept: str | None = None
    symbol: str | None = None
    explicit_glyph: bool = False

    def pictogram(self, face: str = "card", *, icon_found: bool = True) -> Pictogram | None:
        """Return the one pictogram the node shows on a face, or ``None``.

        | Case | Pictogram |
        | --- | --- |
        | an operation with a ``symbol``, or with no icon | the symbol |
        | ``card`` and an explicit glyph | the glyph, in the body |
        | an icon that resolves | the icon, in the header |
        | an operation | its symbol: the concept's, else ``ƒ`` |
        | ``card`` | the kind default glyph (``tensor`` for data) |

        Parameters
        ----------
        face
            The face that draws the node. Only ``card`` draws a body glyph.
        icon_found
            Whether :attr:`icon` resolved in the active pack.
        """
        if self.icon is None and self.symbol is not None:
            return Pictogram("symbol", self.symbol)
        if face == "card" and self.explicit_glyph and self.glyph:
            return Pictogram("glyph", self.glyph)
        if self.icon is not None and icon_found:
            return Pictogram("icon", self.icon)
        if self.symbol is not None:
            return Pictogram("symbol", self.symbol)
        if face == "card" and self.glyph:
            return Pictogram("glyph", self.glyph)
        return None


def register_node_type(name: str, *, replace: bool = False, **fields: Any) -> NodeTypeSpec:
    """Register a node type in Python and return it.

    Parameters
    ----------
    name
        Type name. Same rules as a node id. Nodes use it with ``type=name``.
    replace
        Allow a name that is already registered, or that is built in.
    fields
        Fields of :class:`~okasa.spec.NodeTypeSpec`: ``label``, ``description``,
        ``shape``, ``glyph``, ``face``, ``badges`` and ``inspector``.

    Raises
    ------
    SpecError
        When the name is not a valid id, when it is taken and ``replace`` is not
        set, when a field is not valid, or when a field entry fails :func:`check_field`.
        The message names the type.

    Notes
    -----
    A type declared under ``node_types:`` in a document wins over a type
    registered here. The document then renders the same everywhere.
    """
    from pydantic import ValidationError

    if not _ID.match(name):
        raise SpecError(
            f"node type {name!r} is not a valid name. Use letters, digits, '_', '-' and '.'"
        )
    if (name in _REGISTRY or name in BUILTIN_TYPES) and not replace:
        where = "built in" if name in BUILTIN_TYPES and name not in _REGISTRY else "registered"
        raise SpecError(f"node type {name!r} is already {where}. Pass replace=True to replace it")
    try:
        node_type = NodeTypeSpec(**fields)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise SpecError(
            f"node type {name!r}: {where}: {first['msg'].removeprefix('Value error, ')}"
        ) from None
    _REGISTRY[name] = node_type
    return node_type


def node_types(document: Document | None = None) -> dict[str, NodeTypeSpec]:
    """Return every known node type, after precedence.

    Built-in types first, then Python types, then the types of the document.
    A later source replaces an earlier one with the same name. Entry points of
    :data:`ENTRY_POINT_GROUP` load on the first call, in name order. A plugin
    that fails to load gives a ``RuntimeWarning`` and is skipped.

    Returns
    -------
    dict
        Type name to type, sorted by name.
    """
    _load_entry_points()
    merged: dict[str, NodeTypeSpec] = {**BUILTIN_TYPES, **_REGISTRY}
    if document is not None:
        merged.update(document.node_types)
    return dict(sorted(merged.items()))


def parse_field(entry: str) -> tuple[str, str]:
    """Split a field entry into its label and its path.

    ``"Memory=exec.resources.mem"`` gives ``("Memory", "exec.resources.mem")``.
    Without ``=`` the label is the last segment of the path with ``_`` written
    as a space: ``"exec.resources.cpus_per_task"`` gives ``("cpus per task", ...)``.

    A path is segments joined by ``.``. The first segment is a node field. Other
    segments are fields, properties or mapping keys made of letters, digits,
    ``_`` and ``-``. Meta keys with other characters cannot be named.

    Raises
    ------
    ValueError
        When the label or the path is empty, or the path is not valid.
    """
    label, sep, path = entry.partition("=")
    if not sep:
        label, path = "", entry
    label, path = label.strip(), path.strip()
    if sep and not label:
        raise ValueError(f"field {entry!r}: the label before '=' is empty")
    if not _PATH.match(path):
        raise ValueError(
            f"field {entry!r}: {path!r} is not a field path like 'units' or 'meta.category'"
        )
    return label or path.rsplit(".", 1)[-1].replace("_", " "), path


def check_field(entry: str) -> None:
    """Check a field entry against the node models, without a node.

    The first segment must be a field or a property of ``DataNode``, ``OpNode``
    or ``ExternalNode``. While the declared type of a segment is a pydantic
    model, the next segment must be one of its fields or properties. Checking
    stops at a mapping or at ``Any``, for example inside ``meta``. A typo such
    as ``exec.resource.mem`` is therefore an error, not a silent blank.

    Raises
    ------
    ValueError
        When :func:`parse_field` fails or a segment is unknown. The message
        lists the names allowed at that segment.
    """
    _, path = parse_field(entry)
    segments = path.split(".")
    owners: tuple[type[BaseModel], ...] = (DataNode, OpNode, ExternalNode)
    walked: list[str] = []
    for segment in segments:
        allowed = sorted({n for owner in owners for n in _names_of(owner)})
        found = [owner for owner in owners if segment in _names_of(owner)]
        if not found:
            here = ".".join(walked) if walked else "a node"
            raise ValueError(
                f"field {entry!r}: {segment!r} is not a field of {here}. "
                f"Allowed: {', '.join(allowed)}"
            )
        walked.append(segment)
        owners = tuple(
            sorted(
                {m for owner in found for m in _model_types(owner, segment)},
                key=lambda m: m.__name__,
            )
        )
        if not owners:
            return  # a scalar, a property, a mapping or Any: nothing more to check


def field_text(value: Any) -> str | None:
    """Turn a field value into the text that is printed.

    | Value | Text |
    | --- | --- |
    | ``None``, ``""``, empty list or mapping | ``None``: the field is missing |
    | string | as it is |
    | ``True``, ``False`` | ``yes``, ``no`` |
    | integer, float | ``str(value)``, for example ``8`` or ``0.25`` |
    | date, time, datetime | ISO 8601 |
    | list, tuple, mapping, pydantic model | one line of JSON |
    | anything else | ``str(value)`` |

    JSON keeps key order, keeps non-ASCII text and uses ``", "`` and ``": "``
    as separators. A pydantic model is dumped without ``None`` values and
    without defaults, as in a spec file. Text is never shortened here. The
    viewer clips long face rows and shows the full text in the inspector.
    """
    if value is None or (isinstance(value, (str, list, tuple, dict)) and not value):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
        if not value:
            return None
    if isinstance(value, (Mapping, list, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(", ", ": "), default=_json_value)
    return str(value)


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
    return str(value)


def resolve_field(node: NodeView | SpecNode, entry: str) -> FieldValue | None:
    """Resolve one field entry against one node.

    The path walks from the spec node (``node.spec`` for a ``NodeView``):

    - On a pydantic model a segment names a field or a property, for example
      ``exec``, ``array`` and then ``text``.
    - On a mapping a segment names a key, for example ``meta`` and then ``category``.
    - Anything else, or a name that is not there, ends the walk: the field is missing.

    The value becomes text with :func:`field_text`.

    Returns
    -------
    FieldValue or None
        The label from :func:`parse_field` and the text. ``None`` when the
        field is missing, so the row or badge is skipped. A path that does not
        fit the kind of node, such as ``units`` on an operation, is missing too.

    Raises
    ------
    ValueError
        When the entry is not valid (see :func:`parse_field`).
    """
    label, path = parse_field(entry)
    value: Any = getattr(node, "spec", node)
    for segment in path.split("."):
        if isinstance(value, BaseModel):
            if segment not in _names_of(type(value)):
                return None
            value = getattr(value, segment, None)
        elif isinstance(value, Mapping):
            value = value.get(segment)
        else:
            return None
        if value is None:
            return None
    text = field_text(value)
    return None if text is None else FieldValue(label, text)


def check_types(document: Document) -> list[tuple[str, str]]:
    """Find node type problems in a document, before anything is drawn.

    Checked: every ``type`` of a node is known (see :func:`node_types`), and
    every field entry in ``node_types:`` and in ``view:`` passes :func:`check_field`.
    ``resolve`` calls it. Strict mode raises on any problem. Otherwise the
    problems become errors in ``model.issues``.

    Returns
    -------
    list of (node id, message)
        In spec order. In a variant set the node id is ``variant/node``. The
        message for an unknown type is the one of :class:`UnknownNodeTypeError`.
    """
    types = node_types(document)
    problems: list[tuple[str, str]] = []
    if isinstance(document, VariantSetSpec):
        scopes = [(f"{v.id}/", v.nodes) for v in document.variants]
    else:
        scopes = [("", document.nodes)]
    for prefix, nodes in scopes:
        for node in nodes:
            if node.type is not None and node.type not in types:
                problems.append((f"{prefix}{node.id}", _unknown_message(node, types)))
            hints = node.view
            for entry in [*(hints.face or []), *(hints.badges or [])] if hints else []:
                try:
                    check_field(entry)
                except ValueError as error:
                    problems.append((f"{prefix}{node.id}", f"node {node.id!r}: view: {error}"))
    for name, node_type in document.node_types.items():
        entries = [*node_type.face, *node_type.badges]
        entries += [f for section in node_type.inspector for f in section.fields]
        for entry in entries:
            try:
                check_field(entry)
            except ValueError as error:
                problems.append(("", f"node type {name!r}: {error}"))
    return problems


def presentation(node: NodeView, document: Document, *, strict: bool = True) -> Presentation:
    """Return how a node looks: its type applied, then its ``view`` hints.

    The type is the explicit ``type`` of the node, looked up with
    :func:`node_types`. Without one it is the built-in type from the execution
    fields: ``array`` when ``exec.array`` is set, ``job`` when ``exec`` is set,
    ``storage`` for a data node with ``storage``. Otherwise there is no type.

    Each part takes the first value that is set:

    | Part | Order |
    | --- | --- |
    | shape | ``view.shape``, type shape, the concept's shape, :data:`KIND_SHAPES` |
    | glyph | ``view.glyph``, own ``glyph`` (data nodes), type glyph, :data:`KIND_GLYPHS` |
    | icon | ``view.icon``, type ``icon``, the concept, none. None for an operation with a symbol |
    | symbol | operations: ``symbol``, the concept's symbol, :data:`DEFAULT_SYMBOL` |
    | badges | ``view.badges``, type badges, none |
    | face | ``view.face``, type face, none |

    The concept is the node's own ``concept`` when the vocabulary knows it,
    else the one :func:`okasa.vocab.infer_concept` infers. An unknown concept
    is ignored here. :func:`okasa.vocab.check_concepts` reports it.

    Sections are the inspector sections of the type, then ``Execution``
    (:data:`EXEC_FIELDS`) when the node has ``exec``, then ``Storage``
    (:data:`STORAGE_FIELDS`) when it has ``storage``. Missing fields are
    skipped. A section with no rows is left out.

    Parameters
    ----------
    node
        A resolved node. Its ``spec`` holds the fields.
    document
        The flow or variant set the node belongs to. Its ``node_types`` win.
    strict
        When false, an unknown type falls back to the built-in rule instead of raising.

    Raises
    ------
    UnknownNodeTypeError
        When ``strict`` is set and the node names an unknown type.

    Notes
    -----
    Written against the changes proposed for ``ViewHints`` and ``DataNode``
    (they differ from the spec models at the time of writing):

    - ``ViewHints.badges`` holds field entries, like ``ViewHints.face``.
      Currently it holds plain text.
    - ``ViewHints.badges`` and ``ViewHints.face`` default to ``None``, which
      takes the value of the type. ``[]`` shows nothing. Currently both default
      to ``[]``, so an empty list cannot be told from "not stated".
    - ``DataNode.glyph`` defaults to ``None``, so a type glyph can apply.
      Currently it defaults to ``"tensor"`` and ``Flow.data`` always sets it,
      so a type glyph would never apply to a data node.
    """
    spec = node.spec
    types = node_types(document)
    name, node_type = _type_of(spec, types, strict=strict)
    hints = spec.view
    kind = spec.kind
    glyph = _glyph_of(spec, node_type)
    concept_id = node_concept(spec, glyph=glyph)
    concept = lookup(concept_id) if concept_id is not None else None
    implied = concept.shape if concept is not None and concept.shape in SHAPES else None
    shape = (
        (hints.shape if hints else None)
        or (node_type.shape if node_type else None)
        or cast("Shape | None", implied)
    )
    symbol: str | None = None
    if isinstance(spec, OpNode):
        symbol = spec.symbol or (concept.symbol if concept else None) or DEFAULT_SYMBOL
    if hints is not None and hints.badges is not None:
        badge_entries: Sequence[str] = hints.badges
    else:
        badge_entries = node_type.badges if node_type else []
    if hints is not None and hints.face is not None:
        face_entries: Sequence[str] = hints.face
    else:
        face_entries = node_type.face if node_type else []
    sections: list[SectionRows] = []
    if node_type is not None and name is not None:
        for index, section in enumerate(node_type.inspector):
            rows = _resolve_all(spec, section.fields)
            if rows:
                sections.append(SectionRows(f"{name}.{index}", section.title, rows))
    exe = getattr(spec, "exec", None)
    if exe is not None:
        # a job is not a singleton unless it says so. A "no" row on every job is noise
        fields = [f for f in EXEC_FIELDS if exe.singleton or not f.endswith("exec.singleton")]
        rows = _resolve_all(spec, fields)
        if rows:
            sections.append(SectionRows("execution", "Execution", rows))
    if getattr(spec, "storage", None) is not None:
        rows = _resolve_all(spec, STORAGE_FIELDS)
        if rows:
            sections.append(SectionRows("storage", "Storage", rows))
    return Presentation(
        type=name,
        shape=shape or KIND_SHAPES[kind],
        glyph=glyph,
        badges=_resolve_all(spec, badge_entries),
        face=_resolve_all(spec, face_entries),
        sections=tuple(sections),
        icon=_icon_of(spec, node_type, concept_id),
        concept=concept_id,
        symbol=symbol,
        explicit_glyph=_explicit_glyph(spec, node_type) is not None,
    )


def _type_of(
    node: SpecNode, types: Mapping[str, NodeTypeSpec], *, strict: bool
) -> tuple[str | None, NodeTypeSpec | None]:
    """Return the name and the type of a node, explicit or built-in. See :func:`presentation`."""
    if node.type is not None:
        if node.type in types:
            return node.type, types[node.type]
        if strict:
            raise UnknownNodeTypeError(_unknown_message(node, types))
    run = getattr(node, "exec", None)
    implicit: str | None = None
    if run is not None:
        implicit = "array" if run.array is not None else "job"
    elif getattr(node, "storage", None) is not None and isinstance(node, DataNode):
        implicit = "storage"
    if implicit is None:
        return None, None
    return implicit, types.get(implicit)


def _resolve_all(node: SpecNode, entries: Sequence[str]) -> tuple[FieldValue, ...]:
    """Resolve entries in order and drop the missing ones."""
    rows = (resolve_field(node, entry) for entry in entries)
    return tuple(row for row in rows if row is not None)


def _load_entry_points() -> None:
    """Import the modules of :data:`ENTRY_POINT_GROUP` once, in name order.

    A module registers its types with :func:`register_node_type` when imported,
    as glyph and layout plugins do. Failures warn and are skipped.
    """
    global _entry_points_loaded
    if _entry_points_loaded:
        return
    _entry_points_loaded = True
    for entry in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            entry.load()
        except Exception as error:  # a broken plugin must not break rendering
            warnings.warn(
                f"node type plugin {entry.name!r} could not be loaded: {error}",
                RuntimeWarning,
                stacklevel=2,
            )
