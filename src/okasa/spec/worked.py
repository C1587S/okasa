"""The ``worked-example`` document: arrays of toy values, checked and drawn as cell grids.

A worked example is its own document kind, not a block on a flow spec. It has no
nodes and no edges. Values are decimal text.
The model keeps the text the author wrote, so ``"0.50"`` prints ``0.50``. Every
result array is declared and checked by :mod:`okasa.worked`.

``illustrates`` names the step of a flow spec that the example explains. It is
text only. okasa does not resolve it or check it against a spec.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from okasa.roles import Role
from okasa.spec.io import SpecError

__all__ = [
    "LIMIT_CELLS",
    "LIMIT_CHARS",
    "LIMIT_DIMS",
    "LIMIT_MULTIPLES",
    "WORKED_SCHEMA_VERSION",
    "Agree",
    "Differ",
    "Highlight",
    "Illustrates",
    "Nonnegative",
    "Row",
    "SameTotal",
    "Square",
    "Squares",
    "SumsTo",
    "WorkedArray",
    "WorkedDimension",
    "WorkedResult",
    "WorkedSpec",
    "dumps_worked",
    "load_worked",
    "loads_worked",
    "worked_from_dict",
    "worked_schema",
]

WORKED_SCHEMA_VERSION = "0.1"

#: Largest grid, in rows and in columns.
LIMIT_CELLS = 12
#: Most dimensions of one array. The third is drawn as small multiples.
LIMIT_DIMS = 3
#: Most small multiples, the labels of the third dimension.
LIMIT_MULTIPLES = 4
#: Most characters of one value.
LIMIT_CHARS = 6
#: Most arrays in a row, and most squares.
LIMIT_ARRAYS = 8
LIMIT_SQUARES = 2
#: Longest code line.
LIMIT_CODE = 72

_TOY = "A worked example holds toy values"
CELLS_MESSAGE = (
    f"{_TOY}: at most {LIMIT_CELLS} × {LIMIT_CELLS} cells per grid. Use the data layouts for data."
)
DIMS_MESSAGE = (
    f"{_TOY}: at most {LIMIT_DIMS} dimensions per array, the third as at most "
    f"{LIMIT_MULTIPLES} small multiples. Use the data layouts for data."
)
CHARS_MESSAGE = (
    f"{_TOY}: at most {LIMIT_CHARS} characters per value. Use the data layouts for data."
)

_DECIMAL = re.compile(r"^-?\d+(\.\d+)?$")
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def value_text(raw: Any, where: str = "value") -> str:
    """Return the decimal text of a value: the text as written, or the digits of a number.

    A string keeps its digits. An integer or a float is written in plain decimal form,
    without an exponent. A YAML float loses trailing zeros, so quote a value whose zeros
    matter.
    """
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        raise ValueError(f"{where} {raw!r} is not a number or a quoted decimal")
    if isinstance(raw, float):
        if raw != raw or raw in (float("inf"), float("-inf")):
            raise ValueError(f"{where} {raw!r} is not a finite number")
        text = format(Decimal(repr(raw)), "f")
    else:
        text = str(raw).strip()
    if not _DECIMAL.match(text):
        raise ValueError(f'{where} {raw!r} is not a decimal such as 2, -1.5 or "0.50"')
    return text


class Illustrates(_Model):
    """The step of a flow spec that the example explains. Text only. Not checked."""

    spec: str
    step: str


class WorkedDimension(_Model):
    """One index. Its letter is the key in ``dimensions``."""

    name: str
    role: Role = "other"
    labels: list[str] = Field(min_length=1)

    @field_validator("labels", mode="before")
    @classmethod
    def _labels_are_text(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [
                str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v
                for v in value
            ]
        return value

    @model_validator(mode="after")
    def _unique(self) -> WorkedDimension:
        if len(set(self.labels)) != len(self.labels):
            raise ValueError(f"labels of {self.name!r} are not unique")
        return self


class WorkedResult(_Model):
    """The operation that makes an array from declared arrays.

    ``op`` is free text, so that an operation outside the list of the evaluator is
    drawn with ``?`` cells and not refused. ``multiply`` and ``divide`` take ``input``
    and ``other`` and no ``over``.
    """

    op: str
    input: str | None = None
    weights: str | None = None
    other: str | None = None
    over: str | None = None
    q: Any = None
    method: str | None = None

    @field_validator("q", mode="before")
    @classmethod
    def _q_is_text(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, list):
            return [value_text(v, "q") for v in value]
        return value_text(value, "q")


def _flatten(raw: Any, depth: int, where: str) -> Any:
    """Convert nested lists of values to nested lists of text, ``depth`` levels deep."""
    if depth == 0:
        return value_text(raw, where)
    if not isinstance(raw, list):
        raise ValueError(f"{where} needs {depth} nested list{'s' if depth > 1 else ''}")
    return [_flatten(item, depth - 1, f"{where}[{i}]") for i, item in enumerate(raw)]


class WorkedArray(_Model):
    """An array of toy values, in the order of ``dims``.

    ``values`` are nested lists of numbers or quoted decimals. With ``result`` they are
    the declared result, and okasa checks them against the computation.
    """

    name: str = ""
    symbol: str | None = None
    dims: list[str] = Field(default_factory=list)
    quantity: str | None = None
    values: Any
    result: WorkedResult | None = None

    @field_validator("values", mode="before")
    @classmethod
    def _text_values(cls, value: Any, info: ValidationInfo) -> Any:
        dims = info.data.get("dims")
        if dims is None:
            return value  # the dims are invalid. That error is reported
        return _flatten(value, len(dims), "values")


class SumsTo(_Model):
    """Every slice of ``array`` sums to ``value`` over ``over``."""

    kind: Literal["sums_to"]
    array: str
    over: str
    value: Any
    note: str = ""

    @field_validator("value", mode="before")
    @classmethod
    def _text(cls, value: Any) -> Any:
        return value_text(value, "value")


class Nonnegative(_Model):
    """No value of ``array`` is below 0."""

    kind: Literal["nonnegative"]
    array: str
    note: str = ""


class SameTotal(_Model):
    """The totals of two arrays agree for each label of ``keep``.

    Without ``keep``, or with an empty one, the totals of the whole arrays agree.
    """

    kind: Literal["same_total"]
    arrays: tuple[str, str]
    keep: list[str] = Field(default_factory=list)
    note: str = ""


class Agree(_Model):
    """Two results are equal."""

    kind: Literal["agree"]
    arrays: tuple[str, str]
    note: str = ""


class Differ(_Model):
    """Two results are not equal."""

    kind: Literal["differ"]
    arrays: tuple[str, str]
    note: str = ""


Invariant = Annotated[
    SumsTo | Nonnegative | SameTotal | Agree | Differ, Field(discriminator="kind")
]


class Row(_Model):
    """Arrays left to right, wrapped to the width."""

    kind: Literal["row"]
    order: list[str] = Field(min_length=1)


class Square(_Model):
    """One commutative square.

    The input is at the top left, its total at the top right, the summary of the input
    at the bottom left. The bottom right holds two results: ``sum_first`` is the result of
    the top path, and ``summary_first`` the result of the left path.
    """

    title: str = ""
    input: str
    total: str
    summary: str
    sum_first: str
    summary_first: str


class Squares(_Model):
    """One commutative square per operation, side by side, stacked when narrow."""

    kind: Literal["squares"]
    squares: list[Square] = Field(min_length=1)


Arrange = Annotated[Row | Squares, Field(discriminator="kind")]


class Highlight(_Model):
    """The cell the note explains. ``cell`` maps a dimension letter to a label.

    The note is prose. It may hold no number other than a declared label.
    """

    array: str
    cell: dict[str, str] = Field(default_factory=dict)
    note: str = ""

    @field_validator("cell", mode="before")
    @classmethod
    def _cell_text(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return {str(k): str(v) for k, v in value.items()}
        return value


class WorkedSpec(_Model):
    """A worked example: dimensions, arrays, invariants and how to arrange them."""

    schema_version: Literal["0.1"] = WORKED_SCHEMA_VERSION  # type: ignore[assignment]
    kind: Literal["worked-example"] = "worked-example"
    id: str
    title: str
    subtitle: str = ""
    illustrates: Illustrates | None = None
    dimensions: dict[str, WorkedDimension]
    arrays: dict[str, WorkedArray] = Field(min_length=1)
    invariants: list[Invariant] = Field(default_factory=list)
    arrange: Arrange | None = None
    highlight: Highlight | None = None
    code: str | None = None
    caption: str = ""

    @field_validator("code")
    @classmethod
    def _one_line(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "\n" in value or len(value) > LIMIT_CODE:
            raise ValueError(f"code is one line of at most {LIMIT_CODE} characters")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> WorkedSpec:
        _check_dimensions(self)
        _check_arrays(self)
        _check_references(self)
        return self

    def labels(self, dim: str) -> list[str]:
        """The labels of a dimension, in order."""
        return self.dimensions[dim].labels

    def shape(self, key: str) -> tuple[int, ...]:
        """The length of each dimension of an array."""
        return tuple(len(self.dimensions[d].labels) for d in self.arrays[key].dims)

    def symbol(self, key: str) -> str:
        """The symbol an array is drawn with. Its key unless ``symbol`` is given."""
        return self.arrays[key].symbol or key

    def declared(self, key: str) -> dict[tuple[int, ...], str]:
        """The declared values of an array, as text by cell index."""
        out: dict[tuple[int, ...], str] = {}
        array = self.arrays[key]

        def walk(raw: Any, index: tuple[int, ...]) -> None:
            if len(index) == len(array.dims):
                out[index] = raw
                return
            for i, item in enumerate(raw):
                walk(item, (*index, i))

        walk(array.values, ())
        return out


def _check_dimensions(spec: WorkedSpec) -> None:
    for letter in spec.dimensions:
        if not _NAME.match(letter):
            raise ValueError(f"dimension letter {letter!r} is not a letter or an identifier")


def _check_arrays(spec: WorkedSpec) -> None:
    for key, array in spec.arrays.items():
        if not _NAME.match(key):
            raise ValueError(f"array key {key!r} is not an identifier")
        if len(array.dims) > LIMIT_DIMS:
            raise ValueError(f"array {key}: {DIMS_MESSAGE}")
        for d in array.dims:
            if d not in spec.dimensions:
                known = ", ".join(spec.dimensions)
                raise ValueError(
                    f"array {key}: dimension {d!r} is not declared. Dimensions: {known}"
                )
        if len(set(array.dims)) != len(array.dims):
            raise ValueError(f"array {key}: dimensions {array.dims} repeat a letter")
        shape = spec.shape(key)
        if len(shape) >= 2 and (shape[0] > LIMIT_CELLS or shape[1] > LIMIT_CELLS):
            raise ValueError(f"array {key}: {shape[0]} × {shape[1]} cells. {CELLS_MESSAGE}")
        if len(shape) == 1 and shape[0] > LIMIT_CELLS:
            raise ValueError(f"array {key}: {shape[0]} × 1 cells. {CELLS_MESSAGE}")
        if len(shape) == 3 and shape[2] > LIMIT_MULTIPLES:
            raise ValueError(f"array {key}: {DIMS_MESSAGE}")
        _check_shape(array.values, shape, f"array {key}: values")
        for text in spec.declared(key).values():
            if len(text) > LIMIT_CHARS:
                raise ValueError(
                    f"array {key}: value {text!r} has {len(text)} characters. {CHARS_MESSAGE}"
                )


def _check_shape(raw: Any, shape: tuple[int, ...], where: str) -> None:
    if not shape:
        return
    if len(raw) != shape[0]:
        raise ValueError(
            f"{where} has {len(raw)} entries where the dimension has {shape[0]} labels"
        )
    for i, item in enumerate(raw):
        _check_shape(item, shape[1:], f"{where}[{i}]")


def _known(spec: WorkedSpec, key: str, where: str) -> None:
    if key not in spec.arrays:
        raise ValueError(
            f"{where}: array {key!r} is not declared. Arrays: {', '.join(spec.arrays)}"
        )


def _check_references(spec: WorkedSpec) -> None:
    for key, array in spec.arrays.items():
        res = array.result
        if res is None:
            continue
        for ref in (res.input, res.weights, res.other):
            if ref is not None:
                _known(spec, ref, f"array {key} result")
                if ref == key:
                    raise ValueError(f"array {key} result: an array cannot be made from itself")
        if res.over is not None and res.over not in spec.dimensions:
            raise ValueError(f"array {key} result: dimension {res.over!r} is not declared")
    for inv in spec.invariants:
        for ref in getattr(inv, "arrays", None) or [inv.array]:  # type: ignore[union-attr]
            _known(spec, ref, f"invariant {inv.kind}")
        for letter in ([inv.over] if isinstance(inv, SumsTo) else []) + (
            inv.keep if isinstance(inv, SameTotal) else []
        ):
            if letter not in spec.dimensions:
                raise ValueError(f"invariant {inv.kind}: dimension {letter!r} is not declared")
    arrange = spec.arrange
    if isinstance(arrange, Row):
        if len(arrange.order) > LIMIT_ARRAYS:
            raise ValueError(
                f"{_TOY}: at most {LIMIT_ARRAYS} arrays in a row. Use the data layouts for data."
            )
        for key in arrange.order:
            _known(spec, key, "arrange")
    elif isinstance(arrange, Squares):
        if len(arrange.squares) > LIMIT_SQUARES:
            raise ValueError(
                f"{_TOY}: at most {LIMIT_SQUARES} squares. Use the data layouts for data."
            )
        for square in arrange.squares:
            for key in (
                square.input,
                square.total,
                square.summary,
                square.sum_first,
                square.summary_first,
            ):
                _known(spec, key, "arrange")
    shown = _drawn(spec)
    if spec.highlight is not None:
        hl = spec.highlight
        _known(spec, hl.array, "highlight")
        if hl.array not in shown:
            raise ValueError(f"highlight: array {hl.array!r} is not in the arrangement")
        dims = spec.arrays[hl.array].dims
        if set(hl.cell) != set(dims):
            raise ValueError(
                f"highlight: cell needs a label for each of {dims}, not {list(hl.cell)}"
            )
        for d, label in hl.cell.items():
            if label not in spec.labels(d):
                raise ValueError(f"highlight: {label!r} is not a label of {d!r}")


def _drawn(spec: WorkedSpec) -> list[str]:
    """The keys of the arrays the figure draws, in order, without repeats."""
    arrange = spec.arrange
    if isinstance(arrange, Row):
        return list(dict.fromkeys(arrange.order))
    if isinstance(arrange, Squares):
        keys = [
            k
            for sq in arrange.squares
            for k in (sq.input, sq.total, sq.summary, sq.sum_first, sq.summary_first)
        ]
        return list(dict.fromkeys(keys))
    return list(spec.arrays)


def drawn_arrays(spec: WorkedSpec) -> list[str]:
    """The keys of the arrays the figure draws. Without ``arrange`` every array, as a row."""
    return _drawn(spec)


# ------------------------------------------------------------------ io


def _where(loc: tuple[Any, ...]) -> str:
    return ".".join(f"[{p}]" if isinstance(p, int) else str(p) for p in loc if p != "") or "spec"


def _worked_error(error: ValidationError, origin: str | None) -> SpecError:
    lines = []
    for item in error.errors():
        message = item["msg"]
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        loc = tuple(
            p
            for p in item["loc"]
            if p
            not in ("sums_to", "nonnegative", "same_total", "agree", "differ", "row", "squares")
        )
        where = _where(loc)
        lines.append(message if where == "spec" else f"{where}: {message}")
    head = f"{origin}: " if origin else ""
    count = len(lines)
    title = "invalid worked example" if count == 1 else f"invalid worked example ({count} problems)"
    return SpecError(f"{head}{title}\n  " + "\n  ".join(lines))


def worked_from_dict(raw: Any, origin: str | None = None) -> WorkedSpec:
    """Validate plain data and return a worked example.

    Raises
    ------
    SpecError
        When the data is not a valid worked example. Unknown keys are errors.
    """
    if not isinstance(raw, dict):
        raise SpecError(f"{origin or 'worked example'}: expected a mapping at the top level")
    try:
        return WorkedSpec.model_validate(raw)
    except ValidationError as error:
        raise _worked_error(error, origin) from None


def loads_worked(text: str, format: str = "yaml", origin: str | None = None) -> WorkedSpec:
    """Parse YAML or JSON text and return a worked example."""
    try:
        raw = json.loads(text) if format == "json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise SpecError(f"{origin or 'worked example'}: cannot parse {format}: {error}") from None
    return worked_from_dict(raw, origin)


def load_worked(path: str | Path) -> WorkedSpec:
    """Read a worked example file. The suffix selects YAML or JSON."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in (".yaml", ".yml", ".json"):
        raise SpecError(f"{path}: unknown format {suffix!r}. Use .yaml, .yml or .json")
    fmt = "json" if suffix == ".json" else "yaml"
    return loads_worked(path.read_text(encoding="utf-8"), fmt, origin=str(path))


def dumps_worked(spec: WorkedSpec, format: str = "yaml") -> str:
    """Serialize a worked example to YAML or JSON text. Values keep their text."""
    body = spec.model_dump(mode="json", exclude_defaults=True)
    for key in ("schema_version", "kind", "id"):
        body.pop(key, None)
    data = {"schema_version": spec.schema_version, "kind": spec.kind, "id": spec.id, **body}
    if format == "json":
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if format in ("yaml", "yml"):
        return yaml.safe_dump(
            data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100
        )
    raise ValueError(f"unknown format {format!r}. Use 'yaml' or 'json'")


def worked_schema() -> dict[str, Any]:
    """Return the JSON Schema of a worked example."""
    schema = WorkedSpec.model_json_schema()
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$comment": f"okasa worked example schema, version {WORKED_SCHEMA_VERSION}",
        **schema,
        "title": "Okasa worked example",
    }
