"""Read the facts of a file lazily: dimension sizes, element type and hash.

Only metadata and the columns that name dimensions are read, never array values.
Gridded files (Zarr, NetCDF) go through :func:`okasa.open`. Tables (Parquet,
CSV, TSV) count the distinct values of their dimension columns.
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "EVERYWHERE",
    "SITES_ENV",
    "SITE_NAME",
    "FileFacts",
    "Sites",
    "absolute_paths",
    "find_sites",
    "found_path",
    "is_external",
    "itemsize",
    "mark_external",
    "parse_sites",
    "read_facts",
    "relative",
    "scrub",
    "sha256_file",
    "sites_in_force",
    "use_sites",
]

_TABLES = {".parquet": "parquet", ".csv": "csv", ".tsv": "tsv", ".txt": "csv"}
_GRIDS = (".zarr", ".nc", ".nc4", ".netcdf", ".h5", ".hdf5")
#: Hash files up to this size. Larger files get no hash, so a plan stays quick.
HASH_LIMIT = 1 << 30


@dataclass
class FileFacts:
    """What a lazy read of one file found.

    Attributes
    ----------
    exists
        False when the path does not exist. ``reason`` says why nothing was read.
    sizes
        Plan dimension name to length.
    dtype
        Element type of the main variable or value column.
    """

    path: Path
    exists: bool
    reason: str | None = None
    sizes: dict[str, int] = field(default_factory=dict)
    dtype: str | None = None
    sha256: str | None = None
    rows: int | None = None


def sha256_file(path: Path, limit: int | None = HASH_LIMIT) -> str | None:
    """Hex SHA-256 of a regular file, or None for a folder or a file above the limit.

    ``limit`` is in bytes. None sets no limit.
    """
    if not path.is_file() or (limit is not None and path.stat().st_size > limit):
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _numpy_dtype(text: str | None) -> str | None:
    if not text:
        return None
    arrow = {"double": "float64", "float": "float32", "int64": "int64", "int32": "int32"}
    return arrow.get(text, text)


def itemsize(dtype: str | None) -> int | None:
    """Bytes per element of a dtype name, or None when it is not a fixed-size number."""
    if not dtype:
        return None
    try:
        import numpy as np

        kind = np.dtype(dtype)
    except ImportError:  # numpy is optional: the common names are sized without it
        return _ITEMSIZES.get(str(dtype).lower().lstrip("<>=|"))
    except (TypeError, ValueError):
        return None
    return int(kind.itemsize) if kind.kind in "biufc" else None


_ITEMSIZES = {
    **{f"int{n}": n // 8 for n in (8, 16, 32, 64)},
    **{f"uint{n}": n // 8 for n in (8, 16, 32, 64)},
    **{f"float{n}": n // 8 for n in (16, 32, 64)},
    "complex64": 8,
    "complex128": 16,
    "bool": 1,
}


def read_facts(
    path: str | Path, rename: Mapping[str, str] | None = None, wanted: Collection[str] = ()
) -> FileFacts:
    """Read the sizes and the element type of one file without loading values.

    Parameters
    ----------
    path
        The file or Zarr folder.
    rename
        File dimension or column name to plan dimension name.
    wanted
        Plan dimension names a table may hold as columns. Only these are counted.
    """
    target = Path(path)
    rename = dict(rename or {})
    if not target.exists():
        return FileFacts(target, False, "not found")
    suffix = target.suffix.lower()
    try:
        if suffix in _TABLES:
            facts = _table(target, _TABLES[suffix], rename, set(wanted))
        elif suffix in _GRIDS or target.is_dir():
            facts = _grid(target, rename)
        else:
            return FileFacts(target, True, f"no reader for {suffix or 'this file'}")
    except Exception as error:  # a broken file must not break a plan
        return FileFacts(target, True, f"could not be read: {type(error).__name__}")
    facts.sha256 = sha256_file(target)
    return facts


def _grid(path: Path, rename: Mapping[str, str]) -> FileFacts:
    import okasa

    ref = okasa.open(path)
    bound = ref.summary()
    sizes = {rename.get(k, k): int(v) for k, v in bound.sizes.items()}
    return FileFacts(path, True, sizes=sizes, dtype=bound.dtype)


def _table(path: Path, kind: str, rename: Mapping[str, str], wanted: set[str]) -> FileFacts:
    names = _columns(path, kind)
    keep = [c for c in names if rename.get(c, c) in wanted or c in rename]
    sizes: dict[str, int] = {}
    dtype: str | None = None
    rows: int | None = None
    if kind == "parquet":
        import pyarrow.compute as pc
        import pyarrow.parquet as pq

        table = pq.read_table(path, columns=keep) if keep else None
        for plan_name, columns in _by_plan_name(keep, rename).items():
            assert table is not None
            if len(columns) == 1:
                sizes[plan_name] = int(pc.count_distinct(table[columns[0]]).as_py())
            else:
                # Several columns name one dimension: its size is the distinct tuples.
                sizes[plan_name] = int(table.group_by(columns).aggregate([]).num_rows)
        schema = pq.read_schema(path)
        values = [f for f in schema if f.name not in keep and _is_number(str(f.type))]
        dtype = _numpy_dtype(str(values[0].type)) if values else None
        rows = int(pq.ParquetFile(path).metadata.num_rows)
    else:
        import pandas as pd

        frame = pd.read_csv(path, sep="\t" if kind == "tsv" else ",")
        for plan_name, columns in _by_plan_name(keep, rename).items():
            if len(columns) == 1:
                sizes[plan_name] = int(frame[columns[0]].nunique())
            else:
                sizes[plan_name] = len(frame[columns].drop_duplicates())
        numbers = [c for c in frame.columns if c not in keep and frame[c].dtype.kind in "biuf"]
        dtype = str(frame[numbers[0]].dtype) if numbers else None
        rows = len(frame)
    return FileFacts(path, True, sizes=sizes, dtype=dtype, rows=rows)


def _by_plan_name(columns: list[str], rename: Mapping[str, str]) -> dict[str, list[str]]:
    """The columns of each plan dimension, in file order."""
    out: dict[str, list[str]] = {}
    for name in columns:
        out.setdefault(rename.get(name, name), []).append(name)
    return out


def _columns(path: Path, kind: str) -> list[str]:
    if kind == "parquet":
        import pyarrow.parquet as pq

        return list(pq.read_schema(path).names)
    with path.open(encoding="utf-8") as handle:
        head = handle.readline().rstrip("\n")
    return head.split("\t" if kind == "tsv" else ",")


def _is_number(arrow_type: str) -> bool:
    return arrow_type.startswith(("double", "float", "int", "uint", "halffloat"))


# ------------------------------------------------------------------ paths

#: An absolute path inside text: at the start, or after a space, a quote, a parenthesis,
#: an equals sign or a comma, or an opening bracket that follows one of them. A bracket
#: inside a word, as in ``unmasked[/fair_collapsed_<dims>]``, starts an optional part of a
#: path and stays in the match. TeX such as ``\\,/\\,`` never matches.
_ABSOLUTE = re.compile(
    r"(?:(?<=^)|(?<=[\s'\"(=,])|(?<=^\[)|(?<=[\s'\"(=,]\[))"
    r"(?:/(?=[\w~.<{])|~/|[A-Za-z]:[\\/])(?:[^\s'\",;)\[\]]|\[[^\s\[\]]*\])*"
)


_WINDOWS = re.compile(r"^[A-Za-z]:[\\/]")
_URI = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_PRIVATE_ROOTS = ("/Users/", "/home/")
#: A folder name that marks a personal folder on a shared file system.
_HOME_DIRS = "home_dirs"
#: A base that contains nothing, for text that has no config folder.
_NOWHERE = Path("/.okasa-nowhere")

# ------------------------------------------------------------------ site files

SITE_NAME = "okasa.sites.toml"
SITES_ENV = "OKASA_SITES"


@dataclass(frozen=True)
class Sites:
    """The roots a site file declares, longest first.

    Attributes
    ----------
    roots
        Pairs of a root folder and the name it prints as.
    source
        The site file, or None when no file was found.
    """

    roots: tuple[tuple[str, str], ...] = ()
    source: Path | None = None

    def match(self, flat: str) -> tuple[str, str, str] | None:
        """The longest root that holds a path, as ``(root, name, rest)``, or None."""
        for root, name in self.roots:
            if flat == root:
                return root, name, ""
            if flat.startswith(root + "/"):
                return root, name, flat[len(root) + 1 :]
        return None


#: Every root, kept as written. Home paths and ``home_dirs`` paths stay private still.
EVERYWHERE = Sites((("", ""),))

_PARSED: dict[tuple[str, int], Sites] = {}
_ACTIVE: ContextVar[Sites | None] = ContextVar("okasa_sites", default=None)


def parse_sites(path: str | Path) -> Sites:
    """Read a site file. The parsed file is cached per path and modification time.

    Raises
    ------
    ValueError
        When the file is not valid TOML or ``[roots]`` is not a table of text to text.
    """
    target = Path(path)
    key = (str(target.resolve()), target.stat().st_mtime_ns)
    if key in _PARSED:
        return _PARSED[key]
    from okasa.adapters._config import toml_module

    module = toml_module()
    try:
        data = module.loads(target.read_text(encoding="utf-8"))
    except module.TOMLDecodeError as error:
        raise ValueError(f"site file {target}: not valid TOML: {error}") from None
    table = data.get("roots", {})
    if not isinstance(table, dict):
        raise ValueError(f"site file {target}: [roots] must be a table of root = name")
    roots: dict[str, str] = {}
    for root, name in table.items():
        flat = root.replace("\\", "/").rstrip("/")
        if not isinstance(name, str) or not name or not flat:
            raise ValueError(f"site file {target}: root {root!r} needs a name as text")
        roots[flat] = name
    ordered = tuple(sorted(roots.items(), key=lambda item: (-len(item[0]), item[0])))
    _PARSED[key] = Sites(ordered, target)
    return _PARSED[key]


def find_sites(base: str | Path | None = None, explicit: str | Path | None = None) -> Sites:
    """The site file in force: explicit file, ``OKASA_SITES``, nearest file, user file.

    The first one found wins. Files are not merged. No file means no declared roots.

    Parameters
    ----------
    base
        The config folder. The search for ``okasa.sites.toml`` starts here and climbs.
        The current folder is used when it is empty.
    explicit
        A site file named by the caller. A missing file is an error.
    """
    if explicit is not None:
        if not Path(explicit).is_file():
            raise FileNotFoundError(f"site file {explicit} does not exist")
        return parse_sites(explicit)
    named = os.environ.get(SITES_ENV, "").strip()
    if named and Path(named).is_file():
        return parse_sites(named)
    start = Path(base).resolve() if base is not None else Path.cwd()
    if start.is_file():
        start = start.parent
    for folder in (start, *start.parents):
        if (folder / SITE_NAME).is_file():
            return parse_sites(folder / SITE_NAME)
    user = Path.home() / ".config" / "okasa" / "sites.toml"
    return parse_sites(user) if user.is_file() else Sites()


@contextmanager
def use_sites(sites: Sites | str | Path | None) -> Iterator[Sites | None]:
    """Make one site file the file in force for the calls inside the block.

    Pass a path or a parsed :class:`Sites`. None leaves the lookup as it is.
    """
    chosen = parse_sites(sites) if isinstance(sites, (str, Path)) else sites
    token = _ACTIVE.set(chosen) if chosen is not None else None
    try:
        yield chosen
    finally:
        if token is not None:
            _ACTIVE.reset(token)


def sites_in_force(base: str | Path | None = None, explicit: str | Path | None = None) -> Sites:
    """The site file for a config folder: ``explicit``, else the one set by :func:`use_sites`,
    else the lookup of :func:`find_sites`."""
    if explicit is not None:
        return find_sites(base, explicit)
    return _sites_for(None if base is None else Path(base))


def _sites_for(base: Path | None) -> Sites:
    active = _ACTIVE.get()
    return active if active is not None else find_sites(base)


# ------------------------------------------------------------------ paths


def _is_private(text: str) -> bool:
    """True under the home folder, ``/Users/``, ``/home/``, ``X:\\Users\\`` or ``home_dirs``."""
    flat = text.replace("\\", "/")
    if text.startswith("~"):
        return True
    if _HOME_DIRS in flat.split("/"):
        return True
    if _WINDOWS.match(text):
        return flat[2:].lower().startswith("/users/")
    if flat.startswith(_PRIVATE_ROOTS):
        return True
    home = Path.home().as_posix().rstrip("/")
    return bool(home) and (flat == home or flat.startswith(home + "/"))


def _last(text: str) -> str:
    parts = [p for p in re.split(r"[\\/]", text) if p and p not in (".", "..")]
    return parts[-1] if parts else "."


def _inside(flat: str, base: Path) -> str | None:
    for root in {base.resolve().as_posix(), base.absolute().as_posix()}:
        if flat == root or flat.startswith(root.rstrip("/") + "/"):
            return Path(os.path.relpath(flat, root)).as_posix()
    return None


def _declared(text: str, sites: Sites) -> tuple[str, str] | None:
    """The text a path prints as under a declared root, and its place, or None."""
    flat = text.replace("\\", "/")
    if flat.startswith("/"):
        flat = posixpath.normpath(flat)
    found = sites.match(flat)
    if found is None:
        return None
    root, name, rest = found
    if name == root:
        return text, "external"
    if not rest:
        return name, "external"
    joiner = "" if name.endswith((":", "/")) else "/"
    return f"{name}{joiner}{rest}", "external"


def _place(path: str | Path, base: Path, sites: Sites | None = None) -> tuple[str, str]:
    """The text to write for a path and its place: ``inside``, ``external`` or ``private``.

    An absolute path is private unless a site file declares its root.
    """
    text = str(path)
    if text.startswith("~"):
        return _last(text), "private"
    if text.startswith("/") or _WINDOWS.match(text):
        flat = text if _WINDOWS.match(text) else Path(text).as_posix()
        inner = _inside(flat, base)
        if inner is not None:
            return inner, "inside"
        if not _is_private(text):
            found = _declared(text, sites if sites is not None else _sites_for(base))
            if found is not None:
                return found
        return _last(text), "private"
    if text.startswith("$") or _URI.match(text):
        return text, "external"
    flat = os.path.normpath(text).replace("\\", "/")
    if flat == ".." or flat.startswith("../"):
        return _last(text), "private"
    return flat, "inside"


def relative(path: str | Path, base: Path, sites: Sites | None = None) -> str:
    """A path as a plan may show it. Never climbs above the base folder.

    A path inside ``base`` becomes a relative POSIX path. Any other absolute path is
    private and keeps only its last component, unless a site file declares its root. Then it prints
    under the name of the root. A path under the home
    folder, ``/Users/``, ``/home/``, ``~``, or with a ``home_dirs`` component is
    private even then. So is a relative path that climbs above ``base``.
    """
    return _place(path, base, sites)[0]


def found_path(path: str | Path, base: Path) -> str:
    """A file okasa found on disk, as a plan may show it.

    Inside ``base`` it is a relative POSIX path. Outside it keeps only its name,
    whatever the folder: where a machine keeps a file is private. The hash still
    names the file. Paths an author declares in a spec follow :func:`relative`.
    """
    text, place = _place(path, base, Sites())
    return text if place == "inside" else _last(str(path))


def is_external(path: str | Path, base: Path, sites: Sites | None = None) -> bool:
    """True when a path lies outside the base folder, kept or dropped."""
    return _place(path, base, sites)[1] != "inside"


def mark_external(value: Any, base: Path, sites: Sites | None = None) -> Any:
    """Add ``external: true`` beside the path of every ``storage`` entry outside ``base``."""
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if key == "storage" and isinstance(item, Mapping) and isinstance(item.get("path"), str):
                text, place = _place(item["path"], base, sites)
                entry: dict[str, Any] = {}
                for k, v in item.items():
                    entry[k] = text if k == "path" else v
                    if k == "path" and place != "inside":
                        entry["external"] = True
                out[key] = entry
            else:
                out[key] = mark_external(item, base, sites)
        return out
    if isinstance(value, (list, tuple)):
        return [mark_external(v, base, sites) for v in value]
    return value


def scrub(value: Any, base: Path | None = None, sites: Sites | None = None) -> Any:
    """Rewrite every absolute path inside strings of plain data, see :func:`relative`.

    Without ``base`` no path counts as inside a config folder.
    """
    folder = base if base is not None else _NOWHERE
    use = sites if sites is not None else _sites_for(base)
    if isinstance(value, str):

        def swap(match: re.Match[str]) -> str:
            found = match.group(0)
            tail = ""
            while found and found[-1] in ".:":
                found, tail = found[:-1], found[-1] + tail
            return relative(found, folder, use) + tail if found else match.group(0)

        return _ABSOLUTE.sub(swap, value)
    if isinstance(value, Mapping):
        return {k: scrub(v, base, use) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v, base, use) for v in value]
    return value


def absolute_paths(value: Any, sites: Sites | None = None) -> list[str]:
    """Every absolute path found in strings of plain data that a reader must not see.

    A plan must have none. A path is allowed only when a site file declares its root
    and keeps the path as written. A path with a ``home_dirs`` component,
    and a path under the home folder, is listed even then.
    """
    use = sites if sites is not None else _sites_for(None)
    found: list[str] = []
    if isinstance(value, str):
        for m in _ABSOLUTE.finditer(value):
            text = m.group(0).rstrip(".:")
            if text and relative(text, _NOWHERE, use) != text:
                found.append(m.group(0))
    elif isinstance(value, Mapping):
        for v in value.values():
            found += absolute_paths(v, use)
    elif isinstance(value, (list, tuple)):
        for v in value:
            found += absolute_paths(v, use)
    return found
