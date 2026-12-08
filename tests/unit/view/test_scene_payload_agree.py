"""Static figures and the view payload agree on rows, ports, links and tracks.

Both read the rows, links and tracks of one model. A layout that places row
faces or draws tracks must draw only rows and links the payload knows, with the
ports. The tables, notation and bricks layouts arrive in other
packages. Their cases run as soon as they are installed.
"""

from __future__ import annotations

import warnings

import pytest

import okasa as dt
from okasa.layouts import available_layouts
from okasa.scene.primitives import Group, Port, Scene
from okasa.semantics.model import SemanticModel
from okasa.themes import available_themes, load_theme
from okasa.view import build_view

from .conftest import EXAMPLES, load_example

#: Layouts on this branch that place faces or draw tracks.
ROW_LAYOUTS = sorted(n for n, c in available_layouts().items() if c.faces or c.tracks)
NONE_YET = pytest.param(
    None,
    marks=pytest.mark.skip(
        reason="no layout on this branch places row faces or draws tracks. tables, notation "
        "and bricks arrive with packages C7b, C11a and C11b"
    ),
)


def drawn(scene: Scene) -> tuple[set[str], set[str], dict[str, Port]]:
    """Row ids and link ids that a scene draws, and its ports."""
    rows: set[str] = set()
    links: set[str] = set()
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.role == "row" and "row" in item.data:
            rows.add(item.data["row"])
        if isinstance(item, Group) and item.role == "link" and "link" in item.data:
            links.update(item.data["link"].split())  # one line may carry several links
    return rows, links, scene.ports()


def themes_for(layout: str) -> list[str]:
    """Built-in themes whose face the layout places, else the first theme."""
    cls = available_layouts()[layout]
    fitting = [t for t in available_themes() if load_theme(t).prefers.face in cls.faces]
    return fitting or available_themes()[:1]


@pytest.mark.parametrize("layout", ROW_LAYOUTS or [NONE_YET])
@pytest.mark.parametrize("name", ["towns", "ensemble"])
def test_rows_ports_links_agree(layout: str, name: str) -> None:
    doc = load_example(name)
    assert isinstance(doc, dt.Flow)
    model = doc.model()
    payload = build_view(model)
    rows = {r.id for n in payload.nodes for r in n.rows}
    nodes = {n.id for n in payload.nodes}
    links = {k.id for e in payload.edges for k in e.links}
    tracks = [t.id for t in payload.tracks][:2]
    for theme in themes_for(layout):
        cls = available_layouts()[layout]
        options = {"track": tracks} if cls.tracks else {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            scene = doc.scene(layout, theme=theme, **options)
        drawn_rows, drawn_links, ports = drawn(scene)
        assert drawn_rows <= rows, (theme, sorted(drawn_rows - rows)[:3])
        assert drawn_links <= links, (theme, sorted(drawn_links - links)[:3])
        for row in drawn_rows:
            assert f"in:{row}" in ports and f"out:{row}" in ports, (theme, row)
        for port_id, port in ports.items():
            assert (port.row in rows) if port.row is not None else (port.node in nodes), port_id


@pytest.mark.parametrize("name", EXAMPLES)
def test_tracks_agree_with_the_model(name: str) -> None:
    doc = load_example(name)
    model = doc.model()
    payload = build_view(model)
    if isinstance(model, SemanticModel):
        expected = [
            (t.id, list(t.rows), list(t.links), list(t.edges), list(t.nodes), list(t.starts))
            for t in model.tracks
        ]
        got = [(t.id, t.rows, t.links, t.edges, t.nodes, t.starts) for t in payload.tracks]
        assert got == expected
    rows = {r.id for n in payload.nodes for r in n.rows}
    links = {k.id for e in payload.edges for k in e.links}
    for track in payload.tracks:
        assert set(track.rows) <= rows and set(track.links) <= links
