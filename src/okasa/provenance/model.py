"""The plan document: what a run of a tool does, step by step, as plain data.

A plan is made from a config file by an adapter (``okasa plan``). It is written
as ``plan.json``, embedded in output files by :func:`okasa.provenance.stamp`,
and read back by ``okasa show`` and ``okasa render``. The JSON schema is
:func:`plan_schema`. Paths in a plan are relative, never absolute.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

__all__ = [
    "PLAN_FORMAT",
    "PLAN_FORMAT_VERSION",
    "RESTAMP",
    "Annotations",
    "ConfigRef",
    "Coverage",
    "DimSize",
    "DocumentRecord",
    "Gap",
    "LeafCounts",
    "LeafFormat",
    "LeftOut",
    "LibraryRef",
    "OrderConstraint",
    "Output",
    "Partial",
    "PassRecord",
    "PlanArray",
    "PlanDim",
    "PlanDocument",
    "PlanGroup",
    "Producer",
    "RefusalRecord",
    "Step",
    "Tool",
    "Transform",
    "YearCoverage",
    "plan_schema",
    "producer_text",
    "ragged_text",
]

#: The value of ``format`` in every plan document.
PLAN_FORMAT = "okasa.plan"
#: The version of the plan format. okasa 1.x writes and reads format 1.
PLAN_FORMAT_VERSION = 1
#: The sentence every refusal of a plan of another format ends with.
RESTAMP = "Outputs stamped by pre-1.0 development versions must be stamped again."

Mode = Literal["concept", "inspect"]
TransformKind = Literal["contract-into", "reduce", "introduce", "select", "broadcast"]
#: Whether a step commutes with a weighted sum over another axis.
Commutes = Literal["yes", "no", "when", "unknown"]
#: Kinds of gap. Each one makes a plan incomplete.
GapKind = Literal[
    "unknown-op",
    "unknown-key",
    "not-modelled",
    "upstream",
    "newer-list",
    "unknown-version",
    "invalid-document",
    "conflict",
]
#: Gap kinds of a plan read from a document.
_DOCUMENT_GAPS = frozenset({"unknown-version", "invalid-document", "conflict"})
#: Where a plan comes from: a config file, a dry run (planned) or a manifest (as-run).
Source = Literal["config", "planned", "as-run"]
#: The step fields of a plan read from a document, by field name.
_DOCUMENT_STEP_FIELDS = (
    "n",
    "pass_",
    "unit",
    "dims_in",
    "rows_in",
    "rows_out",
    "params",
    "stated_linear",
    "stated_transforms",
    "meaning",
)


def _refusal(error: BaseException) -> str | None:
    """The sentence of a refused plan format in an error, or None."""
    if isinstance(error, ValidationError):
        for item in error.errors():
            sentence = str(item.get("ctx", {}).get("error", ""))
            if RESTAMP in sentence:
                return sentence.strip()
    for line in str(error).splitlines():
        if RESTAMP in line:
            return line.split("[type=")[0].strip().removeprefix("Value error, ").strip()
    return None


def _plan_like(data: Any) -> bool:
    """True when JSON data names a plan format of any tool version, so a reader refuses it
    with the reason rather than skip it as no plan."""
    return isinstance(data, dict) and str(data.get("format", "")).endswith(".plan")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def ragged_text(over: list[str] | tuple[str, ...]) -> str:
    """``ragged by crop, year`` for a dimension whose length depends on others, else empty."""
    return f"ragged by {', '.join(over)}" if over else ""


class Tool(_Model):
    """The tool whose run the plan describes."""

    name: str = Field(description="Name of the tool, for example cil_regionalization.")
    version: str = Field(description="Version of the tool the adapter follows: a commit or a tag.")
    follows: str = Field(description="The upstream schema the adapter follows, as repo@sha.")
    adapter: str = Field(description="The okasa adapter that read the config.")


class ConfigRef(_Model):
    """A config file the plan was made from."""

    path: str = Field(description="Path of the file, relative.")
    sha256: str = Field(description="Hex SHA-256 of the file's bytes.")
    format: str = Field(description="toml or yaml.")


class PlanDim(_Model):
    """One dimension of the flow."""

    name: str = Field(description="Name of the dimension in the plan.")
    symbol: str | None = Field(None, description="Index letter, as plain text.")
    meaning: str | None = Field(None, description="What the dimension is.")
    role: str = Field("other", description="Semantic role: spatial, time, ensemble and so on.")
    size: int | None = Field(None, description="Length. null when not known in this mode.")
    values: list[str] | None = Field(None, description="Labels the config names, when it does.")
    key: str | None = Field(None, description="The config key that sets the dimension.")
    ragged_over: list[str] = Field(
        default_factory=list,
        description="Dimensions the length depends on. A ragged dimension has no one size.",
    )


class PlanArray(_Model):
    """One array the flow reads, makes or writes."""

    name: str = Field(description="Node id of the array in the plan.")
    symbol: str | None = Field(None, description="Symbol of the array, as plain text.")
    meaning: str | None = Field(None, description="What the array is.")
    dtype: str | None = Field(None, description="Element type, when known.")


class DimSize(_Model):
    """A dimension of an output, with its length."""

    name: str
    size: int | None = Field(None, description="Length, or null when unknown.")
    ragged_over: list[str] = Field(
        default_factory=list,
        description="Dimensions the length depends on. A ragged dimension has no one size.",
    )

    @model_validator(mode="after")
    def _ragged_has_no_size(self) -> DimSize:
        if self.ragged_over and self.size is not None:
            raise ValueError(f"dimension {self.name!r} is ragged, so it has no one size")
        return self

    @property
    def size_text(self) -> str:
        """The size for printing: ``1,024``, ``ragged by crop`` or ``?``."""
        return ragged_text(self.ragged_over) or ("?" if self.size is None else f"{self.size:,}")


class Output(_Model):
    """An array a step makes, and the file it is read from or written to."""

    name: str = Field(description="Node id of the array.")
    symbol: str | None = None
    dims: list[DimSize] = Field(default_factory=list, description="Dimensions in order.")
    dims_unknown: bool = Field(
        False,
        description="True when the config lists no dimensions for the array and states none. "
        "The text view prints ? for its shape.",
    )
    dtype: str | None = None
    bytes: int | None = Field(
        None,
        description="Size in memory: the product of the sizes, or the rows of a table, × itemsize.",
    )
    rows: int | None = Field(
        None, description="Rows of a table file. A long table holds one row per cell it has."
    )
    file: str | None = Field(None, description="Relative path of the file, when there is one.")
    sha256: str | None = Field(None, description="Hex SHA-256 of the file, when it was read.")
    document_sha256: str | None = Field(
        None,
        description="For the load of an input an earlier job wrote: the hex SHA-256 of that "
        "job's document.",
    )


class Transform(_Model):
    """What a step does to one dimension."""

    dim: str = Field(description="The dimension.")
    kind: TransformKind = Field(description="contract-into, reduce, introduce or select.")
    into: str | None = Field(None, description="For contract-into: the dimension it goes into.")
    size: int | None = Field(None, description="For introduce and select: the new length.")
    by: Literal["labels", "data"] | None = Field(
        None, description="For select: labels the config names, or values of data decide."
    )
    decided_by: str | None = Field(
        None, description="For a select by data: the array whose values decide."
    )
    overlap: bool | None = Field(
        None,
        description="For contract-into: true when one cell may fall in two targets, as "
        "overlapping windows do. null means a partition.",
    )


class Producer(_Model):
    """A step that made an input before the tool read it."""

    title: str = Field(description="What the step did, in a few words.")
    source: Literal["declared", "unknown"] = Field(
        description="declared: the author states the step. unknown: a step ran, not described."
    )
    by: str | None = Field(None, description="The tool or script that ran it.")
    note: str | None = Field(None, description="One sentence, for example the bounds of a clip.")


def producer_text(producer: Producer) -> str:
    """``made before the tool: <title> (<by>)``, with ``source unknown`` when it is."""
    who = "source unknown" if producer.source == "unknown" else producer.by
    return f"made before the tool: {producer.title}" + (f" ({who})" if who else "")


class Gap(_Model):
    """Something the run does that the plan does not state correctly."""

    kind: GapKind = Field(
        description="unknown-op, unknown-key, not-modelled, upstream, newer-list, "
        "unknown-version, invalid-document, conflict."
    )
    text: str = Field(description="One sentence that says what is missing.")
    step: str | None = Field(None, description="Id of the step it touches, when there is one.")
    key: str | None = Field(None, description="The config key it comes from, when there is one.")
    cite: str | None = Field(None, description="Where the tool does it: repo@commit:file:line.")


class OrderConstraint(_Model):
    """Two steps of a document whose order must stay, as the document states it."""

    before: str = Field(description="Id of the step that runs first.")
    after: str = Field(description="Id of the step that runs later.")
    reason: str = Field(description="The document's sentence on the property that forces it.")


class LibraryRef(_Model):
    """The library that wrote a document."""

    name: str
    version: str | None = None
    commit: str | None = None


class LeafFormat(_Model):
    """The leaf format a run wrote and read. null when the document does not record it."""

    written: int | None = None
    read: int | None = None


class LeafCounts(_Model):
    """Leaves of the run. null for a count a dry run cannot hold."""

    declared: int | None = None
    excluded: int | None = None
    read: int | None = None
    refused: int | None = None
    written: int | None = None


class PassRecord(_Model):
    """One pass of the job, with what the manifest measured."""

    name: str
    n_workers: int | None = None
    started: str | None = None
    ended: str | None = None
    peak_worker_bytes: int | None = None
    blocks: int | None = None


class RefusalRecord(_Model):
    """A refusal that fired during the run."""

    check: str
    step: str | None = Field(None, description="Id of the step that fired it, when one did.")
    unit: str
    count: int
    reason: str


class YearCoverage(_Model):
    """What the library says of coverage per year."""

    recorded: bool = False
    statement: str | None = None


class LeftOut(_Model):
    """Targets left out of the statistics for one reason."""

    reason: str
    count: int


class Partial(_Model):
    """Targets that rest on part of their weight basis."""

    count: int
    smallest: float | None = None


class Coverage(_Model):
    """What reaches the targets, from a manifest, or one entry a spec states. null is not recorded.

    An entry with ``source`` ``spec`` is stated by hand in ``meta.plan.coverage`` of a spec:
    ``targets`` is then the ``total`` of entries of ``dim`` that enter the step. okasa did not
    measure it.
    """

    step: str | None = Field(None, description="Id of the step, or of the input, it hangs on.")
    basis: str | None = None
    targets: int | None = Field(
        None, description="Targets of the run. For a spec entry, the entries of dim that enter."
    )
    left_out: list[LeftOut] | None = None
    partial: Partial | None = None
    basis_behind: float | None = Field(None, description="A lower bound.")
    weighted: bool = Field(True, description="false when the run applies no weights.")
    dim: str | None = Field(None, description="A spec entry: the dimension that is counted.")
    noun: str | None = Field(None, description="A spec entry: what one entry is called.")
    source: Literal["spec"] | None = Field(
        None, description="spec when a spec states the entry. okasa did not measure it."
    )

    @model_serializer(mode="wrap")
    def _file_form(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A manifest record is written as before. A spec entry leaves its unused fields out."""
        data: dict[str, Any] = handler(self)
        for key in ("dim", "noun", "source"):
            if data.get(key) is None:
                data.pop(key, None)
        if self.source == "spec":
            for key in ("basis", "partial", "basis_behind", "weighted"):
                data.pop(key, None)
        return data


class DocumentRecord(_Model):
    """The document a plan was read from. The root is never stored."""

    kind: Literal["manifest", "dry-run"] | None = None
    schema_version: int | str | None = None
    sha256: str
    path: str
    library: LibraryRef | None = None
    created: str | None = None
    stage: str | None = None
    ops_list_version: int | None = None
    registry_list_version: int | None = None
    contract: str | None = Field(None, description="draft, or the library commit of the copy.")
    include_mean: bool | None = None
    leaf_format: LeafFormat | None = None
    leaves: LeafCounts | None = None
    passes: list[PassRecord] = Field(default_factory=list)
    refusals: list[RefusalRecord] | None = Field(
        None, description="null in a dry run. An empty list says that none fired."
    )
    year_coverage: YearCoverage | None = None


class Step(_Model):
    """One step of the run: a load or an operation that makes data."""

    id: str = Field(description="Node id in the plan.")
    number: str = Field(description="Group and position, for example 2.2.")
    group: int = Field(description="Number of the group of the step.")
    op: str = Field(description="Verb: load, subtract, contract, reduce and so on.")
    title: str = Field(description="Label of the step.")
    formula: str = Field("", description="Compact formula, for example Y = Σr X W.")
    formula_tex: list[str] = Field(
        default_factory=list, description="Full formula lines in the TeX-like notation."
    )
    inputs: list[str] = Field(default_factory=list, description="Arrays the step reads.")
    outputs: list[Output] = Field(default_factory=list, description="Arrays the step makes.")
    transform: list[Transform] = Field(default_factory=list, description="Changes per dimension.")
    linear: bool | None = Field(
        None,
        description="true when the step commutes with weighted sums without condition, false "
        "when not, null otherwise. Follows commutes.",
    )
    commutes: Commutes | None = Field(
        None,
        description="yes, no, when (under the conditions listed) or unknown.",
    )
    conditions: list[str] = Field(
        default_factory=list,
        description="Ids of the conditions under which the step commutes (vocabulary).",
    )
    couples: list[str] = Field(
        default_factory=list,
        description="Dimensions an opaque step couples: each output cell may depend on every "
        "input cell along them.",
    )
    operands: list[str] = Field(
        default_factory=list,
        description="Inputs that are fixed operands, a factor or a bound, not values the "
        "step maps. A swap with a reduction would not reduce them.",
    )
    produced_by: list[Producer] = Field(
        default_factory=list, description="For a load: steps that made the input before the tool."
    )
    order_statistic: bool | None = Field(
        None, description="true for a quantile, median or rank statistic. null when unknown."
    )
    group_title: str | None = Field(None, description="Title of the function group of the step.")
    level: Literal["D1", "D2", "D3"] | None = Field(
        None,
        description="Processing level of what the step makes: D1 model output on native "
        "regions, D2 aggregated to target regions, D3 summary statistics.",
    )
    config_keys: list[str] = Field(
        default_factory=list, description="Config keys that set the step, first the main one."
    )
    note: str | None = None
    n: int | None = Field(None, description="Position in the document.")
    pass_: Literal["aggregate", "reduce"] | None = Field(
        None, alias="pass", description="Pass of the job."
    )
    unit: Literal["leaf", "block", "run"] | None = Field(
        None, description="What one call of the step holds."
    )
    dims_in: list[str] | None = Field(
        None, description="The key columns the document says the step reads."
    )
    rows_in: int | None = Field(None, description="Rows read, summed over the units.")
    rows_out: int | None = Field(None, description="Rows made, summed over the units.")
    params: dict[str, Any] = Field(
        default_factory=dict, description="Resolved values that change numbers."
    )
    stated_linear: bool | None = Field(None, description="The document's linear, as written.")
    stated_transforms: bool | None = Field(
        None, description="The document's transforms, as written: whether the step changes values."
    )
    meaning: str | None = Field(None, description="The registry sentence of the op.")

    model_config = ConfigDict(populate_by_name=True)

    @model_serializer(mode="wrap")
    def _file_form(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Write ``pass`` under its own name, and drop the format-4 fields that are empty."""
        data: dict[str, Any] = handler(self)
        if "pass_" in data:
            data["pass"] = data.pop("pass_")
        for key in (
            "n",
            "pass",
            "unit",
            "dims_in",
            "rows_in",
            "rows_out",
            "stated_linear",
            "stated_transforms",
        ):
            if data.get(key) is None:
                data.pop(key, None)
        for key in ("params", "meaning"):
            if data.get(key) in (None, [], {}):
                data.pop(key, None)
        return data


class PlanGroup(_Model):
    """A group of steps by function, for example 1 INGEST."""

    number: int
    title: str


class Annotations(BaseModel):
    """Free notes about a run, on the run and on single steps.

    Keys read ``namespace.name`` with the namespaces ``slurm``, ``user`` and
    ``git``. This is the one mutable part of a plan. Change it with
    :meth:`PlanDocument.annotate`.
    """

    model_config = ConfigDict(extra="forbid")

    run: dict[str, Any] = Field(default_factory=dict, description="Notes on the whole run.")
    steps: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="Notes per step, keyed by step id."
    )

    @field_validator("steps")
    @classmethod
    def _no_empty_step(cls, value: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {k: v for k, v in value.items() if v}

    @model_validator(mode="after")
    def _valid(self) -> Annotations:
        from okasa.provenance.annotate import check_annotations

        check_annotations(self.run, self.steps)
        return self

    def __bool__(self) -> bool:
        return bool(self.run or self.steps)


def _document_step(step: Step) -> bool:
    """True when a step holds a field of a plan read from a document."""
    return any(getattr(step, name) not in (None, [], {}) for name in _DOCUMENT_STEP_FIELDS)


def _extended_step(step: Step) -> bool:
    """True when a step holds a field of completeness, commutation or a new kind of change."""
    if step.commutes is not None or step.conditions or step.couples or step.operands:
        return True
    if step.produced_by:
        return True
    for t in step.transform:
        if t.kind == "broadcast" or t.by is not None or t.decided_by or t.overlap is not None:
            return True
    return any(d.ragged_over for o in step.outputs for d in o.dims)


class PlanDocument(_Model):
    """A plan: one run of a tool as steps, dimensions and arrays.

    Methods turn it into JSON (:meth:`to_json`), a text view (:meth:`text`),
    W3C PROV (:meth:`to_prov`) and stamps on output files (:meth:`stamp`).
    """

    format: Literal["okasa.plan"] = "okasa.plan"
    format_version: Literal[1] = 1
    tool: Tool
    config: ConfigRef
    call: ConfigRef | None = Field(None, description="A side file of call arguments.")
    okasa_version: str
    run_time: str = Field(description="When the plan was made, ISO 8601 in UTC.")
    mode: Mode = Field(description="concept: no data read. inspect: sizes from files and config.")
    groups: list[PlanGroup] = Field(default_factory=list)
    dims: list[PlanDim] = Field(default_factory=list)
    arrays: list[PlanArray] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    spec: dict[str, Any] | None = Field(
        None, description="The flow spec the plan was derived from. okasa render draws it."
    )
    annotations: Annotations = Field(
        default_factory=Annotations,
        description="Free notes on the run and on steps, with Slurm records.",
    )
    complete: bool | None = Field(
        None,
        description="true when the plan states every step the run takes, false when it has "
        "gaps, null or left out when the plan does not say.",
    )
    gaps: list[Gap] = Field(default_factory=list, description="What the plan misses.")
    source: Source = Field(
        "config",
        description="config, planned (a dry run) or as-run (a manifest). Left out for config.",
    )
    document: DocumentRecord | None = Field(
        None, description="The document the plan was read from."
    )
    coverage: Coverage | None = Field(
        None, description="What reaches the targets, from a manifest."
    )
    order_constraints: list[OrderConstraint] = Field(
        default_factory=list,
        description="Pairs of steps whose order must stay, as the document states them. A pair "
        "with no entry is not stated. Left out when empty.",
    )
    stated_coverage: list[Coverage] = Field(
        default_factory=list,
        description="Coverage a spec states in meta.plan.coverage, one entry per step and "
        "dimension. okasa did not measure it. Left out when empty.",
    )

    @model_validator(mode="before")
    @classmethod
    def _format_one(cls, data: Any) -> Any:
        """Refuse a plan of another format or version."""
        if isinstance(data, dict):
            fmt = data.get("format", PLAN_FORMAT)
            version = data.get("format_version", PLAN_FORMAT_VERSION)
            if fmt != PLAN_FORMAT or not (type(version) is int and version == PLAN_FORMAT_VERSION):
                raise ValueError(
                    f"not an okasa plan of format 1: format {fmt!r}, "
                    f"format_version {version!r}. {RESTAMP}"
                )
        return data

    @model_validator(mode="after")
    def _annotated_steps_exist(self) -> PlanDocument:
        known = {s.id for s in self.steps}
        for key in self.annotations.steps:
            if key not in known:
                raise ValueError(f"annotations name step {key!r}, which the plan does not have")
        for gap in self.gaps:
            if gap.step is not None and gap.step not in known:
                raise ValueError(f"a gap names step {gap.step!r}, which the plan does not have")
        if self.complete is True and self.gaps:
            raise ValueError("a plan with gaps is not complete")
        for pair in self.order_constraints:
            for end in (pair.before, pair.after):
                if end not in known:
                    raise ValueError(
                        f"an order constraint names step {end!r}, which the plan does not have"
                    )
        for entry in self.stated_coverage:
            if entry.source != "spec":
                raise ValueError("stated coverage has source spec")
            if entry.step not in known:
                raise ValueError(
                    f"stated coverage names step {entry.step!r}, which the plan does not have"
                )
        return self

    def _holds_document_fields(self) -> bool:
        return (
            self.source != "config"
            or self.document is not None
            or self.coverage is not None
            or bool(self.order_constraints)
            or any(g.kind in _DOCUMENT_GAPS for g in self.gaps)
            or any(_document_step(s) for s in self.steps)
            or any(o.document_sha256 for s in self.steps for o in s.outputs)
        )

    def _holds_extended_fields(self) -> bool:
        return (
            self.complete is not None
            or bool(self.gaps)
            or any(d.ragged_over for d in self.dims)
            or any(_extended_step(s) for s in self.steps)
        )

    @model_serializer(mode="wrap")
    def _file_form(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """The file form of a plan: format 1, with empty and unused fields left out.

        Fields of completeness, commutation and new kinds of change are written when the
        plan holds one of them: ``complete``, a gap, or a step with ``commutes`` and the
        other step fields. Fields of a plan read from a document (``source``,
        ``document``, ``coverage``, a gap of a document kind or a step field of a document)
        are written when the plan holds one of them. ``annotations`` is left out when empty.
        A missing field means its default.
        """
        data: dict[str, Any] = handler(self)
        document = self._holds_document_fields()
        extended = document or self._holds_extended_fields()
        for dim in data.get("dims", []):
            if not extended or not dim.get("ragged_over"):
                dim.pop("ragged_over", None)
        for step in data.get("steps", []):
            for key in ("commutes", "conditions", "couples", "operands", "produced_by"):
                if not extended or step.get(key) in (None, []):
                    step.pop(key, None)
            for out in step.get("outputs", []):
                if out.get("document_sha256") is None:
                    out.pop("document_sha256", None)
                if not out.get("dims_unknown"):
                    out.pop("dims_unknown", None)
                for dim in out.get("dims", []):
                    if not extended or not dim.get("ragged_over"):
                        dim.pop("ragged_over", None)
            for t in step.get("transform", []):
                for key in ("by", "decided_by", "overlap"):
                    if not extended or t.get(key) is None:
                        t.pop(key, None)
        if not document:
            for key in ("source", "document", "coverage"):
                data.pop(key, None)
        else:
            for key in ("source", "document", "coverage"):
                if data.get(key) in (None, "config"):
                    data.pop(key, None)
        if not extended:
            data.pop("complete", None)
            data.pop("gaps", None)
        if not self.stated_coverage:
            data.pop("stated_coverage", None)
        if not self.order_constraints:
            data.pop("order_constraints", None)
        if not self.annotations:
            data.pop("annotations", None)
        return data

    # ------------------------------------------------------------ views

    def to_json(self, *, indent: int | None = 2) -> str:
        """Return the plan as JSON text."""
        data = self.model_dump(mode="json")
        return json.dumps(data, indent=indent, ensure_ascii=False) + ("\n" if indent else "")

    @classmethod
    def from_json(cls, text: str | bytes) -> PlanDocument:
        """Read a plan from JSON text."""
        return cls.model_validate(json.loads(text))

    def text(self, level: str = "default", width: int | None = None) -> str:
        """Return the text view: ``brief``, ``default`` or ``math``.

        ``width`` wraps the shape column to fit that many characters. ``None`` is wide.
        """
        from okasa.provenance.text import render_text

        return render_text(self, level, width)

    def stamp(self, target: Any, *, slurm: bool = True) -> Any:
        """Write the plan into an output: a dataset, a frame or a file path.

        Inside a Slurm job, a run record is added from the environment unless
        ``slurm`` is false or the plan has one.
        """
        from okasa.provenance.stamp import stamp

        return stamp(target, self, slurm=slurm)

    def annotate(
        self,
        step: str | None,
        values: dict[str, Any],
        *,
        retry: bool = False,
        retry_of: int | str | None = None,
    ) -> PlanDocument:
        """Add, replace or remove annotations and return the plan.

        Parameters
        ----------
        step
            A step id, a step number such as ``2.2``, or ``None`` for the run.
        values
            Keys and values. A value of ``None`` removes the key. A failed call
            changes nothing.
        retry
            The values are the Slurm record of a job that ran tasks of the step again.
            The record of the step stays, and the job is added to ``slurm.retries``.
        retry_of
            The task ids that the retry ran again, such as ``7`` or ``"3,7"``. An array
            job gives them itself. Any other job needs them.
        """
        from okasa.provenance.annotate import apply_annotations

        apply_annotations(self, step, values, retry=retry, retry_of=retry_of)
        return self

    def to_prov(self, output: str | None = None) -> Any:
        """Return the plan as a W3C PROV document (needs the ``prov`` extra)."""
        from okasa.provenance.prov import to_prov

        return to_prov(self, output)

    def step(self, step_id: str) -> Step:
        """The step with this id."""
        for item in self.steps:
            if item.id == step_id:
                return item
        raise KeyError(f"plan has no step {step_id!r}")

    def dim(self, name: str) -> PlanDim | None:
        """The dimension with this name, or None."""
        return next((d for d in self.dims if d.name == name), None)

    def output_files(self) -> list[tuple[Step, Output]]:
        """Each output of a non-load step that has a file, in step order."""
        return [(s, o) for s in self.steps if s.op != "load" for o in s.outputs if o.file]


def plan_schema() -> dict[str, Any]:
    """The JSON schema of a plan document."""
    schema = PlanDocument.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "urn:x-okasa:plan:1"
    schema["title"] = "Okasa plan"
    schema["required"] = ["format", "format_version", *schema.get("required", [])]
    return schema
