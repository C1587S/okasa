"""Reader of the documents cil_regionalization writes about a run.
This module is experimental. It warns once with ``okasa.ExperimentalWarning``.

A document is a manifest (as-run) or a dry run (planned). The reader makes a plan from it and a
flow spec from the same data. It never imports or runs the library, never
opens a data file and never reads the config file the document names. Kind, ``transforms`` and
``linear`` come from the document alone, and only group the steps for drawing. Whether two steps
may change places comes from the document's ``order_constraints`` alone: a pair with no entry is
not stated, and okasa never takes it to commute. A field the document lacks is not recorded.

Nothing here shows the root of the document or any absolute path. A version the reader does not
know, or a document that fails its schema, gives a plan with no steps and one gap.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any

from okasa._experimental import experimental
from okasa._version import __version__
from okasa.adapters import AdapterError, AdapterResult, ConfigFile
from okasa.adapters.cil_notation import (
    DIM_NOTATION,
    INPUT_NOTATION,
    NOTATION,
    Notation,
    indexed,
)
from okasa.adapters.contracts import DRAFT, Contract, Version, load_contract, validate
from okasa.flow import Flow
from okasa.provenance.files import (
    Sites,
    _is_private,
    found_path,
    mark_external,
    relative,
    scrub,
    sites_in_force,
    use_sites,
)
from okasa.provenance.model import (
    ConfigRef,
    Coverage,
    DimSize,
    DocumentRecord,
    Gap,
    LeafCounts,
    LeafFormat,
    LeftOut,
    LibraryRef,
    OrderConstraint,
    Output,
    Partial,
    PassRecord,
    PlanArray,
    PlanDim,
    PlanDocument,
    PlanGroup,
    Producer,
    RefusalRecord,
    Step,
    Tool,
    Transform,
    YearCoverage,
)
from okasa.semantics.model import Check
from okasa.spec.io import from_dict, to_dict
from okasa.vocab import operation_properties

__all__ = [
    "DIM_NOTATION",
    "INPUT_NOTATION",
    "NOTATION",
    "Notation",
    "claims",
    "document_plan",
    "read_document",
]

CONTRACT = "cil_regionalization"
#: Titles of the groups of steps, by pass and unit.
GROUP_TITLES = {
    ("aggregate", "run"): "Aggregate · whole run",
    ("aggregate", "leaf"): "Aggregate · per leaf",
    ("aggregate", "block"): "Aggregate · per block of targets",
    ("reduce", "leaf"): "Reduce · per leaf",
    ("reduce", "block"): "Reduce · per block of targets",
    ("reduce", "run"): "Reduce · whole run",
}
_TEX_SYMBOLS = {"V^hist": r"V^{\mathrm{hist}}", "ω": r"\omega"}
_LEFT = re.compile(r"(\S+) [=←] ")
_KEY = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[([0-9]+)\])?")
_VALUE_LIMIT = 200
_SHOWN = 60


def _key(doc: Mapping[str, Any]) -> tuple[str, str]:
    return (doc["pass"], doc["unit"])


def _runs(steps: Sequence[Mapping[str, Any]]) -> list[int]:
    """The section number of each step: a new one wherever ``(pass, unit)`` changes.

    A group that comes back is a new section with the same title, so the numbers follow the
    order the run takes.
    """
    out: list[int] = []
    for i, doc in enumerate(steps):
        if i == 0:
            out.append(2)
        else:
            out.append(out[-1] + (1 if _key(doc) != _key(steps[i - 1]) else 0))
    return out


def claims(data: Mapping[str, Any]) -> bool:
    """True for a document of the library, or a manifest written before the contract.

    A manifest of today has no ``library`` key. It has ``n_leaves``, ``package_versions`` and
    ``stage``. The reader recognises it and states that it does not read it.
    """
    library = data.get("library")
    if isinstance(library, Mapping) and library.get("name") == "cil_regionalization":
        return True
    return {"n_leaves", "package_versions", "stage"} <= set(data)


# ---------------------------------------------------------------------------- the reader


def read_document(
    path: Path, *, sites: Sites | None = None, run_time: datetime | str | None = None
) -> AdapterResult:
    """Read a manifest or a dry run and return its plan, its flow and its checks.

    Parameters
    ----------
    path
        The document, a JSON file.
    sites
        The site file in force. Without it the lookup applies.
    run_time
        The time to record in the plan. Now by default.

    Raises
    ------
    AdapterError
        When the file is not JSON, or is not a cil_regionalization document.
    """
    experimental("documents")
    target = Path(path)
    raw = target.read_bytes()
    try:
        data = json.loads(raw)
    except ValueError:
        raise AdapterError(f"{target.name} is not JSON") from None
    if not isinstance(data, dict) or not claims(data):
        raise AdapterError(f"{target.name} is not a cil_regionalization document")
    base = target.resolve().parent
    use = sites if sites is not None else sites_in_force(base)
    with use_sites(use):
        return _Reader(target, raw, data, base, use, run_time).read()


def document_plan(
    path: str | Path, *, sites: str | Path | None = None, run_time: datetime | str | None = None
) -> PlanDocument:
    """The plan of a document, for tests and the API. See :func:`read_document`."""
    target = Path(path)
    found = sites_in_force(target.resolve().parent, sites)
    result = read_document(target, sites=found, run_time=run_time)
    assert result.plan is not None
    return result.plan


def _when(run_time: datetime | str | None) -> str:
    if isinstance(run_time, str):
        return run_time
    moment = run_time or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _list_words(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _versions_text(versions: Sequence[Version]) -> str:
    words = ["the draft schema" if v == DRAFT else f"schema version {v}" for v in versions]
    return _list_words(words)


def _version_words(version: Version) -> str:
    return "the draft schema" if version == DRAFT else f"schema version {version}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _slug(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]", "-", text)
    return slug if re.match(r"[A-Za-z0-9]", slug) else f"doc{slug}"


def _short(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= _SHOWN else text[: _SHOWN - 1] + "…"


# ---------------------------------------------------------------------------- the rules


def _step_rules(data: Mapping[str, Any]) -> list[str]:
    """Failures of the rules the schema cannot state (spec 4.1, step 5), in document order."""
    errors: list[str] = []
    steps: list[dict[str, Any]] = data["steps"]
    kinds = {s["n"]: s["kind"] for s in steps}
    errors += _id_rules(steps)
    inputs = [i["id"] for i in data["inputs"]]
    outputs = [o["id"] for o in data["outputs"]]
    for name, ids in (("inputs", inputs), ("outputs", outputs)):
        seen: set[str] = set()
        for k, ident in enumerate(ids):
            if ident in seen:
                errors.append(f"/{name}/{k}/id: {ident} is used twice")
            seen.add(ident)
    for i, step in enumerate(steps):
        at = f"/steps/{i}"
        n = step["n"]
        if n != i + 1:
            errors.append(f"{at}/n: {n} is not {i + 1}. Steps run 1, 2, … with no gap")
        errors += _read_rules(at, step, kinds)
        for name, known in (("inputs", inputs), ("outputs", outputs)):
            for ident in step[name]:
                if ident not in known:
                    errors.append(f"{at}/{name}: {ident} is not an id of the document's {name}")
    errors += _order_rules(data["order_constraints"], steps)
    errors += _refusal_rules(data, kinds, inputs)
    return errors


def _read_rules(at: str, step: Mapping[str, Any], kinds: Mapping[int, str]) -> list[str]:
    out = []
    for m in step["reads"]:
        if m not in kinds or m >= step["n"]:
            out.append(f"{at}/reads: step {m} does not come earlier")
        elif kinds[m] == "check":
            out.append(f"{at}/reads: step {m} is a check, and no step reads a check")
    return out


def _id_rules(steps: Sequence[Mapping[str, Any]]) -> list[str]:
    out = []
    seen: set[str] = set()
    for i, step in enumerate(steps):
        ident = step["id"]
        at = f"/steps/{i}/id"
        if ident in seen:
            out.append(f"{at}: {ident} is used twice")
        seen.add(ident)
        if ident.startswith(("in.", "out.")) or ident.endswith(".rows"):
            out.append(f"{at}: {ident} starts with in. or out., or ends with .rows")
    return out


def _order_rules(
    pairs: Sequence[Mapping[str, Any]], steps: Sequence[Mapping[str, Any]]
) -> list[str]:
    """Each pair names two steps of the document, the first one earlier, and comes once."""
    position = {s["id"]: s["n"] for s in steps}
    kinds = {s["id"]: s["kind"] for s in steps}
    out = []
    seen: set[frozenset[str]] = set()
    for j, pair in enumerate(pairs):
        at = f"/order_constraints/{j}"
        before, after = pair["before"], pair["after"]
        missing = [e for e in ("before", "after") if pair[e] not in position]
        for end in missing:
            out.append(f"{at}/{end}: {pair[end]} is not the id of a step")
        if missing:
            continue
        if position[before] >= position[after]:
            out.append(f"{at}: {before} does not run before {after}")
        if "check" in (kinds[before], kinds[after]):
            out.append(f"{at}: a check takes part in the pair")
        key = frozenset((before, after))
        if key in seen:
            out.append(f"{at}: the pair {before} and {after} is stated twice")
        seen.add(key)
    return out


def _refusal_rules(
    data: Mapping[str, Any], kinds: Mapping[int, str], inputs: Sequence[str]
) -> list[str]:
    out = []
    for j, refusal in enumerate(data.get("refusals", [])):
        if "step" in refusal and refusal["step"] not in kinds:
            out.append(f"/refusals/{j}/step: step {refusal['step']} is not in the document")
    coverage = data.get("target_coverage")
    if isinstance(coverage, dict):
        has_step, has_input = "at_step" in coverage, "at_input" in coverage
        if has_step == has_input:
            out.append("/target_coverage: exactly one of at_step and at_input is present")
        elif has_step and coverage["at_step"] not in kinds:
            out.append(
                f"/target_coverage/at_step: step {coverage['at_step']} is not in the document"
            )
        elif has_input and coverage["at_input"] not in inputs:
            out.append(f"/target_coverage/at_input: {coverage['at_input']} is not an input id")
    return out


# ---------------------------------------------------------------------------- the build


@dataclass
class _Parts:
    """The loads and the steps of a plan, before the plan is made."""

    steps: list[Step]
    gaps: list[Gap]
    groups: list[PlanGroup]
    ids: list[str]


class _Reader:
    def __init__(
        self,
        target: Path,
        raw: bytes,
        data: dict[str, Any],
        base: Path,
        sites: Sites,
        run_time: datetime | str | None,
    ) -> None:
        self.target = target
        self.raw = raw
        self.digest = sha256(raw).hexdigest()
        self.data = data
        self.base = base
        self.sites = sites
        self.run_time = run_time
        self.contract: Contract = load_contract(CONTRACT)
        self.root = ""
        self.follows = f"{CONTRACT}@{self.contract.commit or 'draft'}"
        self.here = found_path(target, Path.cwd())
        #: The dimensions the spec model derives for each node, and the change written per step.
        self.model: dict[str, list[str]] = {}
        self.changes: dict[str, dict[str, Any]] = {}
        #: The notation each step is drawn with, its indices read from the document.
        self.drawn: dict[str, Notation | None] = {}
        #: Steps the spec model cannot follow: their array is ``<id>.rows``, as declared.
        self.unknown: set[str] = set()

    # ------------------------------------------------------------ paths

    def place(self, rel: str) -> str:
        return relative(str(PurePosixPath(self.root) / rel), self.base, self.sites)

    def clean(self, value: Any) -> Any:
        """Strings that start a path, or hold one, go through the private-path rules."""
        if isinstance(value, str):
            return self._clean_text(value)
        if isinstance(value, Mapping):
            return {k: self.clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.clean(v) for v in value]
        return value

    def _clean_text(self, text: str) -> str:
        if text.startswith(("/", "~")) and " " not in text:
            return str(scrub(text, self.base, self.sites))
        if " " not in text and "/" in text and "{" not in text:
            return self.place(text)
        if " " in text:
            return " ".join(self._token(t, True) for t in text.split(" "))
        return self._token(text) if "{" in text else text

    def _token(self, token: str, sentence: bool = False) -> str:
        """One word of a text. A word that is a private path keeps its last part.

        In a sentence, a word that holds ``/`` and is no URI is also rewritten when the root
        joined with it is private.
        """
        bare = token.strip("'\"(),;")
        parts = bare.split("/")
        if bare.startswith(("/", "~")):
            return token.replace(bare, str(scrub(bare, self.base, self.sites)))
        if ".." in parts or "home_dirs" in parts:
            return token.replace(bare, self.place(bare))
        word = sentence and "/" in bare and "://" not in bare and "{" not in bare
        if word and _is_private(str(PurePosixPath(self.root) / bare)):
            return token.replace(bare, self.place(bare))
        return token

    # ------------------------------------------------------------ the entry

    def read(self) -> AdapterResult:
        problem = self._version_problem()
        if problem is not None:
            return self._refusal("unknown-version", problem)
        version = self.data["schema_version"]
        kind = self.data.get("document")
        if kind not in ("manifest", "dry-run"):
            first = f"/document: {_short(kind)} is not one of manifest, dry-run"
            return self._refusal("invalid-document", self._failure(version, [first]), version)
        schema = (
            self.contract.manifest_schema(version)
            if kind == "manifest"
            else self.contract.dryrun_schema(version)
        )
        errors = validate(self.data, schema)
        if not errors:
            errors = _step_rules(self.data)
        if errors:
            return self._refusal("invalid-document", self._failure(version, errors), version, kind)
        self.root = self.data["root"]
        return self._plan(kind, version)

    def _failure(self, version: Version, errors: Sequence[str]) -> str:
        text = (
            f"The document fails {_version_words(version)}: {errors[0]}. "
            f"It has {_plural(len(errors), 'failure')}."
        )
        return str(scrub(text, self.base, self.sites))

    def _version_problem(self) -> str | None:
        versions = self.contract.versions()
        reads = f"okasa reads {CONTRACT} documents of {_versions_text(versions)}."
        if "schema_version" not in self.data:
            return f"The document has no schema_version, so okasa does not read it. {reads}"
        value = self.data["schema_version"]
        if not isinstance(value, bool) and value in versions:
            return None
        numbers = [v for v in versions if isinstance(v, int)]
        if isinstance(value, int) and not isinstance(value, bool):
            if not numbers or value > max(numbers):
                return (
                    f"The document has schema_version {value}, newer than okasa's copy of the "
                    f"contract. okasa reads {_versions_text(versions)}."
                )
            return (
                f"The document has schema_version {value}, which okasa does not know. "
                f"okasa reads {_versions_text(versions)}."
            )
        shown = str(scrub(_short(value), self.base, self.sites))
        return (
            f"The document's schema_version is {shown}, neither draft nor an integer, "
            f"so okasa does not read it. {reads}"
        )

    # ------------------------------------------------------------ the refusal plan (4.8)

    def _refusal(
        self, kind: str, text: str, version: Version | None = None, document: str | None = None
    ) -> AdapterResult:
        if kind == "unknown-version":
            raw = self.data.get("schema_version")
            known = (isinstance(raw, int) and not isinstance(raw, bool)) or raw == DRAFT
            version = raw if known else None
            doc = self.data.get("document")
            document = doc if doc in ("manifest", "dry-run") else None
        source = "planned" if self.data.get("document") == "dry-run" else "as-run"
        gap = Gap(kind=kind, text=text)
        name = self.target.name
        record = DocumentRecord(
            kind=document,
            schema_version=version,
            sha256=self.digest,
            path=self.here,
            contract="draft" if self.contract.draft else self.contract.commit,
        )
        spec = from_dict(
            {
                "id": _slug(self.target.stem),
                "title": f"{CONTRACT} · {name} · not read",
                "schematic": True,
                "provenance": {"repository": CONTRACT, "paths": [name]},
                "nodes": [
                    {
                        "id": "document",
                        "kind": "data",
                        "label": f"{name} · not read",
                        "caveats": [text],
                    }
                ],
                "meta": {
                    "plan": {
                        "adapter": CONTRACT,
                        "follows": self.follows,
                        "source": source,
                        "complete": False,
                        "gaps": [{"kind": kind, "text": text}],
                    }
                },
            },
            origin=name,
        )
        plan = PlanDocument(
            tool=Tool(name=CONTRACT, version="?", follows=self.follows, adapter=CONTRACT),
            config=ConfigRef(path=self.here, sha256=self.digest, format="json"),
            okasa_version=__version__,
            run_time=_when(self.run_time),
            mode="concept",
            spec=self._spec_dict(spec),
            complete=False,
            gaps=[gap],
            source=source,
            document=record,
        )
        label = "document not read" if kind == "unknown-version" else "document invalid"
        checks = (Check(label, "fail", detail=text),)
        return self._result(spec, checks, plan)

    def _spec_dict(self, spec: Any) -> dict[str, Any]:
        out = scrub(mark_external(to_dict(spec), self.base, self.sites), self.base, self.sites)
        for node in out.get("nodes", []):
            for record in node.get("config") or ():
                value = record.get("value")
                if isinstance(value, str) and len(value) > _VALUE_LIMIT:
                    record["value"] = value[: _VALUE_LIMIT - 1] + "…"
        assert isinstance(out, dict)
        return out

    def _result(self, spec: Any, checks: tuple[Check, ...], plan: PlanDocument) -> AdapterResult:
        flow = Flow.from_spec(spec)
        for c in checks:
            flow.check(c.label, c.status, node=c.node, detail=c.detail, key=c.key)
        return AdapterResult(
            flow=flow,
            checks=checks,
            config=ConfigFile(self.here, self.digest, "json"),
            adapter=CONTRACT,
            follows=plan.tool.follows,
            files={},
            sites=self.sites,
            plan=plan,
        )

    # ------------------------------------------------------------ the plan

    def _plan(self, kind: str, version: Version) -> AdapterResult:
        from okasa.adapters.cil_flow import build_flow

        data = self.data
        parts = self._steps()
        flow_spec = build_flow(self, parts.steps, parts.groups, parts.gaps, kind)
        source = "planned" if kind == "dry-run" else "as-run"
        library = data["library"]
        config = data["config"]
        plan = PlanDocument(
            tool=Tool(
                name=CONTRACT,
                version=library.get("commit") or library["version"],
                follows=self.follows,
                adapter=CONTRACT,
            ),
            config=ConfigRef(
                path=self.place(config["path"]), sha256=config["sha256"], format="toml"
            ),
            okasa_version=__version__,
            run_time=_when(self.run_time),
            mode="concept",
            groups=parts.groups,
            dims=self._dims(parts.steps),
            arrays=self._arrays(parts.steps),
            steps=parts.steps,
            spec=self._spec_dict(flow_spec),
            complete=not parts.gaps,
            gaps=parts.gaps,
            annotations=self._annotations(),
            source=source,
            document=self._record(kind, version, parts),
            coverage=self._coverage(parts) if kind == "manifest" else None,
            order_constraints=[
                OrderConstraint(
                    before=p["before"], after=p["after"], reason=str(self.clean(p["reason"]))
                )
                for p in data["order_constraints"]
            ],
        )
        checks = self._checks(version, kind, parts.gaps)
        return self._result(flow_spec, checks, plan)

    def _checks(self, version: Version, kind: str, gaps: Sequence[Gap]) -> tuple[Check, ...]:
        out = [Check(f"document read: {_version_words(version)}, {kind}", "ok")]
        for gap in gaps:
            if gap.kind in ("unknown-op", "conflict"):
                out.append(Check(gap.text.split(". ")[0].rstrip(".") + "", "warn", node=gap.step))
        return tuple(out)

    # ------------------------------------------------------------ steps (4.3, 4.4)

    def _steps(self) -> _Parts:
        data = self.data
        registry = self.contract.registry
        gaps: list[Gap] = []
        groups = [PlanGroup(number=1, title="Inputs")]
        steps: list[Step] = []
        read_dims = self._read_dims()
        for k, inp in enumerate(data["inputs"], 1):
            steps.append(self._load(inp, k, read_dims.get(inp["id"], []), gaps))
        ids = self._ids()
        numbers = self._numbers(data["steps"])
        runs = _runs(data["steps"])
        previous = None
        for doc, group in zip(data["steps"], runs, strict=True):
            if group != previous:
                groups.append(PlanGroup(number=group, title=GROUP_TITLES[_key(doc)]))
                previous = group
        order = self._order_notes(data["steps"])
        for doc, step_id, group in zip(data["steps"], ids, runs, strict=True):
            steps.append(self._step(doc, step_id, group, numbers, ids, order, registry, gaps))
        return _Parts(steps, gaps, groups, ids)

    def _ids(self) -> list[str]:
        """The id of each step: the document's own, which does not move when a step is added."""
        return [doc["id"] for doc in self.data["steps"]]

    def _read_dims(self) -> dict[str, list[str]]:
        """The key columns of an input: those of the first read step that reads it."""
        found: dict[str, list[str]] = {}
        for doc in self.data["steps"]:
            if doc["kind"] == "read":
                for ident in doc["inputs"]:
                    found.setdefault(ident, list(doc["dims_out"]))
        return found

    def _load(self, inp: Mapping[str, Any], k: int, dims: list[str], gaps: list[Gap]) -> Step:
        ident = inp["id"]
        node = f"in.{ident}"
        if dims:
            self.model[node] = list(dims)
        title, symbol = INPUT_NOTATION.get(inp["role"], (inp["role"].replace("_", " "), ident))
        where = self.place(inp["path"])
        pattern = inp.get("pattern")
        right = str(self.clean(pattern)) if pattern else PurePosixPath(where).name
        producers = [
            Producer(
                title=str(self.clean(p["title"])),
                source="declared",
                by=self.clean(p["by"]) if p.get("by") else None,
                note=self.clean(p["note"]) if p.get("note") else None,
            )
            for p in inp.get("produced_by", [])
        ]
        if inp["role"] in ("tree", "sibling") and "produced_by" not in inp:
            gaps.append(
                Gap(
                    kind="upstream",
                    step=node,
                    text="The document does not record the steps that made this input before "
                    "the library.",
                )
            )
        return Step(
            id=node,
            number=f"1.{k}",
            group=1,
            op="load",
            title=title,
            formula=f"{symbol} ← {right}",
            outputs=[
                Output(
                    name=node,
                    symbol=symbol,
                    dims=[DimSize(name=d) for d in dims],
                    file=where,
                    sha256=inp.get("sha256"),
                    document_sha256=inp.get("document_sha256"),
                )
            ],
            group_title="Inputs",
            produced_by=producers,
        )

    def _step(
        self,
        doc: Mapping[str, Any],
        step_id: str,
        group: int,
        numbers: Mapping[int, str],
        ids: Sequence[str],
        notes: Mapping[str, str],
        registry: Any,
        gaps: list[Gap],
    ) -> Step:
        op, kind = doc["op"], doc["kind"]
        entry = NOTATION.get(op)
        known = registry.ops.get(op)
        notation = entry if entry is not None and kind in entry.kinds else None
        if known is None:
            gaps.append(
                Gap(
                    kind="unknown-op",
                    step=step_id,
                    text=f"The op {op} is not in okasa's copy of the op registry "
                    f"(list {registry.list_version}). The step is drawn from the document alone.",
                )
            )
        if entry is not None and notation is None:
            gaps.append(
                Gap(
                    kind="conflict",
                    step=step_id,
                    text=f"The document states that {op} is a {kind} step. okasa's notation draws "
                    f"it as {_list_words(entry.kinds)}. The plan draws it from the document alone.",
                )
            )
        stated = doc["linear"]
        if notation is not None and notation.concept:
            linear = operation_properties(notation.concept)[0]
            if linear is not None and stated is not None and linear != stated:
                words = "linear" if stated else "not linear"
                gaps.append(
                    Gap(
                        kind="conflict",
                        step=step_id,
                        text=f"The document states that {op} is {words}. okasa's concept "
                        f"{notation.concept} states the other. The plan follows the document.",
                    )
                )
        reads = [self.array(ids[n - 1]) for n in doc["reads"]]
        inputs = reads + [f"in.{i}" for i in doc["inputs"]]
        dims_out = list(doc["dims_out"])
        plan_change, unknown = self._change(step_id, doc, inputs)
        own = f"{step_id}.rows" if unknown else step_id
        outputs = [Output(name=own, dims=[DimSize(name=d) for d in dims_out])]
        for ident in doc["outputs"]:
            out = next(o for o in self.data["outputs"] if o["id"] == ident)
            outputs.append(
                Output(
                    name=f"out.{ident}",
                    file=self.place(out["path"]),
                    rows=out.get("rows"),
                    sha256=out.get("sha256"),
                    dims=[DimSize(name=d) for d in dims_out],
                )
            )
        notation = self._indexed(notation, doc)
        self.drawn[step_id] = notation
        formula = notation.formula if notation else ""
        note = notes.get(step_id)
        retired = known.retired if known is not None else None
        if note is None and retired is not None and known is not None:
            note = (
                f"{op} is retired in list {retired}. Read with its meaning of list {known.since}."
            )
        return Step(
            id=step_id,
            number=numbers[doc["n"]],
            group=group,
            op=notation.verb if notation else kind,
            title=notation.title if notation else op,
            formula=formula,
            formula_tex=list(notation.formula_tex) if notation else [],
            inputs=inputs,
            outputs=outputs,
            transform=_plan_transform(plan_change, doc["kind"] == "contract"),
            linear=None,
            commutes="unknown",
            group_title=GROUP_TITLES[(doc["pass"], doc["unit"])],
            level=notation.level if notation else None,
            config_keys=list(doc["keys"]),
            note=note,
            n=doc["n"],
            pass_=doc["pass"],
            unit=doc["unit"],
            dims_in=list(doc["dims_in"]),
            rows_in=doc.get("rows_in"),
            rows_out=doc.get("rows_out"),
            params=self.clean(doc["params"]),
            stated_linear=stated,
            stated_transforms=doc["transforms"],
            meaning=known.meaning if known is not None else None,
        )

    def array(self, step_id: str) -> str:
        """The array a step makes: its id, or ``<id>.rows`` when the spec declares it."""
        return f"{step_id}.rows" if step_id in self.unknown else step_id

    def _indexed(self, notation: Notation | None, doc: Mapping[str, Any]) -> Notation | None:
        """The notation with what the document states: the columns the step removes, whether
        its statistic is weighted, its kind of weights and the array it reads.
        """
        if notation is None:
            return None
        gone = _split(doc["kind"], doc["dims_in"], doc["dims_out"])[0]
        params = doc["params"]
        found = indexed(doc["op"], gone, params.get("weighted") is True, params, self._operand(doc))
        if found is None:
            return notation
        symbol, formula, tex = found
        return replace(notation, symbol=symbol, formula=formula, formula_tex=tex)

    def _operand(self, doc: Mapping[str, Any]) -> tuple[str, str] | None:
        """The symbol of the array a step reads: the left side of the formula that made it."""
        n = doc["reads"][0] if doc["reads"] else None
        while n is not None:
            step = self.data["steps"][n - 1]
            drawn = self.drawn.get(self._ids()[n - 1])
            found = _LEFT.match(drawn.formula) if drawn is not None else None
            if found is not None:
                text = found.group(1)
                return text, _TEX_SYMBOLS.get(text, text)
            n = step["reads"][0] if step["reads"] else None
        return None

    def _change(
        self, step_id: str, doc: Mapping[str, Any], inputs: Sequence[str]
    ) -> tuple[dict[str, Any], bool]:
        """The change the plan writes for a step, and whether the spec model cannot follow it.

        The change comes from the document's own ``dims_in`` and ``dims_out`` and nothing else.
        When the spec model, fed by the steps this one reads, would not end at ``dims_out``, the
        spec gets ``unknown`` for the step and a declared array holds the document's dimensions.
        """
        fed = [self.model[i] for i in inputs if i in self.model]
        merged: list[str] = []
        for dims in fed:
            merged += [d for d in dims if d not in merged]
        out = list(doc["dims_out"])
        # a read of an input that holds no dimensions in the model makes the columns it states
        spec = change(doc["kind"], doc["dims_in"], out, bool(fed))
        # a check changes no value and nothing reads it: the spec never declares an array for it
        unknown = bool(fed) and doc["kind"] != "check" and not _agrees(merged, spec, out)
        self.changes[step_id] = {"unknown": True} if unknown else spec
        name = f"{step_id}.rows" if unknown else step_id
        if unknown:
            self.unknown.add(step_id)
            self.model[name] = out
        elif fed or not inputs or doc["kind"] == "read":
            self.model[name] = _apply(merged, spec)
        return spec, unknown

    def _order_notes(self, steps: Sequence[Mapping[str, Any]]) -> dict[str, str]:
        """For each later step of an order constraint, the note that names its earlier partners
        and quotes the document's reasons.

        Reasons that start with the same words share them, and each ends with the number of its
        partner: ``keeps its order after 2.5 and 2.6: A quantile ... with the sibling (2.5) and
        the spatial sum (2.6)``."""
        number = {doc["id"]: n for doc, n in zip(steps, self._numbers(steps).values(), strict=True)}
        partners: dict[str, dict[str, list[str]]] = {}
        for pair in self.data["order_constraints"]:
            reason = str(self.clean(pair["reason"])).strip().rstrip(".")
            by_reason = partners.setdefault(pair["after"], {})
            by_reason.setdefault(reason, []).append(pair["before"])
        out = {}
        for later, by_reason in partners.items():
            rows = [
                (reason, sorted(set(earlier), key=lambda e: number[e]))
                for reason, earlier in by_reason.items()
            ]
            rows.sort(key=lambda r: number[r[1][0]])
            clusters: list[list[tuple[str, list[str]]]] = []
            for row in rows:
                home = next(
                    (c for c in clusters if len(_shared_words([c[0][0], row[0]])) >= 20), None
                )
                if home is None:
                    clusters.append([row])
                else:
                    home.append(row)
            parts = []
            for cluster in clusters:
                names = _list_words([number[e] for _, earlier in cluster for e in earlier])
                head = _shared_words([reason for reason, _ in cluster]) if len(cluster) > 1 else ""
                if not head:
                    parts.append(f"keeps its order after {names}: {cluster[0][0]}")
                    continue
                tails = [
                    f"{reason[len(head) :]} ({_list_words([number[e] for e in earlier])})"
                    for reason, earlier in cluster
                ]
                parts.append(f"keeps its order after {names}: {head}{_list_words(tails)}")
            out[later] = ". It ".join(parts)
        return out

    def _numbers(self, steps: Sequence[Mapping[str, Any]]) -> dict[int, str]:
        counters: dict[int, int] = {}
        out = {}
        for doc, group in zip(steps, _runs(steps), strict=True):
            counters[group] = counters.get(group, 0) + 1
            out[doc["n"]] = f"{group}.{counters[group]}"
        return out

    # ------------------------------------------------------------ legends

    def _dims(self, steps: Sequence[Step]) -> list[PlanDim]:
        order: list[str] = []
        for step in steps:
            for output in step.outputs:
                for d in output.dims:
                    if d.name not in order:
                        order.append(d.name)
        out = []
        for name in order:
            symbol, role, meaning = DIM_NOTATION.get(name, (name, "other", ""))
            out.append(PlanDim(name=name, symbol=symbol, meaning=meaning or None, role=role))
        return out

    def _arrays(self, steps: Sequence[Step]) -> list[PlanArray]:
        made: dict[str, tuple[Step, Output]] = {o.name: (s, o) for s in steps for o in s.outputs}
        names: list[str] = []
        for step in steps:
            for name in [*step.inputs, *(o.name for o in step.outputs)]:
                if name not in names:
                    names.append(name)
        out = []
        for name in names:
            found = made.get(name)
            owner = found[0] if found else None
            output = found[1] if found else None
            if owner is not None and owner.op == "load":
                meaning = owner.title
            elif name.startswith("out."):
                meaning = "output file"
            else:
                meaning = f"result of {owner.title}" if owner is not None else name
            out.append(
                PlanArray(name=name, symbol=output.symbol if output else None, meaning=meaning)
            )
        return out

    # ------------------------------------------------------------ the record (4.7)

    def _record(self, kind: str, version: Version, parts: _Parts) -> DocumentRecord:
        data = self.data
        lib = data["library"]
        leaf = data.get("leaf_format")
        leaves = data["leaves"]
        year = data.get("year_coverage")
        registry = self.contract.registry
        by_n = {d["n"]: parts.ids[i] for i, d in enumerate(data["steps"])}
        refusals = (
            [
                RefusalRecord(
                    check=r["check"],
                    step=by_n.get(r["step"]) if "step" in r else None,
                    unit=r["unit"],
                    count=r["count"],
                    reason=str(self.clean(r["reason"])),
                )
                for r in data["refusals"]
            ]
            if kind == "manifest"
            else None
        )
        return DocumentRecord(
            kind=kind,
            schema_version=version,
            sha256=self.digest,
            path=self.here,
            library=LibraryRef(
                name=lib["name"], version=lib.get("version"), commit=lib.get("commit")
            ),
            created=data.get("created"),
            stage=data["stage"],
            ops_list_version=data["ops_list_version"],
            registry_list_version=registry.list_version,
            contract="draft" if self.contract.draft else self.contract.commit,
            include_mean=data["include_mean"],
            leaf_format=LeafFormat(**leaf) if leaf else None,
            leaves=LeafCounts(**leaves),
            passes=[PassRecord(**p) for p in data["passes"]],
            refusals=refusals,
            year_coverage=YearCoverage(**year) if year else None,
        )

    def _coverage(self, parts: _Parts) -> Coverage | None:
        if "target_coverage" not in self.data:
            return None
        found = self.data["target_coverage"]
        if found is None:
            return Coverage(weighted=False)
        at = f"in.{found['at_input']}" if "at_input" in found else parts.ids[found["at_step"] - 1]
        return Coverage(
            step=at,
            basis=found["basis"],
            targets=found["targets"],
            left_out=[
                LeftOut(reason=str(self.clean(x["reason"])), count=x["count"])
                for x in found["left_out"]
            ],
            partial=Partial(
                count=found["partial"]["count"], smallest=found["partial"].get("smallest")
            ),
            basis_behind=found["basis_behind"],
            weighted=True,
        )

    def _annotations(self) -> dict[str, Any]:
        run: dict[str, Any] = {}
        slurm = self.data.get("slurm")
        if slurm:
            run["slurm.job_id"] = slurm.get("array_job_id") or slurm["job_id"]
            if "array_task_id" in slurm:
                run["slurm.array_task"] = int(slurm["array_task_id"])
        after = self.data.get("slurm_after") or {}
        for key in (
            "state",
            "start",
            "end",
            "elapsed_s",
            "cpu_used_s",
            "cpu_hours",
            "max_rss_bytes",
            "req_mem_bytes",
        ):
            if key in after:
                run[f"slurm.{key}"] = after[key]
        if run:
            run["slurm.source"] = "manifest"
        return {"run": run}

    # ------------------------------------------------------------ config records

    def config_value(self, key: str) -> str | None:
        """The value of a config key in ``config.validated``, as short text. Never the file."""
        node: Any = self.data["config"]["validated"]
        for part in key.split("."):
            match = _KEY.fullmatch(part)
            if match is None or not isinstance(node, Mapping) or match.group(1) not in node:
                return None
            node = node[match.group(1)]
            if match.group(2) is not None:
                index = int(match.group(2))
                if not isinstance(node, list) or index >= len(node):
                    return None
                node = node[index]
        node = self.clean(node)
        if isinstance(node, str):
            text = node
        elif isinstance(node, bool):
            text = "true" if node else "false"
        else:
            text = json.dumps(node, ensure_ascii=False)
        return text if len(text) <= _VALUE_LIMIT else text[: _VALUE_LIMIT - 1] + "…"


def _shared_words(texts: Sequence[str]) -> str:
    """The words every text starts with, up to and with the last space they share."""
    if not texts:
        return ""
    first = texts[0]
    k = 0
    while k < len(first) and all(len(s) > k and s[k] == first[k] for s in texts):
        k += 1
    head = first[: first.rfind(" ", 0, k + 1) + 1] if k < len(first) else first
    for article in ("the ", "a ", "an "):  # each tail keeps its own article
        if head.endswith(" " + article):
            head = head[: -len(article)]
    return head


def _split(
    kind: str, dims_in: Sequence[str], dims_out: Sequence[str]
) -> tuple[list[str], list[str]]:
    removed = [d for d in dims_in if d not in dims_out]
    added = [d for d in dims_out if d not in dims_in]
    return removed, added


def change(kind: str, dims_in: Sequence[str], dims_out: Sequence[str], fed: bool) -> dict[str, Any]:
    """The change of dimensions of a step, as the keys of a spec ``transform``.

    It reads the document's own ``dims_in`` and ``dims_out`` and nothing else (the table of the
    contract page). A contraction contracts every removed column into the added ones, taken
    together as one key: the first added is the target and each other added column is introduced.
    With no added column each removed is reduced. A reduce reduces each removed and introduces each
    added. A select drops labels. Any other kind removes nothing and introduces each added column.
    A read has no change, unless nothing feeds it.
    """
    removed, added = _split(kind, dims_in, dims_out)
    if kind == "read":
        return {} if fed else {"introduce": list(dims_out)} if dims_out else {}
    out: dict[str, Any] = {}
    if kind == "contract" and removed and added:
        out["contract"] = dict.fromkeys(removed, added[0])
        added = added[1:]
    elif kind in ("contract", "reduce") and dims_in and removed:
        out["reduce"] = removed
    elif kind == "select" and removed:
        out["select"] = dict.fromkeys(removed, "?")
    if added and (dims_in or kind in ("contract", "reduce", "select", "label")):
        out["introduce"] = added
    return out


def _apply(dims: Sequence[str], spec: Mapping[str, Any]) -> list[str]:
    """The dimensions after a change, as the spec model derives them."""
    out = list(dims)
    for src, dst in spec.get("contract", {}).items():
        out = [dst if d == src else d for d in out]
    out = list(dict.fromkeys(out))
    gone = {*spec.get("reduce", []), *spec.get("select", {})}
    out = [d for d in out if d not in gone]
    return out + [d for d in spec.get("introduce", []) if d not in out]


def _agrees(merged: Sequence[str], spec: Mapping[str, Any], out: Sequence[str]) -> bool:
    """True when the spec model, fed with ``merged``, ends at ``out`` with no complaint."""
    removed = {*spec.get("contract", {}), *spec.get("reduce", []), *spec.get("select", {})}
    if not removed <= set(merged) or set(spec.get("introduce", [])) & set(merged):
        return False
    return set(_apply(merged, spec)) == set(out)


def _plan_transform(spec: Mapping[str, Any], contraction: bool = False) -> list[Transform]:
    """The plan's form of a change.

    A contraction into a key of several columns names the first as the target of the
    ``contract-into``. Each other column of the key is an ``introduce`` whose ``into`` is that
    first column (a plan read from a document).
    """
    out: list[Transform] = []
    contract = spec.get("contract", {})
    first = next(iter(contract.values()), None) if contraction else None
    for src, dst in contract.items():
        out.append(Transform(dim=src, kind="contract-into", into=dst))
    for dim in spec.get("reduce", []):
        out.append(Transform(dim=dim, kind="reduce"))
    for dim in spec.get("select", {}):
        out.append(Transform(dim=dim, kind="select", by="labels"))
    for dim in spec.get("introduce", []):
        out.append(Transform(dim=dim, kind="introduce", into=first))
    return out
