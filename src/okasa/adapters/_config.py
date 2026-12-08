"""Shared helpers of the adapters: parse a config file, find key lines, write records.

Nothing here imports a research tool, runs a command or opens a connection.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from importlib import import_module
from pathlib import Path
from typing import Any

import yaml

from okasa.semantics.model import Check, Status

#: A key that is not in the config file.
MISSING: Any = type("Missing", (), {"__repr__": lambda self: "MISSING"})()

#: Detail of a check that needs a file which was not read.
NOT_READ = "not read. Pass --inspect"

#: Longest value text of a config record.
VALUE_LIMIT = 200

#: Largest small file an adapter reads with ``inspect=True``, in bytes.
SMALL_FILE = 5_000_000


class AdapterError(ValueError):
    """A config file cannot be read or does not follow the schema of the adapter."""


# ---------------------------------------------------------------- parsing


def toml_module() -> Any:
    """Return ``tomllib``, else ``tomli``, else raise an error that names the extra."""
    for name in ("tomllib", "tomli"):
        try:
            return import_module(name)
        except ImportError:
            continue
    raise ImportError(
        "reading TOML on Python 3.10 needs tomli. Install the adapters extra: "
        'pip install "okasa[adapters]"'
    )


def parse_toml(text: str, path: str) -> dict[str, Any]:
    """Parse TOML text. A syntax error names the file."""
    module = toml_module()
    try:
        data = module.loads(text)
    except module.TOMLDecodeError as error:
        raise AdapterError(f"config {path}: not valid TOML: {error}") from None
    return dict(data)


def parse_yaml(text: str, path: str) -> dict[str, Any]:
    """Parse YAML text into a mapping. A syntax error names the file."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise AdapterError(f"config {path}: not valid YAML: {error}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise AdapterError(f"config {path}: the top level is not a mapping of keys")
    return data


def sha256(data: bytes) -> str:
    """Return the hex SHA-256 of some bytes."""
    return hashlib.sha256(data).hexdigest()


def get(data: Any, key: str) -> Any:
    """Return the value at a dotted key path, or :data:`MISSING`."""
    node = data
    for part in key.split("."):
        if isinstance(node, Mapping) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return MISSING
    return node


def synthetic(text: str) -> bool:
    """True when a leading comment of the file says the config is synthetic."""
    for line in text.splitlines()[:5]:
        stripped = line.strip()
        if stripped.startswith("#") and "synthetic" in stripped.lower():
            return True
    return False


# ---------------------------------------------------------------- key lines

_HEADER = re.compile(r"^\s*(\[\[?)\s*(.+?)\s*\]\]?\s*(#.*)?$")


def _split_key(text: str) -> list[str]:
    """Split a TOML key such as ``a."b.c".d`` into its parts."""
    parts: list[str] = []
    current = ""
    quote = ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            else:
                current += char
        elif char in "\"'":
            quote = char
        elif char == ".":
            parts.append(current.strip())
            current = ""
        else:
            current += char
    parts.append(current.strip())
    return [p for p in parts if p]


def _key_part(line: str) -> tuple[str, str] | None:
    """Return the key and the value text of a ``key = value`` line, or None."""
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            return None
        elif char == "=":
            key = line[:index].strip()
            return (key, line[index + 1 :]) if key else None
    return None


def _balance(text: str) -> int:
    """Open brackets minus closed brackets outside strings and comments."""
    depth = 0
    quote = ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            break
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
    return depth


def toml_lines(text: str) -> dict[str, int]:
    """Return the first line of each dotted key path, from a line scan (a hint)."""
    lines: dict[str, int] = {}
    table: list[str] = []
    depth = 0
    for number, line in enumerate(text.splitlines(), start=1):
        if depth > 0:
            depth += _balance(line)
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        header = _HEADER.match(line)
        if header and stripped.startswith("["):
            table = _split_key(header.group(2))
            for end in range(1, len(table) + 1):
                lines.setdefault(".".join(table[:end]), number)
            continue
        found = _key_part(line)
        if found is None:
            continue
        key, value = found
        path = [*table, *_split_key(key)]
        for end in range(1, len(path) + 1):
            lines.setdefault(".".join(path[:end]), number)
        depth = max(0, _balance(value))
    return lines


def yaml_lines(text: str) -> dict[str, int]:
    """Return the first line of each dotted key path of a YAML text."""
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return {}
    lines: dict[str, int] = {}

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                path = f"{prefix}{key_node.value}"
                lines.setdefault(path, key_node.start_mark.line + 1)
                walk(value_node, path + ".")
        elif isinstance(node, yaml.SequenceNode):
            for index, item in enumerate(node.value):
                path = f"{prefix}{index}"
                lines.setdefault(path, item.start_mark.line + 1)
                walk(item, path + ".")

    if root is not None:
        walk(root, "")
    return lines


# ---------------------------------------------------------------- text


def text(value: Any) -> str:
    """Return a config value as short plain text, at most 200 characters."""
    out = _text(value).replace("\n", " ")
    return out if len(out) <= VALUE_LIMIT else out[: VALUE_LIMIT - 1] + "…"


def _text(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else str(value)
    if isinstance(value, (int, str)):
        return str(value)
    if isinstance(value, Mapping):
        return "{" + ", ".join(f"{k} = {_text(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_text(v) for v in value) + "]"
    return str(value)


def words(items: Iterable[Any]) -> str:
    """Join items as ``a, b and c``."""
    names = [str(i) for i in items]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


# ---------------------------------------------------------------- records


class Recorder:
    """Write config records for the keys of one file.

    Parameters
    ----------
    file
        Config path as given to the adapter.
    data
        The parsed file.
    lines
        Dotted key path to its first line.
    argument
        True for a file of call arguments: every record gets ``argument: true``.
    """

    def __init__(
        self,
        file: str,
        data: Mapping[str, Any],
        lines: Mapping[str, int],
        *,
        argument: bool = False,
    ) -> None:
        self.file = file
        self.data = data
        self.lines = lines
        self.argument = argument

    def has(self, key: str) -> bool:
        """True when the key is in the file."""
        return get(self.data, key) is not MISSING

    def value(self, key: str, default: Any = None) -> Any:
        """The value of a key, or ``default`` when the file does not have it."""
        found = get(self.data, key)
        return default if found is MISSING else found

    def ref(
        self,
        key: str,
        *,
        dim: str | None = None,
        default: Any = MISSING,
        value: str | None = None,
        bare: bool = False,
    ) -> dict[str, Any] | None:
        """Return the record of a key, or None when the file lacks it and it has no default.

        Parameters
        ----------
        dim
            The row the key concerns.
        default
            The value the tool uses when the key is absent. The record says ``(default)``.
        value
            Text that replaces the value, for example one element of a list.
        bare
            Write no value. Records on ``one_of`` members print their value.
        """
        found = get(self.data, key)
        if found is MISSING and default is MISSING:
            return None
        record: dict[str, Any] = {"file": self.file, "key": key}
        line = self.lines.get(key) if found is not MISSING else None
        if line is not None:
            record["line"] = line
        if not bare:
            if value is not None:
                record["value"] = text(value)
            elif found is MISSING:
                record["value"] = text(f"{_text(default)} (default)")
            else:
                record["value"] = text(found)
        if dim is not None:
            record["dim"] = dim
        if self.argument:
            record["argument"] = True
        return record

    def refs(self, *specs: str | tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
        """Records of several keys. Each entry is a key, or a key and keyword arguments."""
        out = []
        for spec in specs:
            key, options = (spec, {}) if isinstance(spec, str) else spec
            record = self.ref(key, **options)
            if record is not None:
                out.append(record)
        return out


# ---------------------------------------------------------------- the plan


class Plan:
    """A flow under construction, as plain spec data, with the checks of an adapter."""

    def __init__(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, Any]] = []
        self.groups: list[dict[str, Any]] = []
        self.checks: list[Check] = []

    def has(self, node_id: str) -> bool:
        """True when the plan has a node with this id."""
        return any(n["id"] == node_id for n in self.nodes)

    def node(self, kind: str, node_id: str, **fields: Any) -> str:
        """Add a node. Fields that are None or empty are left out."""
        raw: dict[str, Any] = {"id": node_id, "kind": kind}
        for key, value in fields.items():
            if value is None or (isinstance(value, (list, dict, tuple)) and not value):
                continue
            raw[key] = value
        self.nodes.append(raw)
        return node_id

    def data(self, node_id: str, **fields: Any) -> str:
        """Add a data node."""
        return self.node("data", node_id, **fields)

    def op(
        self,
        node_id: str,
        inputs: Sequence[str | tuple[str, str]] | Mapping[str, str] = (),
        **fields: Any,
    ) -> str:
        """Add an operation and its input edges.

        ``inputs`` is a list of sources, where a ``(source, port)`` pair names
        the port, or a mapping from port to source.
        """
        self.node("op", node_id, **fields)
        if isinstance(inputs, Mapping):
            for port, source in inputs.items():
                self.edge(source, node_id, port=port)
            return node_id
        for item in inputs:
            if isinstance(item, str):
                self.edge(item, node_id)
            else:
                self.edge(item[0], node_id, port=item[1])
        return node_id

    def edge(
        self, source: str, target: str, *, port: str | None = None, kind: str = "data"
    ) -> None:
        """Add an edge."""
        edge: dict[str, Any] = {"source": source, "target": target}
        if kind != "data":
            edge["kind"] = kind
        if port is not None:
            edge["port"] = port
        self.edges.append(edge)

    def group(self, group_id: str, kind: str, members: Sequence[str], **fields: Any) -> None:
        """Add a group. Members that are not nodes of the plan are left out."""
        present = [m for m in members if self.has(m)]
        if not present:
            return
        raw: dict[str, Any] = {"id": group_id, "kind": kind, "members": present}
        raw.update({k: v for k, v in fields.items() if v is not None})
        self.groups.append(raw)

    def check(
        self,
        label: str,
        status: Status,
        *,
        node: str | None = None,
        key: str | None = None,
        detail: str | None = None,
    ) -> None:
        """Add a check. A node that the plan does not have is left out of it."""
        if node is not None and not self.has(node):
            node = None
        self.checks.append(Check(label, status, node, detail, key))


def file_info(path: Path) -> tuple[bytes, str]:
    """Read a config file. Return its bytes and its text."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(f"config file {path} does not exist") from None
    except IsADirectoryError:
        raise AdapterError(f"config {path} is a directory, not a file") from None
    try:
        return data, data.decode("utf-8")
    except UnicodeDecodeError:
        raise AdapterError(f"config {path} is not UTF-8 text") from None


def read_small_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read a small JSON file. Return the data, or None and the reason it was not read."""
    try:
        size = path.stat().st_size
    except OSError:
        return None, f"{path} is not reachable"
    if size > SMALL_FILE:
        return None, f"{path} is larger than {SMALL_FILE:,} bytes. Not read"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return None, f"{path} could not be read as JSON: {error}"
    if not isinstance(data, dict):
        return None, f"{path} does not hold a JSON object"
    return data, None


def read_small_text(path: Path) -> tuple[str | None, str | None]:
    """Read a small text file. Return the text, or None and the reason it was not read."""
    try:
        size = path.stat().st_size
    except OSError:
        return None, f"{path} is not reachable"
    if size > SMALL_FILE:
        return None, f"{path} is larger than {SMALL_FILE:,} bytes. Not read"
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as error:
        return None, f"{path} could not be read: {error}"


def local(path_text: str, base: Path) -> Path | None:
    """Resolve a config path as the tools do: relative to the config file's folder.

    Absolute paths pass through. A ``://`` URI is not a local file and gives None.
    """
    if "://" in path_text:
        return None
    candidate = Path(path_text).expanduser()
    return candidate if candidate.is_absolute() else base / candidate


def status_of(ok: bool) -> Status:
    """``ok`` or ``fail``."""
    return "ok" if ok else "fail"


def list_values(text: str | None) -> list[str] | None:
    """Labels of a config value that is a list, for example ``[batch0, batch1]``."""
    if not text or not text.startswith("[") or text.startswith("[["):
        return None
    try:
        parsed = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        parsed = [p.strip() for p in text.strip("[]").split(",") if p.strip()]
    if not isinstance(parsed, (list, tuple)) or any(isinstance(p, (list, tuple)) for p in parsed):
        return None
    return [str(p) for p in parsed]


_FALSE_WORDS = frozenset({"false", "f", "no", "n", "off", "0"})


def read_bool(value: Any, default: bool = True) -> bool:
    """Read a flag as the pydantic models of the library do (``"false"`` is false)."""
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in _FALSE_WORDS
    return bool(value)
