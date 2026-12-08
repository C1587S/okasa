"""The Port item, Scene.ports() and the row and link attributes of the SVG backend."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.scene import Group, Port, Scene
from okasa.scene.primitives import PORT_ENDS, PORT_SIDES
from okasa.testing import check_svg
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]


def _with_ports(scene: Scene) -> Scene:
    """Return a copy of the scene with an in and an out port on every node.

    Some layouts draw one node in several groups. The first group gets the ports.
    """
    clone = copy.deepcopy(scene)
    seen: set[str] = set()
    for item, _, _ in list(clone.walk()):
        if isinstance(item, Group) and item.role == "node" and item.node not in seen:
            box = item.bbox()
            if box is None or item.node is None:
                continue
            seen.add(item.node)
            box = box.moved(-item.dx, -item.dy)  # children are relative to the group
            item.add(Port(box.x, box.cy, item.node, None, "in", "left"))
            item.add(Port(box.x2, box.cy, item.node, None, "out", "right"))
    return clone


@pytest.mark.parametrize("layout", ["lanes", "graph", "plates"])
def test_port_draws_nothing(layout: str) -> None:
    name = "pipeline_variants" if layout == "plates" else "aggregation"
    scene = dt.load(example_spec(name)).scene(layout=layout)
    ported = _with_ports(scene)
    assert ported.ports(), "the copy holds ports"
    assert to_svg(ported) == to_svg(scene)
    assert ported.bbox() == scene.bbox(), "a port has no box"


def test_port_id_and_box() -> None:
    node = Port(0, 10, "tree", None, "out", "right")
    row = Port(0, 30, "tree", "tree#hierid", "in", "left")
    assert node.id == "out:tree"
    assert row.id == "in:tree#hierid"
    assert node.bbox() is None
    assert row.moved(5, -2) == Port(5, 28, "tree", "tree#hierid", "in", "left")


def test_port_rejects_unknown_end_and_side() -> None:
    with pytest.raises(ValueError, match="unknown port end 'up'. Ends: in, out"):
        Port(0, 0, "a", None, "up", "left")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Sides: left, right, top, bottom"):
        Port(0, 0, "a", None, "in", "inside")  # type: ignore[arg-type]
    assert PORT_ENDS == ("in", "out")
    assert PORT_SIDES == ("left", "right", "top", "bottom")


def test_scene_ports_ids() -> None:
    scene = Scene(title="Ports (synthetic)")
    node = scene.group(node="tree", role="node", dx=100, dy=40)
    node.rect(0, 0, 80, 60, fill="#FFFFFF")
    row = node.group(role="row", data={"row": "tree#hierid"}, dy=20)
    row.add(Port(0, 10, "tree", "tree#hierid", "in", "left"))
    row.add(Port(80, 10, "tree", "tree#hierid", "out", "right"))
    node.add(Port(40, 0, "tree", None, "in", "top"))
    ports = scene.ports()
    assert list(ports) == ["in:tree#hierid", "out:tree#hierid", "in:tree"]
    assert (ports["in:tree#hierid"].x, ports["in:tree#hierid"].y) == (100, 70)
    assert (ports["out:tree#hierid"].x, ports["out:tree#hierid"].y) == (180, 70)
    assert (ports["in:tree"].x, ports["in:tree"].y) == (140, 40)
    assert ports["in:tree"].side == "top"


def test_scene_ports_refuses_a_duplicate_id() -> None:
    scene = Scene(title="Ports (synthetic)")
    scene.add(Port(0, 0, "a", None, "in", "left"))
    scene.add(Port(5, 0, "a", None, "in", "left"))
    with pytest.raises(ValueError, match="port 'in:a' is drawn twice"):
        scene.ports()


def test_svg_data_row_and_link() -> None:
    scene = Scene(title="Rows and links (synthetic)")
    node = scene.group(node="tree", role="node")
    row = node.group(role="row", data={"row": "tree#hierid"})
    row.text(10, 20, "hierid", size=12)
    row.add(Port(0, 16, "tree", "tree#hierid", "out", "right"))
    link = scene.group(role="link", data={"link": "tree->apply:values#hierid"})
    link.line(80, 16, 160, 16, stroke="#7C8894")
    svg = to_svg(scene.fit())
    check_svg(svg)
    assert '<g class="dn-node" data-node="tree">' in svg
    assert '<g class="dn-row" data-row="tree#hierid">' in svg
    assert '<g class="dn-link" data-link="tree-&gt;apply:values#hierid">' in svg
    assert "Port" not in svg and "out:tree" not in svg
