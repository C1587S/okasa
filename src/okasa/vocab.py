"""The concept vocabulary: ids of data types, operation types and domain concepts.
This module is internal.

A node names a concept with the spec field ``concept``, for example ``raster``
or ``contract``. The concept chooses the node's default icon. The
vocabulary ships as ``okasa/vocab.yaml``. Look an id up with :func:`lookup`,
list ids with :func:`concept_ids`. A node without ``concept`` gets one from
:func:`infer_concept`. An unknown concept is a warning, found by
:func:`check_concepts`, and is ignored, so a newer spec still renders.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Literal

import yaml

from okasa.spec.models import DataNode, ExternalNode, FlowSpec, OpNode, VariantSetSpec

__all__ = [
    "FORMAT_SPELLINGS",
    "KINDS",
    "Concept",
    "check_concepts",
    "commutes_of",
    "concept_ids",
    "conditions",
    "format_concept",
    "infer_concept",
    "lookup",
    "node_concept",
    "operation_properties",
    "vocabulary",
]

Kind = Literal["data", "operation", "domain"]
SpecNode = DataNode | OpNode | ExternalNode

#: Kinds of concept, in the order of the vocabulary.
KINDS: tuple[str, ...] = ("data", "operation", "domain")

#: Other spellings of the formats in the vocabulary. ``format`` is free text on a data node.
FORMAT_SPELLINGS: dict[str, str] = {
    "netcdf": "nc",
    "netcdf4": "nc",
    "nc4": "nc",
    "hdf5": "h5",
    "hdf": "h5",
    "tiff": "tif",
    "geotiff": "tif",
    "shapefile": "shp",
    "yml": "yaml",
}


@dataclass(frozen=True)
class Concept:
    """One vocabulary entry.

    Attributes
    ----------
    id
        Vocabulary id, for example ``array-store``.
    kind
        ``data``, ``operation`` or ``domain``.
    title
        The plain meaning of the concept.
    aliases
        Other ids of the same concept, for example ``discounting`` for ``discount``.
    formats
        File formats that store the concept, for example ``parquet`` for ``table``.
    shape, symbol, notation
        Defaults a node of this concept takes when nothing else sets them.
        Unset in the shipped vocabulary.
    linear
        For an operation: ``True`` when it commutes with a weighted sum over
        another axis, such as a spatial aggregation. ``False`` when it does
        not. ``None`` when it is not known.
    order_statistic
        For an operation: ``True`` when it is a quantile, a median or a rank
        statistic. Such an operation never commutes with a sum.
    """

    id: str
    kind: Kind
    title: str
    aliases: tuple[str, ...] = ()
    formats: tuple[str, ...] = ()
    shape: str | None = None
    symbol: str | None = None
    notation: str | None = None
    linear: bool | None = None
    order_statistic: bool = False


@cache
def vocabulary() -> dict[str, Concept]:
    """Return every concept by id, in the order of ``okasa/vocab.yaml``."""
    text = resources.files("okasa").joinpath("vocab.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    out: dict[str, Concept] = {}
    for key, entry in data["concepts"].items():
        out[key] = Concept(
            id=key,
            kind=entry["kind"],
            title=entry["title"],
            aliases=tuple(entry.get("aliases", ())),
            formats=tuple(entry.get("formats", ())),
            shape=entry.get("shape"),
            symbol=entry.get("symbol"),
            notation=entry.get("notation"),
            linear=entry.get("linear"),
            order_statistic=bool(entry.get("order_statistic", False)),
        )
        if out[key].order_statistic and out[key].linear:
            raise ValueError(f"vocabulary: {key!r} is an order statistic, so it cannot be linear")
    return out


@cache
def _names() -> dict[str, str]:
    """Every id, alias and format, to the id it names."""
    names: dict[str, str] = {}
    for concept in vocabulary().values():
        for name in (concept.id, *concept.aliases, *concept.formats):
            names.setdefault(name, concept.id)
    return names


def lookup(name: str) -> Concept | None:
    """Return the concept of an id, an alias or a format, or ``None`` when it is unknown.

    ``lookup("discounting")`` and ``lookup("discount")`` both give ``discount``.
    ``lookup("parquet")`` gives ``table``, as the alias table of every pack does.
    """
    key = _names().get(name)
    return None if key is None else vocabulary()[key]


@cache
def conditions() -> dict[str, str]:
    """Every condition of commutation by id, with the clause a figure prints after "if"."""
    text = resources.files("okasa").joinpath("vocab.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    return {str(k): str(v) for k, v in (data.get("conditions") or {}).items()}


def commutes_of(name: str | None) -> str:
    """``yes``, ``no`` or ``unknown`` for a concept, from its ``linear`` property."""
    linear = operation_properties(name)[0]
    return "yes" if linear is True else "no" if linear is False else "unknown"


def operation_properties(name: str | None) -> tuple[bool | None, bool]:
    """Return ``(linear, order_statistic)`` of a concept, an alias or a format.

    An unknown or missing name gives ``(None, False)``: nothing is known. The
    properties are declared in ``okasa/vocab.yaml``, never in a layout.
    """
    concept = lookup(name) if name else None
    if concept is None:
        return None, False
    return concept.linear, concept.order_statistic


def concept_ids(kind: str | None = None) -> list[str]:
    """Return the vocabulary ids, all of them or those of one kind, in vocabulary order.

    Raises
    ------
    ValueError
        When ``kind`` is not one of :data:`KINDS`.
    """
    if kind is not None and kind not in KINDS:
        raise ValueError(f"unknown concept kind {kind!r}. Kinds: {', '.join(KINDS)}")
    return [c.id for c in vocabulary().values() if kind is None or c.kind == kind]


def format_concept(text: str | None) -> str | None:
    """Return the concept id that stores a file format, or ``None``.

    The format is compared in lower case without a leading dot. Other spellings
    of the same format, such as ``netcdf`` for ``nc``, are in :data:`FORMAT_SPELLINGS`.
    """
    if not text:
        return None
    key = text.strip().lower().removeprefix(".")
    key = FORMAT_SPELLINGS.get(key, key)
    for concept in vocabulary().values():
        if key in concept.formats:
            return concept.id
    return None


def infer_concept(node: SpecNode, *, glyph: str | None = None) -> str | None:
    """Infer the concept of a node that states none, by the fixed rule.

    First match wins:

    | Node | Rule |
    | --- | --- |
    | operation | ``contract`` set: ``contract``. Quantile list: ``statistic``. ``reduce``: ``reduce``. ``select``: ``select``. Only ``rename``: ``rename`` |
    | data | format parquet or csv: ``table``. zarr, nc or h5: ``array-store``. tif: ``raster``. shp: ``vector``. toml, yaml or json: ``config``. Glyph ``matrix`` with a normalization: ``sparse-matrix`` |
    | external | none |

    Parameters
    ----------
    node
        A spec node.
    glyph
        The glyph the node is drawn with. By default ``view.glyph``, then the
        node's own ``glyph``. :func:`okasa.nodetypes.presentation` passes the
        glyph after the node type.
    """  # noqa: E501
    if isinstance(node, OpNode):
        t = node.transform
        if t.contract:
            return "contract"
        if isinstance(t.quantiles, list):
            return "statistic"
        if t.reduce:
            return "reduce"
        if t.select:
            return "select"
        if t.rename and not (t.introduce or t.unknown):
            return "rename"
        return None
    if isinstance(node, DataNode):
        found = format_concept(node.format)
        if found is not None:
            return found
        drawn = glyph or (node.view.glyph if node.view is not None else None) or node.glyph
        if drawn == "matrix" and node.normalization is not None:
            return "sparse-matrix"
    return None


def node_concept(node: SpecNode, *, glyph: str | None = None) -> str | None:
    """Return the concept of a node: its own ``concept`` when known, else the inferred one.

    An alias gives its id. An unknown ``concept`` is ignored, as if unset.
    """
    if node.concept is not None:
        known = lookup(node.concept)
        if known is not None:
            return known.id
    return infer_concept(node, glyph=glyph)


def _unknown(node_id: str, concept: str) -> str:
    ids = list(vocabulary())
    close = difflib.get_close_matches(concept, list(_names()), n=3)
    hint = f" Did you mean {', '.join(repr(c) for c in close)}?" if close else ""
    return (
        f"node {node_id!r}: concept {concept!r} is not in the vocabulary and is ignored.{hint} "
        f"Concepts: {', '.join(ids)}"
    )


def check_concepts(document: FlowSpec | VariantSetSpec) -> list[tuple[str, str]]:
    """Find nodes whose ``concept`` is not in the vocabulary.

    Returns
    -------
    list of (node id, message)
        In spec order. In a variant set the node id is ``variant/node``. Each
        is a warning: the concept is ignored and the node renders.
    """
    scopes: Iterable[tuple[str, list[SpecNode]]]
    if isinstance(document, VariantSetSpec):
        scopes = [(f"{v.id}/", list(v.nodes)) for v in document.variants]
    else:
        scopes = [("", list(document.nodes))]
    found: list[tuple[str, str]] = []
    for prefix, nodes in scopes:
        for node in nodes:
            if node.concept is not None and lookup(node.concept) is None:
                found.append((f"{prefix}{node.id}", _unknown(node.id, node.concept)))
    return found
