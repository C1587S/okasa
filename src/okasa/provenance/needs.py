"""The files a run needs, who needs a file, and files no plan names.

Pure functions over plans. Nothing here prints, deletes, moves, renames or writes a
file. A plan is read, a file on disk is looked at for its existence, its size and the
SHA-256 of its bytes, and no data value is read. No path is printed absolute: a
resolved path lives in memory only.

>>> from okasa.provenance.needs import find_plans
>>> found = find_plans(["tests/fixtures/adapters/dscim"])  # doctest: +SKIP
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from dataclasses import replace as updated
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from okasa.provenance.files import (
    HASH_LIMIT,
    Sites,
    relative,
    scrub,
    sha256_file,
    sites_in_force,
)
from okasa.provenance.model import Annotations, PlanDocument, Step, _plan_like, _refusal
from okasa.provenance.text import human_bytes

__all__ = [
    "Base",
    "FileRecord",
    "FoundPlans",
    "LoadedPlan",
    "NeedsReport",
    "check",
    "file_records",
    "find_base",
    "find_plans",
    "load_target",
    "needs",
    "orphans",
    "parse_size",
    "who_needs",
]

FileRole = Literal["source", "derived", "config", "call", "document"]
Status = Literal[
    "present, hash matches",
    "present, hash differs",
    "present, not hashed",
    "missing",
    "not checked",
]
Match = Literal["same path", "same bytes, other path", "inside a named folder", "same name only"]

#: Hash files up to this size by default: 1 GiB.
DEFAULT_LIMIT = HASH_LIMIT
_ROLE_ORDER: tuple[FileRole, ...] = ("document", "config", "call", "source", "derived")
_SKIP_FOLDERS = frozenset({"__pycache__", "node_modules", ".venv", "_build"})
#: Suffixes that hold a plan inside the file, with the extra that reads them.
_EMBEDDED = {
    ".parquet": "parquet",
    ".nc": "data",
    ".nc4": "data",
    ".netcdf": "data",
    ".h5": "data",
    ".hdf5": "data",
    ".svg": None,
}
NO_BASE = "no base. Pass --root DIR"
_MAYBE_PRIVATE = "private path, or missing"
_VARIABLE = re.compile(r"^\$")
_URI = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_WINDOWS = re.compile(r"^[A-Za-z]:[\\/]")
_UNITS = {
    "b": 1,
    "kb": 10**3,
    "mb": 10**6,
    "gb": 10**9,
    "tb": 10**12,
    "kib": 1 << 10,
    "mib": 1 << 20,
    "gib": 1 << 30,
    "tib": 1 << 40,
}


# ------------------------------------------------------------------ the JSON models


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IncompleteEntry(_Model):
    """One cause for an incomplete answer."""

    plan: str
    kind: str = Field(description="A gap kind, or not-read, unstated, tree-leaf, pattern or chain.")
    step: str | None = None
    text: str


class PlanEntry(_Model):
    """A plan that was found, read or not."""

    label: str
    source: str | None = None
    complete: bool | None = None
    read: bool
    error: str | None = None
    tool: str | None = None
    gaps: int = 0


class SkippedEntry(_Model):
    """A file under ``--plans`` that holds no plan, with the reason."""

    path: str
    reason: str


class FileEntry(_Model):
    """One file a plan names."""

    path: str
    role: FileRole
    reads: list[str]
    writes: list[str]
    sha256: str | None
    pattern: str | None
    status: Status
    reason: str | None
    via: str | None
    plan: str


class Reference(FileEntry):
    """A file of a plan that matches the file asked about."""

    match: Match


class Unreferenced(_Model):
    """A file that no known plan references."""

    path: str
    size: int | None
    same_name: list[str]


class Counts(_Model):
    """Files by status. ``present`` holds files that exist and do not differ in hash."""

    present: int = 0
    missing: int = 0
    differs: int = 0
    not_checked: int = 0


class NeedsReport(_Model):
    """The answer of one command. This is the JSON of ``--json`` (``okasa.needs``)."""

    format: Literal["okasa.needs"] = "okasa.needs"
    format_version: Literal[1] = 1
    command: Literal["needs", "who-needs", "orphans"]
    target: str
    complete: bool = Field(description="True when no plan is incomplete or unread.")
    certain: bool = Field(description="True exactly when the exit code is 0.")
    base: str | None = Field(
        None,
        description="Where relative paths start: --root, document root, config hash, "
        "document hash, or null.",
    )
    base_folder: str | None = Field(
        None, description="The base folder as a plan may show it. Never absolute."
    )
    base_file: str | None = Field(
        None, description="For a base found by hash: the file whose hash confirmed it."
    )
    hash_limit: int | None = Field(None, description="Bytes. null: no limit. 0 with no_hash.")
    no_hash: bool = False
    incomplete: list[IncompleteEntry] = Field(default_factory=list)
    plans: list[PlanEntry] = Field(default_factory=list)
    skipped: list[SkippedEntry] = Field(default_factory=list)
    searched: list[str] = Field(default_factory=list)
    files: list[FileEntry] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    unreferenced: list[Unreferenced] = Field(default_factory=list)
    counts: Counts = Field(default_factory=Counts)
    unmatched_records: int = 0
    above_limit: int = 0
    notes: list[str] = Field(default_factory=list)

    @property
    def exit_code(self) -> int:
        """0 when the answer is complete and certain, else 1."""
        return 0 if self.certain else 1


def needs_schema() -> dict[str, Any]:
    """The JSON schema of the report of ``okasa needs``, ``who-needs`` and ``orphans``."""
    schema = NeedsReport.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "urn:x-okasa:needs:1"
    schema["title"] = "Okasa needs"
    return schema


# ------------------------------------------------------------------ records


@dataclass(frozen=True)
class FileRecord:
    """A file a plan names. ``where`` is the resolved path, in memory only.

    ``path`` is as the plan prints it, never absolute. ``where`` and ``doc_sha`` never
    reach the printed views or the JSON.
    """

    path: str
    role: FileRole
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    sha256: str | None
    pattern: str | None
    status: Status
    reason: str | None
    via: str | None
    plan: str
    where: Path | None = field(default=None, repr=False, compare=False)
    doc_sha: str | None = field(default=None, repr=False, compare=False)
    maybe_private: bool = field(default=False, repr=False, compare=False)

    def entry(self) -> FileEntry:
        """The record as the JSON holds it."""
        return FileEntry(
            path=self.path,
            role=self.role,
            reads=list(self.reads),
            writes=list(self.writes),
            sha256=self.sha256,
            pattern=self.pattern,
            status=self.status,
            reason=self.reason,
            via=self.via,
            plan=self.plan,
        )


@dataclass(frozen=True)
class Base:
    """The folders that relative paths start from, in memory, and the text that names them.

    Attributes
    ----------
    folders
        Absolute folders. The first one that holds a file wins, else the first.
    kind
        ``--root``, ``document root``, ``config hash``, ``document hash`` or ``none``.
    shown
        The first folder as a plan may show it. Never absolute.
    confirmed_by
        The file whose hash confirmed the folder, for the two hash kinds.
    names
        A document read directly: the path each node of the plan has in the document,
        relative to the root. The plan keeps only the last component of a private path.
    document_file
        A document read directly: the document itself.
    """

    folders: tuple[Path, ...] = ()
    kind: str = "none"
    shown: str | None = None
    confirmed_by: str | None = None
    names: Mapping[str, str] = field(default_factory=dict)
    document_file: Path | None = None

    @property
    def text(self) -> str:
        """The base line of the text view."""
        if self.kind == "none":
            return "no base folder for relative paths. Pass --root DIR"
        if self.kind == "--root":
            if self.names:
                return f"paths from {self.shown}, given with --root in place of the document's root"
            return f"paths from {self.shown}, given with --root"
        if self.kind == "document root":
            return "paths from the document's root, which is not shown"
        return f"paths from {self.shown}, confirmed by the hash of {self.confirmed_by}"


@dataclass
class LoadedPlan:
    """A plan found on disk, or the error that kept it from being read."""

    label: str
    path: Path | None
    plan: PlanDocument | None
    error: str | None = None
    names: Mapping[str, str] | None = None
    document_root: str | None = None
    holder: Path | None = None
    identity: str = ""
    shown: str = ""


@dataclass
class FoundPlans:
    """The plans under ``--plans``, the files skipped and the places searched."""

    plans: list[LoadedPlan] = field(default_factory=list)
    skipped: list[SkippedEntry] = field(default_factory=list)
    searched: list[str] = field(default_factory=list)

    @property
    def read(self) -> list[LoadedPlan]:
        """The plans that were read."""
        return [p for p in self.plans if p.plan is not None]


# ------------------------------------------------------------------ sizes


def parse_size(text: str) -> int | None:
    """A size such as ``1GiB``, ``500MB`` or ``0`` in bytes. ``none`` is no limit (None).

    Raises
    ------
    ValueError
        When the text is not a size.
    """
    word = "".join(text.lower().split())
    if word in ("none", "no", "off"):
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([a-z]*)", word)
    if match is None or (match.group(2) or "b") not in _UNITS:
        raise ValueError(f"--hash-limit {text!r} is not a size. Use 1GiB, 500MB, 0 or none")
    return int(float(match.group(1)) * _UNITS[match.group(2) or "b"])


def limit_text(limit: int | None) -> str:
    """``1 GiB`` for a power of two, else decimal units. ``no limit`` for None."""
    if limit is None:
        return "no limit"
    for unit, size in (("TiB", 1 << 40), ("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1 << 10)):
        if limit and limit % size == 0:
            return f"{limit // size} {unit}"
    return human_bytes(limit)


# ------------------------------------------------------------------ finding plans


def _shown(path: Path) -> str:
    """A path as a plan may show it: relative inside the current folder, else its name."""
    return relative(path, Path.cwd())


def _identity(plan: PlanDocument) -> str:
    bare = plan.model_copy(update={"annotations": Annotations()})
    return hashlib.sha256(bare.to_json().encode()).hexdigest()


def _document_names(data: Mapping[str, Any]) -> dict[str, str]:
    """The path of each node of a document, by plan node name, relative to its root."""
    names: dict[str, str] = {}
    config = data.get("config")
    if isinstance(config, Mapping) and isinstance(config.get("path"), str):
        names["config"] = config["path"]
    for key, prefix in (("inputs", "in"), ("outputs", "out")):
        for item in data.get(key) or []:
            if (
                isinstance(item, Mapping)
                and isinstance(item.get("id"), str)
                and isinstance(item.get("path"), str)
            ):
                names[f"{prefix}.{item['id']}"] = item["path"]
    return names


def _loaded(path: Path, plan: PlanDocument, **extra: Any) -> LoadedPlan:
    from okasa.provenance.stamp import private_plan

    plan = private_plan(plan, path.parent)
    return LoadedPlan(
        label=path.name,
        path=path,
        plan=plan,
        identity=_identity(plan),
        shown=_shown(path),
        **extra,
    )


def _failed(path: Path, error: Exception | str) -> LoadedPlan:
    text = error if isinstance(error, str) else str(error).splitlines()[0]
    refused = None if isinstance(error, str) else _refusal(error)
    if refused is not None:  # a plan of another format: the reason, not the error count
        text = refused
    return LoadedPlan(
        label=path.name, path=path, plan=None, error=str(scrub(text)), shown=_shown(path)
    )


def _read_json(path: Path) -> LoadedPlan | str:
    """A plan from a JSON file, or the reason the file is skipped."""
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return "not a plan"
    if not isinstance(data, dict):
        return "not a plan"
    if _plan_like(data):
        try:
            return _loaded(path, PlanDocument.model_validate(data))
        except ValueError as error:
            return _failed(path, error)
    from okasa.adapters import AdapterError, detect_document

    try:
        adapter = detect_document(path)
    except AdapterError as error:
        return _failed(path, error)
    if adapter is None:
        return "not a plan"
    from okasa.provenance import plan as make_plan

    try:
        plan = make_plan(path, adapter=adapter)
    except Exception as error:  # a broken document must not stop the search
        return _failed(path, error)
    root = data.get("root") if isinstance(data.get("root"), str) else None
    return _loaded(path, plan, names=_document_names(data), document_root=root)


def _read_embedded(path: Path) -> LoadedPlan | str:
    from okasa.provenance.stamp import find_plan

    suffix = path.suffix.lower()
    extra = "data" if path.is_dir() else _EMBEDDED.get(suffix)
    try:
        plan = find_plan(path)
    except ValueError as error:
        return _failed(path, error)
    if plan is None:
        if extra is not None and not _extra_installed(extra):
            return f"needs the {extra} extra"
        return "holds no plan"
    return _loaded(path, plan, holder=path)


def _extra_installed(extra: str) -> bool:
    import importlib.util

    modules = {"parquet": ("pyarrow",), "data": ("h5netcdf", "zarr")}[extra]
    return all(importlib.util.find_spec(m) is not None for m in modules)


def _plan_files(folder: Path) -> list[Path]:
    """Every file and ``.zarr`` folder under a folder that may hold a plan, in a fixed order."""
    found: list[Path] = []
    for here, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in _SKIP_FOLDERS)
        keep = []
        for d in dirs:
            full = Path(here) / d
            if full.is_symlink():
                continue
            if d.lower().endswith(".zarr"):
                found.append(full)
            else:
                keep.append(d)
        dirs[:] = keep
        found += [Path(here) / n for n in sorted(names)]
    return sorted(found, key=lambda p: p.as_posix())


def find_plans(paths: Sequence[str | Path], *, recurse: bool = True) -> FoundPlans:
    """Read the plans under files and folders. ``recurse`` is kept for symmetry: always True.

    A file is read as it is. A folder is walked, hidden folders skipped. A ``.json`` is a
    plan or a document an adapter claims. A Parquet, NetCDF, HDF5, SVG or Zarr file may
    hold a plan. Other suffixes are not looked at. A plan found twice is read once.

    Raises
    ------
    FileNotFoundError
        When a path does not exist.
    """
    found = FoundPlans()
    seen: set[str] = set()
    for item in paths:
        root = Path(item)
        if not root.exists():
            raise FileNotFoundError(f"{item} does not exist")
        found.searched.append(_shown(root))
        explicit = not root.is_dir() or root.name.lower().endswith(".zarr")
        for path in [root] if explicit else _plan_files(root):
            result = _read_path(path)
            if result is None:
                continue
            if isinstance(result, str):
                found.skipped.append(SkippedEntry(path=_skipped_text(root, path), reason=result))
                continue
            if result.plan is not None:
                if result.identity in seen:
                    continue
                seen.add(result.identity)
            found.plans.append(result)
    _label(found.plans)
    return found


def _skipped_text(root: Path, path: Path) -> str:
    if root == path:
        return _shown(path)
    return (Path(_shown(root)) / path.relative_to(root)).as_posix()


def _read_path(path: Path) -> LoadedPlan | str | None:
    suffix = path.suffix.lower()
    if path.is_dir():
        return _read_embedded(path) if suffix == ".zarr" else None
    if suffix == ".json":
        return _read_json(path)
    if suffix in _EMBEDDED:
        return _read_embedded(path)
    return None


def _label(plans: list[LoadedPlan]) -> None:
    """Names that stay unique: the file name, then the parent folder, then a number."""
    names = [p.label for p in plans]
    for plan in plans:
        if names.count(plan.label) > 1 and plan.path is not None:
            plan.label = f"{plan.path.parent.name}/{plan.path.name}"
    again = [p.label for p in plans]
    seen: dict[str, int] = {}
    for plan in plans:
        if again.count(plan.label) > 1:
            seen[plan.label] = seen.get(plan.label, 0) + 1
            plan.label = f"{plan.label} ({seen[plan.label]})"


def load_target(target: str | Path, plan: PlanDocument) -> LoadedPlan:
    """The target of ``needs``, once the reader of ``okasa show`` made its plan.

    The file is looked at again for what the plan does not keep: the root of a
    document, the path of each node in it, and whether the file holds the plan itself.
    """
    path = Path(target)
    names: dict[str, str] | None = None
    root: str | None = None
    holder: Path | None = None
    suffix = path.suffix.lower()
    if path.is_file() and suffix == ".json" and plan.source != "config":
        try:
            data = json.loads(path.read_bytes())
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict) and not _plan_like(data):
            names = _document_names(data)
            root = data.get("root") if isinstance(data.get("root"), str) else None
    sidecar = path.with_name(path.name + ".plan.json")
    if (path.is_dir() or suffix in _EMBEDDED) and not sidecar.exists():
        holder = path
    return LoadedPlan(
        label=path.name,
        path=path if path.exists() else None,
        plan=plan,
        names=names,
        document_root=root,
        holder=holder,
        identity=_identity(plan),
        shown=_shown(path),
    )


# ------------------------------------------------------------------ the base


def _confirm(folder: Path, printed: str, sha: str) -> bool:
    for name in dict.fromkeys((printed, Path(printed).name)):
        candidate = folder / name
        if candidate.is_file() and sha256_file(candidate, None) == sha:
            return True
    return False


def find_base(
    plan: PlanDocument,
    plan_path: Path | None,
    roots: Sequence[Path],
    document_root: str | None,
    *,
    names: Mapping[str, str] | None = None,
    document_file: Path | None = None,
) -> Base:
    """The base folder of relative paths, the first rule that applies.

    ``--root``, then the root of a document read directly, then the folder that holds the
    config with the hash the plan records, then the same for the document. The search
    starts at the folder of the plan file, climbs to the filesystem root and ends in the
    current folder. No rule applying gives a base of kind ``none``.
    """
    own = dict(names or {})
    if roots:
        folders = tuple(Path(r).absolute() for r in roots)
        return Base(folders, "--root", _shown(folders[0]), None, own, document_file)
    if document_root is not None and names is not None:
        return Base((Path(document_root),), "document root", None, None, own, document_file)
    start = plan_path.resolve().parent if plan_path is not None else Path.cwd().resolve()
    folders_up = [start, *start.parents, Path.cwd().resolve()]
    records: list[tuple[str, str]] = [(plan.config.path, plan.config.sha256)]
    if plan.document is not None:
        records.append((plan.document.path, plan.document.sha256))
    for printed, sha in records:
        for folder in folders_up:
            if _confirm(folder, printed, sha):
                return Base(
                    (folder,),
                    "config hash" if printed == plan.config.path else "document hash",
                    _shown(folder),
                    Path(printed).name,
                    own,
                    document_file,
                )
    return Base((), "none", None, None, own, document_file)


# ------------------------------------------------------------------ resolving


def _resolve(
    printed: str, key: str, base: Base, sites: Sites
) -> tuple[Path | None, str | None, bool]:
    """The path in memory, or the reason there is none, and whether the name may be private."""
    if _VARIABLE.match(printed):
        return None, "variable", False
    if _URI.match(printed):
        return None, "remote store", False
    if key in base.names and base.folders:
        return _join(base.folders, base.names[key]), None, False
    if printed.startswith("/") or _WINDOWS.match(printed):
        return Path(printed), None, False
    declared = _declared(printed, sites)
    if declared:
        return _first(declared), None, False
    if ":" in printed.split("/")[0] and not _WINDOWS.match(printed):
        return None, "private path", False
    if not base.folders:
        return None, NO_BASE, False
    return _join(base.folders, printed), None, "/" not in printed


def _declared(printed: str, sites: Sites) -> list[Path]:
    out: list[Path] = []
    for root, name in sites.roots:
        if not name or name == root:
            continue
        joiner = "" if name.endswith((":", "/")) else "/"
        if printed == name:
            out.append(Path(root))
        elif printed.startswith(name + joiner):
            out.append(Path(root) / printed[len(name + joiner) :])
    return out


def _first(options: Sequence[Path]) -> Path:
    return next((p for p in options if p.exists()), options[0])


def _join(folders: Sequence[Path], text: str) -> Path:
    if Path(text).is_absolute():
        return Path(text)
    return _first([f / text for f in folders])


def _split_pattern(printed: str) -> tuple[str, str | None]:
    """The folder part of a path with ``{level}`` parts, and the rest."""
    if "{" not in printed:
        return printed, None
    parts = printed.split("/")
    cut = next(i for i, p in enumerate(parts) if "{" in p)
    return "/".join(parts[:cut]) or ".", "/".join(parts[cut:])


def _formula_pattern(step: Step) -> str | None:
    if "←" not in step.formula:
        return None
    right = step.formula.split("←", 1)[1].strip()
    return right if "{" in right else None


def _steps_reading(plan: PlanDocument, name: str) -> list[str]:
    return [s.number for s in plan.steps if name in s.inputs]


def file_records(
    plan: PlanDocument, *, label: str, base: Base | None, sites: Sites | None = None
) -> list[FileRecord]:
    """The files a plan names, in the order document, config, call, sources, derived.

    A load whose file a step of the plan writes is ``derived``. Each record is resolved
    in memory against ``base``. A path that cannot be resolved is ``not checked`` with
    its reason. The rest wait for :func:`check`.
    """
    base = base or Base()
    use = sites if sites is not None else sites_in_force(base.folders[0] if base.folders else None)
    table: dict[tuple[str, FileRole, str | None], dict[str, Any]] = {}

    def add(
        printed: str | None,
        role: FileRole,
        sha: str | None,
        *,
        key: str,
        reads: Sequence[str] = (),
        writes: Sequence[str] = (),
        pattern: str | None = None,
        doc_sha: str | None = None,
    ) -> None:
        if not printed:
            return
        folder, inner = _split_pattern(printed)
        pattern = pattern or inner
        slot = table.setdefault(
            (folder if inner else printed, role, pattern),
            {"key": key, "reads": [], "writes": [], "sha": None, "doc": None},
        )
        slot["reads"] += [r for r in reads if r not in slot["reads"]]
        slot["writes"] += [w for w in writes if w not in slot["writes"]]
        slot["sha"] = slot["sha"] or sha
        slot["doc"] = slot["doc"] or doc_sha

    if plan.document is not None:
        add(plan.document.path, "document", plan.document.sha256, key="document")
    add(plan.config.path, "config", plan.config.sha256, key="config")
    if plan.call is not None:
        add(plan.call.path, "call", plan.call.sha256, key="call")
    written = {o.file for s in plan.steps if s.op != "load" for o in s.outputs if o.file}
    for step in plan.steps:
        for out in step.outputs:
            if not out.file:
                continue
            reads = _steps_reading(plan, out.name)
            if step.op == "load":
                kind: FileRole = "derived" if out.file in written else "source"
                add(
                    out.file,
                    kind,
                    out.sha256,
                    key=out.name,
                    reads=reads,
                    pattern=_formula_pattern(step),
                    doc_sha=out.document_sha256,
                )
            else:
                add(
                    out.file,
                    "derived",
                    out.sha256,
                    key=out.name,
                    reads=reads,
                    writes=[step.number],
                )
    records: list[FileRecord] = []
    for (printed, role, pattern), slot in table.items():
        where, reason, maybe = _resolve(printed, slot["key"], base, use)
        if role == "document" and base.document_file is not None:
            where, reason, maybe = base.document_file, None, False
            printed = Path(printed).name
        records.append(
            FileRecord(
                path=printed,
                role=role,
                reads=tuple(slot["reads"]),
                writes=tuple(slot["writes"]),
                sha256=slot["sha"],
                pattern=pattern,
                status="not checked",
                reason=reason,
                via=None,
                plan=label,
                where=where,
                doc_sha=slot["doc"],
                maybe_private=maybe,
            )
        )
    records.sort(key=lambda r: _ROLE_ORDER.index(r.role))
    return records


# ------------------------------------------------------------------ checking


def check(
    records: list[FileRecord],
    *,
    hash_limit: int | None = DEFAULT_LIMIT,
    hash_files: bool = True,
    holder: Path | None = None,
) -> list[FileRecord]:
    """Look at each file on disk: exists, size and the SHA-256 of whole files.

    A file the plan holds no hash of is never hashed. A file above ``hash_limit`` is
    not hashed. ``holder`` is the file that holds the plan itself: a stamp changed its
    bytes, so the hash the plan holds cannot match.
    """
    return [_check_one(r, hash_limit, hash_files, holder) for r in records]


def _check_one(
    rec: FileRecord, limit: int | None, hash_files: bool, holder: Path | None
) -> FileRecord:
    if rec.where is None:
        return rec
    where = rec.where
    if not where.exists():
        if rec.maybe_private:
            return updated(rec, status="not checked", reason=_MAYBE_PRIVATE)
        return updated(rec, status="missing", reason=None)
    if rec.pattern is not None:
        return updated(rec, status="present, not hashed", reason="pattern not expanded")
    if where.is_dir():
        return updated(rec, status="present, not hashed", reason="a folder")
    if holder is not None and _same_file(where, holder):
        return updated(rec, status="present, not hashed", reason="it holds this plan")
    if rec.sha256 is None:
        return updated(rec, status="present, not hashed", reason="the plan holds no hash")
    if not hash_files:
        return updated(rec, status="present, not hashed", reason="--no-hash")
    if limit is not None and where.stat().st_size > limit:
        return updated(rec, status="present, not hashed", reason=f"larger than {limit_text(limit)}")
    digest = sha256_file(where, None)
    status: Status = "present, hash matches" if digest == rec.sha256 else "present, hash differs"
    return updated(rec, status=status, reason=None)


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


# ------------------------------------------------------------------ incompleteness


def _step_text(plan: PlanDocument, step_id: str | None) -> str | None:
    if step_id is None:
        return None
    for step in plan.steps:
        if step.id == step_id:
            return f"{step.number} {step.title.split(' · ')[0]}"
    return step_id


def _is_tree_load(plan: PlanDocument, step: Step) -> bool:
    """A load of a config plan that names one leaf of a tree of files."""
    if plan.source != "config" or step.op != "load" or step.id != "tree":
        return False
    return any((d.key or "").startswith("tree.") for d in plan.dims)


def _sentence(text: str) -> str:
    return text.strip().rstrip(".")


def incomplete_lines(loaded: LoadedPlan) -> list[IncompleteEntry]:
    """Why the files of one plan may not be all the files of its run."""
    label = loaded.label
    plan = loaded.plan
    if plan is None:
        reason = _sentence(loaded.error or "the file could not be read")
        return [
            IncompleteEntry(
                plan=label,
                kind="not-read",
                text=f"{label}: not read. {reason}. It names no file.",
            )
        ]
    out: list[IncompleteEntry] = []
    for gap in plan.gaps:
        where = _step_text(plan, gap.step)
        head = f"{label} · {where}" if where else label
        if gap.kind == "upstream":
            text = f"{head}: the files that made this input are not listed."
        elif gap.kind in ("unknown-op", "unknown-key", "not-modelled", "newer-list"):
            text = (
                f"{head}: the plan does not state this step, so it may read or write files "
                "the list does not name."
            )
        elif gap.kind in ("unknown-version", "invalid-document"):
            text = f"{label}: not read. {_sentence(gap.text)}. It names no file."
        else:
            continue
        out.append(IncompleteEntry(plan=label, kind=gap.kind, step=gap.step, text=text))
    if plan.complete is None:
        out.append(
            IncompleteEntry(
                plan=label,
                kind="unstated",
                text=f"{label}: the plan does not say whether it is complete.",
            )
        )
    for step in plan.steps:
        if _is_tree_load(plan, step):
            out.append(
                IncompleteEntry(
                    plan=label,
                    kind="tree-leaf",
                    step=step.id,
                    text=f"{label} · {_step_text(plan, step.id)}: the plan names one leaf "
                    "of the tree. The other leaves are not listed.",
                )
            )
        out += _pattern_lines(plan, step, label)
    return out


def _pattern_lines(plan: PlanDocument, step: Step, label: str) -> list[IncompleteEntry]:
    """A tree folder with a pattern: the leaves under it are not checked one by one."""
    if step.op != "load":
        return []
    for output in step.outputs:
        if not output.file:
            continue
        folder, inner = _split_pattern(output.file)
        pattern = _formula_pattern(step) or inner
        if pattern is None:
            continue
        text = (
            f"{label} · {_step_text(plan, step.id)}: the files under {folder} that match "
            f"{pattern} are not checked one by one."
        )
        return [IncompleteEntry(plan=label, kind="pattern", step=step.id, text=text)]
    return []


# ------------------------------------------------------------------ one run


@dataclass
class _Context:
    roots: Sequence[Path]
    hash_limit: int | None
    hash_files: bool
    sites: Sites | None = None
    _records: dict[str, list[FileRecord]] = field(default_factory=dict)
    _bases: dict[str, Base] = field(default_factory=dict)

    def base(self, loaded: LoadedPlan) -> Base:
        if loaded.identity not in self._bases:
            assert loaded.plan is not None
            document_file = (
                loaded.path
                if loaded.names is not None and loaded.path is not None and loaded.path.is_file()
                else None
            )
            self._bases[loaded.identity] = find_base(
                loaded.plan,
                loaded.path,
                self.roots,
                loaded.document_root,
                names=loaded.names,
                document_file=document_file,
            )
        return self._bases[loaded.identity]

    def records(self, loaded: LoadedPlan) -> list[FileRecord]:
        """The records of a plan, resolved and not yet checked on disk."""
        if loaded.identity not in self._records:
            assert loaded.plan is not None
            self._records[loaded.identity] = file_records(
                loaded.plan, label=loaded.label, base=self.base(loaded), sites=self.sites
            )
        return self._records[loaded.identity]

    def checked(self, loaded: LoadedPlan) -> list[FileRecord]:
        return check(
            self.records(loaded),
            hash_limit=self.hash_limit,
            hash_files=self.hash_files,
            holder=loaded.holder,
        )


def _entry(loaded: LoadedPlan) -> PlanEntry:
    plan = loaded.plan
    if plan is None:
        return PlanEntry(label=loaded.label, read=False, error=loaded.error)
    return PlanEntry(
        label=loaded.label,
        source=plan.source,
        complete=plan.complete,
        read=True,
        tool=f"{plan.tool.name} {plan.tool.version}",
        gaps=len(plan.gaps),
    )


def _counts(files: Sequence[FileRecord]) -> Counts:
    counts = Counts()
    for rec in files:
        if rec.status == "missing":
            counts.missing += 1
        elif rec.status == "not checked":
            counts.not_checked += 1
        elif rec.status == "present, hash differs":
            counts.differs += 1
        else:
            counts.present += 1
    return counts


def _base_fields(base: Base) -> dict[str, Any]:
    return {
        "base": None if base.kind == "none" else base.kind,
        "base_folder": base.shown,
        "base_file": base.confirmed_by,
    }


def _sources(records: Sequence[FileRecord]) -> list[FileRecord]:
    return [r for r in records if r.role == "source"]


def needs(
    target: LoadedPlan,
    *,
    plans: FoundPlans | None = None,
    depth: int = 1,
    roots: Sequence[Path] = (),
    hash_limit: int | None = DEFAULT_LIMIT,
    hash_files: bool = True,
    sites: Sites | None = None,
) -> NeedsReport:
    """The files the run of one plan needs, with status, and the files behind its sources.

    With ``plans`` and ``depth`` of 1 or more, each source is followed to the plan that
    made it, by path, by hash or by the hash of the document that made it. Its sources
    are listed with ``via`` set.
    """
    ctx = _Context(roots, hash_limit, hash_files, sites)
    notes: list[str] = []
    if target.plan is None:
        raise ValueError(f"{target.label} holds no plan")
    files = ctx.checked(target)
    incomplete = incomplete_lines(target)
    entries = [_entry(target)]
    if plans is not None and depth > 0:
        chain = _Chain(ctx, plans, depth, target)
        chain.follow(_sources(files), 1)
        files += chain.files
        incomplete += chain.incomplete
        notes += chain.notes
        entries += [_entry(p) for p in chain.expanded]
    base = ctx.base(target)
    files = _say_where(files, base)
    counts = _counts(files)
    complete = not incomplete
    certain = complete and counts.missing == counts.differs == counts.not_checked == 0
    if base.kind == "document root" and counts.missing and not _root_exists(base):
        notes.append("The root of the document is not on this machine. Pass --root DIR.")
    return NeedsReport(
        command="needs",
        target=target.label,
        complete=complete,
        certain=certain,
        hash_limit=hash_limit,
        no_hash=not hash_files,
        incomplete=incomplete,
        plans=entries,
        files=[f.entry() for f in files],
        counts=counts,
        notes=notes,
        **_base_fields(base),
    )


#: The reason of a file that is not under a base folder okasa chose itself.
NOT_FOUND_UNDER = "not found under"


def _say_where(files: list[FileRecord], base: Base) -> list[FileRecord]:
    """A file not found under a base okasa found by a hash is not shown as missing.

    The file may lie under another root. Only a root the user gave, or the root a document
    names, makes a file missing. The status stays ``missing``, the reason says where
    okasa looked and what to do.
    """
    if base.kind not in ("config hash", "document hash"):
        return files
    reason = f"{NOT_FOUND_UNDER} {base.shown}. Pass --root DIR"
    return [
        updated(f, reason=reason) if f.status == "missing" and f.reason is None else f
        for f in files
    ]


def _root_exists(base: Base) -> bool:
    return any(f.exists() for f in base.folders)


class _Chain:
    """Follow the sources of a plan to the plans that made them."""

    def __init__(self, ctx: _Context, found: FoundPlans, depth: int, start: LoadedPlan) -> None:
        self.ctx = ctx
        self.found = found
        self.depth = depth
        self.stack = [start.identity]
        self.files: list[FileRecord] = []
        self.incomplete: list[IncompleteEntry] = []
        self.notes: list[str] = []
        self.expanded: list[LoadedPlan] = []
        self.start = start

    def follow(self, sources: Sequence[FileRecord], level: int) -> None:
        for rec in sources:
            makers = self._makers(rec)
            if not makers:
                if rec.doc_sha:
                    self._line(rec, "made by no plan under --plans")
                continue
            for maker in makers:
                self._enter(rec, maker, level)

    def _enter(self, rec: FileRecord, maker: LoadedPlan, level: int) -> None:
        if maker.identity in self.stack:
            note = f"cycle at {maker.label}"
            if note not in self.notes:
                self.notes.append(note)
            return
        if level > self.depth:
            self._line(rec, f"made by a plan beyond --depth {self.depth}")
            return
        if any(p.identity == maker.identity for p in self.expanded):
            return
        self.expanded.append(maker)
        self.incomplete += incomplete_lines(maker)
        got = [updated(r, via=rec.path) for r in self.ctx.checked(maker) if r.role == "source"]
        self.files += got
        self.stack.append(maker.identity)
        self.follow(got, level + 1)
        self.stack.pop()

    def _line(self, rec: FileRecord, text: str) -> None:
        self.incomplete.append(
            IncompleteEntry(plan=rec.plan, kind="chain", text=f"{rec.plan} · {rec.path}: {text}")
        )

    def _makers(self, rec: FileRecord) -> list[LoadedPlan]:
        """The plans that made a file. The strongest kind of match only: the hash of the
        document that made it, then the hash of the file, then its path."""
        found: list[list[LoadedPlan]] = [[], [], []]
        for loaded in self.found.read:
            if loaded.label == rec.plan:
                continue
            assert loaded.plan is not None
            document = loaded.plan.document
            if rec.doc_sha and document is not None and document.sha256 == rec.doc_sha:
                found[0].append(loaded)
                continue
            for made in self.ctx.records(loaded):
                if made.role != "derived":
                    continue
                if rec.sha256 is not None and made.sha256 == rec.sha256:
                    found[1].append(loaded)
                    break
                mine, theirs = rec.where, made.where
                if mine is not None and theirs is not None and _same_file(mine, theirs):
                    found[2].append(loaded)
                    break
        return next((kind for kind in found if kind), [])


# ------------------------------------------------------------------ who needs a file


def _match(where: Path | None, digest: str | None, name: str, rec: FileRecord) -> Match | None:
    """How a file on disk matches a record of a plan, or None."""
    if rec.where is not None and where is not None:
        if _same_file(where, rec.where):
            return "same path"
        if (rec.pattern is not None or rec.where.is_dir()) and _inside(where, rec.where):
            return "inside a named folder"
    if rec.sha256 is not None and digest is not None and digest == rec.sha256:
        return "same bytes, other path"
    if Path(rec.path).name == name:
        return "same name only"
    return None


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except (ValueError, OSError):
        return False
    return True


def _hash_of(path: Path, ctx: _Context, wanted: bool) -> str | None:
    if not wanted or not ctx.hash_files or not path.is_file():
        return None
    return sha256_file(path, ctx.hash_limit)


def _incomplete_all(found: FoundPlans) -> list[IncompleteEntry]:
    out: list[IncompleteEntry] = []
    for loaded in found.plans:
        out += incomplete_lines(loaded)
    return out


def who_needs(
    file: Path,
    plans: FoundPlans,
    *,
    roots: Sequence[Path] = (),
    hash_limit: int | None = DEFAULT_LIMIT,
    hash_files: bool = True,
    sites: Sites | None = None,
) -> NeedsReport:
    """The plans that reference one file, by path or by bytes. A name alone is a hint."""
    if not file.exists():
        raise FileNotFoundError(f"{file} does not exist")
    if file.is_dir():
        raise ValueError(f"{file.name} is a folder. who-needs takes a file")
    ctx = _Context(roots, hash_limit, hash_files, sites)
    wanted = any(r.sha256 for p in plans.read for r in ctx.records(p))
    digest = _hash_of(file, ctx, wanted)
    refs: list[Reference] = []
    hints: list[Reference] = []
    for loaded in plans.read:
        for rec in ctx.records(loaded):
            how = _match(file, digest, file.name, rec)
            if how is None:
                continue
            item = Reference(**rec.entry().model_dump(), match=how)
            (hints if how == "same name only" else refs).append(item)
    incomplete = _incomplete_all(plans)
    certain = bool(refs) and not incomplete
    return NeedsReport(
        command="who-needs",
        target=file.name,
        complete=not incomplete,
        certain=certain,
        hash_limit=hash_limit,
        no_hash=not hash_files,
        incomplete=incomplete,
        plans=[_entry(p) for p in plans.plans],
        skipped=plans.skipped,
        searched=plans.searched,
        references=refs + hints,
    )


# ------------------------------------------------------------------ files no plan names


def _walk_folder(folder: Path, recurse: bool) -> list[Path]:
    """Files and ``.zarr`` stores under a folder. Hidden names and symlinked folders are left."""
    found: list[Path] = []
    for here, dirs, names in os.walk(folder, followlinks=False):
        keep = []
        for d in sorted(dirs):
            full = Path(here) / d
            if d.startswith(".") or d in _SKIP_FOLDERS or full.is_symlink():
                continue
            if d.lower().endswith(".zarr"):
                found.append(full)
            else:
                keep.append(d)
        dirs[:] = keep if recurse else []
        found += [Path(here) / n for n in sorted(names) if not n.startswith(".")]
    return sorted(found, key=lambda p: p.relative_to(folder).as_posix())


def _size(path: Path) -> int | None:
    try:
        if path.is_dir():
            return sum(
                f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink()
            )
        return path.stat().st_size
    except OSError:
        return None


def orphans(
    folder: Path,
    plans: FoundPlans,
    *,
    recurse: bool = True,
    roots: Sequence[Path] = (),
    hash_limit: int | None = DEFAULT_LIMIT,
    hash_files: bool = True,
    sites: Sites | None = None,
) -> NeedsReport:
    """The files under a folder that no known plan references. Never certain of more.

    A file is referenced when a record of a plan resolves to it, to a folder that holds
    it, or when its SHA-256 equals a hash a plan holds. A plan file under ``--plans`` is
    not listed. Nothing is deleted or changed.
    """
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} is not a folder")
    ctx = _Context(roots, hash_limit, hash_files, sites)
    records = [r for p in plans.read for r in ctx.records(p)]
    hashes = {r.sha256 for r in records if r.sha256}
    names: dict[str, list[str]] = {}
    for rec in records:
        names.setdefault(Path(rec.path).name, []).append(rec.plan)
    plan_files = [p.path for p in plans.plans if p.path is not None]
    listed: list[Unreferenced] = []
    seen_hashes: set[str] = set()
    above = 0
    for path in _walk_folder(folder, recurse):
        if any(_same_file(path, p) for p in plan_files):
            continue
        if any(r.where is not None and _path_hit(path, r) for r in records):
            continue
        size = _size(path)
        if hashes and hash_files and path.is_file():
            if hash_limit is not None and size is not None and size > hash_limit:
                above += 1
            else:
                digest = sha256_file(path, None)
                if digest in hashes and digest is not None:
                    seen_hashes.add(digest)
                    continue
        listed.append(
            Unreferenced(
                path=path.relative_to(folder).as_posix(),
                size=size,
                same_name=sorted(dict.fromkeys(names.get(path.name, []))),
            )
        )
    unresolved = sum(
        1 for r in records if r.where is None and (r.sha256 is None or r.sha256 not in seen_hashes)
    )
    incomplete = _incomplete_all(plans)
    certain = bool(plans.read) and not incomplete and not any(r.where is None for r in records)
    return NeedsReport(
        command="orphans",
        target=_shown(folder),
        complete=not incomplete,
        certain=certain,
        hash_limit=hash_limit,
        no_hash=not hash_files,
        incomplete=incomplete,
        plans=[_entry(p) for p in plans.plans],
        skipped=plans.skipped,
        searched=plans.searched,
        unreferenced=listed,
        unmatched_records=unresolved,
        above_limit=above,
    )


def _path_hit(path: Path, rec: FileRecord) -> bool:
    assert rec.where is not None
    if _same_file(path, rec.where):
        return True
    return (rec.pattern is not None or rec.where.is_dir()) and _inside(path, rec.where)
