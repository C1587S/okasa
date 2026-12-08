"""Which icon, shape, symbol and pictogram a node gets."""

from __future__ import annotations

from typing import Any

import pytest

from okasa import nodetypes
from okasa.nodetypes import DEFAULT_SYMBOL, Pictogram, Presentation, presentation
from okasa.semantics import resolve
from okasa.spec import FlowSpec, from_dict
from okasa.vocab import Concept


def _look(node: dict[str, Any], **document: Any) -> Presentation:
    """The presentation of one node in a one-node synthetic flow."""
    spec = from_dict({"id": "p", "title": "Presentation (synthetic)", "nodes": [node], **document})
    assert isinstance(spec, FlowSpec)
    return presentation(resolve(spec, strict=False).node(node["id"]), spec)


TYPES = {"node_types": {"store": {"icon": "open:archive", "shape": "cylinder", "glyph": "series"}}}


def test_icon_order() -> None:
    """``view.icon``, the node type's ``icon``, the node's concept, the inferred concept, none."""
    full = {"id": "a", "dims": ["x"], "type": "store", "concept": "raster", "format": "csv"}
    assert _look({**full, "view": {"icon": "math:table"}}, **TYPES).icon == "math:table"
    assert _look(full, **TYPES).icon == "open:archive"
    assert _look({k: v for k, v in full.items() if k != "type"}).icon == "raster"
    assert _look({"id": "a", "dims": ["x"], "format": "csv"}).icon == "table"
    assert _look({"id": "a", "dims": ["x"]}).icon is None
    assert _look({"id": "e", "kind": "external"}).icon is None


def test_concept_is_named_or_inferred() -> None:
    assert _look({"id": "a", "concept": "discounting"}).concept == "discount"
    assert _look({"id": "a", "concept": "nope", "format": "zarr"}).concept == "array-store"
    look = _look({"id": "w", "dims": ["a", "b"], "glyph": "matrix", "normalization": "per_source"})
    assert (look.concept, look.icon) == ("sparse-matrix", "sparse-matrix")


def test_explicit_glyph_beats_icon_on_card() -> None:
    look = _look({"id": "w", "dims": ["a", "b"], "glyph": "matrix", "concept": "raster"})
    assert look.explicit_glyph and look.glyph == "matrix" and look.icon == "raster"
    assert look.pictogram("card") == Pictogram("glyph", "matrix")
    assert look.pictogram("table") == Pictogram("icon", "raster")  # everywhere else the icon wins


def test_kind_default_glyph_only_when_no_icon_resolves() -> None:
    look = _look({"id": "t", "dims": ["x"], "format": "parquet"})
    assert not look.explicit_glyph and look.glyph == "tensor"
    assert look.pictogram("card") == Pictogram("icon", "table")
    assert look.pictogram("card", icon_found=False) == Pictogram("glyph", "tensor")
    assert look.pictogram("tui", icon_found=False) is None
    assert _look({"id": "p", "dims": ["x"]}).pictogram("card") == Pictogram("glyph", "tensor")


def test_symbol_beats_icon() -> None:
    op = {"id": "s", "kind": "op", "transform": {"contract": {"a": "b"}}}
    look = _look({**op, "symbol": "Σ"})
    assert (look.icon, look.symbol, look.concept) == (None, "Σ", "contract")
    assert look.pictogram("card") == Pictogram("symbol", "Σ")
    look = _look({**op, "symbol": "Σ", "view": {"icon": "open:contract"}})
    assert look.icon is None and look.pictogram("table") == Pictogram("symbol", "Σ")
    plain = _look(op)
    assert (plain.icon, plain.symbol) == ("contract", DEFAULT_SYMBOL)
    assert plain.pictogram("card") == Pictogram("icon", "contract")
    assert plain.pictogram("card", icon_found=False) == Pictogram("symbol", "ƒ")
    bare = _look({"id": "o", "kind": "op"})
    assert (bare.icon, bare.pictogram("card")) == (None, Pictogram("symbol", "ƒ"))


def test_data_nodes_have_no_operation_symbol() -> None:
    assert _look({"id": "d", "dims": ["x"], "symbol": "W"}).symbol is None


def test_shape_order_with_a_concept_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    """``view.shape``, the node type, the concept's shape, the kind default."""
    shaped = Concept(id="raster", kind="data", title="values on a regular grid", shape="cylinder")
    monkeypatch.setattr(nodetypes, "lookup", lambda name: shaped if name == "raster" else None)
    node = {"id": "a", "dims": ["x"], "concept": "raster"}
    assert _look(node).shape == "cylinder"
    assert (
        _look({**node, "type": "card_type"}, node_types={"card_type": {"shape": "folder"}}).shape
        == "folder"
    )
    assert _look({**node, "view": {"shape": "hexagon"}}).shape == "hexagon"
    assert _look({"id": "b", "dims": ["x"]}).shape == "card"


def test_v02_parts_unchanged() -> None:
    look = _look({"id": "a", "dims": ["x"], "glyph": "table"})
    assert (look.type, look.shape, look.glyph, look.badges, look.face) == (
        None,
        "card",
        "table",
        (),
        (),
    )


def test_a_layout_learns_whether_the_pack_was_chosen() -> None:
    """A static figure draws icons only for a pack that the caller or the theme named."""
    from okasa.layouts import get_layout
    from okasa.render import choose

    assert not choose("flow").icons_chosen and choose("flow").icons == "geometric"
    assert choose("flow", icons="open").icons_chosen
    assert choose("flow", theme="terminal-tui").icons_chosen, "the theme prefers a pack"
    layout = get_layout("graph")()
    assert layout.icon_resolver(None) is None, "no pack chosen, no resolver"
