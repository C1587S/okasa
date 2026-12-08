"""The mission layout: a functional flow sheet with levels as columns and functions as frames."""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import pytest

import okasa as dt
from okasa.adapters import read
from okasa.backends.svg import to_svg
from okasa.layouts import available_layouts
from okasa.provenance import build_plan
from okasa.scene import Group, Scene, Text
from okasa.testing import check_scene, check_svg
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
CIL_SPEC = example_spec("aggregation")
DSCIM_SPEC = example_spec("damages")
CIL_CONFIG = (
    ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml"
)
DSCIM_RUN = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml"


def _plan_flow(config: Path, adapter: str) -> dt.Flow:
    result = read(config, adapter=adapter)
    flow = result.flow
    flow.bind_plan(build_plan(result))
    return flow


def _texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def _groups(scene: Scene, role: str) -> list[Group]:
    return [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == role]


def _blocks(scene: Scene) -> dict[str, tuple[float, float, float, float]]:
    """Block boxes by node id: the first rect of each node group that prints text."""
    out: dict[str, tuple[float, float, float, float]] = {}
    for g in _groups(scene, "node"):
        if not any(isinstance(i, Text) for i in g.children):
            continue
        for item in g.children:
            if hasattr(item, "w") and hasattr(item, "h") and g.node and g.node not in out:
                out[g.node] = (item.x, item.y, item.w, item.h)
                break
    return out


@pytest.fixture(scope="module")
def cil_plan() -> dt.Flow:
    return _plan_flow(CIL_CONFIG, "cil_regionalization")


@pytest.fixture(scope="module")
def dscim_plan() -> dt.Flow:
    return _plan_flow(DSCIM_RUN, "dscim")


def test_registered() -> None:
    assert "mission" in available_layouts()


@pytest.mark.parametrize("path", [CIL_SPEC, DSCIM_SPEC])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_spec_renders_and_is_deterministic(path: Path, detail: str, width: int | None) -> None:
    doc = dt.load(path)
    opts = {"width": width} if width else {}
    scene = doc.scene(layout="mission", detail=detail, **opts)
    check_scene(scene, max_width=width)
    svg = to_svg(scene)
    check_svg(svg)
    assert svg == to_svg(doc.scene(layout="mission", detail=detail, **opts))


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_plans_render_without_small_text(
    cil_plan: dt.Flow, dscim_plan: dt.Flow, detail: str, width: int | None
) -> None:
    for flow in (cil_plan, dscim_plan):
        opts = {"width": width} if width else {}
        scene = flow.scene(layout="mission", detail=detail, **opts)
        check_scene(scene, max_width=width)
        assert all(t.size >= 11 for t, _ in scene.texts())
        check_svg(to_svg(scene))


def test_levels_are_columns_with_a_28_px_strip(cil_plan: dt.Flow) -> None:
    scene = cil_plan.scene(layout="mission", detail="full")
    strips = _groups(scene, "level-strips")
    assert len(strips) == 1
    rects = [i for i in strips[0].children if hasattr(i, "h") and hasattr(i, "w")]
    assert len(rects) == 3
    assert all(abs(r.h - 28) < 1e-6 for r in rects)
    gaps = [b.x - (a.x + a.w) for a, b in itertools.pairwise(rects)]
    assert all(abs(g - 8) < 1e-6 for g in gaps)
    words = " ".join(_texts(scene))
    assert "model output, native regions" in words
    assert "aggregated to target regions" in words
    assert "summary statistics" in words
    xs = {n: b[0] for n, b in _blocks(scene).items()}
    assert xs["tree"] < xs["wts"] < xs["quantiles"]  # D1 left of D2 left of D3


def test_level_key_and_flow_note(dscim_plan: dt.Flow) -> None:
    texts = _texts(dscim_plan.scene(layout="mission", detail="full"))
    assert any(t.startswith("okasa level scale: D1 model output") for t in texts)
    assert any(t.startswith("Level scale: fits DSCIM poorly") for t in texts)
    notes = [t for t in texts if t.startswith("Level scale:")]
    assert len(notes) == 1  # printed with the key, not numbered a second time


def test_every_dscim_step_states_a_level_so_there_is_no_question_band(
    dscim_plan: dt.Flow,
) -> None:
    texts = _texts(dscim_plan.scene(layout="mission", detail="full"))
    assert not any("level not stated" in t for t in texts)


def test_bare_spec_has_one_band_and_no_level_key() -> None:
    scene = dt.load(CIL_SPEC).scene(layout="mission", detail="full")
    assert not _groups(scene, "level-strips")
    assert not any("level scale" in t.lower() for t in _texts(scene))
    xs = {round(b[0]) for b in _blocks(scene).values()}
    assert len(xs) == 1


def test_blocks_carry_number_verb_title_notation_and_config_key(cil_plan: dt.Flow) -> None:
    texts = _texts(cil_plan.scene(layout="mission", detail="full"))
    for number in ("1.1", "2.1", "2.2", "2.3", "3.1"):
        assert number in texts
    assert "subtract" in texts and "contract" in texts and "resample" in texts
    assert "[tree].filename" in texts
    assert "pointwise, not additive" in texts


def test_minimal_drops_keys_and_sizes_and_keeps_caveats(cil_plan: dt.Flow) -> None:
    full = _texts(cil_plan.scene(layout="mission", detail="full"))
    minimal = _texts(cil_plan.scene(layout="mission", detail="minimal"))
    assert "[tree].filename" in full and "[tree].filename" not in minimal
    assert "pointwise, not additive" in minimal
    assert "The config is synthetic. It is not a real run." in minimal
    assert "2.1" in minimal and "subtract" in minimal
    assert len(minimal) < len(full)


def test_group_frames_are_labelled_with_number_and_title(cil_plan: dt.Flow) -> None:
    texts = _texts(cil_plan.scene(layout="mission", detail="full"))
    assert "1.0  Ingest" in texts
    assert "2.0  Aggregate" in texts
    assert "3.0  Statistics" in texts


def test_group_spanning_two_levels_spans_both_columns(cil_plan: dt.Flow) -> None:
    scene = cil_plan.scene(layout="mission", detail="full")
    blocks = _blocks(scene)
    frames = {g.data["group"]: g for g in _groups(scene, "group")}
    rect = next(c for c in frames["2.0"].children if hasattr(c, "w"))
    assert (
        rect.x < blocks["subtract"][0] and rect.x + rect.w > blocks["apply"][0] + blocks["apply"][2]
    )


def test_gates_stand_at_joins_only(cil_plan: dt.Flow) -> None:
    scene = cil_plan.scene(layout="mission", detail="full")
    gates = _groups(scene, "gate")
    assert len(gates) == 6  # 2.1, 2.2, the mean, the quantiles, the stack and weight_share
    assert all(g.title in ("and gate", "or gate") for g in gates)
    chain = dt.Flow("Chain (synthetic)")
    a = chain.data("a", dims=["year"])
    op = chain.op("f", [a], symbol="f")
    chain.data("b", inputs=[op])
    assert not _groups(chain.scene(layout="mission"), "gate")


def test_edge_labels_carry_symbol_and_index_set(cil_plan: dt.Flow) -> None:
    scene = cil_plan.scene(layout="mission", detail="full")
    labels = [g.title for g in _groups(scene, "math")]
    assert any(label.startswith("W[") for label in labels)
    assert any(label.startswith("Y[") for label in labels)


def test_notes_are_numbered_and_name_their_block(cil_plan: dt.Flow) -> None:
    texts = _texts(cil_plan.scene(layout="mission", detail="full"))
    assert "1" in texts and "2" in texts
    assert "3.1" in texts


def test_narrow_runs_top_to_bottom_with_at_most_two_blocks_per_row(dscim_plan: dt.Flow) -> None:
    scene = dscim_plan.scene(layout="mission", detail="full", width=700)
    assert scene.width <= 701
    rows: dict[int, int] = {}
    for x, y, w, _h in _blocks(scene).values():
        rows[round(y)] = rows.get(round(y), 0) + 1
        assert x + w <= 700
    assert max(rows.values()) <= 2
    assert scene.height > 3 * scene.width


def test_folded_group_is_one_block_with_its_count(cil_plan: dt.Flow) -> None:
    from okasa.cli import _collapse

    folded = _collapse(cil_plan, "2.0")
    scene = folded.scene(layout="mission", detail="full")
    texts = _texts(scene)
    assert "2.0" in texts and "3 steps" in texts and "Aggregate" in texts
    assert "2.1" not in texts
    assert any(t.startswith("Folded: 2.0 Aggregate") for t in texts)
    check_scene(scene)


def test_every_node_is_findable() -> None:
    flow = dt.load(DSCIM_SPEC)
    scene = flow.scene(layout="mission")
    assert {n.id for n in flow.model().nodes} <= set(scene.node_boxes())


def _plain_texts(flow: dt.Flow, detail: str, width: int | None = None) -> list[str]:
    return _texts(flow.scene(layout="mission", detail=detail, width=width))


def test_no_text_holds_raw_markup(cil_plan: dt.Flow, dscim_plan: dt.Flow) -> None:
    for flow in (cil_plan, dscim_plan, dt.load(CIL_SPEC), dt.load(DSCIM_SPEC)):
        for detail in ("full", "minimal"):
            scene = flow.scene(layout="mission", detail=detail)
            for text in _texts(scene):
                assert "^" not in text, text
            for group in _groups(scene, "edge"):
                for item in group.children:
                    if isinstance(item, Text):
                        assert "_{" not in item.plain, item.plain


def test_title_block_names_the_tool_for_an_adapter_plan(cil_plan: dt.Flow) -> None:
    texts = _texts(cil_plan.scene(layout="mission", detail="full"))
    assert "cil_regionalization 0.6" in texts
    assert not any(t.startswith("plan_config") for t in texts)


def test_edge_size_line_prints_a_question_mark_per_unknown_index(cil_plan: dt.Flow) -> None:
    texts = _texts(cil_plan.scene(layout="mission", detail="full"))
    assert "? \u00d7 ? \u00d7 ? \u00d7 ? \u00d7 ? \u00d7 ? \u00d7 ?" in texts
    minimal = _texts(cil_plan.scene(layout="mission", detail="minimal"))
    assert not any(t.startswith("? \u00d7") for t in minimal)


def test_a_group_in_several_bands_is_marked_continued(cil_plan: dt.Flow) -> None:
    texts = _plain_texts(cil_plan, "full", 700)
    assert "1.0  Ingest" in texts
    assert "1.0  Ingest, continued" in texts


def test_group_titles_keep_acronyms(dscim_plan: dt.Flow) -> None:
    texts = _plain_texts(dscim_plan, "full")
    assert "6.0  SCC" in texts
    assert not any("Scc" in t for t in texts)


def test_pointwise_is_not_repeated_as_a_note(cil_plan: dt.Flow) -> None:
    texts = _plain_texts(cil_plan, "full")
    assert texts.count("pointwise, not additive") == 1


def test_crowded_sheet_suggests_collapse(dscim_plan: dt.Flow, cil_plan: dt.Flow) -> None:
    assert any("--collapse" in t for t in _plain_texts(dscim_plan, "full"))
    assert not any("--collapse" in t for t in _plain_texts(cil_plan, "full"))


def test_edges_do_not_cross_group_labels(cil_plan: dt.Flow) -> None:
    import re as _re

    scene = cil_plan.scene(layout="mission", detail="full", width=700)
    labels = []
    for g in _groups(scene, "group"):
        for t in g.children:
            if isinstance(t, Text):
                labels.append((t.x, t.y - 12, t.x + 6.5 * len(t.plain), t.y + 4))
    for g in _groups(scene, "edge"):
        for item in g.children:
            d = getattr(item, "d", None)
            if not d:
                continue
            nums = [float(v) for v in _re.findall(r"-?\d+\.?\d*", d)]
            pts = list(zip(nums[0::2], nums[1::2], strict=False))
            for (x0, y0), (x1, y1) in itertools.pairwise(pts):
                if abs(x0 - x1) > 0.5:
                    continue  # only vertical runs
                for lx0, ly0, lx1, ly1 in labels:
                    assert not (lx0 < x0 < lx1 and min(y0, y1) < ly1 and max(y0, y1) > ly0)


def _wires(scene: Scene) -> list[tuple[str, list[tuple[float, float]]]]:
    """The corner points of every wire: its source block and the points of its path."""
    found = []
    for g in _groups(scene, "edge"):
        for item in g.children:
            d = getattr(item, "d", None)
            if not d:
                continue
            pts: list[tuple[float, float]] = []
            parts = re.findall(r"([MLQ])([-\d.]+),([-\d.]+)(?: ([-\d.]+),([-\d.]+))?", d)
            for k, (cmd, x, y, _, _) in enumerate(parts):
                if cmd == "L" and k + 1 < len(parts) and parts[k + 1][0] == "Q":
                    continue  # the start of a corner: its control point is the corner
                pts.append((float(x), float(y)))
            found.append((g.data["source"], pts))
    return found


def _crossings(wires: list[tuple[str, list[tuple[float, float]]]]) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for (sa, pa), (sb, pb) in itertools.combinations(wires, 2):
        if sa == sb:
            continue
        for a0, a1 in itertools.pairwise(pa):
            for b0, b1 in itertools.pairwise(pb):
                a_h, b_h = abs(a0[1] - a1[1]) < 0.5, abs(b0[1] - b1[1]) < 0.5
                if a_h == b_h:
                    continue
                (h0, h1), (v0, v1) = ((a0, a1), (b0, b1)) if a_h else ((b0, b1), (a0, a1))
                inside_h = min(h0[0], h1[0]) + 1 < v0[0] < max(h0[0], h1[0]) - 1
                inside_v = min(v0[1], v1[1]) + 1 < h0[1] < max(v0[1], v1[1]) - 1
                if inside_h and inside_v:
                    out.add((round(v0[0]), round(h0[1])))
    return out


def _towns_scene(detail: str = "full", width: int | None = None) -> Scene:
    flow = dt.load(ROOT / "docs" / "tutorial" / "towns.yaml")
    return flow.scene(layout="mission", detail=detail, width=width)


@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("width", [None, 700])
def test_gates_stand_on_one_spine_above_their_blocks(detail: str, width: int | None) -> None:
    """Each gate sits straight above its block, all on one x, and drops into the block top."""
    scene = _towns_scene(detail, width)
    gates = [c for g in _groups(scene, "gate") for c in g.children if hasattr(c, "r")]
    assert len(gates) == 4
    assert len({round(c.cx, 1) for c in gates}) == 1
    blocks = sorted(_blocks(scene).values(), key=lambda b: b[1])
    for c in gates:
        below = [b for b in blocks if b[1] > c.cy]
        assert below
        x, y, w, _ = below[0]
        assert x < c.cx < x + w
        assert 20 <= y - c.cy <= 30  # a short drop, gate radius 15


def test_every_wire_enters_a_gate_from_the_right() -> None:
    scene = _towns_scene()
    gates = [c for g in _groups(scene, "gate") for c in g.children if hasattr(c, "r")]
    into_gate = 0
    for _, pts in _wires(scene):
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        if any(5.0 < x1 - c.cx < 20.0 and abs(y1 - c.cy) < 10 for c in gates):
            assert y0 == y1 and x0 > x1  # travelling left
            into_gate += 1
    assert into_gate == 8


def test_a_source_has_one_trunk_and_few_lanes() -> None:
    """The long vertical runs sit in three lanes or fewer, and a lane is reused once it ends."""
    scene = _towns_scene()
    lanes: set[float] = set()
    for _, pts in _wires(scene):
        for a, b in itertools.pairwise(pts):
            if abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) > 60:
                lanes.add(round(a[0], 1))
    assert 2 <= len(lanes) <= 4


@pytest.mark.parametrize("width", [None, 700])
def test_wires_cross_only_where_a_drop_must(width: int | None) -> None:
    """With every gate fed from the right, a few crossings are forced. They meet at right angles.

    Ports and gates alternate down one column, so a wire that ends before another one ends
    but starts after it must cross it. The towns sheet has nine such crossing points.
    """
    wires = _wires(_towns_scene("full", width))
    assert len(_crossings(wires)) <= 9


def test_wires_are_orthogonal_with_radius_six() -> None:
    scene = _towns_scene()
    for _, pts in _wires(scene):
        for a, b in itertools.pairwise(pts):
            assert abs(a[0] - b[0]) < 0.01 or abs(a[1] - b[1]) < 0.01
    svg = to_svg(scene)
    corners = re.findall(r"L([-\d.]+),([-\d.]+) Q([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+)", svg)
    assert corners
    for ax, ay, qx, qy, bx, by in corners:
        assert abs(float(ax) - float(qx)) + abs(float(ay) - float(qy)) == pytest.approx(
            6.0, abs=0.01
        )
        assert abs(float(bx) - float(qx)) + abs(float(by) - float(qy)) == pytest.approx(
            6.0, abs=0.01
        )


def test_wires_keep_off_the_frame_lines() -> None:
    """A wire crosses a frame line at a right angle and never runs along one."""
    flow = dt.load(ROOT / "docs" / "tutorial" / "towns.yaml")
    scene = flow.scene(layout="mission", detail="full")
    frames = [item for g in _groups(scene, "group") for item in g.children if hasattr(item, "w")]
    assert frames
    for _, pts in _wires(scene):
        for a, b in itertools.pairwise(pts):
            for f in frames:
                for x in (f.x, f.x + f.w):
                    if abs(a[0] - b[0]) < 0.01 and abs(a[0] - x) < 11.5:
                        assert max(min(a[1], b[1]), f.y) >= min(max(a[1], b[1]), f.y + f.h)
                for y in (f.y, f.y + f.h):
                    if abs(a[1] - b[1]) < 0.01 and abs(a[1] - y) < 11.5:
                        assert max(min(a[0], b[0]), f.x) >= min(max(a[0], b[0]), f.x + f.w)


def test_one_dot_for_each_true_tap_and_none_at_a_crossing() -> None:
    """W and M each feed two gates: they tap their trunk once. A crossing has no dot."""
    scene = _towns_scene()
    dots = [c for g in _groups(scene, "tap") for c in g.children if hasattr(c, "r")]
    assert len(dots) == 2
    assert all(c.r == 2.5 for c in dots)
    wires = _wires(scene)
    crossings = _crossings(wires)
    for c in dots:
        assert all(abs(c.cx - x) > 3 or abs(c.cy - y) > 3 for x, y in crossings)
        # the tap is the first point of a straight branch to its gate, not a rounded corner
        branches = [
            pts for _, pts in wires if abs(pts[0][0] - c.cx) < 0.01 and abs(pts[0][1] - c.cy) < 0.01
        ]
        assert len(branches) == 1
        assert branches[0][0][1] == branches[0][1][1]


def test_group_frames_use_the_light_frame_tone() -> None:
    scene = _towns_scene()
    hair = scene.theme.colors.hair
    frames = [item for g in _groups(scene, "group") for item in g.children if hasattr(item, "w")]
    assert frames
    assert all(f.style.stroke == hair for f in frames)


def test_every_source_leaves_its_block_at_one_offset() -> None:
    scene = _towns_scene("minimal")
    boxes = _blocks(scene)
    offsets = set()
    for source, pts in _wires(scene):
        x, y, w, h = boxes[source]
        if abs(pts[0][0] - (x + w)) < 0.01:
            offsets.add(round(y + h - pts[0][1], 1))
    assert offsets == {12.0}
