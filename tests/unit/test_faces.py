"""The face protocol and its registry. No concrete face ships in this package."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

import okasa as dt
import okasa.faces as faces
from okasa.faces import FACES, Face, FaceContext, FaceGeometry, available_faces, get_face, register
from okasa.scene import Port, Scene
from okasa.themes import load_theme

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = "tests.unit.face_plugin"


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> dict[str, type[Face]]:
    """An empty face registry, with ``tui`` loading from the toy plugin module."""
    fresh: dict[str, type[Face]] = {}
    monkeypatch.setattr(faces, "_REGISTRY", fresh)
    monkeypatch.setattr(faces, "_BUILTIN", {**faces._BUILTIN, "tui": PLUGIN})
    monkeypatch.delitem(sys.modules, PLUGIN, raising=False)
    return fresh


def test_face_list_is_closed_and_ordered() -> None:
    assert FACES == ("card", "table", "notation", "tui")


def test_builtin_face_loads_by_name_on_first_use(registry: dict[str, type[Face]]) -> None:
    assert "tui" not in registry
    cls = get_face("tui")
    assert cls.name == "tui"
    assert cls.__module__ == PLUGIN
    assert "tui" in available_faces()
    assert cls.describe().startswith("A box with a header")


def test_unknown_face_lists_the_faces() -> None:
    message = r"^unknown face 'grid'. Faces: card, table, notation, tui$"
    with pytest.raises(ValueError, match=message):
        get_face("grid")


def test_card_has_no_class() -> None:
    with pytest.raises(ValueError, match="drawn by the layout 'graph' itself"):
        get_face("card")
    assert "card" not in available_faces()


def test_missing_builtin_face_says_not_installed(registry: dict[str, type[Face]]) -> None:
    registry.clear()
    faces._BUILTIN["table"] = "okasa.faces.no_such_module"
    with pytest.raises(ValueError, match="face 'table' is not installed. Installed faces"):
        get_face("table")


def test_register_refuses_names_outside_the_list(registry: dict[str, type[Face]]) -> None:
    class Grid(Face):
        """A grid (test)."""

        def measure(self, node, ctx):  # type: ignore[no-untyped-def]
            return FaceGeometry(1, 1)

        def draw(self, group, node, geometry, ctx):  # type: ignore[no-untyped-def]
            return None

    with pytest.raises(ValueError, match="unknown face 'grid'. Faces: card, table, notation, tui"):
        register("grid")(Grid)
    with pytest.raises(ValueError, match="'card' is drawn by the layout 'graph'"):
        register("card")(Grid)
    with pytest.raises(TypeError, match="subclass of okasa.faces.Face"):
        register("table")(object)  # type: ignore[type-var]
    register("table")(Grid)
    assert get_face("table") is Grid

    class Other(Grid):
        """Another table (test)."""

    with pytest.raises(ValueError, match="already registered by Grid"):
        register("table")(Other)


def test_register_needs_a_docstring(registry: dict[str, type[Face]]) -> None:
    class Bare(Face):
        def measure(self, node, ctx):  # type: ignore[no-untyped-def]
            return FaceGeometry(1, 1)

        def draw(self, group, node, geometry, ctx):  # type: ignore[no-untyped-def]
            return None

    with pytest.raises(ValueError, match="needs a docstring"):
        register("notation")(Bare)


def test_geometry_files_ports_by_id() -> None:
    port = Port(0, 10, "tree", "tree#hierid", "in", "left")
    geometry = FaceGeometry(100, 40, ports={port.id: port})
    assert geometry.ports["in:tree#hierid"] is port
    with pytest.raises(ValueError, match="filed under 'tree'"):
        FaceGeometry(100, 40, ports={"tree": port})
    with pytest.raises(ValueError, match="at least zero"):
        FaceGeometry(-1, 40)


def test_context_icon_resolver() -> None:
    theme = load_theme()
    assert FaceContext(theme).icon(object()) is None  # type: ignore[arg-type]
    ctx = FaceContext(theme, icons=lambda node: f"icon of {node}")
    assert ctx.icon("tree") == "icon of tree"  # type: ignore[arg-type]
    assert ctx.detail == "full" and ctx.direction == "LR" and ctx.tracked == frozenset()


def test_face_contract(registry: dict[str, type[Face]]) -> None:
    """Ports exist for every drawn row, drawing stays inside w and h, text keeps the minimum."""
    model = dt.load(ROOT / "docs" / "tutorial" / "towns.yaml").model()
    face = get_face("tui")()
    theme = load_theme()
    ctx = FaceContext(theme)
    scene = Scene(theme=theme, title="Faces (synthetic)")
    y = 0.0
    for node in model.nodes:
        geometry = face.measure(node, ctx)
        group = scene.group(node=node.id, role="node", dy=y)
        face.draw(group, node, geometry, ctx)
        for port in geometry.ports.values():
            group.add(port)
        box = group.bbox()
        assert box is not None
        assert box.x >= -0.01 and box.x2 <= geometry.w + 0.01
        assert box.y - y >= -0.01 and box.y2 - y <= geometry.h + 0.01
        drawn_rows = {
            item.data["row"]
            for item, _, _ in scene.walk()
            if getattr(item, "role", None) == "row" and getattr(item, "node", None) is None
        }
        for row in geometry.rows:
            assert row in drawn_rows
            assert f"in:{row}" in geometry.ports and f"out:{row}" in geometry.ports
        y += geometry.h + 10
    ports = scene.ports()
    assert {p.node for p in ports.values()} == {n.id for n in model.nodes}
    for text, _ in scene.texts():
        assert text.size >= theme.fonts.min_size
