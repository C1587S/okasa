"""Build a plan document from the result of an adapter.

The plan follows the flow the adapter derived: loads for the arrays the run reads,
then every operation that makes data, grouped by function. In concept mode no
file is read and sizes are unknown. In inspect mode sizes come from the config
and, lazily, from the files the config names that are reachable.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from okasa._version import __version__
from okasa.adapters._config import list_values
from okasa.provenance.files import (
    FileFacts,
    found_path,
    itemsize,
    mark_external,
    read_facts,
    scrub,
    sha256_file,
    sites_in_force,
    use_sites,
)
from okasa.provenance.gaps import unknown_step_gaps
from okasa.provenance.model import (
    ConfigRef,
    Coverage,
    DimSize,
    Gap,
    LeftOut,
    Output,
    PlanArray,
    PlanDim,
    PlanDocument,
    PlanGroup,
    Producer,
    Step,
    Tool,
    Transform,
)
from okasa.provenance.tex import tex_text
from okasa.spec.io import to_dict
from okasa.vocab import commutes_of, operation_properties

if TYPE_CHECKING:
    from okasa.adapters import AdapterResult, SourceFile
    from okasa.semantics.model import NodeView, SemanticModel

__all__ = ["build_plan", "concept_plan", "is_flow_spec", "plan", "plan_for", "spec_plan"]

#: Verb of a step by concept of its operation.
_VERBS = {
    "difference": "subtract",
    "contract": "contract",
    "resample": "resample",
    "statistic": "statistic",
    "quantiles": "statistic",
    "mean": "reduce",
    "certainty-equivalent": "statistic",
    "select": "select",
    "join": "join",
    "fit": "fit",
    "regrid": "regrid",
    "intersect": "intersect",
    "discount": "discount",
    "simulate": "simulate",
    "extrapolate": "extrapolate",
    "validate": "check",
}
_PREFIX_OPS = ("Σ", "∏", "∫")
#: Ports of an input that is a fixed operand of a pointwise step, not values.
OPERAND_PORTS = frozenset({"operand", "factor", "bound"})


def plan(
    config: str | Path,
    *,
    adapter: str,
    inspect: bool = False,
    call: str | Path | None = None,
    bind: Mapping[str, str | Path] | None = None,
    run_time: datetime | str | None = None,
    sites: str | Path | None = None,
) -> PlanDocument:
    """Read a config file with an adapter and return its plan.

    Parameters
    ----------
    config
        The config file of the tool.
    adapter
        Name of the adapter, for example ``cil_regionalization`` or ``dscim``.
    inspect
        Read sizes from the config and, lazily, from the files it names.
    call
        A side file of call arguments, for adapters that take one.
    bind
        Node id to a file, in place of the file the config names.
    run_time
        The time to record. Now by default.
    sites
        A site file that declares the roots a path may show. Without it the
        lookup is ``OKASA_SITES``, the nearest ``okasa.sites.toml``, then the user file.
    """
    from okasa.adapters import read

    result = read(config, adapter=adapter, inspect=inspect, call=call, sites=sites)
    return build_plan(result, inspect=inspect, bind=bind, run_time=run_time)


def build_plan(
    result: AdapterResult,
    *,
    inspect: bool = False,
    bind: Mapping[str, str | Path] | None = None,
    run_time: datetime | str | None = None,
    sites: str | Path | None = None,
) -> PlanDocument:
    """Turn an adapter result into a plan document. See :func:`plan`.

    A document reader sets ``result.plan``. It comes back as it is, since a document holds
    its own measurements and names no file to bind.
    """
    if result.plan is not None:
        if bind:
            raise ValueError("a document holds its own files. --bind applies to a config")
        return result.plan
    return _Builder(result, inspect, dict(bind or {}), run_time, sites=sites).build()


def concept_plan(model: SemanticModel) -> PlanDocument:
    """A concept plan made from a resolved spec alone, with no config and no file read.

    The tool is the spec, the adapter is ``spec``, the config is the spec's own
    text and ``run_time`` is empty, so the plan is the same on every call.
    """
    import hashlib
    import json

    from okasa.adapters import AdapterResult, ConfigFile
    from okasa.flow import Flow

    spec = model.spec
    content = to_dict(spec)
    content.pop("layout_hints", None)  # presentation only: positions change no step
    digest = hashlib.sha256(
        json.dumps(content, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    result = AdapterResult(
        flow=Flow.from_spec(spec),
        checks=(),
        config=ConfigFile(path=f"{spec.id}.spec.yaml", sha256=digest, format="yaml"),
        adapter="spec",
        follows=f"{spec.id}@spec {spec.schema_version}",
    )
    return _Builder(result, False, {}, "", model=model).build()


def is_flow_spec(path: str | Path) -> bool:
    """True when a YAML or JSON file states ``kind: flow`` at its top level."""
    import json

    import yaml

    target = Path(path)
    suffix = target.suffix.lower()
    if suffix not in (".yaml", ".yml", ".json") or not target.is_file():
        return False
    try:
        text = target.read_text(encoding="utf-8")
        data = json.loads(text) if suffix == ".json" else yaml.safe_load(text)
    except (OSError, ValueError, yaml.YAMLError):
        return False
    return isinstance(data, dict) and data.get("kind") == "flow"


def spec_plan(path: str | Path, *, sites: str | Path | None = None) -> PlanDocument:
    """The concept plan of a flow spec file, with the facts the spec declares.

    The config of the plan is the spec file: its name relative to its folder and the
    SHA-256 of its bytes, as for an adapter's config. That folder is the base of relative
    paths. No data file is read and the run time is empty, so the plan is the same on every
    call. What the spec declares is a fact and is kept: dimension sizes, and the ``dtype``
    of a data node, which gives its size in bytes when every size is known. A data node with
    a relative ``storage.path`` names a file. An input node is a source of its load step. A
    node that no step reads is an output. A node in the middle of the run is derived: a step
    writes it and a later step reads it. A path that is absolute, holds a variable or a URI,
    or leaves the folder of the spec, names no file.

    Parameters
    ----------
    path
        A spec file (``.yaml``, ``.yml`` or ``.json``) with ``kind: flow``.
    sites
        A site file that declares the roots a path may show. Without it the lookup is
        ``OKASA_SITES``, the nearest ``okasa.sites.toml``, then the user file.

    Raises
    ------
    ValueError
        When the file is not a flow spec.
    """
    import hashlib

    from okasa.adapters import AdapterResult, ConfigFile, SourceFile
    from okasa.flow import Flow
    from okasa.spec.io import load_spec
    from okasa.spec.models import FlowSpec

    target = Path(path)
    spec = load_spec(target)
    if not isinstance(spec, FlowSpec):
        raise ValueError(f"{target.name} is not a flow spec (kind: flow)")
    flow = Flow.from_spec(spec)
    base = target.resolve().parent
    files: dict[str, SourceFile] = {}
    for node in spec.nodes:
        storage = getattr(node, "storage", None)
        named = getattr(storage, "path", None)
        if node.kind not in ("data", "external") or not named or not _inside(named, base):
            continue
        files[node.id] = SourceFile(str(base / named), "storage.path")
    result = AdapterResult(
        flow=flow,
        checks=(),
        config=ConfigFile(
            path=str(target.resolve()),
            sha256=hashlib.sha256(target.read_bytes()).hexdigest(),
            format="json" if target.suffix.lower() == ".json" else "yaml",
        ),
        adapter="spec",
        follows=f"{spec.id}@spec {spec.schema_version}",
        files=files,
    )
    return _Builder(result, False, {}, "", sites=sites, declared=True).build()


_COVERAGE_FIELDS = frozenset({"step", "dim", "noun", "total", "left_out"})


def _whole(where: str, value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{where} is a whole number of 0 or more, not {value!r}")
    return value


def _stated(
    index: int, raw: Any, by_id: dict[str, Step], dims_of: dict[str, list[str]]
) -> Coverage:
    """One entry of ``meta.plan.coverage`` as a ``Coverage`` of source ``spec``."""
    at = f"meta.plan.coverage[{index}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{at} is a mapping with step, dim, total and left_out")
    extra = sorted(set(raw) - _COVERAGE_FIELDS)
    if extra:
        raise ValueError(f"{at} has an unknown field {extra[0]!r}")
    step_id = raw.get("step")
    if step_id not in by_id:
        raise ValueError(f"{at}.step names step {step_id!r}, which the plan does not have")
    step = by_id[step_id]
    held: list[str] = []
    for name in step.inputs or [o.name for o in step.outputs]:
        held += [d for d in dims_of.get(name, []) if d not in held]
    dim = raw.get("dim")
    if dim not in held:
        raise ValueError(
            f"{at}.dim names dimension {dim!r}, which the input of step {step_id!r} does not "
            f"hold. It holds: {', '.join(held) or 'none'}"
        )
    noun = raw.get("noun")
    if noun is not None and not (isinstance(noun, str) and noun.strip()):
        raise ValueError(f"{at}.noun is a word, not {noun!r}")
    if "total" not in raw:
        raise ValueError(f"{at}.total is missing")
    total = _whole(f"{at}.total", raw["total"])
    left: list[LeftOut] | None = None
    if raw.get("left_out") is not None:
        items = raw["left_out"]
        if not isinstance(items, list):
            raise ValueError(f"{at}.left_out is a list of count and reason, or null")
        left = []
        for j, item in enumerate(items):
            where = f"{at}.left_out[{j}]"
            if not isinstance(item, dict) or set(item) - {"count", "reason"}:
                raise ValueError(f"{where} is a mapping with count and reason")
            reason = item.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"{where}.reason is a sentence, not {reason!r}")
            left.append(
                LeftOut(reason=reason.strip(), count=_whole(f"{where}.count", item.get("count")))
            )
        lost = sum(x.count for x in left)
        if lost > total:
            raise ValueError(f"{at}: {lost} left out is more than the total {total}")
    return Coverage(
        step=step_id,
        dim=dim,
        noun=noun.strip() if isinstance(noun, str) else f"{dim} entries",
        targets=total,
        left_out=left,
        source="spec",
    )


def _inside(named: str, base: Path) -> bool:
    """True when a declared path is relative and stays inside the folder of the spec."""
    if named.startswith(("/", "~", "$")) or "://" in named or "{" in named:
        return False
    if len(named) > 1 and named[1] == ":":  # a drive letter
        return False
    return (base / named).resolve().is_relative_to(base)


def plan_for(model: SemanticModel, *, declared: bool = False) -> PlanDocument:
    """The plan attached to a model, else its concept plan.

    With ``declared``, a model read from a spec file gets the plan of that file before the
    concept plan. That plan holds the sizes the spec declares, so a layout that draws sizes
    (``sankey`` and ``minard``) asks for it. Other layouts keep the concept plan.
    """
    attached = getattr(model, "plan", None)
    if attached is None and declared:
        attached = getattr(model, "file_plan", None)
    if attached is not None:
        return attached  # type: ignore[no-any-return]
    return concept_plan(model)


#: Longest config value a spec holds (``ConfigRef.value``).
_VALUE_LIMIT = 200


def _fit_values(spec: Any) -> Any:
    """Clip config values that grew past the limit when paths became relative.

    An absolute path written relative can be longer than it was. The spec of a
    plan must still load, so such a value ends with an ellipsis.
    """
    for node in (spec or {}).get("nodes", []):
        for record in node.get("config", None) or ():
            value = record.get("value")
            if isinstance(value, str) and len(value) > _VALUE_LIMIT:
                record["value"] = value[: _VALUE_LIMIT - 1] + "…"
    return spec


def _when(run_time: datetime | str | None) -> str:
    if isinstance(run_time, str):
        return run_time
    moment = run_time or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class _Builder:
    def __init__(
        self,
        result: AdapterResult,
        inspect: bool,
        bind: dict[str, str | Path],
        run_time: datetime | str | None,
        *,
        model: SemanticModel | None = None,
        sites: str | Path | None = None,
        declared: bool = False,
    ) -> None:
        self.result = result
        #: A spec plan keeps the sizes and dtypes the spec declares, with no file read.
        self.declared = declared
        self.inspect = inspect
        self.bind = bind
        self.run_time = run_time
        self.model: SemanticModel = model if model is not None else result.flow.model()
        self.base = Path(result.config.path).resolve().parent
        self.sites = (
            sites_in_force(self.base, sites)
            if sites is not None
            else (result.sites or sites_in_force(self.base))
        )
        self.facts: dict[str, FileFacts] = {}
        self.sizes: dict[str, int] = {}
        self.dtypes: dict[str, str | None] = {}

    # ------------------------------------------------------------ build

    def build(self) -> PlanDocument:
        with use_sites(self.sites):
            return self._build()

    def _build(self) -> PlanDocument:
        if self.inspect:
            self._read_files()
        loads, ops = self._choose()
        groups, number_of = self._groups(loads, ops)
        index = {n.id: i for i, n in enumerate(self.model.nodes)}
        loads.sort(key=lambda n: (number_of[n.id], index[n.id]))
        ops.sort(key=lambda n: (number_of[n.id], n.rank, index[n.id]))
        titles = {g.number: g.title for g in groups}
        ordered = sorted([*loads, *ops], key=lambda n: number_of[n.id])  # stable: loads first
        steps: list[Step] = []
        counters: dict[int, int] = {}
        for node in ordered:
            group = number_of[node.id]
            counters[group] = counters.get(group, 0) + 1
            number = f"{group}.{counters[group]}"
            step = (
                self._load(node, number, group)
                if node.kind != "op"
                else self._op(node, number, group)
            )
            steps.append(
                step.model_copy(
                    update={"group_title": titles.get(group), "level": self._level(node)}
                )
            )
        steps = self._notes(steps)
        arrays = self._arrays(steps)
        complete, gaps = self._gaps(steps)
        r = self.result
        tool, _, version = r.follows.partition("@")
        return PlanDocument(
            tool=Tool(
                name=tool or r.adapter, version=version or "?", follows=r.follows, adapter=r.adapter
            ),
            config=ConfigRef(
                path=found_path(r.config.path, self.base if self.declared else Path.cwd()),
                sha256=r.config.sha256,
                format=r.config.format,
            ),
            call=None
            if r.call is None
            else ConfigRef(
                path=found_path(r.call.path, Path.cwd()), sha256=r.call.sha256, format=r.call.format
            ),
            okasa_version=__version__,
            run_time=_when(self.run_time),
            mode="inspect" if self.inspect else "concept",
            groups=groups,
            dims=self._dims(steps),
            arrays=arrays,
            steps=steps,
            spec=_fit_values(scrub(mark_external(to_dict(self.model.spec), self.base), self.base)),
            complete=complete,
            gaps=gaps,
            stated_coverage=self._coverage(steps),
        )

    def _coverage(self, steps: list[Step]) -> list[Coverage]:
        """The coverage a spec states in ``meta.plan.coverage``. Empty for any other source.

        Each entry names a step of the plan and a dimension that the input of the step holds,
        as ``meta.plan.gaps`` names its step, or the spec fails. okasa adds and subtracts the
        counts the author wrote. It reads no value.
        """
        meta = self.model.spec.meta.get("plan") if isinstance(self.model.spec.meta, dict) else None
        raw = meta.get("coverage") if isinstance(meta, dict) else None
        if self.result.adapter != "spec" or raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError("meta.plan.coverage is a list of entries")
        dims_of = {o.name: [d.name for d in o.dims] for s in steps for o in s.outputs}
        by_id = {s.id: s for s in steps}
        return [_stated(i, e, by_id, dims_of) for i, e in enumerate(raw)]

    def _gaps(self, steps: list[Step]) -> tuple[bool | None, list[Gap]]:
        """``complete`` and the gaps the adapter or the spec wrote in ``meta.plan``.

        An adapter's gap that names a node the plan has no step for keeps no step id. The author
        of a spec states the same fields by hand, so a gap of a spec that names a missing step
        is an error. A plan whose source states nothing has ``complete`` null and is written in
        an older format. A spec that lists gaps and no ``complete`` is incomplete.
        """
        meta = self.model.spec.meta.get("plan") if isinstance(self.model.spec.meta, dict) else None
        if not isinstance(meta, dict):
            meta = {}
        known = {s.id for s in steps}
        if self.result.adapter == "spec":
            self._check_stated(meta, known)
        gaps = []
        for raw in meta.get("gaps") or ():
            entry = dict(raw)
            if entry.get("step") not in known:
                entry["step"] = None
            gaps.append(Gap.model_validate(scrub(entry, self.base)))
        stated = "complete" in meta or bool(meta.get("gaps"))
        if self.result.adapter == "spec":
            for found in unknown_step_gaps(self.model):
                if found["step"] in known:
                    gaps.append(Gap.model_validate(found))
        if not stated and not gaps:
            return None, []
        return bool(meta.get("complete", False)) and not gaps, gaps

    @staticmethod
    def _check_stated(meta: dict[str, Any], known: set[str]) -> None:
        """Refuse a completeness that a spec states badly: a gap with no kind or text, or a step
        that the plan does not have."""
        for raw in meta.get("gaps") or ():
            step = raw.get("step") if isinstance(raw, dict) else None
            if not isinstance(raw, dict) or not raw.get("kind") or not raw.get("text"):
                raise ValueError("meta.plan.gaps: each gap has a kind and a text")
            if step is not None and step not in known:
                raise ValueError(
                    f"meta.plan.gaps names step {step!r}, which the plan does not have"
                )
        if "complete" in meta and not isinstance(meta["complete"], bool):
            raise ValueError("meta.plan.complete is true or false")

    # ------------------------------------------------------------ files

    def _source(self, node_id: str) -> SourceFile | None:
        from okasa.adapters import SourceFile

        if node_id in self.bind:
            known = self.result.files.get(node_id)
            rename = dict(known.rename) if known else {}
            return SourceFile(str(self.bind[node_id]), known.key if known else None, rename)
        return self.result.files.get(node_id)

    def _read_files(self) -> None:
        for node in self.model.nodes:
            source = self._source(node.id)
            if source is None or node.kind == "op":
                continue
            wanted = {d.name for d in node.dims or ()}
            facts = read_facts(source.path, source.rename, wanted)
            self.facts[node.id] = facts
            for name, size in facts.sizes.items():
                self.sizes.setdefault(name, size)

    # ------------------------------------------------------------ choice of steps

    def _data_inputs(self, node: NodeView) -> list[str]:
        """Arrays a step reads: data nodes, and operations that feed it directly.

        An operation that feeds another one with no data node between makes an
        array that has no node of its own. The plan names it by the operation's id.
        """
        out: list[str] = []
        kinds = {n.id: n.kind for n in self.model.nodes}
        edges = [e for e in self.model.spec.edges if e.kind == "data"]
        for e in edges:
            if e.target == node.id and e.source not in out:
                out.append(e.source)
        # A data node that feeds an output of this step directly, with no operation
        # between (a merge the spec draws as an edge), is read by this step too.
        made = {e.target for e in edges if e.source == node.id}
        for e in edges:
            if (
                e.target in made
                and e.source != node.id
                and kinds.get(e.source) in ("data", "external")
                and kinds.get(e.target) in ("data", "external")
                and e.source not in out
            ):
                out.append(e.source)
        return out

    def _data_outputs(self, node: NodeView) -> list[str]:
        """Data nodes a step writes into, or its own id when it feeds operations only."""
        kinds = {n.id: n.kind for n in self.model.nodes}
        targets = [
            e.target for e in self.model.spec.edges if e.source == node.id and e.kind == "data"
        ]
        data = [t for t in dict.fromkeys(targets) if kinds.get(t) in ("data", "external")]
        if data:
            return data
        return [node.id] if targets else []

    def _choose(self) -> tuple[list[NodeView], list[NodeView]]:
        left_out: set[str] = set()
        for group in self.model.groups:
            chosen = group.declared_default
            if group.kind == "one_of" and chosen is not None:
                left_out |= {m for m in group.members if m != chosen}
        ops = [
            n
            for n in self.model.nodes
            if n.kind == "op" and n.id not in left_out and self._data_outputs(n)
        ]
        ops.sort(key=lambda n: n.rank)
        used = {i for n in ops for i in self._data_inputs(n)}
        loads = [n for n in self.model.nodes if n.kind != "op" and not n.inputs and n.id in used]
        return loads, ops

    def _groups(
        self, loads: list[NodeView], ops: list[NodeView]
    ) -> tuple[list[PlanGroup], dict[str, int]]:
        """Number the function groups.

        A node that states ``group`` keeps it. The others take 1 INGEST for a
        load, then one group per stage group of the spec, then COMPUTE.
        """
        titles: dict[int, str] = {}
        number_of: dict[str, int] = {}
        for node in [*loads, *ops]:
            stated = getattr(node.spec, "group", None)
            if stated:
                number = int(stated.split(".")[0])
                number_of[node.id] = number
                title = getattr(node.spec, "group_title", None)
                if title or number not in titles:
                    titles[number] = (title or "").upper() or titles.get(number, "")
        if any(n.id not in number_of for n in loads) and 1 not in titles:
            titles[1] = "INGEST"
        for n in loads:
            number_of.setdefault(n.id, 1)

        def next_number() -> int:
            return max(titles, default=0) + 1

        for stage in [g for g in self.model.groups if g.kind == "stage"]:
            members = [n for n in ops if n.id in stage.members and n.id not in number_of]
            if not members:
                continue
            number = next_number()
            titles[number] = (stage.label or stage.id).upper()
            for n in members:
                number_of[n.id] = number
        rest = [n for n in ops if n.id not in number_of]
        if rest:
            number = next_number()
            titles[number] = "COMPUTE"
            for n in rest:
                number_of[n.id] = number
        for number, title in titles.items():
            titles[number] = title or f"GROUP {number}"
        groups = [PlanGroup(number=k, title=titles[k]) for k in sorted(titles)]
        return groups, number_of

    # ------------------------------------------------------------ steps

    def _size(self, node: NodeView, name: str) -> int | None:
        if self.declared and not self.inspect:
            return next((d.size for d in node.dims or () if d.name == name), None)
        if not self.inspect:
            return None
        for dim in node.dims or ():
            if dim.name == name and dim.size is not None:
                return dim.size
        own = self.facts.get(node.id)
        if own is not None and name in own.sizes:
            return own.sizes[name]
        return self.sizes.get(name)

    def _output(self, node: NodeView, dtype: str | None) -> Output:
        dims = [
            DimSize(
                name=d.name,
                size=None if d.ragged_over else self._size(node, d.name),
                ragged_over=list(d.ragged_over),
            )
            for d in node.dims or ()
        ]
        if self.declared and not self.inspect:  # only a dtype the data node states itself
            dtype = None if node.kind == "op" else getattr(node.spec, "dtype", None)
        size = itemsize(dtype)
        facts = self.facts.get(node.id)
        rows = facts.rows if facts is not None and facts.exists else None
        nbytes: int | None = None
        if self.inspect and size is not None and rows is not None:
            nbytes = size * rows
        elif (
            (self.inspect or self.declared)
            and size is not None
            and all(d.size is not None for d in dims)
        ):
            nbytes = size
            for d in dims:
                nbytes *= int(d.size or 0)
        source = None if node.kind == "op" else self._source(node.id)
        file = found_path(source.path, self.base) if source is not None else None
        digest = facts.sha256 if facts is not None and facts.exists else None
        if digest is None and self.inspect and source is not None and node.kind != "op":
            target = Path(source.path)
            digest = sha256_file(target) if target.exists() else None
        return Output(
            name=node.id,
            symbol=None
            if node.kind == "op"
            else tex_text(getattr(node.spec, "symbol", None)) or None,
            dims=dims,
            dims_unknown=node.kind != "op" and node.dims is None,
            dtype=dtype if self.inspect or self.declared else None,
            bytes=nbytes,
            rows=rows,
            file=file,
            sha256=digest,
        )

    def _node_dtype(self, node: NodeView) -> str | None:
        declared = getattr(node.spec, "dtype", None)
        if declared:
            return str(declared)
        for variable in (getattr(node.spec, "variables", None) or {}).values():
            if getattr(variable, "dtype", None):
                return str(variable.dtype)
        facts = self.facts.get(node.id)
        return facts.dtype if facts is not None else None

    def _keys(self, node: NodeView, first: str | None = None) -> list[str]:
        keys = [first] if first else []
        for record in getattr(node.spec, "config", None) or ():
            key = f"call: {record.key}" if record.argument else record.key
            if key not in keys:
                keys.append(key)
        return keys

    def _level(self, node: NodeView) -> str | None:
        """The processing level of what a step makes: its own, else that of its output."""
        own = getattr(node.spec, "level", None)
        if own:
            return str(own)
        if node.kind != "op":
            return None
        for out_id in self._data_outputs(node):
            if out_id != node.id:
                level = getattr(self.model.node(out_id).spec, "level", None)
                if level:
                    return str(level)
        return None

    def _load(self, node: NodeView, number: str, group: int = 1) -> Step:
        source = self._source(node.id)
        dtype = self._node_dtype(node)
        self.dtypes[node.id] = dtype
        output = self._output(node, dtype)
        symbol = output.symbol or node.id
        where = Path(output.file).name if output.file else "?"
        note = None
        facts = self.facts.get(node.id)
        if self.inspect and facts is not None and facts.reason:
            note = f"not read: {facts.reason}"
        elif self.inspect and source is None:
            note = "no file in the config"
        producers = [
            Producer.model_validate(scrub(p.model_dump(), self.base))
            for p in getattr(node.spec, "produced_by", None) or ()
        ]
        return Step(
            id=node.id,
            number=number,
            group=group,
            op="load",
            title=getattr(node.spec, "label", None) or node.id,
            formula=f"{symbol} ← {where}",
            outputs=[output],
            config_keys=self._keys(node, source.key if source else None),
            note=note,
            produced_by=producers,
        )

    def _op(self, node: NodeView, number: str, group: int) -> Step:
        spec = node.spec
        inputs = self._data_inputs(node)
        outputs_ids = self._data_outputs(node)
        dtype = self._result_dtype(inputs)
        outputs = []
        for out_id in outputs_ids:
            out_node = self.model.node(out_id)
            out_dtype = (self._node_dtype(out_node) if out_id != node.id else None) or dtype
            self.dtypes[out_id] = out_dtype
            outputs.append(self._output(out_node, out_dtype))
        concept = getattr(spec, "concept", None) or ""
        transform = self._transform(node)
        commutes = self._commutes(node, concept, transform)
        verb = (
            "opaque"
            if getattr(spec, "couples", None)
            else self._verb(concept, transform, getattr(spec, "transform", None))
        )
        return Step(
            id=node.id,
            number=number,
            group=group,
            op=verb,
            title=getattr(spec, "label", None) or node.id,
            formula=self._formula(node, inputs, outputs_ids),
            formula_tex=list(getattr(spec, "formula_lines", ()) or ()),
            inputs=inputs,
            outputs=outputs,
            transform=transform,
            linear={"yes": True, "no": False}.get(commutes),
            commutes=commutes,
            conditions=list(getattr(spec, "conditions", None) or ()),
            couples=list(getattr(spec, "couples", None) or ()),
            operands=self._operands(node, inputs),
            order_statistic=operation_properties(concept)[1] if concept else None,
            config_keys=self._keys(node),
            note=self._kind_note(node),
        )

    @staticmethod
    def _kind_note(node: NodeView) -> str | None:
        """``per-source, extensive`` for an operation that needs normalized weights."""
        needs = getattr(node.spec, "needs_normalization", None)
        if not needs:
            return None
        parts = [str(needs).replace("_", "-")]
        label = getattr(node.spec, "label", None) or ""
        if " · " in label:
            parts.append(label.rsplit(" · ", 1)[1])
        elif label.endswith(")") and " (" in label:  # ``apply weights (extensive)``
            parts.append(label[label.rindex(" (") + 2 : -1])
        return ", ".join(parts)

    def _result_dtype(self, inputs: list[str]) -> str | None:
        known = [self.dtypes.get(i) for i in inputs if self.dtypes.get(i)]
        if not known:
            return None
        try:
            import numpy as np

            return str(np.result_type(*[np.dtype(k) for k in known]))
        except (ImportError, TypeError, ValueError):  # numpy is not a core dependency
            return known[0]

    def _transform(self, node: NodeView) -> list[Transform]:
        out: list[Transform] = []
        spec_t = getattr(node.spec, "transform", None)
        decided = dict(getattr(spec_t, "select_by", None) or {})
        overlap = bool(getattr(spec_t, "overlap", False))
        for change in node.changes:
            if change.kind == "broadcast":
                out.append(Transform(dim=change.name, kind="broadcast"))
            elif change.kind == "contract":
                out.append(
                    Transform(
                        dim=change.name,
                        kind="contract-into",
                        into=change.into,
                        overlap=True if overlap else None,
                    )
                )
            elif change.kind == "reduce":
                out.append(Transform(dim=change.name, kind="reduce"))
            elif change.kind == "introduce":
                size = change.after.size if change.after is not None and self.inspect else None
                out.append(Transform(dim=change.name, kind="introduce", size=size))
            elif change.kind in ("select", "selected"):
                size = change.after.size if change.after is not None and self.inspect else None
                if change.name in decided:  # the labels come from data: no size in a plan
                    out.append(
                        Transform(
                            dim=change.name,
                            kind="select",
                            by="data",
                            decided_by=decided[change.name],
                        )
                    )
                else:
                    out.append(Transform(dim=change.name, kind="select", size=size, by="labels"))
            elif change.kind == "drop":  # one label chosen, the dimension removed: no size
                out.append(Transform(dim=change.name, kind="select", by="labels"))
        return out

    @staticmethod
    def _verb(concept: str, transform: list[Transform], stated: Any = None) -> str:
        """The verb of a step. ``?`` when the transform is unknown and nothing else says.

        A transform the spec states keeps its verb even when the input shape is unknown,
        so no dimension change is drawn as known that the spec leaves open.
        """
        if concept in _VERBS:
            return _VERBS[concept]
        kinds = {t.kind for t in transform}
        if not kinds and stated is not None:
            if getattr(stated, "unknown", False):
                return "?"
            if getattr(stated, "contract", None):
                kinds.add("contract-into")
            elif getattr(stated, "reduce", None):
                kinds.add("reduce")
            elif getattr(stated, "select", None):
                kinds.add("select")
            elif getattr(stated, "introduce", None):
                kinds.add("introduce")
        if "contract-into" in kinds:
            return "contract"
        if "reduce" in kinds:
            return "reduce"
        if "select" in kinds:
            return "select"
        if "introduce" in kinds:
            return "expand"
        return "map"

    def _operands(self, node: NodeView, inputs: list[str]) -> list[str]:
        """Inputs that enter on a port of a fixed operand: ``operand``, ``factor`` or ``bound``."""
        ports = {
            e.source
            for e in self.model.spec.edges
            if e.target == node.id and e.kind == "data" and e.port in OPERAND_PORTS
        }
        return [i for i in inputs if i in ports]

    def _commutes(self, node: NodeView, concept: str, transform: list[Transform]) -> str:
        """``yes``, ``no``, ``when`` or ``unknown``.

        The step's own ``commutes`` wins: an adapter declares it in its table of
        operations. A select decided by data with no declaration is unknown. Else the concept's
        property in the vocabulary. A step with no
        declaration whose formula divides is not taken as a plain sum, so it is unknown.
        """
        declared = getattr(node.spec, "commutes", None)
        if declared:
            return str(declared)
        if any(t.by == "data" for t in transform):
            return "unknown"  # the labels kept come from data: nothing is declared about it
        caveats = " ".join(getattr(node.spec, "caveats", None) or ())
        if "not additive" in caveats:
            return "no"
        found = commutes_of(concept) if concept else "unknown"
        lines = " ".join(getattr(node.spec, "formula_lines", ()) or ())
        if found == "yes" and concept == "contract" and "/" in lines:
            return "unknown"  # a weighted mean or a ratio: not a plain sum
        return found

    def _symbol(self, node_id: str) -> str:
        node = self.model.node(node_id)
        if node.kind == "op":
            return node_id  # the array an operation makes for the next one has no symbol
        return tex_text(getattr(node.spec, "symbol", None)) or node_id

    def _formula(self, node: NodeView, inputs: list[str], outputs: list[str]) -> str:
        op = tex_text(getattr(node.spec, "symbol", None))
        lhs = ", ".join(self._symbol(o) for o in outputs) or "?"
        args = [self._symbol(i) for i in inputs]
        if not op:
            return f"{lhs} = {node.id}({', '.join(args)})"
        if args and all(part in op for a in args for part in a.split(", ")):
            return f"{lhs} = {op}"
        if op.startswith(_PREFIX_OPS):
            # An argument the operator already names is not written again.
            missing = [a for a in args if not any(part in op for part in a.split(", "))]
            return f"{lhs} = {op} {' '.join(missing)}".rstrip()
        return f"{lhs} = {op}({', '.join(args)})"

    def _notes(self, steps: list[Step]) -> list[Step]:
        """State the order the run takes for each step that does not commute (rule 9).

        The note names every aggregation on the lineage that the step does not commute with,
        and says whether the run takes the step after them or before them. It states the order of
        this run. It
        never says which order is right: that is the choice of the science.
        """
        made_by = {o.name: s for s in steps for o in s.outputs}
        readers: dict[str, list[Step]] = {}
        for s in steps:
            for i in s.inputs:
                readers.setdefault(i, []).append(s)

        order = {s.id: i for i, s in enumerate(steps)}

        def aggregations(start: list[Step], ahead: bool) -> list[Step]:
            """Every aggregation on the lineage that the step does not commute with."""
            seen: set[str] = set()
            queue = list(start)
            found: list[Step] = []
            while queue:
                current = queue.pop(0)
                if current.id in seen:
                    continue
                seen.add(current.id)
                kinds = {t.kind for t in current.transform}
                if current.commutes in ("yes", "when") and kinds & {"contract-into", "reduce"}:
                    found.append(current)
                if ahead:
                    queue += [r for o in current.outputs for r in readers.get(o.name, [])]
                else:
                    queue += [made_by[i] for i in current.inputs if i in made_by]
            return sorted(found, key=lambda x: order[x.id])

        def named(items: list[Step]) -> str:
            numbers = [x.number for x in items]
            return (
                numbers[0] if len(numbers) == 1 else ", ".join(numbers[:-1]) + f" and {numbers[-1]}"
            )

        out: list[Step] = []
        for step in steps:
            if step.commutes == "no" and step.note is None:
                before = aggregations([made_by[i] for i in step.inputs if i in made_by], False)
                after: list[Step] = []
                if not before:
                    after = aggregations(
                        [r for o in step.outputs for r in readers.get(o.name, [])], True
                    )
                other, where = (before, "after") if before else (after, "before")
                if other:
                    last = (
                        other[0].number
                        if len(other) == 1
                        else "both"
                        if len(other) == 2
                        else "them"
                    )
                    note = f"does not commute with {named(other)}. The run takes it {where} {last}"
                else:
                    note = "does not commute with a sum"
                step = step.model_copy(update={"note": note})
            out.append(step)
        return out

    # ------------------------------------------------------------ legends

    def _dims(self, steps: list[Step]) -> list[PlanDim]:
        order: list[str] = []
        for step in steps:
            for output in step.outputs:
                for d in output.dims:
                    if d.name not in order:
                        order.append(d.name)
        records: dict[str, list[Any]] = {}
        for node in self.model.nodes:
            for record in getattr(node.spec, "config", None) or ():
                if record.dim:
                    records.setdefault(record.dim, []).append(record)
        out = []
        # A load holds a dimension with its own size. An operation that introduces one makes
        # it grow, step by step, so its size is the size at the last step that holds it.
        loaded = {d.name for s in steps if s.op == "load" for o in s.outputs for d in o.dims}
        for name in order:
            spec = self.model.spec.dimensions.get(name)
            found = records.get(name, [])
            values = next((v for r in found if (v := list_values(r.value))), None)
            key = next(
                (r.key for r in found if list_values(r.value)), found[0].key if found else None
            )
            if name in self.result.dim_values:
                values = list(self.result.dim_values[name])
            size = None
            if (self.inspect or self.declared) and not (spec is not None and spec.ragged_over):
                held = [
                    o_dim.size
                    for s in steps
                    for o in s.outputs
                    for o_dim in o.dims
                    if o_dim.name == name and o_dim.size is not None
                ]
                if held:
                    size = held[0] if name in loaded else held[-1]
            out.append(
                PlanDim(
                    name=name,
                    symbol=tex_text(spec.symbol) if spec is not None and spec.symbol else None,
                    meaning=scrub(spec.label, self.base) if spec is not None else None,
                    role=str(spec.role) if spec is not None and spec.role else "other",
                    size=size,
                    values=values,
                    key=key,
                    ragged_over=list(spec.ragged_over) if spec is not None else [],
                )
            )
        return out

    def _arrays(self, steps: list[Step]) -> list[PlanArray]:
        names: list[str] = []
        for step in steps:
            for name in [*step.inputs, *(o.name for o in step.outputs)]:
                if name not in names:
                    names.append(name)
        out = []
        for name in names:
            node = self.model.node(name)
            label = getattr(node.spec, "label", None) or name
            implicit = node.kind == "op"
            out.append(
                PlanArray(
                    name=name,
                    symbol=None
                    if implicit
                    else tex_text(getattr(node.spec, "symbol", None)) or None,
                    meaning=scrub(f"result of {label}" if implicit else label, self.base),
                    dtype=self.dtypes.get(name) if self.inspect else None,
                )
            )
        return out
