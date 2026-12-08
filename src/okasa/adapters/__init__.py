"""Adapters: turn the config file of a research tool into a plan flow with checks.
Submodules are internal. Import from this package.

An adapter reads one config file and returns a :class:`AdapterResult`: a flow
whose nodes record the config keys that produced them, and the checks that can
be decided from the config and from small reachable files. An adapter never
imports the tool it describes, never runs a command and never opens a network
connection. Files other than the config are touched only with ``inspect=True``.

Example
-------
>>> from okasa.adapters import read
>>> result = read("tests/fixtures/adapters/cil_regionalization/config.synthetic.toml",
...               adapter="cil_regionalization")  # doctest: +SKIP
>>> result.flow.to_svg("plan.svg", "graph")  # doctest: +SKIP

Built-in adapters load only when named. Third parties register a subclass of
:class:`Adapter` with :func:`register_adapter` in a module named by an entry
point of the group ``okasa.adapters``.
"""

from __future__ import annotations

import json
import warnings
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar

from okasa.adapters._config import AdapterError
from okasa.provenance.files import (
    Sites,
    found_path,
    mark_external,
    scrub,
    sites_in_force,
    use_sites,
)
from okasa.semantics.model import Check, worst_status

if TYPE_CHECKING:
    from okasa.flow import Flow
    from okasa.provenance.model import PlanDocument

__all__ = [
    "Adapter",
    "AdapterError",
    "AdapterResult",
    "ConfigFile",
    "SourceFile",
    "available_adapters",
    "detect_adapter",
    "detect_document",
    "get_adapter",
    "read",
    "register_adapter",
]

#: Built-in adapters by name, with their modules. Each loads only when named.
_BUILTIN: dict[str, str] = {
    "cil_regionalization": "okasa.adapters.cil_regionalization",
    "dscim": "okasa.adapters.dscim",
}

_REGISTRY: dict[str, type[Adapter]] = {}
_entry_points_loaded = False

A = TypeVar("A", bound="type[Adapter]")


@dataclass(frozen=True)
class ConfigFile:
    """A config file that an adapter read.

    Attributes
    ----------
    path
        The path as given to the adapter.
    sha256
        Hex SHA-256 of the file's bytes.
    format
        ``toml`` or ``yaml``.
    """

    path: str
    sha256: str
    format: str


@dataclass(frozen=True)
class SourceFile:
    """Where a node of the plan lives on disk, as the tool resolves the config.

    Attributes
    ----------
    path
        The local path, relative paths resolved against the config file's folder.
        It may not exist. Provenance writes it relative to that folder, never absolute.
    key
        The config key that names the file, for example ``tree.filename``.
    rename
        File dimension or column name to plan dimension name, when they differ.
    """

    path: str
    key: str | None = None
    rename: Mapping[str, str] = field(default_factory=dict)


_MARKS = {"ok": "ok", "warn": "WARN", "fail": "FAIL", "unknown": "?"}


@dataclass(frozen=True)
class AdapterResult:
    """What an adapter returns for one config file.

    Attributes
    ----------
    flow
        The plan as a flow. The checks are attached to it.
    checks
        The same checks, in a fixed order.
    config
        The config file that was read.
    adapter, follows
        Name of the adapter and the upstream schema it follows, as ``repo@sha``.
    call
        The side file of call arguments, when the adapter read one.
    files
        Node id to the file the tool reads or writes for it, as far as the
        config names one. Nothing is read to fill it.
    sites
        The site file in force when the config was read. The flow and
        the checks show a path only as that file allows.
    plan
        Set by a document reader: the plan it made. ``build_plan`` returns it as it is.
    dim_values
        Labels of a dimension the adapter states itself, in order. They replace the labels a
        config list gives. Never serialized.
    """

    flow: Flow
    checks: tuple[Check, ...]
    config: ConfigFile
    adapter: str
    follows: str
    call: ConfigFile | None = None
    files: Mapping[str, SourceFile] = field(default_factory=dict)
    sites: Sites | None = None
    plan: PlanDocument | None = None
    dim_values: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        """True when a check has status ``fail``."""
        return any(c.status == "fail" for c in self.checks)

    def counts(self) -> dict[str, int]:
        """Number of checks per status, in the order ok, warn, fail, unknown."""
        return {
            s: sum(c.status == s for c in self.checks) for s in ("ok", "warn", "fail", "unknown")
        }

    def report(self) -> str:
        """Return the checks as a plain-text table, one check per line and its detail below."""
        here = Path.cwd()
        head = (
            f"{self.adapter} plan of {found_path(self.config.path, here)}, following {self.follows}"
        )
        if self.call is not None:
            head += f", with call arguments from {found_path(self.call.path, here)}"
        counts = ", ".join(f"{n} {s}" for s, n in self.counts().items())
        lines = [head, f"{len(self.checks)} checks: {counts}", ""]
        node_w = max([len("node"), *(len(c.node or "") for c in self.checks)])
        key_w = max([len("key"), *(len(c.key or "") for c in self.checks)])
        lines.append(f"{'status':<7} {'node':<{node_w}}  {'key':<{key_w}}  check")
        for check in self.checks:
            mark = _MARKS[check.status]
            lines.append(
                f"{mark:<7} {check.node or '':<{node_w}}  {check.key or '':<{key_w}}  {check.label}"
            )
            if check.detail:
                lines.append(f"{'':<7} {'':<{node_w}}  {'':<{key_w}}    {check.detail}")
        worst = worst_status([c.status for c in self.checks])
        lines.append("")
        lines.append(f"worst: {worst or 'none'}")
        return "\n".join(lines) + "\n"

    def checks_json(self) -> str:
        """Return the checks as JSON text, with the config file and the adapter."""
        data = {
            "adapter": self.adapter,
            "follows": self.follows,
            "config": {
                "path": found_path(self.config.path, Path.cwd()),
                "sha256": self.config.sha256,
            },
            "call": None
            if self.call is None
            else {"path": found_path(self.call.path, Path.cwd()), "sha256": self.call.sha256},
            "counts": self.counts(),
            "checks": [
                {
                    "status": c.status,
                    "node": c.node,
                    "key": c.key,
                    "label": c.label,
                    "detail": c.detail,
                }
                for c in self.checks
            ],
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


class Adapter(ABC):
    """Base class of a config adapter. Subclasses read one kind of config file.

    Attributes
    ----------
    name
        Set by :func:`register_adapter`.
    suffixes
        File suffixes the adapter reads, for example ``(".toml",)``.
    follows
        The upstream schema it follows, as ``repo@sha``.
    calls
        True when the adapter takes a side file of call arguments (``--call``).
    sections
        Top-level keys that mark a config of this adapter. ``detect_adapter`` reads them.
    documents
        ``module:function`` of the reader of the documents the library writes about a run,
        or None. The reader makes a plan from a document and never from a config.
    document_suffixes
        File suffixes of those documents.
    """

    name: ClassVar[str] = ""
    suffixes: ClassVar[tuple[str, ...]] = ()
    sections: ClassVar[tuple[str, ...]] = ()
    follows: ClassVar[str] = ""
    calls: ClassVar[bool] = False
    documents: ClassVar[str | None] = None
    document_suffixes: ClassVar[tuple[str, ...]] = (".json",)

    @classmethod
    def claims(cls, data: Mapping[str, Any]) -> bool:
        """True when a parsed JSON document is one this adapter's reader reads."""
        return False

    @classmethod
    def describe(cls) -> str:
        """First line of the docstring: what the adapter reads."""
        return (cls.__doc__ or "").strip().splitlines()[0] if cls.__doc__ else ""

    @abstractmethod
    def read(self, path: Path, *, inspect: bool = False, call: Path | None = None) -> AdapterResult:
        """Parse the config file and return the plan with its checks.

        Parameters
        ----------
        path
            The config file.
        inspect
            Allow reads of small reachable files and existence tests of paths.
        call
            A side file of call arguments. Only adapters with ``calls = True`` take one.
        """


def register_adapter(name: str) -> Callable[[A], A]:
    """Class decorator that registers an adapter under a name.

    The class must subclass :class:`Adapter`, have a docstring, and name the
    schema it follows as ``repo@sha``. A taken name is an error.
    """

    def decorator(cls: A) -> A:
        if not (isinstance(cls, type) and issubclass(cls, Adapter)):
            raise TypeError(f"adapter {name!r} must be a subclass of okasa.adapters.Adapter")
        if not cls.describe():
            raise ValueError(
                f"adapter {name!r} needs a docstring. Its first line is the description"
            )
        follows = cls.follows
        repo, sep, sha = follows.partition("@")
        if not (repo and sep and sha):
            raise ValueError(
                f"adapter {name!r}: follows {follows!r} must name the upstream schema as "
                f"'repo@sha', for example 'cil_regionalization@4f80503'"
            )
        suffixes = tuple(cls.suffixes)
        if not suffixes or any(not s.startswith(".") for s in suffixes):
            raise ValueError(f"adapter {name!r}: suffixes must be file suffixes such as ('.toml',)")
        existing = _REGISTRY.get(name)
        same = existing is not None and (existing.__module__, existing.__qualname__) == (
            cls.__module__,
            cls.__qualname__,
        )
        if existing is not None and not same:
            raise ValueError(f"adapter name {name!r} is already registered by {existing.__name__}")
        cls.name = name
        cls.suffixes = suffixes
        _REGISTRY[name] = cls
        return cls

    return decorator


def _load_builtin(name: str) -> None:
    import_module(_BUILTIN[name])


def _load_entry_points() -> None:
    global _entry_points_loaded
    if _entry_points_loaded:
        return
    _entry_points_loaded = True
    for entry in sorted(entry_points(group="okasa.adapters"), key=lambda e: e.name):
        try:
            entry.load()
        except Exception as error:  # a broken plugin must not break the registry
            warnings.warn(
                f"adapter plugin {entry.name!r} could not be loaded: {error}",
                RuntimeWarning,
                stacklevel=2,
            )


def available_adapters() -> dict[str, type[Adapter]]:
    """Return every registered adapter. Built-in adapters come first, then others by name."""
    for name in _BUILTIN:
        if name not in _REGISTRY:
            _load_builtin(name)
    _load_entry_points()
    builtin = [n for n in _BUILTIN if n in _REGISTRY]
    others = sorted(n for n in _REGISTRY if n not in _BUILTIN)
    return {name: _REGISTRY[name] for name in [*builtin, *others]}


def get_adapter(name: str) -> type[Adapter]:
    """Return the adapter class registered under a name.

    Raises
    ------
    AdapterError
        When no adapter has that name. The message lists the adapters.
    """
    if name not in _REGISTRY and name in _BUILTIN:
        _load_builtin(name)
    if name not in _REGISTRY:
        _load_entry_points()
    if name not in _REGISTRY:
        known = ", ".join(available_adapters()) or "none"
        raise AdapterError(f"unknown adapter {name!r}. Adapters: {known}")
    return _REGISTRY[name]


def detect_adapter(path: str | Path) -> str:
    """Name the adapter of a config file from its sections. ``--adapter`` overrides this.

    Raises
    ------
    AdapterError
        When no adapter or more than one adapter matches. The message lists the adapters.
    """
    from okasa.adapters._config import file_info, parse_toml, parse_yaml

    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"config file {path} does not exist")
    adapters = available_adapters()
    suffix = target.suffix.lower()
    known = ", ".join(adapters) or "none"
    if not any(suffix in c.suffixes for c in adapters.values()):
        raise AdapterError(f"no adapter reads {suffix or 'this file'}. Adapters: {known}")
    _, body = file_info(target)
    data = parse_toml(body, str(path)) if suffix == ".toml" else parse_yaml(body, str(path))
    found = [
        name
        for name, cls in adapters.items()
        if suffix in cls.suffixes and cls.sections and all(k in data for k in cls.sections)
    ]
    if len(found) != 1:
        why = "matches no adapter" if not found else f"matches {', '.join(found)}"
        raise AdapterError(f"config {path} {why}. Name one with --adapter. Adapters: {known}")
    return found[0]


def read(
    path: str | Path,
    *,
    adapter: str,
    inspect: bool = False,
    call: str | Path | None = None,
    sites: str | Path | None = None,
) -> AdapterResult:
    """Read one config file with one adapter and return the plan with its checks.

    Parameters
    ----------
    path
        The config file. Records name it as given.
    adapter
        Name of the adapter, for example ``cil_regionalization`` or ``dscim``.
        There is no guessing from the suffix.
    inspect
        Allow reads of small reachable files (manifests, tables, file headers)
        and existence tests of the paths in the config. Off by default: checks
        that need a file then have status ``unknown``.
    call
        A side file of call arguments, for adapters that take one (``dscim``).
    sites
        A site file that declares the roots a path may show. Without it the
        lookup is ``OKASA_SITES``, the nearest ``okasa.sites.toml``, then the user file.
        Every other absolute path in the flow and the checks keeps only its last component.
    """
    cls = get_adapter(adapter)
    if call is not None and not cls.calls:
        takes = ", ".join(n for n, c in available_adapters().items() if c.calls) or "none"
        raise AdapterError(
            f"adapter {adapter!r} takes no call file. Adapters with call arguments: {takes}"
        )
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"config file {path} does not exist")
    found = sites_in_force(target.resolve().parent, sites)
    if cls.documents is not None and target.suffix.lower() in cls.document_suffixes:
        if inspect or call is not None:
            raise AdapterError(
                "a document holds its own measurements. --inspect, --call and --bind read "
                "files for a config"
            )
        from okasa._experimental import experimental

        experimental("documents")
        reader = _reader(cls.documents)
        with use_sites(found):
            return _private(reader(target, sites=found), target.resolve().parent, found)
    with use_sites(found):
        if cls.calls:
            result = cls().read(target, inspect=inspect, call=None if call is None else Path(call))
        else:
            result = cls().read(target, inspect=inspect)
        return _private(result, target.resolve().parent, found)


def _reader(spec: str) -> Callable[..., AdapterResult]:
    """The document reader that a ``module:function`` text names."""
    module, _, name = spec.partition(":")
    reader: Callable[..., AdapterResult] = getattr(import_module(module), name)
    return reader


def detect_document(path: str | Path) -> str | None:
    """Name the adapter whose reader claims a JSON document, or None when none does.

    Raises
    ------
    AdapterError
        When more than one adapter claims it. The message names them.
    """
    target = Path(path)
    if target.suffix.lower() != ".json" or not target.is_file():
        return None
    try:
        data = json.loads(target.read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    found = [
        name
        for name, cls in available_adapters().items()
        if cls.documents is not None
        and target.suffix.lower() in cls.document_suffixes
        and cls.claims(data)
    ]
    if len(found) > 1:
        raise AdapterError(
            f"document {path} is claimed by {', '.join(found)}. Name one with --adapter"
        )
    return found[0] if found else None


def _private(result: AdapterResult, base: Path, sites: Sites) -> AdapterResult:
    """The result with every absolute path in the flow and the checks made private."""
    from dataclasses import replace

    from okasa.flow import Flow
    from okasa.spec.io import from_dict, to_dict

    flow = result.flow
    data = to_dict(flow.spec) if hasattr(flow, "spec") else None
    checks = tuple(
        replace(c, detail=scrub(c.detail, base, sites), label=scrub(c.label, base, sites))
        for c in result.checks
    )
    if data is not None and isinstance(flow, Flow):
        clean = scrub(mark_external(data, base, sites), base, sites)
        if clean != data or checks != result.checks:
            flow = Flow.from_spec(from_dict(clean))  # type: ignore[arg-type]
            for c in checks:
                flow.check(c.label, c.status, node=c.node, detail=c.detail, key=c.key)
    return replace(result, flow=flow, checks=checks, sites=sites)
