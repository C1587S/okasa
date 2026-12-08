"""Spec models: the contract between authoring and rendering.

A spec describes a flow once, in semantic terms. It holds no pixels and no
rendering options. Layouts read the resolved form of a spec and draw it.

Two documents exist:

- :class:`FlowSpec` is one pipeline: data nodes, operation nodes, edges and groups.
- :class:`VariantSetSpec` is a set of variants of one pipeline, aligned by stage.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_serializer,
    model_validator,
)

from okasa._version import BASE_SCHEMA_VERSION
from okasa.roles import Role
from okasa.shapes import Shape
from okasa.spec.execution import Dependency, ExecSpec, StorageSpec

__all__ = [
    "FIELDS_SINCE",
    "LEVELS",
    "READABLE_VERSIONS",
    "SYMBOL_LIMIT",
    "CodeRef",
    "ConfigRef",
    "DataNode",
    "DimensionSpec",
    "Edge",
    "ExternalNode",
    "FlowSpec",
    "ForceHints",
    "FormulaCase",
    "FormulaCases",
    "Group",
    "InspectorSection",
    "LayoutHints",
    "Node",
    "NodeTypeSpec",
    "OpNode",
    "ProducerSpec",
    "Provenance",
    "StageSpec",
    "SymbolSpec",
    "Transform",
    "VariableSpec",
    "Variant",
    "VariantSetSpec",
    "ViewHints",
    "fields_newer_than",
    "version_key",
]

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_DIM = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: An icon reference: ``id`` or ``pack:id``.
_ICON_REF = re.compile(r"^([a-z0-9][a-z0-9-]*:)?[a-z0-9][a-z0-9-]*$")
#: A vocabulary id, for example ``raster`` or ``sparse-matrix``.
_CONCEPT = re.compile(r"^[a-z0-9][a-z0-9-]*$")

#: A function group number, for example ``2.0``.
_FUNCTION_GROUP = re.compile(r"^[1-9][0-9]*\.0$")
#: Processing levels of the okasa scale: D1 model output on native
#: regions, D2 aggregated to target regions, D3 summary statistics.
Level = Literal["D1", "D2", "D3"]
LEVELS: tuple[str, ...] = ("D1", "D2", "D3")

#: Spec versions this build reads.
READABLE_VERSIONS: tuple[str, ...] = ("0.1", "0.2", "0.3", "0.5", "0.6")

#: Longest operation symbol before 0.3, and the limit of 0.3.
_SYMBOL_V02 = 12
SYMBOL_LIMIT = 120

Size = Annotated[int, Field(ge=0)]
Line = Annotated[str, Field(min_length=1)]
Finite = Annotated[float, Field(allow_inf_nan=False)]


def version_key(version: str) -> tuple[int, int]:
    """Return ``(major, minor)`` of a version text such as ``"0.2"``.

    Raises
    ------
    ValueError
        When the text is not a version.
    """
    try:
        major, minor = (int(part) for part in version.split(".")[:2])
    except ValueError:
        raise ValueError(f"schema_version {version!r} is not a version like '0.1'") from None
    return major, minor


def _check_id(value: str, what: str) -> str:
    if not _ID.match(value):
        raise ValueError(
            f"{what} {value!r} is not a valid id. Use letters, digits, '_', '-' and '.'"
        )
    return value


def _check_icon(value: str | None, what: str) -> str | None:
    if value is not None and not _ICON_REF.match(value):
        raise ValueError(
            f"{what} {value!r} is not an icon reference. Write 'id' or 'pack:id' with "
            f"lower-case letters, digits and '-', for example 'raster' or 'geometric:raster'"
        )
    return value


def _check_lines(values: list[str]) -> list[str]:
    for value in values:
        if "\n" in value or "\r" in value:
            raise ValueError(f"{value!r} holds a line break. Give one line per entry")
    return values


def _check_dims(names: list[str], where: str) -> list[str]:
    seen: set[str] = set()
    for name in names:
        if not _DIM.match(name):
            raise ValueError(f"{where}: {name!r} is not a valid dimension name")
        if name in seen:
            raise ValueError(f"{where}: dimension {name!r} is listed twice")
        seen.add(name)
    return names


class _Model(BaseModel):
    """Base model. Unknown keys are errors, so typos do not pass silently."""

    model_config = ConfigDict(extra="forbid", validate_assignment=False)


class Provenance(_Model):
    """Where the content of a spec comes from."""

    repository: str | None = None
    commit: str | None = None
    paths: list[str] = Field(default_factory=list)
    url: str | None = None
    note: str | None = None


class CodeRef(_Model):
    """Reference to the code that implements a node. It is never executed."""

    path: str | None = None
    language: str | None = None
    call: str | None = None
    lines: str | None = None


class DimensionSpec(_Model):
    """Flow-wide facts about one dimension.

    Attributes
    ----------
    size
        Length of the dimension. ``None`` means unknown. Unknown is never zero.
    role
        Semantic role. Overrides the default role map.
    label
        Human label, for example "impact region" for ``hierid``.
    symbol
        One-letter index for notation, for example ``r`` for ``region``.
    dtype
        Element type of the coordinate labels, for example ``int64`` for years.
        New in 0.3.
    size_source
        Where a stated size comes from, for example ``README.md:110``. Only with
        ``size``. Figures print such a size with ``*`` and a footer line. New in 0.3.
    ragged_over
        Dimensions the length depends on, as each crop covers its own targets. A
        ragged dimension has no one size, so it takes no ``size``. New in 0.6.
    """

    size: Size | None = None
    role: Role | None = None
    label: str | None = None
    symbol: str | None = None
    units: str | None = None
    dtype: str | None = None
    size_source: Line | None = None
    ragged_over: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _ragged_has_no_size(self) -> DimensionSpec:
        _check_dims(list(self.ragged_over), "ragged_over")
        if self.ragged_over and self.size is not None:
            raise ValueError("a ragged dimension has no one size. Remove size or ragged_over")
        return self

    @model_validator(mode="after")
    def _source_needs_size(self) -> DimensionSpec:
        if self.size_source is None:
            return self
        if self.size is None:
            raise ValueError(
                f"size_source {self.size_source!r} needs a size. Set size, or remove size_source"
            )
        _check_lines([self.size_source])
        return self


class VariableSpec(_Model):
    """One variable of a data or external node. A variable holds values, not an index.

    Attributes
    ----------
    dtype
        Element type of the values, for example ``float64``.
    units
        Units of the values.
    label
        Human label.
    symbol
        Name of the variable in notation, for example ``V^{hist}``.
    """

    dtype: str | None = None
    units: str | None = None
    label: str | None = None
    symbol: str | None = Field(default=None, max_length=SYMBOL_LIMIT)


class ConfigRef(_Model):
    """One config key that produced a node.

    Attributes
    ----------
    file
        Config path as given to the adapter.
    key
        Dotted key path, for example ``stats.quantiles``.
    line
        First line of the key, when known. A hint.
    value
        The value as short text, at most 200 characters.
    dim
        The row the key concerns, for example ``quantile``.
    argument
        True when the value is a call argument and not a key of the file.
    """

    file: str = Field(min_length=1)
    key: str = Field(min_length=1)
    line: int | None = Field(default=None, ge=1)
    value: str | None = Field(default=None, max_length=200)
    dim: str | None = None
    argument: bool = False

    @field_validator("value", mode="before")
    @classmethod
    def _value_text(cls, value: Any) -> Any:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        return value

    @field_validator("key")
    @classmethod
    def _key_ok(cls, value: str) -> str:
        if value != value.strip() or "\n" in value or any(not p for p in value.split(".")):
            raise ValueError(
                f"config key {value!r} is not a dotted key path such as 'stats.quantiles'"
            )
        return value

    @field_validator("dim")
    @classmethod
    def _dim_ok(cls, value: str | None) -> str | None:
        if value is not None:
            _check_dims([value], "config.dim")
        return value


class FormulaCase(_Model):
    """One row of a case split: a value and the condition under which it holds."""

    value: str = Field(min_length=1)
    when: str = Field(min_length=1)


class FormulaCases(_Model):
    """A definition by cases: ``lhs`` equals one ``value`` per condition.

    Attributes
    ----------
    lhs
        Left side in notation, for example ``y_{a,t}``.
    cases
        One row per case, in order.
    """

    lhs: str = Field(min_length=1)
    cases: list[FormulaCase] = Field(min_length=1)

    def lines(self) -> tuple[str, ...]:
        """Plain text, one line per case: ``lhs = value, when``."""
        return tuple(f"{self.lhs} = {case.value}, {case.when}" for case in self.cases)


def _formula_form(value: Any) -> str | None:
    """Pick the form of a formula, so errors name only that form."""
    if isinstance(value, str):
        return "formula_text"
    if isinstance(value, (list, tuple)):
        return "formula_lines"
    if isinstance(value, (dict, FormulaCases)):
        return "formula_cases"
    return None


#: The tags of the formula forms. Error locations leave them out.
FORMULA_TAGS = ("formula_text", "formula_lines", "formula_cases")

Formula = Annotated[
    Annotated[str, Tag("formula_text")]
    | Annotated[list[str], Tag("formula_lines")]
    | Annotated[FormulaCases, Tag("formula_cases")],
    Discriminator(
        _formula_form,
        custom_error_type="formula_form",
        custom_error_message="formula must be text, a list of text or {lhs, cases}",
    ),
]


class SymbolSpec(_Model):
    """A symbol of the document that is not an index letter, for example ``\\eta``.

    Attributes
    ----------
    symbol
        The symbol in notation.
    label
        What it stands for.
    value
        Its value as text. Unset when the symbol is a variable without a value.
    """

    symbol: str = Field(min_length=1, max_length=SYMBOL_LIMIT)
    label: str = Field(min_length=1)
    value: str | None = None

    @field_validator("value", mode="before")
    @classmethod
    def _value_text(cls, value: Any) -> Any:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
        return value


class ForceHints(_Model):
    """Parameters of the live force arrangement of the viewer."""

    seed: int | None = None
    charge: Finite | None = None
    link: Finite | None = None
    collide: Finite | None = None
    frozen: bool | None = None


class LayoutHints(_Model):
    """Opening state of the interactive viewer, saved from the canvas.

    No semantic code and no static layout reads it.

    Attributes
    ----------
    arrange
        Live arrangement: ``layered``, ``force``, ``radial`` or ``manual``.
    direction
        ``LR`` or ``TB``.
    force
        Parameters of the force arrangement.
    positions
        Node id to ``[x, y]`` in canvas units at zoom 1.
    """

    arrange: Literal["layered", "force", "radial", "manual"] | None = None
    direction: Literal["LR", "TB"] | None = None
    force: ForceHints | None = None
    positions: dict[str, tuple[Finite, Finite]] = Field(default_factory=dict)


class Transform(_Model):
    """How an operation changes dimensions. Steps apply in the order below.

    Attributes
    ----------
    select
        Dimension to label or list of labels. One label drops the dimension.
        A list keeps it with the length of the list.
    rename
        Old name to new name.
    contract
        Source dimension to target dimension. A weighted contraction removes the
        source and writes into the target, for example ``{"town": "region"}``.
    reduce
        Dimensions removed by a reduction such as a mean, a sum or a quantile.
    keepdims
        Reduced dimensions that stay with length one. ``True`` keeps all of them.
    introduce
        New dimensions with an optional size.
    quantiles
        Quantile levels. A list introduces a ``quantile`` dimension with one
        entry per level. A single number introduces nothing.
    unknown
        The output dimensions cannot be derived. The declared output wins.
    broadcast
        Dimensions an operand lacks and the step lays over it without data, as
        one cap per year laid over every region. The main input holds
        them. New in 0.6.
    select_by
        Dimension to the id of the array whose values decide the selection, as
        a warming level decides its members. The labels come from data. New in 0.6.
    overlap
        On a contraction: one cell may fall into two targets, as overlapping
        windows do. Absent means a partition. New in 0.6.
    """

    select: dict[str, Any] = Field(default_factory=dict)
    rename: dict[str, str] = Field(default_factory=dict)
    contract: dict[str, str] = Field(default_factory=dict)
    reduce: list[str] = Field(default_factory=list)
    keepdims: bool | list[str] = False
    introduce: dict[str, Size | None] = Field(default_factory=dict)
    quantiles: float | list[float] | None = None
    unknown: bool = False
    broadcast: list[str] = Field(default_factory=list)
    select_by: dict[str, str] = Field(default_factory=dict)
    overlap: bool = False
    note: str | None = None

    @field_validator("broadcast", mode="before")
    @classmethod
    def _broadcast_single(cls, value: Any) -> Any:
        return [value] if isinstance(value, str) else value

    @field_validator("introduce", mode="before")
    @classmethod
    def _introduce_list(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            return dict.fromkeys(value)
        if isinstance(value, str):
            return {value: None}
        return value

    @field_validator("reduce", mode="before")
    @classmethod
    def _reduce_single(cls, value: Any) -> Any:
        return [value] if isinstance(value, str) else value

    @model_serializer(mode="wrap")
    def _compact(self, handler: Any) -> Any:
        """Write ``introduce`` as a plain list of names when no size is known."""
        data = handler(self)
        introduce = data.get("introduce")
        if isinstance(introduce, dict):
            if not introduce:
                del data["introduce"]
            elif all(size is None for size in introduce.values()):
                data["introduce"] = list(introduce)
        return data

    @model_validator(mode="after")
    def _consistent(self) -> Transform:
        _check_dims(list(self.reduce), "transform.reduce")
        _check_dims(list(self.introduce), "transform.introduce")
        _check_dims(list(self.broadcast), "transform.broadcast")
        _check_dims(list(self.select_by), "transform.select_by")
        if self.overlap and not self.contract:
            raise ValueError("transform.overlap needs transform.contract")
        for old, new in {**self.rename, **self.contract}.items():
            _check_dims([old], "transform")
            _check_dims([new], "transform")
        removed = set(self.reduce) | set(self.contract)
        both = removed & set(self.introduce)
        if both:
            raise ValueError(
                f"transform: {sorted(both)} cannot be both removed and introduced by one operation"
            )
        clash = set(self.rename.values()) & set(self.introduce)
        if clash:
            raise ValueError(f"transform: {sorted(clash)} is both a new name and introduced")
        twice = set(self.reduce) & set(self.contract)
        if twice:
            raise ValueError(f"transform: {sorted(twice)} is both reduced and contracted")
        if isinstance(self.keepdims, list):
            extra = set(self.keepdims) - set(self.reduce)
            if extra:
                raise ValueError(f"transform.keepdims: {sorted(extra)} is not in transform.reduce")
        levels = self.quantiles if isinstance(self.quantiles, list) else []
        if any(not 0 <= q <= 1 for q in levels) or (
            isinstance(self.quantiles, float) and not 0 <= self.quantiles <= 1
        ):
            raise ValueError("transform.quantiles: levels must be between 0 and 1")
        return self

    @property
    def is_identity(self) -> bool:
        """True when the operation changes no dimension."""
        return not (
            self.select
            or self.rename
            or self.contract
            or self.reduce
            or self.introduce
            or isinstance(self.quantiles, list)
            or self.unknown
            or self.broadcast
            or self.select_by
        )


def _check_entries(entries: list[str]) -> None:
    """Check field entries with :func:`okasa.nodetypes.check_field`. It imports late."""
    from okasa.nodetypes import check_field

    for entry in entries:
        check_field(entry)


class ViewHints(_Model):
    """How one node likes to be shown. Hints only. A layout may ignore them.

    Attributes
    ----------
    shape
        Outline of the node in the interactive viewer and in layouts that draw shapes.
    glyph
        Name of a registered glyph. It overrides the glyph of the node type.
    badges
        Short markers printed on the node. Each entry is a field entry like those
        of ``face``. ``None`` takes the badges of the node type. ``[]`` shows none.
    face
        Fields printed on the node below its label. Each entry is a field path
        such as ``units`` or ``meta.category``. Write ``Label=path`` to set the label.
        ``None`` takes the face of the node type. ``[]`` shows none.
    icon
        Icon reference, ``id`` or ``pack:id``. It beats the icon of the node type
        and of the concept. New in 0.3.
    """

    shape: Shape | None = None
    glyph: str | None = None
    badges: list[str] | None = None
    face: list[str] | None = None
    icon: str | None = None

    @field_validator("badges", "face")
    @classmethod
    def _field_entries(cls, value: list[str] | None) -> list[str] | None:
        _check_entries(value or [])
        return value

    @field_validator("icon")
    @classmethod
    def _icon_ref(cls, value: str | None) -> str | None:
        return _check_icon(value, "view.icon")


class InspectorSection(_Model):
    """One titled block of fields in the inspector of a node type."""

    title: str = Field(min_length=1)
    fields: list[str] = Field(min_length=1)


class NodeTypeSpec(_Model):
    """A kind of node with its own look and inspector content.

    Field paths name a value of the node: ``label``, ``units``, ``meta.category``,
    ``exec.resources.mem``, ``storage.tier``. Write ``Label=path`` to set the
    printed label. A path with no value on a node is skipped.

    Attributes
    ----------
    shape
        Outline of nodes of this type.
    glyph
        Name of a registered glyph.
    face
        Field paths printed on the node below its label.
    badges
        Field paths whose values are printed as short markers.
    inspector
        Extra inspector sections. A mapping of title to field paths is accepted.
    icon
        Icon reference of nodes of this type, ``id`` or ``pack:id``. New in 0.3.
    """

    label: str | None = None
    description: str | None = None
    shape: Shape | None = None
    glyph: str | None = None
    face: list[str] = Field(default_factory=list)
    badges: list[str] = Field(default_factory=list)
    inspector: list[InspectorSection] = Field(default_factory=list)
    icon: str | None = None

    @field_validator("face", "badges")
    @classmethod
    def _field_entries(cls, value: list[str]) -> list[str]:
        _check_entries(value)
        return value

    @field_validator("icon")
    @classmethod
    def _icon_ref(cls, value: str | None) -> str | None:
        return _check_icon(value, "node type icon")

    @model_validator(mode="after")
    def _inspector_entries(self) -> NodeTypeSpec:
        for section in self.inspector:
            _check_entries(section.fields)
        return self

    @field_validator("inspector", mode="before")
    @classmethod
    def _inspector_shorthand(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return [{"title": title, "fields": fields} for title, fields in value.items()]
        return value


class ProducerSpec(_Model):
    """A step that made an input before the tool read it.

    Attributes
    ----------
    title
        What the step did, in a few words, for example ``1st and 99th percentile clamp``.
    source
        ``declared``: the author states the step. ``unknown``: a step ran and is not
        described.
    by
        The tool or script that ran it.
    note
        One sentence, for example the axes of the clamp.
    """

    title: str
    source: Literal["declared", "unknown"] = "declared"
    by: str | None = None
    note: str | None = None

    @property
    def text(self) -> str:
        """``made before the tool: <title> (<by>)``, with ``source unknown`` when it is."""
        who = "source unknown" if self.source == "unknown" else self.by
        return f"made before the tool: {self.title}" + (f" ({who})" if who else "")


class _NodeBase(_Model):
    id: str
    type: str | None = None
    concept: str | None = None
    label: str | None = None
    short: str | None = None
    description: str | None = None
    notes: list[str] = Field(default_factory=list)
    caveats: list[Line] = Field(default_factory=list)
    code: CodeRef | None = None
    config: list[ConfigRef] = Field(default_factory=list)
    stage: str | None = None
    group: str | None = None
    group_title: str | None = None
    level: Level | None = None
    view: ViewHints | None = None
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator("group")
    @classmethod
    def _valid_group(cls, value: str | None) -> str | None:
        if value is not None and not _FUNCTION_GROUP.match(value):
            raise ValueError(
                f"group {value!r} is not a function group number. Use '<n>.0', for example '2.0'"
            )
        return value

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _check_id(value, "node id")

    @field_validator("type")
    @classmethod
    def _valid_type(cls, value: str | None) -> str | None:
        return None if value is None else _check_id(value, "node type")

    @field_validator("concept")
    @classmethod
    def _valid_concept(cls, value: str | None) -> str | None:
        if value is not None and not _CONCEPT.match(value):
            raise ValueError(
                f"concept {value!r} is not a vocabulary id. Use lower-case letters, digits "
                f"and '-', for example 'raster' or 'sparse-matrix'"
            )
        return value

    @field_validator("caveats")
    @classmethod
    def _caveat_lines(cls, value: list[str]) -> list[str]:
        return _check_lines(value)

    @property
    def title(self) -> str:
        """Label to print. Falls back to the id."""
        return self.label or self.id

    @property
    def short_title(self) -> str:
        """Short label for compact nodes."""
        return self.short or self.title


class _WithDims(_NodeBase):
    dims: list[str] | None = None
    sizes: dict[str, Size | None] = Field(default_factory=dict)
    symbol: str | None = Field(default=None, max_length=SYMBOL_LIMIT)
    variables: dict[str, VariableSpec] = Field(default_factory=dict)
    produced_by: list[ProducerSpec] = Field(default_factory=list)

    @field_validator("variables", mode="before")
    @classmethod
    def _variable_list(cls, value: Any) -> Any:
        if isinstance(value, (list, tuple)):
            names = [str(v) for v in value]
            twice = sorted({n for n in names if names.count(n) > 1})
            if twice:
                raise ValueError(f"{', '.join(repr(n) for n in twice)} is listed twice")
            return {name: {} for name in names}
        if isinstance(value, dict):
            return {k: ({} if v is None else v) for k, v in value.items()}
        return value

    @model_serializer(mode="wrap")
    def _variables_compact(self, handler: Any) -> Any:
        """Write ``variables`` as a plain list of names when no variable carries a field."""
        data = handler(self)
        variables = data.get("variables") if isinstance(data, dict) else None
        if (
            isinstance(variables, dict)
            and variables
            and all(
                isinstance(v, dict) and all(x is None for x in v.values())
                for v in variables.values()
            )
        ):
            data["variables"] = list(variables)
        return data

    @model_validator(mode="after")
    def _dims_ok(self) -> _WithDims:
        if self.dims is not None:
            _check_dims(self.dims, f"node {self.id!r}: dims")
        unknown = set(self.sizes) - set(self.dims or [])
        if unknown:
            raise ValueError(
                f"node {self.id!r}: sizes names {sorted(unknown)}, which is not in dims"
            )
        for name in self.variables:
            if not _DIM.match(name):
                raise ValueError(f"node {self.id!r}: variables: {name!r} is not a valid name")
        clash = [name for name in self.variables if name in (self.dims or [])]
        if clash:
            raise ValueError(
                f"node {self.id!r}: {', '.join(repr(n) for n in clash)} is both a dimension "
                f"and a variable. Dimensions and variables share one name space per node. "
                f"Rename the variable"
            )
        return self


class DataNode(_WithDims):
    """An array, a table, a matrix or a file.

    Attributes
    ----------
    dims
        Dimension names in order. ``None`` means the dimensions are taken from
        the operation that produces the node, or are unknown.
    sizes
        Sizes for this node only. They override the flow-wide sizes.
    glyph
        Name of a registered glyph, for example ``tensor``, ``matrix`` or ``table``.
        ``None`` takes the glyph of the node type, then ``tensor``.
    normalization
        For weight matrices. ``per_source`` means the weights of each source sum
        to one. ``per_destination`` means the weights of each destination sum to one.
    storage
        Where the data lives: tier, path and retention. Optional.
    symbol
        Name of the object in notation, for example ``W``. New in 0.3.
    variables
        Names of the variables the node holds, or name to ``{dtype, units, label,
        symbol}``. Dimensions and variables share one name space. New in 0.3.
    """

    kind: Literal["data"] = "data"
    glyph: str | None = None
    format: str | None = None
    units: str | None = None
    dtype: str | None = None
    normalization: Literal["per_source", "per_destination"] | None = None
    storage: StorageSpec | None = None


class OpNode(_NodeBase):
    """An operation that turns inputs into an output.

    Attributes
    ----------
    symbol
        Operator symbol, for example ``Σ``, ``μ``, ``Q``, ``f``, ``Δ``, ``⋈``, or
        notation such as ``\\sum_r``. At most 120 characters (12 before 0.3).
    op
        Kind of operation in words, for example ``weighted contraction``.
    transform
        The change of dimensions.
    formula
        One line of notation, a list of lines, or a definition by cases
        (:class:`FormulaCases`). The list and the cases are new in 0.3.
    exec
        How the operation runs: engine, job array, resources, container. Optional.
        It describes execution. Nothing is ever run.
    needs
        Conditions the operation needs, each one line of notation or words.
        New in 0.3.
    needs_normalization
        The normalization the operation needs from its weights input:
        ``per_source`` or ``per_destination``. Resolve compares it with the
        ``normalization`` of each data input. New in 0.3.
    commutes
        Whether the operation commutes with a weighted sum over another axis:
        ``yes`` without condition, ``no``, ``when`` the listed ``conditions`` hold,
        or ``unknown``. It wins over the concept's property. New in 0.6.
    conditions
        Ids of the conditions of the vocabulary under which it commutes. Only with
        ``commutes: when``. New in 0.6.
    couples
        Dimensions an opaque operation couples: each output cell may depend on
        every input cell along them, as in a market model. New in 0.6.
    """

    kind: Literal["op"] = "op"
    symbol: str | None = Field(default=None, max_length=SYMBOL_LIMIT)
    op: str | None = None
    transform: Transform = Field(default_factory=Transform)
    formula: Formula | None = None
    exec: ExecSpec | None = None
    needs: list[Line] = Field(default_factory=list)
    needs_normalization: Literal["per_source", "per_destination"] | None = None
    commutes: Literal["yes", "no", "when", "unknown"] | None = None
    conditions: list[str] = Field(default_factory=list)
    couples: list[str] = Field(default_factory=list)

    @field_validator("needs")
    @classmethod
    def _need_lines(cls, value: list[str]) -> list[str]:
        return _check_lines(value)

    @field_validator("conditions")
    @classmethod
    def _known_conditions(cls, value: list[str]) -> list[str]:
        from okasa.vocab import conditions

        known = conditions()
        unknown = [c for c in value if c not in known]
        if unknown:
            raise ValueError(
                f"condition {unknown[0]!r} is not in the vocabulary. Use one of {', '.join(known)}"
            )
        return value

    @model_validator(mode="after")
    def _conditions_need_when(self) -> OpNode:
        if self.conditions and self.commutes != "when":
            raise ValueError(
                f"node {self.id!r}: conditions need commutes: when, not {self.commutes!r}"
            )
        if self.commutes == "when" and not self.conditions:
            raise ValueError(f"node {self.id!r}: commutes: when needs at least one condition")
        return self

    @property
    def formula_lines(self) -> tuple[str, ...]:
        """The formula as plain text lines. Empty without a formula."""
        if self.formula is None:
            return ()
        if isinstance(self.formula, str):
            return (self.formula,)
        if isinstance(self.formula, FormulaCases):
            return self.formula.lines()
        return tuple(self.formula)


class ExternalNode(_WithDims):
    """Code or a service outside the described repository. Its inside is not shown.

    ``symbol`` and ``variables`` are as on :class:`DataNode`.
    """

    kind: Literal["external"] = "external"
    system: str | None = None
    exec: ExecSpec | None = None


Node = Annotated[DataNode | OpNode | ExternalNode, Field(discriminator="kind")]


class Edge(_Model):
    """A connection from one node to another.

    Attributes
    ----------
    kind
        ``data`` carries an array. ``control`` orders steps. ``reference`` points
        to related material.
    port
        Role of the input at the target, for example ``weights``. Shaped like an
        id, so the key of an edge never holds a space.
    dependency
        Scheduler condition, for example ``afterok``: the target starts only
        after the source ended well. Allowed on ``control`` and ``data`` edges,
        not on ``reference`` edges. Both ends must be operations or external nodes.
    """

    source: str
    target: str
    kind: Literal["data", "control", "reference"] = "data"
    port: str | None = None
    label: str | None = None
    dependency: Dependency | None = None

    @field_validator("port")
    @classmethod
    def _port_is_an_id(cls, value: str | None) -> str | None:
        return value if value is None else _check_id(value, "port")

    @model_validator(mode="after")
    def _dependency_on_control(self) -> Edge:
        if self.dependency is not None and self.kind == "reference":
            raise ValueError(
                f"edge {self.key!r}: dependency {self.dependency!r} needs kind 'control' or "
                f"'data', not 'reference'"
            )
        return self

    @property
    def key(self) -> str:
        """Stable identifier of the edge."""
        base = f"{self.source}->{self.target}"
        return f"{base}:{self.port}" if self.port else base


class Group(_Model):
    """A set of nodes with a meaning.

    Attributes
    ----------
    kind
        ``stage`` is a phase of the pipeline. ``each_of`` members all run, for
        example one branch per administrative level. ``one_of`` members are
        alternatives and only one is used, for example DSCIM recipes.
    default
        For ``one_of``: the member that linear layouts follow.
    tag
        Short marker, for example a panel letter.
    """

    id: str
    kind: Literal["stage", "each_of", "one_of"]
    label: str | None = None
    sublabel: str | None = None
    members: list[str] = Field(min_length=1)
    default: str | None = None
    tag: str | None = None

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _check_id(value, "group id")

    @model_validator(mode="after")
    def _members_ok(self) -> Group:
        if len(set(self.members)) != len(self.members):
            raise ValueError(f"group {self.id!r}: a member is listed twice")
        if self.default is not None:
            if self.kind != "one_of":
                raise ValueError(f"group {self.id!r}: only one_of groups have a default")
            if self.default not in self.members:
                raise ValueError(
                    f"group {self.id!r}: default {self.default!r} is not one of its members"
                )
        return self


def _find_cycle(nodes: list[str], edges: list[tuple[str, str]]) -> list[str] | None:
    """Return one cycle as a list of node ids, or None when the graph is acyclic."""
    out: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in edges:
        out[a].append(b)
    state: dict[str, int] = dict.fromkeys(nodes, 0)  # 0 new, 1 on the path, 2 done
    for start in nodes:
        if state[start]:
            continue
        path: list[str] = [start]
        cursors: list[int] = [0]
        state[start] = 1
        while path:
            node = path[-1]
            if cursors[-1] < len(out[node]):
                target = out[node][cursors[-1]]
                cursors[-1] += 1
                if state[target] == 1:
                    return [*path[path.index(target) :], target]
                if state[target] == 0:
                    state[target] = 1
                    path.append(target)
                    cursors.append(0)
            else:
                state[node] = 2
                path.pop()
                cursors.pop()
    return None


def _normalize_graph(data: Any) -> Any:
    """Turn the ``inputs`` shorthand on nodes into explicit edges.

    Nodes without a ``kind`` are data nodes.
    """
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        return data
    data = dict(data)
    edges = list(data.get("edges") or [])
    nodes = []
    for raw in data["nodes"]:
        if isinstance(raw, dict):
            raw = dict(raw)
            raw.setdefault("kind", "data")
            for source in raw.pop("inputs", None) or []:
                if isinstance(source, dict):
                    edges.append({**source, "target": raw.get("id")})
                else:
                    edges.append({"source": source, "target": raw.get("id")})
        nodes.append(raw)
    data["nodes"] = nodes
    data["edges"] = edges
    return data


def _validate_graph(owner: str, nodes: list[Any], edges: list[Edge], groups: list[Group]) -> None:
    ids = [n.id for n in nodes]
    seen: set[str] = set()
    for node_id in ids:
        if node_id in seen:
            raise ValueError(f"{owner}: duplicate node id {node_id!r}")
        seen.add(node_id)
    keys: set[str] = set()
    kinds = {n.id: n.kind for n in nodes}
    for edge in edges:
        for end, name in ((edge.source, "source"), (edge.target, "target")):
            if end not in seen:
                raise ValueError(f"{owner}: edge {edge.key!r} has unknown {name} node {end!r}")
        if edge.source == edge.target:
            raise ValueError(f"{owner}: edge {edge.key!r} connects node {edge.source!r} to itself")
        if edge.key in keys:
            raise ValueError(
                f"{owner}: duplicate edge {edge.key!r}. Give the edges different ports"
            )
        keys.add(edge.key)
        if edge.dependency is not None:
            for end in (edge.source, edge.target):
                if kinds[end] == "data":
                    raise ValueError(
                        f"{owner}: edge {edge.key!r} has dependency {edge.dependency!r}, "
                        f"but {end!r} is a data node. Only operations and external nodes "
                        f"can depend on each other"
                    )
    # reference edges point to related material. They do not order the graph.
    cycle = _find_cycle(ids, [(e.source, e.target) for e in edges if e.kind != "reference"])
    if cycle:
        raise ValueError(f"{owner}: the graph has a cycle: {' -> '.join(cycle)}")
    group_ids: set[str] = set()
    staged: dict[str, str] = {}
    for group in groups:
        if group.id in group_ids or group.id in seen:
            raise ValueError(f"{owner}: duplicate id {group.id!r} (groups and nodes share ids)")
        group_ids.add(group.id)
        for member in group.members:
            if member not in seen:
                raise ValueError(f"{owner}: group {group.id!r} has unknown member {member!r}")
            if group.kind == "stage":
                if member in staged:
                    raise ValueError(
                        f"{owner}: node {member!r} is in two stage groups "
                        f"({staged[member]!r} and {group.id!r})"
                    )
                staged[member] = group.id


class _Document(_Model):
    schema_version: str = BASE_SCHEMA_VERSION
    id: str
    title: str = Field(min_length=1)
    subtitle: str | None = None
    description: str | None = None
    provenance: Provenance | None = None
    schematic: bool = True
    dimensions: dict[str, DimensionSpec] = Field(default_factory=dict)
    roles: dict[str, Role] = Field(default_factory=dict)
    node_types: dict[str, NodeTypeSpec] = Field(default_factory=dict)
    notation: list[str] = Field(default_factory=list)
    symbols: list[SymbolSpec] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _check_id(value, "id")

    @field_validator("schema_version")
    @classmethod
    def _known_version(cls, value: str) -> str:
        key = version_key(value)
        if key not in {version_key(v) for v in READABLE_VERSIONS}:
            readable = ", ".join(repr(v) for v in READABLE_VERSIONS[:-1])
            raise ValueError(
                f"schema_version {value!r} is not supported. This build reads {readable} "
                f"and {READABLE_VERSIONS[-1]!r}. Upgrade okasa to read a newer spec"
            )
        return value

    @field_validator("symbols")
    @classmethod
    def _unique_symbols(cls, value: list[SymbolSpec]) -> list[SymbolSpec]:
        seen: set[str] = set()
        for item in value:
            if item.symbol in seen:
                raise ValueError(f"{item.symbol!r} is listed twice")
            seen.add(item.symbol)
        return value

    @model_validator(mode="after")
    def _fields_of_version(self) -> _Document:
        newer = _newer_fields(self, self.schema_version)
        if newer and "schema_version" not in self.model_fields_set:
            # A document that states no version gets the lowest one that holds its fields.
            wanted = max((since for _, since in newer), key=version_key)
            object.__setattr__(self, "schema_version", wanted)
            return self
        if newer:
            paths = [path for path, _ in newer]
            names = paths[0] if len(paths) == 1 else ", ".join(paths[:-1]) + f" and {paths[-1]}"
            them = "it" if len(paths) == 1 else "them"
            wanted = max((since for _, since in newer), key=version_key)
            raise ValueError(
                f"schema_version {self.schema_version!r} does not have {names}. "
                f"Set schema_version: {wanted!r} to use {them}"
            )
        return self

    @field_validator("dimensions", mode="before")
    @classmethod
    def _dimension_shorthand(cls, value: Any) -> Any:
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for name, spec in value.items():
                if spec is None:
                    out[name] = {}
                elif isinstance(spec, int) and not isinstance(spec, bool):
                    out[name] = {"size": spec}
                elif isinstance(spec, str):
                    out[name] = {"role": spec}
                else:
                    out[name] = spec
            return out
        return value

    @model_validator(mode="after")
    def _dimension_names(self) -> _Document:
        _check_dims(list(self.dimensions), "dimensions")
        _check_dims(list(self.roles), "roles")
        for name in self.node_types:
            _check_id(name, "node type")
        return self


class FlowSpec(_Document):
    """One pipeline, described once.

    Nodes may carry an ``inputs`` list as shorthand. It is turned into edges
    when the spec is read.

    ``notes`` are printed in full detail only. ``caveats`` are printed by every
    layout in every detail level. Use them for statements that keep a figure
    honest, for example "not found in the source at this commit".
    """

    kind: Literal["flow"] = "flow"
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    groups: list[Group] = Field(default_factory=list)
    main_path: list[str] | None = None
    layout_hints: LayoutHints | None = None

    @model_validator(mode="before")
    @classmethod
    def _inputs_shorthand(cls, data: Any) -> Any:
        return _normalize_graph(data)

    @model_validator(mode="after")
    def _graph_ok(self) -> FlowSpec:
        _validate_graph(f"flow {self.id!r}", self.nodes, self.edges, self.groups)
        ids = {n.id for n in self.nodes}
        path = self.main_path or []
        for node_id in path:
            if node_id not in ids:
                raise ValueError(f"flow {self.id!r}: main_path has unknown node {node_id!r}")
        linked = {(e.source, e.target) for e in self.edges}
        for a, b in itertools.pairwise(path):
            if (a, b) not in linked:
                raise ValueError(f"flow {self.id!r}: main_path has no edge from {a!r} to {b!r}")
        if self.layout_hints is not None:
            unknown = [n for n in self.layout_hints.positions if n not in ids]
            if unknown:
                raise ValueError(
                    f"flow {self.id!r}: layout_hints.positions names unknown node "
                    f"{', '.join(repr(n) for n in unknown)}. Nodes: "
                    f"{', '.join(n.id for n in self.nodes) or 'none'}"
                )
        return self

    def node(self, node_id: str) -> DataNode | OpNode | ExternalNode:
        """Return the node with this id."""
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(f"flow {self.id!r} has no node {node_id!r}")


class StageSpec(_Model):
    """One shared column of a variant set, for example "DF coefficients"."""

    id: str
    label: str | None = None

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _check_id(value, "stage id")

    @property
    def title(self) -> str:
        """Label to print. Falls back to the id."""
        return self.label or self.id


class Variant(_Model):
    """One variant of the pipeline. Data nodes name their ``stage``."""

    id: str
    label: str | None = None
    note: str | None = None
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    groups: list[Group] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _check_id(value, "variant id")

    @model_validator(mode="before")
    @classmethod
    def _inputs_shorthand(cls, data: Any) -> Any:
        return _normalize_graph(data)

    @model_validator(mode="after")
    def _graph_ok(self) -> Variant:
        _validate_graph(f"variant {self.id!r}", self.nodes, self.edges, self.groups)
        return self

    @property
    def title(self) -> str:
        """Label to print. Falls back to the id."""
        return self.label or self.id


class VariantSetSpec(_Document):
    """Variants of one pipeline, aligned by shared stages.

    Attributes
    ----------
    stages
        Ordered columns that every variant shares.
    baseline
        Variant that the others are compared with. The first one by default.
    """

    kind: Literal["variants"] = "variants"
    stages: list[StageSpec] = Field(min_length=1)
    baseline: str | None = None
    variants: list[Variant] = Field(min_length=1)

    @model_validator(mode="after")
    def _aligned(self) -> VariantSetSpec:
        stage_ids = [s.id for s in self.stages]
        if len(set(stage_ids)) != len(stage_ids):
            raise ValueError(f"variant set {self.id!r}: duplicate stage id")
        variant_ids = [v.id for v in self.variants]
        if len(set(variant_ids)) != len(variant_ids):
            raise ValueError(f"variant set {self.id!r}: duplicate variant id")
        if self.baseline is not None and self.baseline not in variant_ids:
            raise ValueError(
                f"variant set {self.id!r}: baseline {self.baseline!r} is not a variant id"
            )
        for variant in self.variants:
            used: dict[str, str] = {}
            for node in variant.nodes:
                if node.stage is None:
                    continue
                if node.stage not in stage_ids:
                    raise ValueError(
                        f"variant {variant.id!r}: node {node.id!r} names unknown stage "
                        f"{node.stage!r}"
                    )
                if node.kind == "data":
                    if node.stage in used:
                        raise ValueError(
                            f"variant {variant.id!r}: stage {node.stage!r} has two data nodes "
                            f"({used[node.stage]!r} and {node.id!r})"
                        )
                    used[node.stage] = node.id
        return self

    @property
    def baseline_id(self) -> str:
        """Id of the baseline variant."""
        return self.baseline or self.variants[0].id

    def variant(self, variant_id: str) -> Variant:
        """Return the variant with this id."""
        for variant in self.variants:
            if variant.id == variant_id:
                return variant
        raise KeyError(f"variant set {self.id!r} has no variant {variant_id!r}")

    def flow(self, variant_id: str) -> FlowSpec:
        """Return one variant as a stand-alone flow spec."""
        variant = self.variant(variant_id)
        return FlowSpec(
            schema_version=self.schema_version,
            id=f"{self.id}.{variant.id}",
            title=f"{self.title} · {variant.title}",
            subtitle=variant.note,
            provenance=self.provenance,
            schematic=self.schematic,
            dimensions=self.dimensions,
            roles=self.roles,
            node_types=self.node_types,
            symbols=self.symbols,
            notes=self.notes,
            caveats=self.caveats,
            nodes=variant.nodes,
            edges=variant.edges,
            groups=variant.groups,
        )


# ---------------------------------------------------------------- versions

_Used = Callable[[Any], bool]


def _icon_set(view: ViewHints | None) -> bool:
    return view is not None and view.icon is not None


def _formula_v03(node: Any) -> bool:
    return (
        isinstance(node, OpNode) and node.formula is not None and not isinstance(node.formula, str)
    )


def _long_symbol(node: Any) -> bool:
    return isinstance(node, OpNode) and node.symbol is not None and len(node.symbol) > _SYMBOL_V02


#: Node fields by the spec version that added them. A field is used
#: when its value differs from the default, which is also when it is saved.
_NODE_FIELDS: tuple[tuple[str, str, _Used], ...] = (
    ("concept", "0.3", lambda n: n.concept is not None),
    ("group", "0.5", lambda n: n.group is not None),
    ("group_title", "0.5", lambda n: n.group_title is not None),
    ("level", "0.5", lambda n: n.level is not None),
    ("caveats", "0.3", lambda n: bool(n.caveats)),
    ("config", "0.3", lambda n: bool(n.config)),
    ("view.icon", "0.3", lambda n: _icon_set(n.view)),
    ("symbol", "0.3", lambda n: isinstance(n, _WithDims) and n.symbol is not None),
    ("variables", "0.3", lambda n: isinstance(n, _WithDims) and bool(n.variables)),
    ("needs", "0.3", lambda n: isinstance(n, OpNode) and bool(n.needs)),
    (
        "needs_normalization",
        "0.3",
        lambda n: isinstance(n, OpNode) and n.needs_normalization is not None,
    ),
    ("formula (a list or cases)", "0.3", _formula_v03),
    ("commutes", "0.6", lambda n: isinstance(n, OpNode) and n.commutes is not None),
    ("conditions", "0.6", lambda n: isinstance(n, OpNode) and bool(n.conditions)),
    ("couples", "0.6", lambda n: isinstance(n, OpNode) and bool(n.couples)),
    ("transform.broadcast", "0.6", lambda n: isinstance(n, OpNode) and bool(n.transform.broadcast)),
    ("transform.select_by", "0.6", lambda n: isinstance(n, OpNode) and bool(n.transform.select_by)),
    ("transform.overlap", "0.6", lambda n: isinstance(n, OpNode) and n.transform.overlap),
    ("produced_by", "0.6", lambda n: isinstance(n, _WithDims) and bool(n.produced_by)),
    (f"symbol (more than {_SYMBOL_V02} characters)", "0.3", _long_symbol),
)

#: Document fields by the spec version that added them.
_DOCUMENT_FIELDS: tuple[tuple[str, str, _Used], ...] = (
    ("symbols", "0.3", lambda d: bool(d.symbols)),
    ("layout_hints", "0.3", lambda d: getattr(d, "layout_hints", None) is not None),
)

#: Every versioned field by where it sits, with the version that added it.
FIELDS_SINCE: dict[str, str] = {
    **{name: since for name, since, _ in _DOCUMENT_FIELDS},
    "dimensions.<name>.dtype": "0.3",
    "dimensions.<name>.size_source": "0.3",
    "dimensions.<name>.ragged_over": "0.6",
    "node_types.<name>.icon": "0.3",
    **{f"nodes[].{name}": since for name, since, _ in _NODE_FIELDS},
}


def _newer_fields(doc: _Document, version: str) -> list[tuple[str, str]]:
    """Return ``(path, version)`` of every used field newer than ``version``."""
    ours = version_key(version)
    found: list[tuple[str, str]] = []
    for name, since, used in _DOCUMENT_FIELDS:
        if version_key(since) > ours and used(doc):
            found.append((name, since))
    if version_key("0.3") > ours:
        for name, dim in doc.dimensions.items():
            set_fields = [field for field in ("dtype", "size_source") if getattr(dim, field)]
            found += [(f"dimensions.{name}.{field}", "0.3") for field in set_fields]
        found += [(f"node_types.{k}.icon", "0.3") for k, t in doc.node_types.items() if t.icon]
    if version_key("0.6") > ours:
        found += [
            (f"dimensions.{name}.ragged_over", "0.6")
            for name, dim in doc.dimensions.items()
            if dim.ragged_over
        ]
    groups: list[tuple[str, list[Any]]] = []
    if isinstance(doc, FlowSpec):
        groups.append(("", list(doc.nodes)))
    elif isinstance(doc, VariantSetSpec):
        groups += [
            (f"variants[{i}] (id {v.id!r}).", list(v.nodes)) for i, v in enumerate(doc.variants)
        ]
    for prefix, nodes in groups:
        for index, node in enumerate(nodes):
            where = f"{prefix}nodes[{index}] (id {node.id!r})"
            for name, since, used in _NODE_FIELDS:
                if version_key(since) > ours and used(node):
                    found.append((f"{where}.{name}", since))
    return found


def fields_newer_than(doc: FlowSpec | VariantSetSpec, version: str) -> list[str]:
    """Return the paths of the fields a document uses that ``version`` does not have.

    A field is used when its value differs from its default.

    Parameters
    ----------
    doc
        A validated document.
    version
        A spec version such as ``"0.2"``.
    """
    return [path for path, _ in _newer_fields(doc, version)]
