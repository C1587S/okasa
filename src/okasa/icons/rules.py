"""The check of ``okasa icons check``: sanitizer, vocabulary coverage and design rules.

Every pack must pass the sanitizer. Built-in packs must also pass the design
rules and cover the whole vocabulary: that is
``--strict``. User packs need only the sanitizer. The design rules check the
root element, the ``title``, the 0.25 grid, the stroke-centre list for
``rect`` edges and axis-aligned ``line`` elements, and the primitive count.
Paths and polylines are judged by eye in a 16 px render.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from okasa.icons.model import IconPack, PackFile
from okasa.icons.registry import read_pack
from okasa.icons.sanitize import SVG_NS

__all__ = ["DESIGN_ROOT", "PRIMITIVE_LIMITS", "PackCheck", "check_pack", "design_problems"]

_NS = f"{{{SVG_NS}}}"
#: The root element of every built-in icon, exactly.
DESIGN_ROOT: dict[str, str] = {
    "viewBox": "0 0 24 24",
    "fill": "none",
    "stroke": "currentColor",
    "stroke-width": "1.5",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
}
#: Most primitives per glyph in each built-in pack. Other packs get the largest.
PRIMITIVE_LIMITS: dict[str, int] = {"math": 6, "geometric": 10, "open": 14}
_DRAW = frozenset({"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"})
_GEOMETRY = frozenset(
    {
        "d",
        "x",
        "y",
        "width",
        "height",
        "rx",
        "ry",
        "cx",
        "cy",
        "r",
        "x1",
        "y1",
        "x2",
        "y2",
        "points",
    }
)
_NUMBERS = re.compile(r"-?\d*\.?\d+")


def _off_centre(value: float) -> bool:
    """Whether a stroke centre is off the list 0.75 + 1.5k."""
    return abs((value - 0.75) / 1.5 - round((value - 0.75) / 1.5)) > 1e-9


def design_problems(text: str, *, limit: int, title: str | None = None) -> tuple[int, list[str]]:
    """Check one icon file against the design rules of the built-in packs.

    Parameters
    ----------
    text
        The SVG text. It must have passed the sanitizer.
    limit
        Most primitives the glyph may have.
    title
        The title of ``pack.yaml``. The ``title`` element must say the same.

    Returns
    -------
    tuple
        The primitive count and the problems, in order, each once.
    """
    root = ET.fromstring(text)
    problems: list[str] = []
    if root.tag != _NS + "svg" or root.attrib != DESIGN_ROOT:
        wrong = sorted(
            k for k in {*root.attrib, *DESIGN_ROOT} if root.attrib.get(k) != DESIGN_ROOT.get(k)
        )
        problems.append(f"root element differs ({', '.join(wrong) or 'namespace'})")
    kids = list(root)
    first = (kids[0].text or "").strip() if kids and kids[0].tag == _NS + "title" else ""
    if not first:
        problems.append("title missing or not first")
    elif title is not None and " ".join(first.split()) != " ".join(title.split()):
        problems.append(f"title {first!r} differs from pack.yaml {title!r}")
    primitives = 0
    for el in root.iter():
        tag = el.tag.replace(_NS, "")
        if el is root or tag == "title":
            continue
        if tag not in _DRAW | {"g"}:
            problems.append(f"element {tag}")
        for key, value in el.attrib.items():
            if key in ("fill", "stroke"):
                if value not in ("currentColor", "none"):
                    problems.append(f"{key}={value}")
            elif key not in _GEOMETRY:
                problems.append(f"attribute {key}")
            elif any(float(n) * 4 % 1 for n in _NUMBERS.findall(value)):
                problems.append(f"{key} off the 0.25 grid")
        get = {
            k: float(el.get(k, 0)) for k in ("x", "y", "width", "height", "x1", "y1", "x2", "y2")
        }
        edges: list[float] = []
        if tag == "rect":
            edges = [get["x"], get["y"], get["x"] + get["width"], get["y"] + get["height"]]
        if tag == "line":
            edges = [get["x1"]] * (get["x1"] == get["x2"]) + [get["y1"]] * (get["y1"] == get["y2"])
        if any(_off_centre(e) for e in edges):
            problems.append(f"{tag} edge off the stroke-centre list")
        if tag in _DRAW:
            primitives += len(re.findall(r"[Mm]", el.get("d", ""))) if tag == "path" else 1
    if primitives > limit:
        problems.append(f"{primitives} primitives, more than {limit}")
    return primitives, list(dict.fromkeys(problems))


@dataclass(frozen=True)
class PackCheck:
    """The result of :func:`check_pack`.

    Attributes
    ----------
    path
        The pack folder.
    pack
        The pack, or ``None`` when the sanitizer or ``pack.yaml`` stopped it.
    strict
        Whether the design rules and full coverage were checked.
    errors, warnings
        Problems, each naming the file and the element or attribute.
    covered, borrowed, missing
        Vocabulary ids the pack draws (as an icon or an alias), those its
        fallback pack draws, and those neither draws.
    primitives
        Icon id to its primitive count. Filled with ``strict`` only.
    """

    path: Path
    pack: IconPack | None
    strict: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    covered: tuple[str, ...] = ()
    borrowed: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    primitives: Mapping[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True when there is no error."""
        return not self.errors

    def lines(self, *, verbose: bool = False) -> list[str]:
        """Return the report as lines of text, errors and warnings last.

        ``verbose`` adds one line per icon with its primitive count (``strict`` only).
        """
        mode = "strict: sanitizer, vocabulary and design rules" if self.strict else "sanitizer"
        out = [f"check {self.path} ({mode})"]
        if self.pack is not None:
            p = self.pack
            out.append(
                f"pack {p.id}: {len(p.icons)} icons, {len(p.aliases)} aliases, version {p.version}"
            )
            total = len(self.covered) + len(self.borrowed) + len(self.missing)
            line = f"vocabulary: {len(self.covered)} of {total} ids drawn"
            if self.borrowed:
                line += f", {len(self.borrowed)} from the fallback pack {p.fallback!r}"
            if self.missing:
                line += f". No icon for: {_shorten(self.missing)}"
            out.append(line)
        for name, count in self.primitives.items() if verbose else ():
            out.append(f"  {name:<28} {count:>2} primitives")
        out += [f"warning: {w}" for w in self.warnings]
        out += [f"error: {e}" for e in self.errors]
        out.append("ok" if self.ok else f"{len(self.errors)} errors")
        return out


def _shorten(ids: tuple[str, ...] | list[str], most: int = 12) -> str:
    return ", ".join(ids[:most]) + (f" and {len(ids) - most} more" if len(ids) > most else "")


def _coverage(pack: IconPack) -> tuple[list[str], list[str], list[str], list[str]]:
    """Vocabulary ids drawn, borrowed from the fallback and missing, and alias problems."""
    from okasa.icons.registry import available_packs
    from okasa.vocab import vocabulary

    fallback = available_packs().get(pack.fallback) if pack.fallback else None
    covered: list[str] = []
    borrowed: list[str] = []
    missing: list[str] = []
    aliases: list[str] = []
    for concept in vocabulary().values():
        if concept.id in pack:
            covered.append(concept.id)
        elif fallback is not None and concept.id in fallback:
            borrowed.append(concept.id)
        else:
            missing.append(concept.id)
        target = pack.icon(concept.id)
        for alias in (*concept.aliases, *concept.formats):
            found = pack.icon(alias)
            if target is not None and (found is None or found.id != target.id):
                aliases.append(f"alias {alias!r} must point to {concept.id!r}")
    return covered, borrowed, missing, aliases


def _design(
    manifest: PackFile, folder: Path, sources: Mapping[str, str]
) -> tuple[list[str], dict[str, int]]:
    errors: list[str] = []
    counts: dict[str, int] = {}
    where = folder / "pack.yaml"
    if manifest.grid != 24:
        errors.append(f"{where}: grid is {manifest.grid}. Built-in packs use 24")
    if manifest.stroke != 1.5:
        errors.append(f"{where}: stroke is {manifest.stroke:g}. Built-in packs use 1.5")
    limit = PRIMITIVE_LIMITS.get(manifest.id, max(PRIMITIVE_LIMITS.values()))
    for name, entry in manifest.icons.items():
        if name not in sources:
            continue
        count, problems = design_problems(sources[name], limit=limit, title=entry.title)
        counts[name] = count
        errors += [f"{folder / (name + '.svg')}: {problem}" for problem in problems]
    return errors, counts


def check_pack(path: str | os.PathLike[str], *, strict: bool = False) -> PackCheck:
    """Check a pack folder without registering it.

    Always: ``pack.yaml``, the strict SVG profile of every listed icon and the
    vocabulary coverage, reported. With ``strict``: also the design rules of
    the built-in packs (:func:`design_problems`, ``grid`` 24, ``stroke`` 1.5),
    every vocabulary id drawn by the pack or its fallback, and every alias and
    format of the vocabulary pointing to its concept. A pack id that differs
    from the folder name is a warning.
    """
    folder = Path(path)
    result = read_pack(folder)
    errors = list(result.errors)
    notes = list(result.warnings)
    covered: list[str] = []
    borrowed: list[str] = []
    missing: list[str] = []
    counts: dict[str, int] = {}
    where = folder / "pack.yaml"
    if result.pack is not None:
        covered, borrowed, missing, aliases = _coverage(result.pack)
        if strict and missing:
            errors.append(
                f"{where}: no icon for {len(missing)} vocabulary ids: {_shorten(missing)}"
            )
        if strict:
            errors += [f"{where}: {problem}" for problem in aliases]
    if strict and result.manifest is not None:
        found, counts = _design(result.manifest, folder, result.sources)
        errors += found
        if result.manifest.id != folder.name:
            notes.append(f"{where}: id {result.manifest.id!r} differs from the folder name")
    return PackCheck(
        path=folder,
        pack=result.pack,
        strict=strict,
        errors=tuple(errors),
        warnings=tuple(notes),
        covered=tuple(covered),
        borrowed=tuple(borrowed),
        missing=tuple(missing),
        primitives=counts,
    )
