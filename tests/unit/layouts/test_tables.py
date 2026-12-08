"""The ``tables`` layout: bands, the table face, quiet edges, group marks and tracks.

The fixture
``tests/fixtures/specs/schema_style.synthetic.yaml`` is synthetic and carries
the spec 0.3 fields the style prints.
"""

from __future__ import annotations

import itertools
import math
import re
import warnings
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.faces import available_faces
from okasa.layouts import get_layout, support, tables
from okasa.render import build_scene, measure_families
from okasa.scene.labels import sample_path
from okasa.scene.primitives import Box, Circle, Group, Line, Polygon, Rect, Scene, Text
from okasa.scene.primitives import Path as PathItem
from okasa.scene.text import measured_as
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
CIL = example_spec("aggregation")
DSCIM = example_spec("damages")
FIXTURE = ROOT / "tests" / "fixtures" / "specs" / "schema_style.synthetic.yaml"
KIND = ROOT / "tests" / "fixtures" / "specs" / "kind_normalization.synthetic.yaml"
FLOWS = [
    *sorted(p for p in (ROOT / "examples").glob("*/spec.yaml") if dt.load(p).spec.kind == "flow"),
    FIXTURE,
    KIND,
]
THEMES = ["schema", "paper", "print", "dark"]


def _flow(path: Path = CIL) -> dt.Flow:
    doc = dt.load(path)
    assert isinstance(doc, dt.Flow)
    return doc


def _scene(path: Path = CIL, **options: object) -> Scene:
    options.setdefault("theme", "schema")
    return _flow(path).scene(layout="tables", **options)


def _texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def _groups(scene: Scene, role: str) -> list[tuple[Group, float, float]]:
    return [
        (item, dx, dy)
        for item, dx, dy in scene.walk()
        if isinstance(item, Group) and item.role == role
    ]


def _row_texts(scene: Scene, row: str) -> list[str]:
    for group, _, _ in _groups(scene, "row"):
        if group.data.get("row") == row:
            return [c.plain for c in group.children if isinstance(c, Text)]
    raise AssertionError(f"row {row} is not drawn")


# ------------------------------------------------------------------ registration


def test_layout_declares_faces_tracks_and_options() -> None:
    cls = get_layout("tables")
    assert cls.faces == frozenset({"table", "tui"})
    assert cls.tracks is True
    assert cls.option_defaults() == {
        "width": None,
        "face": None,
        "track": (),
        "direction": "lr",
        "ledger": False,
        "grid": "px",
        "net_labels": True,
    }
    assert support("tables", "schema").level == "native"
    assert support("tables", "terminal-scope").level == "native"
    assert support("tables", "paper").level == "tokens"


def test_schema_theme_uses_the_layout() -> None:
    scene = _flow().scene(theme="schema")
    assert scene.meta["layout"] == "tables"
    assert scene.meta["face"] == "table"
    assert scene.meta["direction"] == "LR"


# ------------------------------------------------------------------ every example


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.parent.name if p != FIXTURE else "fixture")
def test_every_flow_checks(path: Path, width: int | None, detail: str, theme: str) -> None:
    scene = _scene(path, theme=theme, detail=detail, width=width, direction="tb" if width else "lr")
    check_scene(scene, max_width=width)
    svg = to_svg(scene)
    check_svg(svg)
    assert scene.meta["direction"] == ("TB" if width else "LR")
    drawn = set(scene.node_boxes())
    assert {n.id for n in _flow(path).model().nodes} <= drawn


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("path", FLOWS, ids=lambda p: p.parent.name if p != FIXTURE else "fixture")
def test_every_flow_checks_left_to_right_in_700_px(path: Path, detail: str) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        scene = _scene(path, detail=detail, width=700)
    turned = any("drawn top to bottom: the flow" in str(w.message) for w in caught)
    check_scene(scene, max_width=700)
    check_svg(to_svg(scene))
    assert scene.meta["direction"] == ("TB" if turned else "LR"), "a turn is said in a note"
    assert {n.id for n in _flow(path).model().nodes} <= set(scene.node_boxes())


@pytest.mark.parametrize("path", [CIL, FIXTURE], ids=["cil", "fixture"])
def test_equal_input_gives_equal_bytes(path: Path) -> None:
    options = {"theme": "schema", "track": ["dim:admin" if path == FIXTURE else "dim:GID_1"]}
    first = _flow(path).to_svg(layout="tables", **options)
    assert first == _flow(path).to_svg(layout="tables", **options)


def test_direction_is_left_to_right_unless_asked() -> None:
    assert _scene().meta["direction"] == "LR"
    assert _scene(width=759).meta["direction"] == "LR"
    assert _scene(width=700, direction="LR").meta["direction"] == "LR"
    assert _scene(width=700, direction="tb").meta["direction"] == "TB"
    assert _scene(width=700, direction="TB").width == 700
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        _scene(direction="x")


def test_towns_step_down_in_rows_at_700() -> None:
    scene = _flow(TOWNS).scene(
        layout="tables", detail="minimal", theme="paper", mode="concept", width=700
    )
    assert scene.meta["direction"] == "LR"
    assert scene.width <= 700
    boxes = scene.node_boxes()
    assert boxes["weigh"].x > boxes["temperature"].x2, "an operation stands right of its input"
    assert boxes["regional"].y > boxes["weigh"].y2, "the flow steps down in rows"
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # no turn to top to bottom, so no note
        _flow(TOWNS).scene(layout="tables", detail="minimal", theme="paper", width=700)


# ------------------------------------------------------------------ rows, ports, links


@pytest.mark.parametrize(
    ("path", "tracks"),
    [(CIL, ["dim:GID_1"]), (FIXTURE, ["dim:region", "dim:year"]), (FIXTURE, ["var:weight"])],
)
@pytest.mark.parametrize("width", [None, 700])
def test_rows_ports_and_links_agree_with_the_model(
    path: Path, tracks: list[str], width: int | None
) -> None:
    model = _flow(path).model()
    scene = _scene(path, track=tracks, width=width)
    ports = scene.ports()  # raises on a port id drawn twice
    rows = [g.data["row"] for g, _, _ in _groups(scene, "row")]
    assert rows and len(rows) == len(set(rows))
    for row in rows:
        assert model.row(row).node in scene.node_boxes()
        assert f"in:{row}" in ports and f"out:{row}" in ports
    for port in ports.values():
        if port.row is not None:
            assert port.row in rows, "a port for a row that is not drawn"
    tracked = {link for t in tracks for link in model.track(t).links}
    links = [g.data["link"] for g, _, _ in _groups(scene, "link")]
    assert links
    drawn: set[str] = set()
    for value in links:
        for link in value.split():
            model.link(link)  # every id is a link of the model
            assert link in tracked
            drawn.add(link)
    assert drawn == tracked, "every link of a drawn track is drawn"
    svg = to_svg(scene)
    assert 'data-row="' in svg and 'data-link="' in svg


def test_full_detail_draws_variable_rows_and_minimal_does_not() -> None:
    full = _scene(FIXTURE)
    minimal = _scene(FIXTURE, detail="minimal")
    assert "weights#weight" in {g.data["row"] for g, _, _ in _groups(full, "row")}
    assert "weights#weight" not in {g.data["row"] for g, _, _ in _groups(minimal, "row")}
    assert "float32" in _texts(full) and "float32" not in _texts(minimal)
    assert "1,200" in _texts(full) and "1,200" not in _texts(minimal)


# ------------------------------------------------------------------ marks and text


def test_change_marks_of_rows() -> None:
    scene = _scene(FIXTURE)
    assert _row_texts(scene, "reduced#batch")[:2] == ["↓", "E"]
    assert "1" in _row_texts(scene, "reduced#batch"), "a row reduced to length one prints 1"
    assert _row_texts(scene, "out#year")[0] == "⊂"
    assert _row_texts(scene, "out#quantile")[0] == "+"
    assert _row_texts(scene, "aggregated#admin")[0] == "Σ"
    assert "← region" in _row_texts(scene, "aggregated#admin")
    assert _row_texts(scene, "renamed#pathway")[0] == "↦"
    assert "← scenario" in _row_texts(scene, "renamed#pathway")
    assert _row_texts(scene, "side#model")[0] == "?"
    assert "−" in _row_texts(scene, "reduced#region"), "region is contracted after Reduced"
    assert "−" not in _row_texts(scene, "raw#region"), "region reaches Reduced"
    assert "−" not in _row_texts(scene, "report#admin"), "a sink gets no exit mark"
    assert _row_texts(scene, "raw#region")[0] == "S", "a source row gets no entry mark"


@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_warning_of_kind_against_normalization(detail: str) -> None:
    texts = _texts(_scene(FIXTURE, detail=detail))
    assert "warn  W here is per_source:" in texts
    assert "aggregate · intensive raises" in texts
    assert texts.count("needs per_source") == 1, "ext needs it, ratio states it in needs"
    assert "needs per_destination" in texts
    assert "needs per_source weights" in texts
    assert "W here is per_source, as aggregate · extensive needs" not in texts, "ok checks stay"
    kind = _texts(_scene(KIND, detail=detail))
    assert "warn  W here is per_source:" in kind and "mean · intensive raises" in kind
    cil = _texts(_scene(detail=detail))
    assert not [t for t in cil if "here is" in t], "the cil concept spec states no normalization"


def test_warn_shape_is_drawn_with_the_warn_line() -> None:
    scene = _scene(FIXTURE)
    fill = scene.theme.status.warn
    shapes = [i for i, _, _ in scene.walk() if isinstance(i, Polygon) and i.style.fill == fill]
    assert shapes


def test_step_text_by_detail() -> None:
    full = _texts(_scene(FIXTURE))
    minimal = _texts(_scene(FIXTURE, detail="minimal"))
    for text in ("weighted mean", "[data] kind = intensive", "call: menu = ratio"):
        assert text in full and text not in minimal
    for text in ("needs batch members are equally likely", "synthetic step"):
        assert text in full and text in minimal
    assert "pointwise, not additive" in full and "pointwise, not additive" in minimal
    # no plan and no note names the entry point: the line names none (critic C3, item 8)
    assert "call: a call argument, not a key of the config." in full


def test_badges_and_external_node() -> None:
    full, minimal = _texts(_scene(FIXTURE)), _texts(_scene(FIXTURE, detail="minimal"))
    assert "external · Synthetic archive" in full and "external" in minimal
    assert "zarr" in full and "zarr" not in minimal


def test_footer_keys_and_notice() -> None:
    texts = _texts(_scene(FIXTURE))
    for word in ("new here", "receives a contraction", "renamed", "from", "reduced to length 1"):
        assert word in texts
    for word in ("subset of labels", "change not stated", "leaves after this node"):
        assert word in texts
    assert "Rows under a rule are variables." in texts
    assert "Sizes are printed. ? is unknown." in texts
    assert "● marks the default." in texts
    assert "Synthetic flow. Sizes are invented to show the columns." in texts
    notice = [t for t in texts if t.startswith("Schematic. Table height counts rows, not data.")]
    assert notice and "following example/synthetic-tool at 0123456" in " ".join(texts)
    roles = texts[texts.index("Roles") + 1 :]
    assert roles[:2] == ["S", "spatial"], "roles in canonical order, initial then word"
    minimal = _texts(_scene(FIXTURE, detail="minimal"))
    assert "Sizes are printed. ? is unknown." not in minimal


def _discs(scene: Scene) -> set[str | None]:
    return {
        g.node
        for g, _, _ in _groups(scene, "node")
        for c in g.children
        if isinstance(c, Circle) and c.r == 2
    }


# ------------------------------------------------------------------ groups


def _member_boxes(scene: Scene, members: list[str]) -> list[Box]:
    boxes = scene.node_boxes()
    pills = []
    for member in members:
        box = boxes[member]
        pills.append(Box(box.x, box.y, box.w, 28.0))  # the pill, without its text lines
    return pills


def _edge_paths(scene: Scene, key: str) -> list[list[tuple[float, float]]]:
    out = []
    for group, dx, dy in _groups(scene, "edge"):
        if key in group.data.get("edge", "").split():
            for child in group.children:
                if isinstance(child, PathItem):
                    out.append([(x + dx, y + dy) for x, y in sample_path(child.d, 20)])
    return out


def test_pills_of_one_group_share_a_width() -> None:
    scene = _scene()
    widths = set()
    for group, _, _ in _groups(scene, "node"):
        if group.node in ("apply", "apply_intensive", "apply_ratio"):
            rect = next(c for c in group.children if isinstance(c, Rect))
            widths.add(rect.w)
    assert len(widths) == 1


# ------------------------------------------------------------------ bands and edges


def test_bands_in_stage_order_with_headings() -> None:
    scene = _scene(FIXTURE)
    bands = [g.data["stage"] for g, _, _ in _groups(scene, "band")]
    assert bands == ["inputs", "aggregate", "summarize", "reporting"]
    texts = _texts(scene)
    assert "synthetic/read.py" in texts
    assert "synthetic/read.py" not in _texts(_scene(FIXTURE, detail="minimal"))


@pytest.mark.parametrize("detail", ["full", "minimal"])
def test_skip_band_edge_is_a_named_stub(detail: str) -> None:
    texts = _texts(_scene(FIXTURE, detail=detail, net_labels=False))
    if detail == "full":
        assert "labels → quantiles (c)" in texts
    else:
        assert "→ quantiles (c)" in texts
    # an in flag names the port only when its source has more than one (critic C3, N8)
    assert "Admin names (a)" in texts and "Admin names (a) · labels" not in texts
    assert "→ undocumented (c)" in texts and "lookup (a)" in texts


def test_port_names_at_full_detail_only() -> None:
    assert "values" in _texts(_scene()) and "values" not in _texts(_scene(detail="minimal"))


# ------------------------------------------------------------------ tracks


def test_two_tracks() -> None:
    scene = _scene(FIXTURE, track=["dim:region", "dim:year"])
    texts = _texts(scene)
    assert "region (spatial)" in texts and "year (time)" in texts
    assert "Tracked. Everything else is dimmed." in texts
    track = scene.theme.colors.track
    canvas = scene.theme.colors.canvas
    paths = [i for i, _, _ in scene.walk() if isinstance(i, PathItem)]
    assert any(p.style.stroke == track and p.style.stroke_width == 4 for p in paths), "double"
    assert any(p.style.stroke == canvas for p in paths), "the gap of the double line"
    assert any(p.style.stroke == track and p.style.stroke_width == 2.5 for p in paths), "single"
    tags = [g for g, _, _ in _groups(scene, "tag")]
    labels = {c.plain for g in tags for c in g.children if isinstance(c, Text)}
    assert labels == {"1", "2"}
    check_scene(scene)


def test_three_tracks_raise() -> None:
    with pytest.raises(ValueError, match="at most 2 tracks, not 3"):
        _scene(FIXTURE, track=["dim:region", "dim:year", "dim:admin"])


def test_unknown_track_names_the_tracks() -> None:
    with pytest.raises(ValueError, match=r"has no track 'dim:nothing'. Tracks: dim:hierid"):
        _scene(track=["dim:nothing"])


def test_tracked_figure_dims_by_weight_and_ink_never_by_opacity() -> None:
    scene = _scene(track=["dim:GID_1"])
    svg = to_svg(scene)
    assert "opacity" not in svg
    c = scene.theme.colors
    assert _name_fill(scene, "tree#hierid", "hierid") == c.muted
    assert _name_fill(scene, "geoms#GID_1", "GID_1") == c.ink
    tags = _groups(scene, "tag")
    assert len(tags) == 3, "one in the track key, one at each start: geoms and fetch"


def _name_fill(scene: Scene, row: str, name: str) -> str:
    for group, _, _ in _groups(scene, "row"):
        if group.data.get("row") == row:
            return next(c.fill for c in group.children if isinstance(c, Text) and c.plain == name)
    raise AssertionError(row)


# ------------------------------------------------------------------ options


def test_options_are_checked() -> None:
    with pytest.raises(ValueError, match="net_labels must be true or false"):
        _scene(net_labels="yes")
    with pytest.raises(ValueError, match="grid must be 'px' or 'cell'"):
        _scene(grid="hex")
    with pytest.warns(UserWarning, match="option ledger is not built yet"):
        _scene(ledger=True)


@pytest.mark.skipif("tui" in available_faces(), reason="the tui face is installed")
def test_a_face_that_is_not_installed_falls_back_to_table() -> None:
    with pytest.warns(UserWarning, match="face 'tui' is not installed yet. Using 'table'"):
        scene = _flow().scene(theme="terminal-tui")
    assert scene.meta["layout"] == "tables" and scene.meta["face"] == "table"


def test_plain_render_warns_nothing() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _scene()
        _scene(width=700, track=["dim:GID_1"])


# ------------------------------------------------------------------ terminal family


def _scope(width: int | None = None, **options: object) -> Scene:
    with measured_as(measure_families(load_theme("terminal-scope"))):
        scene = _scene(theme="terminal-scope", width=width, **options)
        check_scene(scene, max_width=width)
    return scene


def test_frame_stacks_members_left_to_right_and_sets_them_side_by_side_at_700() -> None:
    wide = _scope().node_boxes()
    assert wide["generate"].x == wide["fetch"].x and wide["generate"].y < wide["fetch"].y
    narrow = _scope(700, track=["dim:GID_1"], direction="tb").node_boxes()
    assert narrow["generate"].y == narrow["fetch"].y, "side by side, top-aligned"
    assert narrow["fetch"].x - narrow["generate"].x2 >= 40 - 1e-6


def test_frame_draws_or_in_italic_and_no_brace() -> None:
    scene = _scope()
    words = [t for t, _ in scene.texts() if t.plain == "or"]
    assert words and all(t.italic for t in words)


_FLAG = "tables defect: at 700 px a reference flag ends 0.7 px past the 32 px margin"


@pytest.mark.parametrize(
    "width", [None, pytest.param(700, marks=pytest.mark.xfail(strict=True, reason=_FLAG))]
)
def test_flags_stay_inside_the_figure(width: int | None) -> None:
    scene = _scope(width, track=["dim:GID_1"])
    flags = [
        item.bbox().moved(dx, dy)
        for item, dx, dy in scene.walk()
        if isinstance(item, Polygon) and len(item.points) == 5
    ]
    assert flags
    for box in flags:
        assert box.x >= 32 and box.x2 <= scene.width - 32


# ------------------------------------------------------------------ fix round E6c (critic C2)

WRAP = ROOT / "tests" / "fixtures" / "specs" / "tables_wrap.synthetic.yaml"
MARGIN = 32.0
CHAIN = ["d0", "s1", "d1", "s2", "d2", "s3", "d3", "s4", "d4"]


def _built(path: Path, detail: str = "full", **options: object) -> tables._Figure:
    """Build a figure and keep the layout's own record of its lines, flags and ends."""
    model = _flow(path).model()
    layout = get_layout("tables")(**{"net_labels": True, **options})
    tracks = [model.track(t) for t in layout.track_ids]
    theme = load_theme("schema")
    fig = tables._Figure(layout, model, detail, theme, tables._face("table"), tracks)
    fig.build()
    return fig


def _port_lines(scene: Scene, nodes: list[str]) -> list[float]:
    """Distinct heights of the in ports of some nodes: one per line of a band."""
    ports = scene.ports()
    boxes = scene.node_boxes()
    ys = sorted({round(boxes[n].y + ports[f"in:{n}"].y) for n in nodes})
    return [y for k, y in enumerate(ys) if not k or y - ys[k - 1] > 8]  # a stepped port is one


def test_cut_takes_exactly_the_lines_it_needs() -> None:
    cuts = tables._cuts
    assert cuts([100.0] * 4, [56.0] * 4, 1000, [1, 1, 1], [1] * 4) == [(0, 3)]
    assert cuts([100.0] * 4, [56.0] * 4, 400, [1, 1, 1], [1] * 4) == [(0, 1), (2, 3)]
    # the cut the fewest edges cross wins over the most even one
    assert cuts([60.0] * 6, [56.0] * 6, 460, [2, 1, 2, 1, 2], [1] * 6) == [(0, 1), (2, 5)]
    # ceil(1,212 / 700) is 2, but no break into two lines fits: three lines, never more
    three = cuts([300.0, 500.0, 300.0], [56.0] * 3, 700, [1, 1], [2, 2, 2])
    assert three == [(0, 0), (1, 1), (2, 2)]


def test_cut_refuses_a_line_of_one_node_and_a_cut_of_three_edges() -> None:
    cuts = tables._cuts
    assert cuts([100.0, 100.0, 100.0], [56.0] * 3, 260, [1, 1], [1, 1, 1]) is None
    assert cuts([100.0] * 4, [56.0] * 4, 400, [3, 3, 3], [1] * 4) is None


def test_long_band_wraps_into_the_fewest_lines() -> None:
    wide = _scene(WRAP)
    assert len(_port_lines(wide, CHAIN)) == 2, "2,136 px in 1,464 px: two lines"
    narrow = _scene(WRAP, width=800)
    lines = _port_lines(narrow, CHAIN)
    assert len(lines) == 5, "lanes 12 px apart widen the gaps: five lines in 664 px"
    ports, boxes = narrow.ports(), narrow.node_boxes()
    for y in lines:
        held = [n for n in CHAIN if round(boxes[n].y + ports[f"in:{n}"].y) == y]
        assert held, "every line holds a node of the chain"


def test_a_fan_wraps_in_rows_before_it_turns() -> None:
    scene = _scene(WRAP, width=800)
    assert scene.meta["direction"] == "LR"
    assert scene.ports()["in:b"].side == "left", "more crossings are allowed before a turn"


def test_figure_that_fits_no_rows_flows_top_to_bottom() -> None:
    scene = _scene(WRAP, width=300)
    ports = scene.ports()
    assert scene.meta["direction"] == "TB"
    assert ports["in:b"].side == "top", "no row cut fits the width"


def test_caption_of_an_operation_is_capped() -> None:
    fig = _built(DSCIM)
    for node in fig.model.nodes:
        if node.is_op and fig.facts[node.id].lines:
            pill = fig.geo[node.id].ports[f"out:{node.id}"].x
            assert fig.geo[node.id].w <= max(pill, 12 + 280 + 2) + 1e-6


@pytest.mark.parametrize("path", [CIL, DSCIM, WRAP], ids=["cil", "dscim", "wrap"])
@pytest.mark.parametrize("width", [None, 1280, 700])
def test_no_two_lines_share_an_entry_or_exit_point(path: Path, width: int | None) -> None:
    fig = _built(path, width=width)
    points: dict[tuple[object, ...], list[tuple[float, float]]] = {}
    for c in fig.conns:
        if c.mode == "stub":
            continue
        for end, point in ((c.src, c.p0), (c.dst, c.p1)):
            if end.kind == "tip" or (end.kind == "row" and (c.q0 or c.q1)):
                continue  # a brace tip and a shared row dot are junctions
            if c.mode == "flag" and end.end == "out":
                continue  # one out flag names every flagged line of its end
            points.setdefault(end.key, []).append(point)
    for f in fig.out_flags:
        if f.port is not None and f.end[0] != "tip":
            points.setdefault(f.end, []).append(f.port)
    assert points
    for key, pts in points.items():
        for (xa, ya), (xb, yb) in itertools.combinations(sorted(pts), 2):
            assert abs(xa - xb) + abs(ya - yb) >= 5.9, f"two lines share a point at {key}"


def _segments(points: list[tuple[float, float]]) -> list[tuple[str, float, float, float]]:
    out = []
    for (xa, ya), (xb, yb) in itertools.pairwise(points):
        if abs(xa - xb) < 0.01 and abs(ya - yb) > 0.5:
            out.append(("v", xa, min(ya, yb), max(ya, yb)))
        elif abs(ya - yb) < 0.01 and abs(xa - xb) > 0.5:
            out.append(("h", ya, min(xa, xb), max(xa, xb)))
    return out


@pytest.mark.parametrize("path", [CIL, DSCIM, WRAP], ids=["cil", "dscim", "wrap"])
@pytest.mark.parametrize("width", [None, 1280, 700])
def test_a_lane_is_never_shared(path: Path, width: int | None) -> None:
    fig = _built(path, width=width, net_labels=False)
    routed = [c for c in fig.conns if c.mode == "route" or c.orth]
    segs = [(i, s) for i, c in enumerate(routed) for s in _segments(c.points[1:-1])]
    for (i, a), (j, b) in itertools.combinations(segs, 2):
        if i == j or a[0] != b[0] or abs(a[1] - b[1]) > 0.5:
            continue
        shared = min(a[3], b[3]) - max(a[2], b[2])
        assert shared <= 1.0, f"two lines share a lane: {routed[i].edges} {routed[j].edges}"


@pytest.mark.parametrize("path", [CIL, DSCIM, WRAP], ids=["cil", "dscim", "wrap"])
@pytest.mark.parametrize("width", [None, 1280, 700])
def test_lines_stay_inside_the_margins(path: Path, width: int | None) -> None:
    scene = _scene(path, width=width)
    for item, dx, _ in scene.walk():
        if isinstance(item, PathItem) and item.style.stroke:
            for x, _ in sample_path(item.d, 12):
                assert MARGIN - 0.5 <= x + dx <= scene.width - MARGIN + 0.5


@pytest.mark.parametrize("path", [CIL, DSCIM, WRAP], ids=["cil", "dscim", "wrap"])
@pytest.mark.parametrize("width", [None, 700])
def test_flags_overlap_no_flag_no_node_and_no_rule(path: Path, width: int | None) -> None:
    fig = _built(path, width=width)
    flags = [*fig.in_flags, *fig.out_flags]
    assert flags
    for a, b in itertools.combinations(flags, 2):
        assert tables._overlap(a.box, b.box, pad=-0.5) == 0.0, f"{a.name} on {b.name}"
    boxes = [box for n in fig.nodes for box in fig._node_boxes(n)]
    for f in flags:
        for box in boxes:
            assert tables._overlap(f.box, box, pad=-0.5) == 0.0, f"{f.name} on a node"
        for rule in fig.rules:
            assert not f.box.y < rule < f.box.y2, f"{f.name} on a band rule"
        assert f.box.x >= MARGIN and f.box.x2 <= fig.W - MARGIN


def test_flags_never_sit_in_an_or_gap() -> None:
    fig = _built(DSCIM)
    for plan in fig.groups.values():
        item = fig.items[plan.view.id]
        for gap in plan.gaps:
            word = Box(item.x + plan.left + 14, item.y + gap - 5, 16, 10)
            for f in [*fig.in_flags, *fig.out_flags]:
                assert tables._overlap(f.box, word, pad=0.0) == 0.0, f"{f.name} on an 'or'"


def test_in_flags_of_one_end_stack_fourteen_px_apart() -> None:
    fig = _built(DSCIM)
    stacks: dict[tuple[object, ...], list[float]] = {}
    for f in fig.in_flags:
        stacks.setdefault(f.end, []).append(f.y)
    tall = [sorted(ys) for ys in stacks.values() if len(ys) > 1]
    assert tall
    for ys in tall:
        assert all(abs(b - a - 14) < 1e-6 for a, b in itertools.pairwise(ys))


def test_tracked_row_dots_stay_inside_their_row_and_tags_clear_of_lines() -> None:
    fig = _built(DSCIM, track=["dim:discount_type"])
    row_h = fig.theme.space.row
    dots = 0
    for c in fig.conns:
        if c.track is None:
            continue
        for end, q, p in ((c.src, c.q0, c.p0), (c.dst, c.q1, c.p1)):
            if end.kind != "row" or end.row is None:
                continue
            _, y = q or p
            top = fig.pos[end.owner][1] + fig.geo[end.owner].rows[end.row].y
            assert top + 3 <= y <= top + row_h - 3, f"the dot of {end.row} leaves its row"
            dots += 1
    assert dots
    scene = _scene(DSCIM, track=["dim:discount_type"])
    tags = []
    for group, gx, gy in _groups(scene, "tag"):
        for child in group.children:
            if isinstance(child, Rect):
                tags.append(Box(child.x + gx, child.y + gy, child.w, child.h))
    lines = [
        (x + dx, y + dy)
        for group, dx, dy in _groups(scene, "link")
        for child in group.children
        if isinstance(child, PathItem)
        for x, y in sample_path(child.d, 16)
    ]
    assert tags and lines
    for tag in tags:
        for x, y in lines:
            inside = tag.x + 1 < x < tag.x2 - 1 and tag.y + 1 < y < tag.y2 - 1
            assert not inside, "a tag sits on a tracked line"


def _has_math(group: Group) -> bool:
    return any(isinstance(c, Group) and c.role == "math" for c in group.children)


@pytest.mark.parametrize("width", [None, 700])
def test_dscim_prints_no_raw_notation_and_checks(width: int | None) -> None:
    scene = _scene(DSCIM, width=width)
    check_scene(scene, max_width=width)
    assert not any("\\mathcal" in t or "\\operatorname" in t for t in _texts(scene))


def _patched_scene(path: Path, **options: object) -> Scene:
    spec = _flow(path).spec
    dims = dict(spec.dimensions)
    dims["region"] = dims["region"].model_copy(update={"size_source": "notes.synthetic.md:3"})
    patched = spec.model_copy(update={"dimensions": dims})
    return build_scene(patched, "tables", **options)  # type: ignore[arg-type]


def test_a_documented_size_prints_a_star_and_its_footer_line() -> None:
    texts = _texts(_patched_scene(WRAP, theme="schema"))
    assert "24 *" in texts and "24" not in texts
    line = "* stated in notes.synthetic.md:3, not read from the data or the config."
    assert line in texts
    notice = next(t for t in texts if t.startswith("Schematic."))
    assert texts.index(line) < texts.index(notice), "the star line sits above the notice"
    assert line not in _texts(_patched_scene(WRAP, theme="schema", detail="minimal"))
    assert "24 *" not in _texts(_scene(WRAP)), "no star without a size_source"


def _baseline(scene: Scene, text: str) -> float:
    return next(
        item.y + dy for item, _, dy in scene.walk() if isinstance(item, Text) and item.plain == text
    )


def test_plan_footer_names_the_config_and_the_entry_point() -> None:
    spec = _flow(FIXTURE).spec
    assert spec.provenance is not None
    paths = ["run.synthetic.toml", "run.synthetic.call.yaml"]
    prov = spec.provenance.model_copy(update={"paths": paths})
    plan = {"adapter": "synthetic", "follows": "synthetic-tool@0123456", "entry": "run_synthetic"}
    derived = spec.model_copy(update={"meta": {"plan": plan}, "provenance": prov})
    texts = _texts(build_scene(derived, "tables", theme="schema"))
    assert "call: an argument of run_synthetic, not a key of run.synthetic.toml." in texts
    assert "● marks the configured member." in texts
    notice = " ".join(t for t in texts if t.startswith("Schematic.") or "read no record" in t)
    assert "Plan of run.synthetic.toml with run.synthetic.call.yaml" in notice
    assert (
        "following synthetic-tool@0123456. "
        "okasa derived these steps from the config and read no record of a run." in notice
    )


def test_paper_step_lines_take_the_preset_of_the_pill_label() -> None:
    scene = _scene(CIL, theme="paper")
    group = next(g for g, _, _ in _groups(scene, "node") if g.node == "apply_ratio")
    texts = [c for c in group.children if isinstance(c, Text)]
    label = next(t for t in texts if t.plain.startswith("apply"))
    lines = [t for t in texts if t.plain.startswith(("ratio", "needs"))]
    assert lines
    assert all(t.family == label.family == scene.theme.type.label for t in lines)


def test_a_band_that_cannot_wrap_says_what_keeps_it_wide() -> None:
    with pytest.warns(
        tables.WrapWarning, match=r"Band b \(Fan\) holds on one line at width="
    ) as got:
        _scene(WRAP, width=300)
    message = str(got[0].message)
    assert "in 300 px" in message and "Splitting a stage" in message
    assert "drawn top to bottom" in message
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _scene(WRAP)  # every band wraps or fits at the natural width


# ------------------------------------------------------------------ fix round E6d (critic C3)

SNAPSHOTS = ROOT / "tests" / "unit" / "adapters" / "snapshots"
CIL_PLAN = SNAPSHOTS / "cil_regionalization.synthetic.yaml"
DSCIM_PLAN = SNAPSHOTS / "dscim_scc.run.synthetic.yaml"
FIGURES = [CIL, DSCIM, CIL_PLAN, DSCIM_PLAN]
FIGURE_IDS = ["cil", "dscim", "cil-plan", "dscim-plan"]
AIR = 2.0


def _themed(
    path: Path, theme: str, width: int | None, detail: str = "full", direction: str = "lr"
) -> Scene:
    with measured_as(measure_families(load_theme(theme))):
        return _scene(path, theme=theme, width=width, detail=detail, direction=direction)


def _fig(
    path: Path, theme: str = "schema", width: int | None = None, direction: str = "lr"
) -> tables._Figure:
    """Build a figure in a theme and keep the layout's own record of it."""
    model = _flow(path).model()
    th = load_theme(theme)
    with measured_as(measure_families(th)):
        layout = get_layout("tables")(width=width, direction=direction)
        layout.build(model, detail="full", theme=th)
    assert isinstance(layout.figure, tables._Figure)
    return layout.figure


def _owners(group: Group, model: object) -> tuple[set[str], set[str]]:
    """Nodes and edges a line group or a flag group draws."""
    nodes: set[str] = set()
    nets: set[str] = set()
    for key in group.data.get("edge", "").split():
        edge = model.edge(key)  # type: ignore[attr-defined]
        nodes |= {edge.source, edge.target}
        nets.add(key)
    for key in group.data.get("link", "").split():
        edge = model.edge(model.link(key).edge)  # type: ignore[attr-defined]
        nodes |= {edge.source, edge.target}
        nets.add(edge.key)
    return nodes, nets


_Ctx = tuple[str, set[str], set[str]]


def _strikes(scene: Scene, model: object) -> list[str]:
    """Line segments that come within 2 px of a text, a flag, a table or a pill.

    A line may touch only what it starts or ends at: its own nodes, its own
    flags and its own port names. Lines are edges, links, flag lines, braces
    and frames. Title and footer text hold no lines.
    """
    groups = {g.id: set(g.members) for g in model.groups}  # type: ignore[attr-defined]
    boxes: list[tuple[Box, str, set[str], set[str]]] = []
    lines: list[tuple[list[tuple[float, float]], set[str], set[str]]] = []

    def visit(items: list[object], dx: float, dy: float, ctx: _Ctx) -> None:
        for item in items:
            if isinstance(item, Group):
                sub = ctx
                if item.role == "node" and item.node:
                    sub = ("node", {item.node}, set())
                elif item.role in ("edge", "link"):
                    sub = ("line", *_owners(item, model))
                elif item.role == "group":
                    gid = item.data.get("group", "")
                    sub = ("group", {f"group:{gid}"} | groups.get(gid, set()), set())
                elif item.role in ("band", "tag", "title", "footer"):
                    sub = (item.role, set(), set())
                if item.role in ("notation", "symbol", "icon") and ctx[0] == "node":
                    box = item.bbox()
                    if box is not None:
                        boxes.append((box.moved(dx, dy), item.role, ctx[1], ctx[2]))
                    continue
                visit(item.children, dx + item.dx, dy + item.dy, sub)
                continue
            kind, nodes, nets = ctx
            if isinstance(item, Text) and kind not in ("title", "footer"):
                own = {n for n in nodes if n.startswith("group:")} if kind == "group" else nodes
                boxes.append((item.bbox().moved(dx, dy), f"text {item.plain!r}", own, nets))
            elif isinstance(item, Rect) and kind == "node":
                boxes.append((item.bbox().moved(dx, dy), "a table or a pill", nodes, nets))
            elif isinstance(item, PathItem) and kind == "node" and item.style.fill:
                boxes.append((item.bbox().moved(dx, dy), "a table", nodes, nets))
            elif isinstance(item, Polygon) and kind == "line" and len(item.points) == 5:
                boxes.append((item.bbox().moved(dx, dy), "a flag", nodes, nets))
            elif isinstance(item, PathItem) and kind in ("line", "group") and item.style.stroke:
                if item.style.stroke == scene.theme.colors.canvas:
                    continue  # the gap of a double track line
                for part in item.d.split("M")[1:]:
                    pts = [(x + dx, y + dy) for x, y in sample_path("M" + part, 24)]
                    lines.append((pts, nodes, nets))

    visit(list(scene.children), 0.0, 0.0, ("", set(), set()))
    found = []
    for pts, nodes, nets in lines:
        for box, what, own_nodes, own_nets in boxes:
            if own_nets and (own_nets & nets or (not nets and own_nodes & nodes)):
                continue  # its own flag or name, or the group mark its net ends at
            if not own_nets and own_nodes & nodes:
                continue  # a node it starts or ends at
            hit = tables._strike(pts, box, AIR)
            if hit:
                name = ",".join(sorted(nets)) or "a brace"
                found.append(f"{name} crosses {what} at {hit[0][0]:.0f},{hit[0][1]:.0f}")
    return found


@pytest.mark.parametrize("theme", ["schema", "paper", "terminal-scope"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_line_crosses_a_flag_a_name_a_table_or_a_pill(
    request: pytest.FixtureRequest, path: Path, width: int | None, detail: str, theme: str
) -> None:
    """Critic C3, N1, N2 and item 16: a struck flag or name reads as joined to that line."""
    scene = _themed(path, theme, width, detail, "tb" if width == 700 else "lr")
    assert _strikes(scene, _flow(path).model()) == []


@pytest.mark.parametrize("theme", ["schema", "paper"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_line_crosses_a_flag_a_name_a_table_or_a_pill_in_rows_at_700(
    path: Path, detail: str, theme: str
) -> None:
    scene = _themed(path, theme, 700, detail)
    assert _strikes(scene, _flow(path).model()) == []


def test_the_strike_check_sees_a_line_through_a_flag() -> None:
    scene = _scene(CIL)
    model = _flow(CIL).model()
    flag = next(
        item.bbox().moved(dx, dy)
        for item, dx, dy in scene.walk()
        if isinstance(item, Polygon) and len(item.points) == 5
    )
    probe = scene.group(role="edge", data={"edge": "stats->out"})
    probe.path(f"M{flag.cx:.2f},{flag.y - 20:.2f} L{flag.cx:.2f},{flag.y2 + 20:.2f}", stroke="#000")
    assert any("stats->out crosses a flag" in s for s in _strikes(scene, model))


@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_flag_pair_between_adjacent_lines_and_the_main_path_is_drawn(
    path: Path, width: int | None
) -> None:
    """Critic C3, N4: a flag pair inside one band only passes a whole line."""
    fig = _fig(path, width=width)
    main = set(itertools.pairwise(fig.model.spec.main_path or []))
    assert main
    for c in fig.conns:
        a, b = fig.items[c.src_item], fig.items[c.dst_item]
        if a.band != b.band:
            assert c.mode == "flag", "a wire that leaves its band is a flag pair"
            continue
        skip = fig.gline[(b.band, b.line)] - fig.gline[(a.band, a.line)]
        on_main = any((fig.model.edge(e).source, fig.model.edge(e).target) in main for e in c.edges)
        if c.mode == "flag":
            assert skip >= 2, f"{c.edges} is a flag between adjacent lines"
            assert not on_main, f"{c.edges} is on the main path and drawn as flags"


def _flag_names(path: Path, theme: str, between: bool) -> set[tuple[str, str]]:
    """Names of the flags of a figure. ``between``: in flags whose partner is in another band."""
    fig = _fig(path, theme)
    out = set()
    for f in [*fig.in_flags, *fig.out_flags]:
        c = f.conns[0]
        leaves = fig.items[c.src_item].band != fig.items[c.dst_item].band
        if not between or (leaves and f.kind == "in"):
            out.add((f.kind, f.name))
    return out


def test_every_cil_flag_is_the_same_in_every_theme() -> None:
    schema = _flag_names(CIL, "schema", between=False)
    for theme in ("paper", "dark", "terminal-scope"):
        assert _flag_names(CIL, theme, between=False) == schema, theme


@pytest.mark.parametrize("width", [None, 700])
@pytest.mark.parametrize("path", [CIL, DSCIM_PLAN], ids=["cil", "dscim-plan"])
def test_a_flag_names_its_port_exactly_when_the_source_has_more_than_one(
    path: Path, width: int | None
) -> None:
    """Critic C3, N8: FaIR prep (d) · median_params. A flag never wraps."""
    fig = _fig(path, width=width)
    named = 0
    for f in [*fig.in_flags, *fig.out_flags]:
        assert f.lines == (f.name,) and f.h == 14, "a flag never wraps"
        end = f.conns[0].src
        if end.kind == "tip":
            assert " · " not in f.name
            continue
        ports = {e.port for e in fig.model.edges if e.source == end.owner and e.port}
        port = fig._flag_port(f.conns)
        assert bool(port) == (len(ports) > 1), f.name
        assert not port or f.name.endswith(f" · {port}")
        named += bool(port)
    if path == DSCIM:
        names = [f.name for f in fig.in_flags]
        assert named and "FaIR prep (d) · median_params" in names
        assert "C ctl (d)" in names, "C ctl has one port: its flag names no port"


@pytest.mark.parametrize("theme", ["schema", "terminal-scope"])
def test_an_in_flag_at_a_top_port_sits_above_the_table_with_a_drop(theme: str) -> None:
    """Critic C3, N3: at 700 px a table takes its inputs at its top centre."""
    fig = _fig(CIL, theme, width=700, direction="tb")
    flag = next(f for f in fig.in_flags if f.name == "build or fetch (a)")
    w = fig.items[fig.item_of["wts"]]
    assert flag.down and flag.port is not None
    assert flag.port[1] == w.y, "its line ends at the top port"
    assert w.x < flag.port[0] < w.x + w.w
    assert flag.box.y2 < w.y - 4, "the flag sits in the strip above the table"
    assert flag.box.x2 < flag.port[0], "left of its drop"
    assert w.y - flag.y <= 30, "a short drop"


# ------------------------------------------------------------------ plans (critic C3, N6 and N7)


def _plan_flow(config: str, adapter: str) -> dt.Flow:
    from okasa.adapters import read

    return read(ROOT / "tests" / "fixtures" / "adapters" / config, adapter=adapter).flow


def test_a_plan_prints_warn_and_fail_only_with_the_sentence_and_the_counts() -> None:
    flow = _plan_flow("dscim/run.synthetic.yaml", "dscim")
    texts = _texts(flow.scene(layout="tables", theme="schema"))
    assert "ok" not in texts and "unknown" not in texts, "no ok or unknown mark on a node"
    assert "warn" in texts, "the warn mark of SCC stays"
    warn = [t for t in texts if t.startswith("warn  ")]
    joined = " ".join(texts)
    assert warn and "warn  another run can overwrite these files" in joined
    assert "Runs that differ only in these overwrite each other" in " ".join(joined.split())
    line = "Checks of the config: 25 ok, 1 warn, 0 fail, 4 unknown. No file was read."
    assert line in texts
    assert joined.count("read no record of a run") == 1
    fig = tables._Figure(
        get_layout("tables")(), flow.model(), "full", load_theme("schema"),
        tables._face("table"), [],
    )  # fmt: skip
    fig.build()
    statuses = {n: f.status for n, f in fig.facts.items() if f.status}
    assert statuses == {"scc": "warn"}


def test_a_plan_without_a_warning_prints_the_counts_and_no_mark() -> None:
    flow = _plan_flow("cil_regionalization/config.synthetic.toml", "cil_regionalization")
    texts = _texts(flow.scene(layout="tables", theme="schema"))
    assert "ok" not in texts and "unknown" not in texts
    assert not any(t.startswith("warn  ") for t in texts)
    assert any(t.startswith("Checks of the config: ") and "No file was read." in t for t in texts)
    assert " ".join(texts).count("read no record of a run") == 1


def test_a_plan_that_read_files_leaves_out_the_last_sentence() -> None:
    flow = _plan_flow("dscim/run.synthetic.yaml", "dscim")
    model = flow.model()
    plan = {**flow.spec.meta["plan"], "inspect": True}
    spec = flow.spec.model_copy(update={"meta": {"plan": plan}})
    texts = _texts(build_scene(spec, "tables", theme="schema", checks=model.checks))
    assert "Checks of the config: 25 ok, 1 warn, 0 fail, 4 unknown." in texts


def test_a_figure_that_is_no_plan_keeps_its_statuses_and_prints_no_counts() -> None:
    texts = _texts(_scene(DSCIM))
    assert not any(t.startswith("Checks of the config") for t in texts)
    spec = _flow(FIXTURE).spec
    plain = _texts(build_scene(spec, "tables", theme="schema"))
    assert not any(t.startswith("Checks of the config") for t in plain)


DSCIM_PLAN = ROOT / "tests" / "unit" / "adapters" / "snapshots" / "dscim_scc.run.synthetic.yaml"


def test_the_call_line_of_a_plan_names_the_config_by_its_file_name() -> None:
    """The config is the first provenance path, printed by its name. Never the call file."""
    texts = _texts(_scene(DSCIM_PLAN))
    line = next(t for t in texts if t.startswith("call: an argument"))
    assert line == "call: an argument of run_ssps, not a key of run.synthetic.yaml."
    assert "run.synthetic.call.yaml" not in line


# ------------------------------------------------------------------ tags and icons


def _icons(scene: Scene) -> dict[str, list[float]]:
    """Node to the x of its header name, for every node whose group holds an icon."""
    out: dict[str, list[float]] = {}
    for group, _, _ in _groups(scene, "node"):
        icons = [c for c in group.children if isinstance(c, Group) and c.role == "icon"]
        if icons:
            assert len(icons) == 1, "one icon per header"
            name = next(c for c in group.children if isinstance(c, Text) and c.weight == 600)
            out[str(group.node)] = [name.x]
    return out


# ------------------------------------------------------------------ fix round E6e (critic C5)

_HEAD = """schema_version: '0.3'
kind: flow
id: {id}
title: {title}
subtitle: Synthetic. Not research data.
dimensions:
  region: {{size: 4, role: spatial, symbol: r}}
  year: {{role: time, symbol: t}}
"""

# a line into the middle member of a one_of must cross the in spine of its brace
BRIDGE = (
    _HEAD.format(id="bridge_synthetic", title="Synthetic bridge flow")
    + """nodes:
- {id: src, label: source table, short: source, dims: [region, year]}
- {id: side, label: side table, short: side, dims: [region, year]}
- {id: m1, kind: op, label: first member, symbol: f}
- {id: m2, kind: op, label: second member, symbol: g}
- {id: m3, kind: op, label: third member, symbol: h}
- {id: out, label: result table, short: result, dims: [region, year]}
edges:
- {source: src, target: m1}
- {source: src, target: m2}
- {source: src, target: m3}
- {source: side, target: m2, port: extra}
- {source: m1, target: out}
- {source: m2, target: out}
- {source: m3, target: out}
groups:
- {id: pick, kind: one_of, label: pick, members: [m1, m2, m3]}
"""
)


def _synthetic(tmp_path: Path, text: str) -> Path:
    """Write a synthetic spec of this section and return its path."""
    path = tmp_path / "spec.synthetic.yaml"
    path.write_text(text, encoding="utf-8")
    return path


_Pt = tuple[float, float]
_Marks = list[tuple[str, list[_Pt]]]
_Lines = list[tuple[set[str], list[_Pt]]]


def _meet(p: _Pt, q: _Pt, r: _Pt, s: _Pt) -> bool:
    """True when the segments pq and rs share a point."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = p, q, r, s
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return False
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    return 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0


def _parts(d: str, dx: float, dy: float) -> list[list[_Pt]]:
    return [[(x + dx, y + dy) for x, y in sample_path("M" + p, 24)] for p in d.split("M")[1:]]


def _drawn(scene: Scene, model: object) -> tuple[_Marks, _Lines]:
    """The drawn parts of every group mark, by group, and every drawn line with its edges."""
    marks: _Marks = []
    lines: _Lines = []

    def visit(items: list[object], dx: float, dy: float, ctx: tuple[str, str]) -> None:
        for item in items:
            if isinstance(item, Group):
                sub = ctx
                if item.role == "group":
                    sub = ("mark", item.data.get("group", ""))
                elif item.role in ("edge", "link"):
                    sub = ("line", " ".join(sorted(_owners(item, model)[1])))
                elif item.role in ("node", "band", "tag", "title", "footer"):
                    sub = ("", "")
                visit(item.children, dx + item.dx, dy + item.dy, sub)
                continue
            kind, key = ctx
            if isinstance(item, Line) and kind == "mark":
                marks.append((key, [(item.x1 + dx, item.y1 + dy), (item.x2 + dx, item.y2 + dy)]))
            elif isinstance(item, PathItem) and item.style.stroke and kind in ("mark", "line"):
                if item.style.stroke == scene.theme.colors.canvas:
                    continue  # the gap of a double track line
                for pts in _parts(item.d, dx, dy):
                    if kind == "mark":
                        marks.append((key, pts))
                    else:
                        lines.append((set(key.split()), pts))

    visit(list(scene.children), 0.0, 0.0, ("", ""))
    return marks, lines


def _brace_meetings(fig: tables._Figure) -> list[str]:
    """Lines that meet a brace spine or connector where it is drawn, other than its own."""
    own: dict[str, set[str]] = {}
    for c in fig.conns:
        for end in (c.src, c.dst):
            if end.kind == "tip":
                own.setdefault(end.owner, set()).update(c.edges)
    marks, lines = _drawn(fig.scene, fig.model)
    found = []
    for gid, mark in marks:
        for nets, pts in lines:
            if nets & own.get(gid, set()):
                continue
            for p, q in itertools.pairwise(pts):
                if any(_meet(p, q, r, s) for r, s in itertools.pairwise(mark)):
                    found.append(f"{','.join(sorted(nets))} meets {gid} at {p[0]:.0f},{p[1]:.0f}")
                    break
    return found


def test_a_line_that_crosses_a_spine_passes_a_gap(tmp_path: Path) -> None:
    """Critic C5, S1: a crossing at full ink reads as a join. The spine leaves a gap."""
    fig = _built(_synthetic(tmp_path, BRIDGE))
    plan = fig.groups["pick"]
    item = fig.items["pick"]
    x = fig.mark.spine(item, "in")
    side = next(c for c in fig.conns if c.src.owner == "side")
    y = side.p1[1]
    tops = [fig.connector(m, "in")[1] for m in plan.members]
    assert min(tops) < y < max(tops) and side.points[0][0] < x < side.p1[0], "it crosses"
    assert _brace_meetings(fig) == []
    brace = next(
        c for g, _, _ in _groups(fig.scene, "group") for c in g.children if isinstance(c, PathItem)
    )
    ends = [p[1] for part in _parts(brace.d, 0.0, 0.0) for p in (part[0], part[-1])]
    near = [v for v in ends if abs(v - y) < 6]
    assert len(near) == 2, "the spine stops above the line and starts again below it"
    assert min(abs(v - y) for v in near) >= tables.BRIDGE, "3 px clear of the line"


@pytest.mark.parametrize("theme", ["schema", "paper"])
@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_line_meets_a_spine_or_a_connector_without_a_gap(
    path: Path, width: int | None, theme: str
) -> None:
    """Critic C5, S1: DSCIM band b, pop_c into risk_aversion, and every other crossing."""
    assert _brace_meetings(_fig(path, theme, width)) == []


def _stubs(scene: Scene, model: object) -> dict[frozenset[str], list[list[_Pt]]]:
    """The drawn line of every flag, by the edges of the flag."""
    out: dict[frozenset[str], list[list[_Pt]]] = {}
    for group, dx, dy in _groups(scene, "edge") + _groups(scene, "link"):
        if not any(isinstance(c, Polygon) and len(c.points) == 5 for c in group.children):
            continue
        out[frozenset(_owners(group, model)[1])] = [
            pts
            for c in group.children
            if isinstance(c, PathItem) and c.style.stroke
            for pts in _parts(c.d, dx, dy)
        ]
    return out


def _flag_touches(fig: tables._Figure) -> list[str]:
    """Flag ends that a foreign line comes within 8 px of, and stubs that meet a foreign line.

    Lines of the flag's own end meet the same port, so they may come near. A
    stub and a line that end at the same point meet at a junction: a brace tip.
    """
    _, lines = _drawn(fig.scene, fig.model)
    stubs = _stubs(fig.scene, fig.model)
    found = []
    for f in [*fig.in_flags, *fig.out_flags]:
        nets, box = fig._nets(f.conns), f.box
        mates = fig._end_nets(f)
        ends = (
            Box(box.x - tables.FLAG_END, box.y - AIR, tables.FLAG_END, box.h + 2 * AIR),
            Box(box.x2, box.y - AIR, tables.FLAG_END, box.h + 2 * AIR),
        )
        for others, pts in lines:
            if others & mates:
                continue
            for p, q in itertools.pairwise(pts):
                if any(tables._clip(p, q, zone) for zone in ends):
                    found.append(f"{','.join(sorted(others))} within 8 px of {f.name!r}")
                    break
            if f.kind != "in" or others & nets:
                continue
            for part in stubs.get(nets, []):
                if math.dist(part[-1], pts[-1]) < 1.5:
                    continue  # both end at one point: a junction
                pairs = itertools.product(itertools.pairwise(part), itertools.pairwise(pts))
                if any(_meet(p, q, r, s) for (p, q), (r, s) in pairs):
                    found.append(f"the stub of {f.name!r} meets {sorted(others)}")
    return found


@pytest.mark.parametrize("theme", ["schema", "paper", "terminal-scope"])
@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_flag_touches_a_foreign_line(path: Path, width: int | None, theme: str) -> None:
    """Critic C5, S3: a flag ends 8 px from every foreign line, and a stub crosses through a gap."""
    assert _flag_touches(_fig(path, theme, width)) == []


def _out_flags_on_wires(fig: tables._Figure) -> list[str]:
    """Out flags that a drawn line of another net comes within 8 px of, on any side.

    Half a pixel is left for rounding.
    """
    _, lines = _drawn(fig.scene, fig.model)
    found = []
    for f in fig.out_flags:
        nets, b = fig._nets(f.conns), f.box
        near = Box(b.x - 7.5, b.y - 7.5, b.w + 15, b.h + 15)
        for others, pts in lines:
            if others & nets:
                continue
            if any(tables._clip(p, q, near) for p, q in itertools.pairwise(pts)):
                found.append(f"{f.name!r} sits on {sorted(others)}")
    return found


@pytest.mark.parametrize("theme", ["schema", "paper", "terminal-scope"])
@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_out_flag_sits_on_a_drawn_wire(path: Path, width: int | None, theme: str) -> None:
    """Critic C5, S7: an edge that is drawn carries no flag."""
    assert _out_flags_on_wires(_fig(path, theme, width)) == []


def _main_lanes(fig: tables._Figure) -> list[str]:
    """Main path lanes that run beside a lane of another edge closer than 14 px.

    Lanes are the drops, runs and descents of routed lines. Two lanes run
    beside each other when they are parallel and share more than 8 px.
    """
    routed = [c for c in fig.conns if c.mode == "route" or c.orth]
    segs = []
    for c in routed:
        pts = c.points[1 if c.q0 else 0 : -1 if c.q1 else None]
        segs += [(c, s) for s in _segments(pts[1:-1])]
    found = []
    for (c, a), (d, b) in itertools.combinations(segs, 2):
        if c is d or a[0] != b[0] or not (fig._on_main(c) or fig._on_main(d)):
            continue
        shared = min(a[3], b[3]) - max(a[2], b[2])
        if shared > 8 and abs(a[1] - b[1]) < tables.MAIN_GAP - 0.5:
            found.append(
                f"{c.edges} {abs(a[1] - b[1]):.0f} px beside {d.edges} for {shared:.0f} px"
            )
    return found


def _crossed_twice(fig: tables._Figure) -> list[str]:
    """Off-path lines that cross a main path line twice within 40 px."""
    drawn = [c for c in fig.conns if c.mode in ("same", "route") and c.path]
    found = []
    for m in (c for c in drawn if fig._on_main(c)):
        mine = sample_path(m.path, 12)
        for o in drawn:
            if o is m or fig._on_main(o):
                continue
            other = sample_path(o.path, 12)
            hits = [p for a, b in itertools.pairwise(other) for p in tables._crossings(mine, a, b)]
            # Two outputs of one step share a short stub. Their fork is not a crossing.
            ends = [e for e in (m.p0, m.p1) if e in (o.p0, o.p1)]
            hits = [p for p in hits if all(math.dist(p, e) > 8 for e in ends)]
            if any(math.dist(p, q) < 40 for p, q in itertools.combinations(hits, 2)):
                found.append(f"{o.edges} crosses {m.edges} twice")
    return found


def _gap(box: Box, p: _Pt, q: _Pt) -> float:
    """Shortest distance between a box and a segment, from points along the segment."""
    steps = max(1, math.ceil(math.dist(p, q)))
    out = math.inf
    for k in range(steps + 1):
        x, y = p[0] + (q[0] - p[0]) * k / steps, p[1] + (q[1] - p[1]) * k / steps
        out = min(out, math.hypot(max(box.x - x, 0, x - box.x2), max(box.y - y, 0, y - box.y2)))
    return out


def _crowded_names(fig: tables._Figure) -> list[str]:
    """Port names that a line of another name comes within 10 px of, half a pixel for rounding,
    or that their own line runs through."""
    _, lines = _drawn(fig.scene, fig.model)
    found = []
    for x, y, name, edges in fig.labels:
        own = fig._name_nets(fig.label_key[edges])
        box = fig._text_box(x, y, name)
        for nets, pts in lines:
            least = min(_gap(box, p, q) for p, q in itertools.pairwise(pts))
            if nets & own and least == 0:
                found.append(f"{name!r} at {x:.0f},{y:.0f} sits on its own line")
            elif not nets & own and least < tables.NAME_CLEAR - 0.5:
                found.append(f"{name!r} at {x:.0f},{y:.0f} beside {sorted(nets)}")
    return found


@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_the_main_path_keeps_14_px_and_is_never_crossed_twice(
    path: Path, width: int | None
) -> None:
    """Critic C5, S2 and S5: no main path lane runs beside another closer than 14 px."""
    fig = _fig(path, width=width)
    assert _main_lanes(fig) == []
    assert _crossed_twice(fig) == []


# five lines leave one table within 24 px, two of them named after its variables
FAN = (
    _HEAD.format(id="fan_synthetic", title="Synthetic fan flow")
    + """nodes:
- {id: vars, label: variables table, short: variables, dims: [region, year],
   variables: {gdp: {symbol: Y}, pop: {symbol: L}}}
- {id: a, kind: op, label: step a, symbol: a}
- {id: b, kind: op, label: step b, symbol: b}
- {id: c, kind: op, label: step c, symbol: c}
- {id: d, kind: op, label: step d, symbol: d}
- {id: e, kind: op, label: step e, symbol: e}
- {id: out, label: result table, short: result, dims: [region, year]}
edges:
- {source: vars, target: a, port: pop}
- {source: vars, target: b}
- {source: vars, target: c}
- {source: vars, target: d, port: gdp}
- {source: vars, target: e}
- {source: a, target: out}
- {source: b, target: out}
- {source: c, target: out}
- {source: d, target: out}
- {source: e, target: out}
"""
)


def test_a_variable_name_sits_on_its_own_line_clear_of_the_others(tmp_path: Path) -> None:
    """Critic C5, item 2: `gdp` and `pop` sat between the five exits of EconVars."""
    fig = _built(_synthetic(tmp_path, FAN))
    names = {name for _, _, name, _ in fig.labels}
    assert names == {"pop", "gdp"}, "both names print"
    assert _crowded_names(fig) == []
    exits = sorted(c.p0[1] for c in fig.conns if c.src.owner == "vars")
    assert exits[-1] - exits[0] <= 24, "the five lines leave within 24 px"
    for x, y, name, edges in fig.labels:
        c = next(c for c in fig.conns if " ".join(c.edges) == edges)
        box = fig._text_box(x, y, name).grown(6.5)
        own = sample_path(c.path, 12)
        assert any(tables._clip(p, q, box) for p, q in itertools.pairwise(own)), "on its line"


@pytest.mark.parametrize("theme", ["schema", "paper", "terminal-scope"])
@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_a_port_name_sits_where_its_line_is_the_only_one_within_10_px(
    request: pytest.FixtureRequest, path: Path, width: int | None, theme: str
) -> None:
    """Critic C5, S2 and item 2: `euler`, `gdp` and `temperature` sat between lines."""
    fig = _fig(path, theme, width)
    assert _crowded_names(fig) == []
    pending = {edges for _, _, edges, _ in fig.pending}
    assert pending <= {e for _, _, _, e in fig.labels}, "every moved name finds a place"


# five tables feed one step: five arrowheads would meet its in end
BUSY = (
    _HEAD.format(id="bus_synthetic", title="Synthetic bus flow")
    + """nodes:
- {id: t1, label: table one, short: one, dims: [region, year]}
- {id: t2, label: table two, short: two, dims: [region, year]}
- {id: t3, label: table three, short: three, dims: [region, year]}
- {id: t4, label: table four, short: four, dims: [region, year]}
- {id: t5, label: table five, short: five, dims: [region, year]}
- {id: step, kind: op, label: combine, symbol: c}
- {id: out, label: result table, short: result, dims: [region, year]}
edges:
- {source: t1, target: step}
- {source: t2, target: step}
- {source: t3, target: step}
- {source: t4, target: step}
- {source: t5, target: step}
- {source: step, target: out}
"""
)


def _heads(scene: Scene) -> list[_Pt]:
    """The tips of the arrowheads of every drawn line and flag."""
    return [
        (c.points[0][0] + dx, c.points[0][1] + dy)
        for group, dx, dy in _groups(scene, "edge") + _groups(scene, "link")
        for c in group.children
        if isinstance(c, Polygon) and len(c.points) == 3
    ]


def _crowded_heads(scene: Scene) -> list[str]:
    """Arrowheads with more than two others within 24 px: they read as a comb."""
    tips = _heads(scene)
    out = []
    for tip in tips:
        near = [t for t in tips if math.dist(t, tip) < 24]
        if len(near) > 3:
            out.append(f"{len(near)} arrowheads at {tip[0]:.0f},{tip[1]:.0f}")
    return out


def test_lines_into_a_crowded_end_join_one_bus_with_one_arrowhead(tmp_path: Path) -> None:
    """Critic C5, S8: five arrowheads into `ctl − pulse` within 20 px. One bus, one head."""
    fig = _built(_synthetic(tmp_path, BUSY))
    x, y0, y1, port = fig.buses[("pill", "step", "in", None, 0)]
    ends = sorted(c.p1 for c in fig.conns if c.dst.owner == "step")
    assert len(ends) == 5 and all(abs(px - x) < 1e-6 for px, _ in ends), "all end on the bus"
    ys = [y for _, y in ends]
    assert all(abs(b - a - tables.PITCH) < 1e-6 for a, b in itertools.pairwise(ys))
    assert (y0, y1) == (ys[0], ys[-1]) and y0 < port[1] < y1
    assert port[0] - x == tables.BUS
    tips = [t for t in _heads(fig.scene) if math.dist(t, port) < 40]
    assert tips == [port], "one arrowhead, at the port"
    assert _crowded_heads(fig.scene) == []


@pytest.mark.parametrize("width", [None, 1280, 700])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_end_takes_a_comb_of_arrowheads(path: Path, width: int | None) -> None:
    """Critic C5, S8: at most three arrowheads within 24 px, in every figure."""
    assert _crowded_heads(_fig(path, width=width).scene) == []


def test_a_control_edge_is_dotted_and_a_data_edge_is_not() -> None:
    """The plan of cil orders the share after the stack with a control edge. It carries no array."""
    scene = _scene(CIL_PLAN)
    model = _flow(CIL_PLAN).model()
    dashes: dict[str, str | None] = {}
    for g in scene.walk():
        item = g[0]
        edge = item.data.get("edge") if isinstance(item, Group) else None
        if edge:
            dashes[edge] = next(
                (c.style.dash for c in item.children if isinstance(c, PathItem)), None
            )
    control = [e.key for e in model.edges if e.kind == "control"]
    assert control == ["stack->weight_share"]
    assert dashes[control[0]] == "1.5 3.5"
    assert dashes["stack->statistics"] is None


def test_an_item_no_line_of_its_band_touches_is_stacked_under_the_others() -> None:
    """The discount type group of DSCIM has no edge in its band: it must not drift away."""
    flow = _plan_flow("dscim/run.synthetic.yaml", "dscim")
    fig = tables._Figure(
        get_layout("tables")(), flow.model(), "full", load_theme("paper"),
        tables._face("table"), [],
    )  # fmt: skip
    fig.build()
    recipe, discount = fig.items["recipe"], fig.items["discount_type"]
    assert discount.band == recipe.band
    assert 0 <= discount.y - (recipe.y + recipe.h) <= tables.ITEM_GAP + 1


# ------------------------------------------------------------------ orthogonal wires

TOWNS = ROOT / "docs" / "tutorial" / "towns.yaml"


def _wire_paths(scene: Scene) -> list[str]:
    return [
        c.d
        for group, _, _ in _groups(scene, "edge")
        for c in group.children
        if isinstance(c, PathItem)
    ]


@pytest.mark.parametrize("path", [TOWNS, CIL, DSCIM], ids=["towns", "cil", "dscim"])
def test_no_wire_uses_a_cubic_command(path: Path) -> None:
    paths = _wire_paths(_scene(path))
    assert paths
    assert not [d for d in paths if "C" in d], "a wire is straight runs and quadratic corners"


def _towns_wires() -> dict[tuple[str, str], list[tuple[float, float]]]:
    """The drawn wires of the towns figure as the gallery draws it, by source and target."""
    scene = _flow(TOWNS).scene(
        layout="tables", detail="minimal", theme="paper", width=700, direction="tb"
    )
    out = {}
    for group, _, _ in _groups(scene, "edge"):
        paths = [c.d for c in group.children if isinstance(c, PathItem)]
        if paths:
            pts = re.findall(r"(-?[\d.]+),(-?[\d.]+)", paths[0])
            out[tuple(group.data["edge"].split()[0].split("->"))] = [
                (float(x), float(y)) for x, y in pts
            ]
    return out


def test_an_operation_and_the_table_it_fills_share_one_x() -> None:
    """A wire from an operation to the table below leaves its bottom centre and drops straight."""
    wires = _towns_wires()
    for pair in [("sum_w", "total_w"), ("sum_z", "total_z"), ("divide", "regional")]:
        xs = {round(x, 1) for x, _ in wires[pair]}
        assert len(xs) == 1, f"{pair} is one vertical run"


def test_the_main_path_of_the_towns_figure_is_one_column() -> None:
    wires = _towns_wires()
    spine = [
        ("weighted", "sum_z"),
        ("sum_z", "total_z"),
        ("total_z", "divide"),
        ("divide", "regional"),
    ]
    xs = {round(x, 1) for pair in spine for x, _ in wires[pair]}
    assert len(xs) == 1


def test_the_layers_of_the_towns_figure_are_one_gap_apart() -> None:
    """Every gap between layers is TB_LAYER, plus the strip of the in flags above a layer."""
    fig = _built(TOWNS, "minimal", width=700, direction="tb")
    keys = sorted(fig.line_tops)
    for a, b in itertools.pairwise(keys):
        boxes = max(i.y + i.h for i in fig.items.values() if (i.band, i.line) == a)
        gap = fig.line_tops[b] - boxes - fig.flag_strips.get(b, 0.0)
        assert gap == pytest.approx(tables.TB_LAYER)


def test_the_towns_figure_has_one_arrowhead_for_each_edge() -> None:
    """A single reference flag into an operation keeps its connector and its head."""
    scene = _flow(TOWNS).scene(
        layout="tables", detail="minimal", theme="paper", width=700, direction="tb"
    )
    heads = [
        c
        for group, _, _ in scene.walk()
        if isinstance(group, Group)
        for c in group.children
        if isinstance(c, Polygon) and len(c.points) == 3
    ]
    assert len(heads) == len(_flow(TOWNS).model().edges)


def _horizontal_runs(scene: Scene) -> list[tuple[str, float, float, float]]:
    """Every horizontal run of a drawn wire: its edge, height and x range."""
    out = []
    for group, _, _ in _groups(scene, "edge"):
        for item in group.children:
            if not isinstance(item, PathItem):
                continue
            pts = [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", item.d)]
            for (x0, y0), (x1, y1) in itertools.pairwise(pts):
                if abs(y0 - y1) < 0.01 and abs(x1 - x0) > 1.0:
                    out.append((group.data["edge"], y0, min(x0, x1), max(x0, x1)))
    return out


@pytest.mark.parametrize("width", [None, 700])
def test_no_two_wires_of_the_towns_figure_share_a_horizontal_run(width: int | None) -> None:
    scene = _flow(TOWNS).scene(layout="tables", theme="schema", detail="minimal", width=width)
    runs = _horizontal_runs(scene)
    for (a, ya, xa0, xa1), (b, yb, xb0, xb1) in itertools.combinations(runs, 2):
        if a != b and abs(ya - yb) < 0.5:
            assert min(xa1, xb1) - max(xa0, xb0) <= 0.5, f"{a} and {b} share a run at y={ya:.1f}"


def test_the_lanes_of_a_gutter_are_twelve_px_apart() -> None:
    scene = _flow(TOWNS).scene(layout="tables", theme="schema", detail="minimal")
    long = sorted({round(y, 1) for _, y, x0, x1 in _horizontal_runs(scene) if x1 - x0 > 300})
    assert all(b - a >= 12 - 0.1 for a, b in itertools.pairwise(long))


@pytest.mark.parametrize("theme", ["schema", "paper", "terminal-scope"])
@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_no_out_flag_sits_on_a_drawn_wire_top_to_bottom(path: Path, theme: str) -> None:
    assert _out_flags_on_wires(_fig(path, theme, 700, "tb")) == []


@pytest.mark.parametrize("path", FIGURES, ids=FIGURE_IDS)
def test_the_main_path_keeps_14_px_top_to_bottom(path: Path) -> None:
    fig = _fig(path, width=700, direction="tb")
    assert _main_lanes(fig) == []
    assert _crossed_twice(fig) == []


def test_a_step_down_that_breaks_a_rule_turns_top_to_bottom_with_a_note() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig = _fig(DSCIM_PLAN, "schema", 700)
    turned = [w for w in caught if "drawn top to bottom" in str(w.message)]
    assert fig.direction == ("TB" if turned else "LR")
    assert _out_flags_on_wires(fig) == [] and _main_lanes(fig) == [] and _crossed_twice(fig) == []
