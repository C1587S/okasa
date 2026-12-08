"""Icon packs in the static figures of the card layouts.

A figure draws icons only when a pack was chosen: ``icons=`` or a theme that
prefers a pack. Then ``Presentation.pictogram`` decides per node: an explicit
glyph that the layout draws wins, an icon that resolves replaces the kind
default glyph, and operations keep their symbol. Every flow here is synthetic.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.icons import IconError, IconWarning, registry
from okasa.scene.parts import ICON_SIZE, header_icon, icon_room, node_icon, snap_icons
from okasa.scene.primitives import Box, Glyph, Group, Polygon, Rect, Scene, Text, Viewport
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
STORMS = ROOT / "examples" / "icon_pack_storms"
CARD_LAYOUTS = [
    "graph",
    "editorial",
    "blocks",
    "compute",
    "method-panels",
    "method-steps",
    "method-anatomy",
    "lanes",
]
PACKS = ["geometric", "math", "open"]
#: The x-height centre of a 12 px label, below the baseline is negative.
X_MID = 0.546 * 12 / 2


@pytest.fixture(autouse=True)
def isolated_registry() -> Iterator[None]:
    """Forget packs loaded by a test, so tests stay independent."""
    loaded = dict(registry._loaded)
    yield
    registry._loaded.clear()
    registry._loaded.update(loaded)


def synthetic() -> dt.Flow:
    """Data nodes without a stated glyph get their icon from a format or a concept."""
    flow = dt.Flow(
        "Icons on cards (synthetic)",
        id="icons_synthetic",
        dimensions={"county": {"size": 3143}, "lat": {}, "lon": {}, "cell": {}},
    )
    shapes = flow.data("county shapes", dims=["county"], format="shp")
    grid = flow.data("population grid", dims=["lat", "lon"], format="tif")
    archive = flow.external("census archive", concept="archive", system="synthetic store")
    cells = flow.data("cell table", dims=["cell"], inputs=[archive], format="parquet")
    inter = flow.op("intersect", [shapes, grid], symbol="∩", unknown=True)
    frags = flow.data("fragments", dims=["county", "cell"], inputs=[inter], concept="fragments")
    wts = flow.data(
        "weights", dims=["cell", "county"], inputs=[frags], glyph="matrix", concept="raster"
    )
    total = flow.op("total", [wts], reduce="cell")  # no symbol: concept reduce, ƒ stays
    flow.data("totals per county", dims=["county"], inputs=[total], format="parquet")
    flow.op("join", [cells], unknown=True)
    return flow


def _quiet_scene(flow: dt.Flow, layout: str, **options: object) -> Scene:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return flow.scene(layout=layout, **options)


def _icons_by_node(scene: Scene) -> dict[str, list[tuple[Group, Box]]]:
    """Every icon group with its absolute box, by the node whose group holds it."""
    out: dict[str, list[tuple[Group, Box]]] = {}

    def visit(items: list, dx: float, dy: float, node: str | None) -> None:
        for item in items:
            if not isinstance(item, Group):
                continue
            owner = item.node if item.role == "node" and item.node else node
            if item.role == "icon":
                port = next(c for c in item.children if isinstance(c, Viewport))
                box = Box(port.x + dx + item.dx, port.y + dy + item.dy, port.w, port.h)
                out.setdefault(owner or "", []).append((item, box))
            visit(item.children, dx + item.dx, dy + item.dy, owner)

    visit(scene.children, 0.0, 0.0, None)
    return out


def _node_groups(scene: Scene) -> dict[str, list[tuple[Group, float, float]]]:
    out: dict[str, list[tuple[Group, float, float]]] = {}
    for item, dx, dy in scene.walk():
        if isinstance(item, Group) and item.role == "node" and item.node:
            out.setdefault(item.node, []).append((item, dx, dy))
    return out


def _walk_group(group: Group, dx: float, dy: float) -> Iterator[tuple[object, float, float]]:
    for child in group.children:
        yield child, dx + group.dx, dy + group.dy
        if isinstance(child, Group) and child.role not in ("icon", "glyph"):
            yield from _walk_group(child, dx + group.dx, dy + group.dy)


def _glyph_kind(item: object) -> str | None:
    """The glyph name of a glyph item, drawn or still a ``Glyph``. ``None`` for other items."""
    if isinstance(item, Glyph):
        return item.kind
    if isinstance(item, Group) and item.role == "glyph":
        return item.data.get("glyph", "")
    return None


# ------------------------------------------------------------------ only on request


@pytest.mark.parametrize("layout", CARD_LAYOUTS)
def test_no_pack_draws_no_icon(layout: str) -> None:
    flow = synthetic()
    svg = flow.to_svg(None, layout)
    assert "data-icon" not in svg
    assert svg == flow.to_svg(None, layout, icons=None)


@pytest.mark.parametrize("layout", CARD_LAYOUTS)
def test_the_three_packs_differ_and_repeat(layout: str) -> None:
    flow = synthetic()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        svgs = {pack: flow.to_svg(None, layout, icons=pack) for pack in PACKS}
        again = flow.to_svg(None, layout, icons="open")
    assert len(set(svgs.values())) == 3, "each pack draws its own icons"
    assert again == svgs["open"], "equal input gives equal bytes"
    for pack, svg in svgs.items():
        check_svg(svg)
        assert f'data-icon="{pack}:' in svg


# ------------------------------------------------------------------ one pictogram per node


@dataclass(frozen=True)
class _Placed:
    """One drawn icon: its box, the node group around it and the label right of it."""

    ref: str
    color: str | None
    box: Box
    group: str | None
    label: Text | None
    label_box: Box | None


def _placed(scene: Scene) -> list[_Placed]:
    """Every icon of a scene with its label: the nearest text that starts right of it."""
    out: list[_Placed] = []

    def visit(items: list, dx: float, dy: float, node: tuple[Group, float, float] | None) -> None:
        for item in items:
            if not isinstance(item, Group):
                continue
            owner = (item, dx, dy) if item.role == "node" and item.node else node
            if item.role == "icon":
                port = next(c for c in item.children if isinstance(c, Viewport))
                box = Box(port.x + dx + item.dx, port.y + dy + item.dy, port.w, port.h)
                found = _label_after(*owner, box) if owner else None
                out.append(
                    _Placed(
                        item.data["icon"],
                        item.color,
                        box,
                        owner[0].node if owner else None,
                        found[0] if found else None,
                        found[1] if found else None,
                    )
                )
            visit(item.children, dx + item.dx, dy + item.dy, owner)

    visit(scene.children, 0.0, 0.0, None)
    return out


def _owner(flow: dt.Flow, placed: _Placed) -> str:
    """The node an icon names: the data or external node whose name its label starts."""
    assert placed.label is not None, f"icon {placed.ref} has no label right of it"
    first = placed.label.plain.strip()
    names = {n.id: (n.label, n.short) for n in flow.model().nodes if first and not n.is_op}
    hits = [i for i, both in names.items() if any(name.startswith(first) for name in both)]
    assert len(hits) == 1, f"label {first!r} of icon {placed.ref} names {hits}"
    return hits[0]


@pytest.mark.parametrize("pack", PACKS)
@pytest.mark.parametrize("layout", CARD_LAYOUTS)
def test_one_pictogram_per_node(layout: str, pack: str) -> None:
    """At most one icon per node drawing, in ink, never on an operation, never with a glyph."""
    flow = synthetic()
    scene = _quiet_scene(flow, layout, icons=pack)
    model = flow.model()
    resolve = registry.icon_resolver(model, pack)
    placed = _placed(scene)
    per_group: dict[tuple[str | None, str], int] = {}
    named: set[str] = set()
    for icon in placed:
        assert icon.ref.startswith(f"{pack}:")
        assert icon.color == scene.theme.colors.ink, "an icon paints in ink"
        node = _owner(flow, icon)  # the label of an icon never names an operation
        named.add(node)
        key = (icon.group, node)
        per_group[key] = per_group.get(key, 0) + 1
        assert per_group[key] == 1, f"{node}: two icons in one drawing"
    groups = _node_groups(scene)
    for node in model.nodes:
        if node.is_op:
            continue
        glyphs = [
            item
            for group, dx, dy in groups[node.id]
            for item, _, _ in _walk_group(group, dx, dy)
            if _glyph_kind(item) is not None
        ]
        own = [i for i in placed if i.group == node.id]
        assert not (own and glyphs), f"{node.id} has both an icon and a glyph"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            found = resolve(node) is not None
        # an edge label of compute and a lane column without room show no icon
        free = layout == "lanes" or (layout == "compute" and node.inputs and node.outputs)
        if found and not glyphs and not free:
            assert node.id in named, f"{node.id}: its icon resolves and no glyph is drawn"


@pytest.mark.parametrize("layout", ["graph", "editorial", "method-panels", "method-anatomy"])
def test_an_icon_replaces_the_default_glyph_and_the_stated_glyph_stays(layout: str) -> None:
    flow = synthetic()
    scene = _quiet_scene(flow, layout, icons="geometric")
    named = {_owner(flow, icon) for icon in _placed(scene)}
    assert named >= {"county_shapes", "population_grid", "fragments", "census_archive"}
    assert "weights" not in named, "the stated matrix glyph wins on a card"
    glyphs = {_glyph_kind(item) for item, _, _ in scene.walk()} - {None}
    assert "tensor" not in glyphs, "the kind default glyph is not drawn when an icon resolves"
    assert "matrix" in glyphs


def test_operations_keep_their_symbol() -> None:
    """An operation with a symbol shows it. One without keeps ƒ: the op mark is its symbol slot."""
    flow = synthetic()
    model = flow.model()
    resolve = registry.icon_resolver(model, "open")
    for op in ("intersect", "total", "join"):
        assert node_icon(resolve, model.node(op), model.spec) is None
    for layout in CARD_LAYOUTS:
        scene = _quiet_scene(flow, layout, icons="open")
        assert all(not model.node(_owner(flow, i)).is_op for i in _placed(scene)), layout


# ------------------------------------------------------------------ slot and geometry


def _label_after(group: Group, dx: float, dy: float, icon: Box) -> tuple[Text, Box] | None:
    """The text of a node group that starts right of an icon, on its line."""
    best: tuple[Text, Box] | None = None
    for item, ox, oy in _walk_group(group, dx, dy):
        if not isinstance(item, Text) or not item.plain.strip():
            continue
        box = item.bbox().moved(ox, oy)
        same_line = box.y < icon.y2 and box.y2 > icon.y
        if same_line and box.x >= icon.x2 - 0.5 and (best is None or box.x < best[1].x):
            best = (item, box)
    return best


def _whole(value: float) -> bool:
    return abs(value - round(value)) < 1e-6


@pytest.mark.parametrize("pack", PACKS)
@pytest.mark.parametrize("layout", CARD_LAYOUTS)
def test_icon_sits_left_of_its_label_inside_its_card(layout: str, pack: str) -> None:
    flow = synthetic()
    scene = _quiet_scene(flow, layout, icons=pack)
    check_scene(scene)
    texts = [(t, b) for t, b in scene.texts() if t.plain.strip()]
    groups = _node_groups(scene)
    placed = _placed(scene)
    assert placed
    for icon in placed:
        box = icon.box
        assert box.w == box.h == ICON_SIZE
        assert _whole(box.x) and _whole(box.y), f"{icon.ref}: not on whole pixels"
        ink = box.grown(-1.0)  # the grid keeps a 1 px margin at 16 px
        for text, tb in texts:
            assert not ink.overlaps(tb, 0.5), f"{icon.ref}: icon overlaps {text.plain!r}"
        assert icon.label is not None and icon.label_box is not None
        label, lb = icon.label, icon.label_box
        gap = lb.x - box.x2
        spine = layout == "method-anatomy" and gap > 5  # design: open, centred on the spine
        assert spine or 3.0 <= gap <= 5.0, f"{icon.ref}: gap {gap:.1f} px"
        baseline = lb.y + 0.86 * label.size  # Text.bbox puts the top 0.86 em above it
        middle = baseline - 0.546 * label.size / 2
        assert abs(box.cy - middle) <= 0.6, f"{icon.ref}: not on the x-height centre"
        if icon.group is None:
            continue
        group, dx, dy = groups[icon.group][0]
        frames = [
            item.bbox().moved(ox, oy)
            for item, ox, oy in _walk_group(group, dx, dy)
            if isinstance(item, (Rect, Polygon))
        ]
        holding = [f for f in frames if _inside(lb, f)]
        if holding:  # the label sits in a card: so does its icon
            card = max(holding, key=lambda f: f.w * f.h)
            assert _inside(box, card), f"{icon.ref}: icon leaves its card"


def _inside(inner: Box, outer: Box, tol: float = 0.5) -> bool:
    return (
        inner.x >= outer.x - tol
        and inner.y >= outer.y - tol
        and inner.x2 <= outer.x2 + tol
        and inner.y2 <= outer.y2 + tol
    )


def test_header_icon_geometry() -> None:
    """16 px, centred on the x-height, ``space.unit`` before the text, then on whole pixels."""
    theme = load_theme("paper")
    icon = registry.get_pack("geometric").icons["table"]
    scene = Scene(theme=theme, title="t")
    moved = scene.group(dx=0.3, dy=0.4)  # a node group placed at a fraction of a pixel
    shift = header_icon(moved, icon, 10.4, 30.0, theme)
    assert shift == ICON_SIZE + theme.space.unit == icon_room(icon, theme) == 20.0
    group = moved.children[0]
    assert isinstance(group, Group) and group.data == {"icon": "geometric:table"}
    assert group.color == theme.colors.ink
    port = group.children[0]
    assert isinstance(port, Viewport) and port.w == port.h == ICON_SIZE
    assert (port.x, port.y) == (10.4, 30.0 - X_MID - 8), "exact until the figure is placed"
    snap_icons(scene)
    assert (port.x + 0.3, port.y + 0.4) == (round(10.7), round(30.4 - X_MID - 8))
    assert header_icon(scene, None, 0, 0, theme) == 0.0 and icon_room(None, theme) == 0.0


def test_node_icon_needs_a_resolver() -> None:
    flow = synthetic()
    model = flow.model()
    node = model.node("county_shapes")
    assert node_icon(None, node, model.spec) is None
    found = node_icon(registry.icon_resolver(model, "math"), node, model.spec)
    assert found is not None and found.ref == "math:vector"


# ------------------------------------------------------------------ errors and user packs


def test_unknown_qualified_icon_raises_the_registry_error() -> None:
    flow = dt.Flow("Bad icon (synthetic)")
    flow.data("storms", dims=["storm"], icon="nopack:storm")
    with pytest.raises(IconError, match="unknown icon pack 'nopack'.*Packs: geometric, math, open"):
        flow.to_svg(None, "graph", icons="open")
    assert "data-icon" not in flow.to_svg(None, "graph"), "no pack, no lookup"


def test_missing_id_falls_back_or_shows_no_icon(tmp_path: Path) -> None:
    """A vocabulary id the pack lacks: the fallback pack, else no icon, a warning and the glyph."""
    flow = dt.Flow("Fallback (synthetic)")
    flow.data("grid", dims=["lat", "lon"], concept="raster")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        svg = flow.to_svg(None, "graph", icons=str(STORMS))
    assert 'data-icon="geometric:raster"' in svg, "storms falls back to geometric"

    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "storm.svg").write_bytes((STORMS / "storm.svg").read_bytes())
    manifest = {
        "format": 1,
        "id": "bare",
        "license": "Synthetic test data.",
        "fallback": None,
        "icons": {"storm": {"title": "storm"}},
    }
    (bare / "pack.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    with pytest.warns(IconWarning, match="node 'grid': icon 'raster' is not in pack 'bare'"):
        scene = flow.scene(layout="graph", icons=str(bare))
    assert not _icons_by_node(scene)
    assert any(_glyph_kind(i) == "tensor" for i, _, _ in scene.walk())


def test_storms_pack_loads_by_folder_and_draws_its_three_icons() -> None:
    flow = dt.Flow("Synthetic storm ensemble", subtitle="Synthetic.")
    track = flow.data("tracks", dims=["storm", "time"], icon="storms:track")
    flow.data("storms", dims=["storm"], icon="storms:storm", inputs=[track])
    flow.data("gauges", dims=["gauge", "time"], icon="storms:gauge")
    flow.data("grid", dims=["lat", "lon"], concept="raster")
    for layout in ("graph", "compute", "method-anatomy"):
        scene = _quiet_scene(flow, layout, icons=str(STORMS))
        refs = sorted(g.data["icon"] for v in _icons_by_node(scene).values() for g, _ in v)
        assert refs == ["geometric:raster", "storms:gauge", "storms:storm", "storms:track"]
        check_scene(scene)


@pytest.mark.parametrize("layout", ["graph", "compute", "lanes"])
def test_theme_that_prefers_a_pack_draws_icons(layout: str) -> None:
    flow = synthetic()
    svg = flow.to_svg(None, layout, theme="terminal-tui")
    assert 'data-icon="math:' in svg, "terminal-tui prefers the math pack"
    assert "data-icon" not in flow.to_svg(None, layout, theme="paper")


@pytest.mark.parametrize("layout", ["graph", "editorial", "compute", "method-anatomy"])
def test_example_figures_differ_by_pack(layout: str) -> None:
    flow = dt.load(example_spec("market_step"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        svgs = [to_svg(flow.scene(layout=layout, icons=pack)) for pack in PACKS]
    assert len(set(svgs)) == 3
    assert "data-icon" not in flow.to_svg(None, layout)
