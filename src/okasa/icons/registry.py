"""The icon registry: built-in packs, entry points, loaded folders and the lookup order.

:func:`available_packs` lists the built-in packs, then the
packs of the entry point group ``okasa.icon_packs`` by name, then the packs
loaded with :func:`load_pack`. :func:`resolve_icon` applies the lookup order.
"""

from __future__ import annotations

import difflib
import inspect
import os
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from dataclasses import replace as _replace
from importlib.metadata import entry_points
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import yaml
from pydantic import ValidationError

from okasa.icons.model import ICON_REF, PACK_ID, Icon, IconError, IconPack, IconWarning, PackFile
from okasa.icons.normalize import normalize
from okasa.icons.sanitize import LIMITS, sanitize_icon

if TYPE_CHECKING:
    from okasa.semantics.model import NodeView, SemanticModel, VariantSetModel

__all__ = [
    "BUILTIN_PACKS",
    "ENTRY_POINT_GROUP",
    "PACK_LIMITS",
    "PackRead",
    "activate",
    "available_packs",
    "get_pack",
    "icon_resolver",
    "load_pack",
    "read_pack",
    "resolve_icon",
]

#: Entry point group of icon packs. The name is the pack id, the value a module
#: whose package folder holds ``pack.yaml``.
ENTRY_POINT_GROUP = "okasa.icon_packs"
#: Built-in packs, in the order they are listed.
BUILTIN_PACKS: tuple[str, ...] = ("geometric", "math", "open")
#: Limits of one pack: icons, bytes of all icon files, bytes of ``pack.yaml``.
PACK_LIMITS: dict[str, int] = {"icons": 1000, "bytes": 4 * 1024 * 1024, "manifest": 256 * 1024}
#: Largest relative difference between an icon's stroke and the pack's ``stroke`` without a warning.
STROKE_TOLERANCE = 0.25

_PACKS = Path(__file__).resolve().parent / "packs"

_builtin: dict[str, IconPack] | None = None
_entries: dict[str, IconPack] | None = None
_loaded: dict[str, IconPack] = {}


@dataclass(frozen=True)
class PackRead:
    """The result of reading a pack folder without registering it.

    Attributes
    ----------
    pack
        The pack, or ``None`` when an error stopped it.
    manifest
        The validated ``pack.yaml``, or ``None`` when it could not be read.
    errors, warnings
        Problems, each naming the file and the element or attribute.
    sources
        Icon id to the raw text of its file, for the design-rule check.
    """

    pack: IconPack | None
    manifest: PackFile | None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    sources: dict[str, str] = field(default_factory=dict)


def _no_yaml_aliases(text: str, where: str) -> None:
    """Refuse YAML anchors and aliases: a short file could expand into a very large one."""
    try:
        for event in yaml.parse(text, Loader=yaml.SafeLoader):
            if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None):
                raise IconError(f"{where}: YAML anchors and aliases (& and *) are not allowed")
    except yaml.YAMLError as error:
        raise IconError(f"{where}: not valid YAML: {error}") from None


def _manifest(folder: Path) -> PackFile:
    where = folder / "pack.yaml"
    if not where.is_file():
        raise IconError(
            f"{folder}: no pack.yaml. A pack folder holds pack.yaml and one <id>.svg per icon"
        )
    raw = where.read_bytes()
    if len(raw) > PACK_LIMITS["manifest"]:
        raise IconError(f"{where}: {len(raw):,} bytes. The limit is 256 KB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise IconError(f"{where}: not UTF-8 text") from None
    _no_yaml_aliases(text, str(where))
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise IconError(f"{where}: must be a mapping with format, id, license and icons")
    try:
        return PackFile.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        loc = ".".join(str(part) for part in first["loc"]) or "pack"
        message = str(first["msg"]).removeprefix("Value error, ")
        raise IconError(f"{where}: {loc}: {message}") from None


def read_pack(path: str | os.PathLike[str], *, source: str = "folder") -> PackRead:
    """Read, sanitize and normalize a pack folder. Nothing is registered.

    Errors are collected, not raised, so a check can list them all. Use
    :func:`load_pack` to register a pack.
    """
    folder = Path(path)
    if not folder.is_dir():
        return PackRead(None, None, (f"{folder}: not a folder",))
    try:
        manifest = _manifest(folder)
    except IconError as error:
        return PackRead(None, None, (str(error),))
    errors: list[str] = []
    notes: list[str] = []
    if len(manifest.icons) > PACK_LIMITS["icons"]:
        errors.append(f"{folder / 'pack.yaml'}: {len(manifest.icons)} icons. The limit is 1,000")
        return PackRead(None, manifest, tuple(errors))
    inside = folder.resolve()
    total = 0
    icons: dict[str, Icon] = {}
    sources: dict[str, str] = {}
    strokes: list[str] = []
    for name, entry in manifest.icons.items():
        file = folder / f"{name}.svg"
        if not file.is_file():
            errors.append(f"{file}: missing. Icon {name!r} is listed in pack.yaml")
            continue
        if inside not in file.resolve().parents:
            errors.append(f"{file}: points outside the pack folder")
            continue
        size = file.stat().st_size
        if size > LIMITS["bytes"]:  # refused before it is read
            errors.append(f"{file}: the file has {size:,} bytes. The limit is 32 KB")
            continue
        raw = file.read_bytes()
        total += len(raw)
        if total > PACK_LIMITS["bytes"]:
            errors.append(f"{folder}: the icon files hold more than 4 MB")
            break
        try:
            checked = sanitize_icon(raw, file=str(file))
        except IconError as error:
            errors.append(str(error))
            continue
        sources[name] = raw.decode("utf-8-sig")
        drawn = normalize(checked, manifest.grid)
        if any(
            abs(w - manifest.stroke) > STROKE_TOLERANCE * manifest.stroke for w in drawn.strokes
        ):
            strokes.append(name)
        icons[name] = Icon(
            pack=manifest.id,
            id=name,
            title=entry.title or checked.title or name,
            svg=drawn.svg,
            tags=tuple(entry.tags),
            grid=manifest.grid,
        )
    listed = set(manifest.icons)
    for extra in sorted(folder.glob("*.svg")):
        if extra.stem not in listed:
            notes.append(f"{extra}: ignored. It is not listed under icons in pack.yaml")
    if strokes:
        notes.append(
            f"{folder}: stroke differs from {manifest.stroke:g} by more than 25 % in: "
            + ", ".join(strokes)
        )
    if errors:
        return PackRead(None, manifest, tuple(errors), tuple(notes), sources)
    pack = IconPack(
        id=manifest.id,
        name=manifest.name or manifest.id,
        version=manifest.version,
        description=manifest.description,
        license=manifest.license,
        fallback=manifest.fallback,
        grid=manifest.grid,
        stroke=manifest.stroke,
        icons=MappingProxyType(icons),
        aliases=MappingProxyType(dict(manifest.aliases)),
        source=source,
        path=folder,
        warnings=tuple(notes),
    )
    return PackRead(pack, manifest, (), tuple(notes), sources)


def _open(path: str | os.PathLike[str], source: str) -> IconPack:
    """Read a pack and raise one error that lists every problem."""
    result = read_pack(path, source=source)
    if result.pack is None:
        shown = list(result.errors[:20])
        more = len(result.errors) - len(shown)
        tail = [f"and {more} more"] if more > 0 else []
        if len(shown) == 1 and not tail:
            raise IconError(shown[0])
        raise IconError(
            f"icon pack {path} has {len(result.errors)} problems:\n  " + "\n  ".join(shown + tail)
        )
    return result.pack


def _builtins() -> dict[str, IconPack]:
    global _builtin
    if _builtin is None:
        _builtin = {name: _open(_PACKS / name, "built in") for name in BUILTIN_PACKS}
    return _builtin


def _module_folder(module: Any) -> Path:
    return Path(inspect.getfile(module)).resolve().parent


def _entry_packs() -> dict[str, IconPack]:
    global _entries
    if _entries is not None:
        return _entries
    found: dict[str, IconPack] = {}
    for entry in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            folder = _module_folder(entry.load())
            pack = _open(folder, f"entry point {entry.name} ({entry.value})")
        except Exception as error:  # a broken plugin must not break rendering
            warnings.warn(
                f"icon pack plugin {entry.name!r} could not be loaded: {error}",
                RuntimeWarning,
                stacklevel=3,
            )
            continue
        if pack.id != entry.name or pack.id in BUILTIN_PACKS:
            why = "is a built-in pack" if pack.id in BUILTIN_PACKS else f"differs from {pack.id!r}"
            warnings.warn(
                f"icon pack plugin {entry.name!r} is skipped: the entry point name {why}",
                RuntimeWarning,
                stacklevel=3,
            )
            continue
        found[pack.id] = pack
    _entries = found
    return found


def available_packs() -> dict[str, IconPack]:
    """Return every available pack by id.

    Built-in packs first, then packs of the entry point group
    :data:`ENTRY_POINT_GROUP` by name, then packs loaded with :func:`load_pack`.
    A loaded pack that replaces another keeps its place. Entry points load on
    the first call. A plugin that fails gives a ``RuntimeWarning`` and is skipped.
    """
    return {**_builtins(), **_entry_packs(), **_loaded}


def get_pack(pack_id: str) -> IconPack:
    """Return one pack.

    Raises
    ------
    IconError
        When no pack has the id. The message lists the known ones.
    """
    packs = available_packs()
    if pack_id in packs:
        return packs[pack_id]
    raise IconError(
        f"unknown icon pack {pack_id!r}. Packs: {', '.join(packs)}. "
        f"Load a folder with okasa.icons.load_pack or pass its path as icons="
    )


def load_pack(path: str | os.PathLike[str], *, replace: bool = False) -> IconPack:
    """Read, sanitize, normalize and register a pack folder.

    Parameters
    ----------
    path
        Folder with ``pack.yaml`` and one ``<id>.svg`` per icon.
    replace
        Allow an id that another pack already has. Loading the same folder
        again always replaces it.

    Raises
    ------
    IconError
        When the folder is not a valid pack (the message lists every problem),
        or when its id is taken and ``replace`` is not set.

    Notes
    -----
    Problems that do not stop the load, such as an SVG file that is not
    listed or a stroke that differs from ``stroke``, are given as
    :class:`~okasa.icons.IconWarning` and kept in ``IconPack.warnings``.
    """
    pack = _open(path, "folder")
    taken = available_packs().get(pack.id)
    same = (
        taken is not None
        and taken.path is not None
        and taken.path.resolve() == Path(path).resolve()
    )
    if taken is not None and not (replace or same):
        raise IconError(
            f"icon pack id {pack.id!r} is taken ({taken.source}). "
            f"Pass replace=True to replace it, or change id in {Path(path) / 'pack.yaml'}"
        )
    if pack.fallback is not None and pack.fallback not in available_packs():
        known = ", ".join(available_packs())
        note = f"{path}: fallback pack {pack.fallback!r} is not available. Packs: {known}"
        pack = _replace(pack, warnings=(*pack.warnings, note))
    for note in pack.warnings:
        warnings.warn(note, IconWarning, stacklevel=2)
    _loaded[pack.id] = pack
    return pack


def _missing_icon(pack: IconPack, name: str) -> str:
    names = [*pack.icons, *pack.aliases]
    close = difflib.get_close_matches(name, names, n=3)
    hint = f" Did you mean {', '.join(repr(c) for c in close)}?" if close else ""
    return f"pack {pack.id!r} has no icon {name!r}.{hint} Icons: {', '.join(pack.icons)}"


def resolve_icon(ref: str, *, active: str) -> Icon | None:
    """Return the icon of a reference, by the lookup order.

    | Reference | Order |
    | --- | --- |
    | ``pack:id`` | that pack, then its aliases. A missing pack or id is an error |
    | ``id`` | the active pack, its aliases, its ``fallback`` pack. Not found: ``None`` |

    Parameters
    ----------
    ref
        ``id`` or ``pack:id``.
    active
        Id of the active pack.

    Raises
    ------
    IconError
        When the reference is not valid, a named pack or the active pack is
        unknown, a qualified id is missing, or the fallback pack is unknown.
        The caller adds the node to the message.
    """
    if not ICON_REF.match(ref):
        raise IconError(
            f"{ref!r} is not an icon reference. Write 'id' or 'pack:id' with lower-case "
            f"letters, digits and '-'"
        )
    pack_id, qualified, name = ref.rpartition(":")
    if qualified:
        pack = get_pack(pack_id)
        found = pack.icon(name)
        if found is None:
            raise IconError(_missing_icon(pack, name))
        return found
    pack = get_pack(active)
    found = pack.icon(name)
    if found is None and pack.fallback is not None:
        if pack.fallback not in available_packs():
            raise IconError(
                f"pack {pack.id!r} falls back to {pack.fallback!r}, which is not available. "
                f"Packs: {', '.join(available_packs())}"
            )
        found = get_pack(pack.fallback).icon(name)
    return found


def activate(icons: str | os.PathLike[str]) -> str:
    """Return the pack id that ``icons=`` or ``--icons`` names.

    A pack id is returned as it is. A folder that is not a pack id is loaded
    with :func:`load_pack` and its id is returned, so it becomes the active
    pack. Anything else is returned as it is: the lookup lists the packs.
    """
    text = os.fspath(icons)
    if text in BUILTIN_PACKS or (PACK_ID.match(text) and text in available_packs()):
        return text
    if Path(text).is_dir():
        return load_pack(text).id
    return text


def icon_resolver(
    model: SemanticModel | VariantSetModel, active: str
) -> Callable[[NodeView], Icon | None]:
    """Return the icon resolver a face gets through ``FaceContext.icons``.

    The resolver takes a node and returns its icon in the active pack: the
    reference of :func:`okasa.nodetypes.presentation`, resolved with
    :func:`resolve_icon`. A reference that does not resolve gives ``None``
    and one :class:`~okasa.icons.IconWarning` that names the node.

    Raises
    ------
    IconError
        Here, when the active pack is unknown. From the resolver, when a
        qualified reference misses. The message names the node.
    """
    from okasa.nodetypes import presentation

    get_pack(active)
    document = model.spec
    seen: dict[tuple[str, int], Icon | None] = {}

    def resolve(node: NodeView) -> Icon | None:
        key = (node.id, id(node.spec))
        if key in seen:
            return seen[key]
        ref = presentation(node, document, strict=False).icon
        icon: Icon | None = None
        if ref is not None:
            try:
                icon = resolve_icon(ref, active=active)
            except IconError as error:
                raise IconError(f"node {node.id!r}: icon {ref!r}: {error}") from None
            if icon is None:
                warnings.warn(
                    f"node {node.id!r}: icon {ref!r} is not in pack {active!r} or its "
                    f"fallback. The node shows no icon",
                    IconWarning,
                    stacklevel=2,
                )
        seen[key] = icon
        return icon

    return resolve
