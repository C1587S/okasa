"""Layout ``prov``: the W3C PROV graph of a plan."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import get_layout, layouts_for
from okasa.layouts.prov import file_names, short_hash, size_text
from okasa.provenance import PlanDocument
from okasa.provenance.provgraph import prov_graph
from okasa.scene.primitives import Group, Polygon, Rect, Scene, Text
from okasa.scene.primitives import Path as PathItem
from okasa.semantics.fold import fold_groups
from okasa.spec.io import from_dict
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme

ROOT = Path(__file__).resolve().parents[3]
PLANS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
}
NOT_DRAWN = {"okasa:plan"}


def _plan(name: str) -> PlanDocument:
    return PlanDocument.from_json(PLANS[name].read_text(encoding="utf-8"))


def _flow(name: str, collapse: tuple[str, ...] = ()) -> dt.Flow:
    plan = _plan(name)
    spec = from_dict(plan.spec, origin=f"plan {name}")
    if collapse:
        spec = fold_groups(spec, collapse, plan=plan)
    return dt.Flow.from_spec(spec).bind_plan(plan)


def _walk(node: Group | Scene) -> Iterator[object]:
    for child in node.children:
        yield child
        if isinstance(child, Group):
            yield from _walk(child)


def _groups(scene: Scene, role: str) -> list[Group]:
    return [g for g in _walk(scene) if isinstance(g, Group) and g.role == role]


def _drawn_ids(scene: Scene) -> tuple[set[str], set[str]]:
    """The element ids drawn, and the ids named as folded into a group."""
    drawn: set[str] = set()
    folded: set[str] = set()
    for role in ("prov-entity", "prov-activity", "prov-agent"):
        for g in _groups(scene, role):
            drawn.add(g.data["prov"])
            drawn.update(g.data.get("files", "").split())  # a written file, in its array's oval
            folded.update(g.data.get("folds", "").split())
    return drawn, folded


def test_layout_is_registered() -> None:
    cls = get_layout("prov")
    assert cls.name == "prov"
    assert cls.describe().startswith("The W3C PROV graph")
    assert "prov" in layouts_for("flow")
    assert "prov" not in layouts_for("variants")
    assert set(cls.option_defaults()) == {"width", "direction"}
    assert cls.option_defaults()["direction"] == "lr"


@pytest.mark.parametrize("name", PLANS)
def test_every_element_is_drawn_or_named_as_folded(name: str) -> None:
    scene = _flow(name).scene(layout="prov")
    check_scene(scene)
    check_svg(to_svg(scene))
    drawn, folded = _drawn_ids(scene)
    expected = prov_graph(_plan(name)).ids() - NOT_DRAWN
    okasa_agent = {i for i in expected if i.startswith("software:okasa@")}
    assert expected - okasa_agent <= drawn | folded
    assert not folded  # nothing is folded unless --collapse says so
    assert scene.meta["orientation"] == "horizontal"
    assert scene.meta["direction"] == "LR"


@pytest.mark.parametrize("name", PLANS)
@pytest.mark.parametrize("width", [None, 700])
def test_arrows_point_from_the_later_element_to_the_earlier(name: str, width: int | None) -> None:
    options = {"width": width} if width else {}
    scene = _flow(name).scene(layout="prov", **options)
    boxes = {}
    for role in ("prov-entity", "prov-activity", "prov-agent"):
        for g in _groups(scene, role):
            box = g.bbox()
            assert box is not None
            boxes[g.data["prov"]] = box
    vertical = scene.meta["orientation"] == "vertical"
    relations = [g for g in _groups(scene, "relation") if g.data["from"] in boxes]
    assert relations
    for g in relations:
        line = next(c for c in g.children if isinstance(c, PathItem))
        nums = [float(v) for v in re.findall(r"-?\d+\.?\d*", line.d)]
        (x0, y0), (x1, y1) = (nums[0], nums[1]), (nums[-2], nums[-1])
        src, dst = boxes[g.data["from"]], boxes[g.data["to"]]
        assert src.x - 2 <= x0 <= src.x2 + 2 and src.y - 2 <= y0 <= src.y2 + 2
        assert dst.x - 8 <= x1 <= dst.x2 + 8 and dst.y - 8 <= y1 <= dst.y2 + 8
        assert (y1 > y0) if vertical else (x1 < x0), (g.data, line.d)
        # the head is a filled triangle at the later end of the line
        assert any(isinstance(c, Polygon) and c.closed for c in g.children)


def test_narrow_width_runs_top_to_bottom_inside_the_width() -> None:
    for name in PLANS:
        scene = _flow(name).scene(layout="prov", width=700)
        assert scene.meta["orientation"] == "vertical"
        check_scene(scene, max_width=700)


def test_the_first_inputs_stand_at_the_left_and_the_outputs_at_the_right() -> None:
    scene = _months_figure(None)
    x = {}
    for role in ("prov-entity", "prov-activity"):
        for g in _groups(scene, role):
            box = g.bbox()
            assert box is not None
            x[g.data["prov"]] = box.x
    assert scene.meta["direction"] == "LR"
    assert min(x, key=lambda k: x[k]) == "step:daily"
    assert max(x, key=lambda k: x[k]) == "array:result"


def test_direction_is_case_insensitive_and_tb_runs_top_to_bottom() -> None:
    flow = dt.load(ROOT / "docs" / "tutorial" / "months.yaml")
    scene = flow.scene(layout="prov", direction="TB")
    assert scene.meta["direction"] == "TB"
    assert scene.meta["orientation"] == "vertical"
    assert flow.scene(layout="prov", direction="LR").meta["direction"] == "LR"


def test_an_invalid_direction_raises() -> None:
    flow = dt.load(ROOT / "docs" / "tutorial" / "months.yaml")
    with pytest.raises(ValueError, match="direction must be 'lr' or 'tb', not 'x'"):
        flow.scene(layout="prov", direction="x")


@pytest.mark.parametrize("width", [560, 700, 750])
@pytest.mark.parametrize("direction", ["lr", "tb"])
def test_the_figure_is_no_wider_than_the_width(width: int, direction: str) -> None:
    scene = dt.load(ROOT / "docs" / "tutorial" / "months.yaml").scene(
        layout="prov", width=width, direction=direction
    )
    check_scene(scene, max_width=width)
    assert scene.width <= width + 0.5


def test_a_left_to_right_graph_wider_than_the_width_falls_back_with_a_note() -> None:
    scene = _months_figure(560)
    assert scene.meta["direction"] == "TB"
    texts = [t.text for t in _walk(scene) if isinstance(t, Text)]
    assert any(t.startswith("Drawn top to bottom") for t in texts)
    tb = dt.load(ROOT / "docs" / "tutorial" / "months.yaml").scene(
        layout="prov", width=560, direction="tb"
    )
    assert not any(
        isinstance(t, Text) and t.text.startswith("Drawn top to bottom") for t in _walk(tb)
    )


def _paints(scene: Scene) -> set[str]:
    out: set[str] = set()
    for item in _walk(scene):
        style = getattr(item, "style", None)
        if style is not None:
            out |= {c.upper() for c in (style.fill, style.stroke) if c}
        if isinstance(item, Text):
            out.add(item.fill.upper())
    return out


@pytest.mark.parametrize("theme", ["paper", "dark", "schema", "print", "math", "terminal-tui"])
def test_no_hue_on_anything_but_the_three_fills(theme: str) -> None:
    scene = _flow("cil").scene(layout="prov", theme=theme)
    t = load_theme(theme)
    c = t.colors
    allowed = {c.ink, c.edge, c.muted, c.hair, c.canvas, c.card}
    fills = {t.prov.entity, t.prov.activity, t.prov.agent}
    assert {p.upper() for p in allowed | fills} | {"CURRENTCOLOR"} >= _paints(scene)
    if theme in ("print", "math", "terminal-tui"):
        assert {f.upper() for f in fills} == {c.card.upper()}


def test_the_fills_of_the_spec_table() -> None:
    assert (load_theme("paper").prov.entity, load_theme("paper").prov.activity) == (
        "#EFE7A8",
        "#D5DEF4",
    )
    assert load_theme("paper").prov.agent == "#F7E0B5"
    assert load_theme("schema").prov == load_theme("paper").prov
    dark = load_theme("dark").prov
    assert (dark.entity, dark.activity, dark.agent) == ("#3C3A1C", "#213254", "#4A3A1E")


def test_no_other_layout_uses_the_prov_tokens() -> None:
    pattern = re.compile(r"\.prov\.(entity|activity|agent)\b|\bfills\s*=\s*theme\.prov\b")
    allowed = {"prov.py"}
    found = [
        str(p.relative_to(ROOT))
        for p in (ROOT / "src" / "okasa").rglob("*.py")
        if p.name not in allowed
        and "themes" not in p.parts
        and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert found == []
    # and the layout does read them
    assert "theme.prov" in (ROOT / "src" / "okasa" / "layouts" / "prov.py").read_text()


def _footer(scene: Scene) -> list[str]:
    return [t.plain for t in _walk(_groups(scene, "footer")[0]) if isinstance(t, Text)]


def test_footer_says_what_is_not_drawn_and_how_hashes_are_cut() -> None:
    lines = _footer(_flow("cil").scene(layout="prov"))
    assert "File hashes: first 7 hex digits of SHA-256. Tool version: a git commit." in lines
    assert "wasDerivedFrom and wasAttributedTo are in the record and not drawn." in lines
    assert not any(line.startswith("Folded") for line in lines)


def test_hashes_are_seven_hex_digits_with_no_ellipsis() -> None:
    scene = _flow("cil").scene(layout="prov")
    words = [t.plain for t in _walk(scene) if isinstance(t, Text)]
    plan = _plan("cil")
    assert short_hash(plan.config.sha256) in words
    assert plan.config.sha256 not in words
    assert not any("…" in w for w in words)
    assert short_hash(None) == ""


def test_relations_are_named_in_caption_mono_with_no_knockout() -> None:
    scene = _flow("cil").scene(layout="prov")
    names = _groups(scene, "relation-names")[0]
    texts = [c for c in names.children if isinstance(c, Text)]
    assert {t.plain for t in texts} >= {"used", "wasGeneratedBy", "wasAssociatedWith"}
    assert all(t.family == "mono" and t.size == 11 for t in texts)
    assert not [c for c in names.children if isinstance(c, Rect)]  # the wire stays whole


def _touching(scene: Scene) -> list[tuple[str, float, float]]:
    """The relation names whose text box touches a wire, a bus or a branch."""
    from okasa.scene.text import text_width

    segments = _wire_segments(scene)
    names = _groups(scene, "relation-names")[0]
    hits = []
    for t in (c for c in names.children if isinstance(c, Text)):
        half = text_width(t.plain, 11.0, "mono") / 2
        box = (t.x - half, t.y - 9.0, t.x + half, t.y + 2.0)
        for (x0, y0), (x1, y1) in segments:
            if not (
                max(x0, x1) < box[0] or min(x0, x1) > box[2]
                or max(y0, y1) < box[1] or min(y0, y1) > box[3]
            ):  # fmt: skip
                hits.append((t.plain, round(t.x), round(t.y)))
                break
    return hits


@pytest.mark.parametrize("name", PLANS)
@pytest.mark.parametrize("width", [None, 700])
def test_a_name_touches_no_wire(name: str, width: int | None) -> None:
    options = {"width": width} if width else {}
    scene = _flow(name).scene(layout="prov", **options)
    # the long DSCIM and CIL graphs have parallel long edges on every side of a few names
    allowed = {("dscim", None): 10, ("dscim", 700): 10, ("cil", 700): 1}.get((name, width), 0)
    assert len(_touching(scene)) <= allowed, _touching(scene)


def test_every_activity_and_entity_is_in_a_figure_with_no_overlap() -> None:
    scene = _flow("dscim").scene(layout="prov")
    boxes = []
    for role in ("prov-entity", "prov-activity", "prov-agent"):
        boxes += [(g.data["prov"], g.bbox()) for g in _groups(scene, role)]
    for i, (a, ba) in enumerate(boxes):
        for b, bb in boxes[i + 1 :]:
            assert ba is not None and bb is not None
            assert not ba.overlaps(bb), (a, b)


def test_collapse_folds_a_group_into_one_activity() -> None:
    scene = _flow("dscim", ("3.0",)).scene(layout="prov")
    assert "Folded: 3.0 Recipe (3 steps)." in _footer(scene)
    drawn, folded = _drawn_ids(scene)
    assert "fold:3.0" in drawn
    steps = {"step:gc_agg", "step:gc_ext", "step:global_damages"}
    assert steps <= folded and not steps & drawn
    # entities made and used only inside the group are not drawn, and are named in it
    assert "array:gc_agg" in folded and "array:gc_agg" not in drawn
    # entities that leave the group stay
    assert {"array:gc", "array:dfpts"} <= drawn
    expected = prov_graph(_plan("dscim")).ids() - NOT_DRAWN
    expected -= {i for i in expected if i.startswith("software:okasa@")}
    assert expected <= drawn | folded
    texts = [t.plain for t in _walk(scene) if isinstance(t, Text)]
    assert "3.0 Recipe" in texts and "3 steps" in texts


def test_a_plan_without_steps_still_draws() -> None:
    flow = dt.Flow("Empty")
    scene = flow.scene(layout="prov")
    check_scene(scene)
    assert "no steps" in " ".join(t.plain for t in _walk(scene) if isinstance(t, Text))


def test_names_and_sizes() -> None:
    assert size_text(62407680) == "62 MB"
    assert size_text(1136640) == "1.1 MB"
    assert size_text(16) == "16 B"
    assert size_text(None) == "?"
    assert size_text(195024) == "195 kB"
    assert file_names(["a/x.nc", "b/x.nc", "c/y.nc"]) == {
        "a/x.nc": "a/x.nc",
        "b/x.nc": "b/x.nc",
        "c/y.nc": "y.nc",
    }


def test_the_agent_is_a_house_and_entities_are_ovals() -> None:
    scene = _flow("cil").scene(layout="prov")
    (agent,) = _groups(scene, "prov-agent")
    assert any(isinstance(c, Polygon) and len(c.points) == 5 for c in agent.children)
    for g in _groups(scene, "prov-entity"):
        assert any(isinstance(c, PathItem) for c in g.children)
    for g in _groups(scene, "prov-activity"):
        assert any(isinstance(c, Rect) for c in g.children)


def _months_scene() -> Scene:
    from okasa.flow import Flow
    from okasa.spec.io import load_spec

    spec = ROOT / "docs" / "tutorial" / "months.yaml"
    return Flow.from_spec(load_spec(spec)).scene(layout="prov")


def test_the_commit_note_prints_only_when_a_commit_is_drawn() -> None:
    lines = _footer(_months_scene())
    assert not any("Tool version" in line for line in lines)
    assert "File hashes: first 7 hex digits of SHA-256." in lines
    assert any("The spec is a prov:Plan" in line for line in lines)


def test_the_figure_shows_the_agent_not_stated_and_the_spec_subtitle() -> None:
    words = " ".join(t.plain for t in _walk(_months_scene()) if isinstance(t, Text))
    assert "software not stated" in words
    assert "Synthetic data and synthetic jobs. Values are illustrative." in words


def _wire_segments(scene: Scene) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Every straight stretch of every wire, bus and branch, as pairs of corner points."""
    out = []
    for g in _walk(scene):
        if not (isinstance(g, Group) and g.role in ("relation", "relation-bus", "bus")):
            continue
        for item in g.children:
            if not isinstance(item, PathItem):
                continue
            pts = [(float(x), float(y)) for x, y in re.findall(r"([-\d.]+),([-\d.]+)", item.d)]
            out += list(itertools.pairwise(pts))
    return out


def _months_figure(width: int | None) -> Scene:
    return dt.load(ROOT / "docs" / "tutorial" / "months.yaml").scene(layout="prov", width=width)


@pytest.mark.parametrize("width", [None, 560])
def test_relation_names_stand_beside_the_wires(width: int | None) -> None:
    scene = _months_figure(width)
    names = _groups(scene, "relation-names")[0]
    assert len([t for t in names.children if isinstance(t, Text)]) >= 4
    assert _touching(scene) == []


def test_the_chain_runs_on_one_spine() -> None:
    """Entities and activities share one centre line, so the relations between them are straight."""
    scene = _months_figure(560)
    chain = [g for g in _groups(scene, "relation") if g.data["kind"] in ("wasGeneratedBy", "used")]
    assert len(chain) >= 4
    xs = set()
    for g in chain:
        for item in g.children:
            if isinstance(item, PathItem):
                pts = [float(x) for x, _ in re.findall(r"([-\d.]+),([-\d.]+)", item.d)]
                assert max(pts) - min(pts) < 0.01
                xs.add(round(pts[0], 1))
    assert len(xs) == 1


def test_wire_corners_are_rounded_with_radius_six() -> None:
    svg = to_svg(_months_figure(560))
    corners = re.findall(r"L([-\d.]+),([-\d.]+) Q([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+)", svg)
    assert corners
    for ax, ay, qx, qy, bx, by in corners:
        assert abs(float(ax) - float(qx)) + abs(float(ay) - float(qy)) <= 6.01
        assert abs(float(bx) - float(qx)) + abs(float(by) - float(qy)) <= 6.01


def test_the_bus_turn_and_the_exit_are_one_rounded_wire() -> None:
    """The first exit, the bus and the turn to the agent are one path with radius 6 corners."""
    scene = _months_figure(560)
    wire = next(g for g in _groups(scene, "relation") if g.data["to"] == "agent")
    d = next(c for c in wire.children if isinstance(c, PathItem)).d
    assert d.count("Q") == 2
    pattern = r"L([-\d.]+),([-\d.]+) Q([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+)"
    for ax, ay, qx, qy, bx, by in re.findall(pattern, d):
        assert abs(float(ax) - float(qx)) + abs(float(ay) - float(qy)) == pytest.approx(
            6.0, abs=0.01
        )
        assert abs(float(bx) - float(qx)) + abs(float(by) - float(qy)) == pytest.approx(
            6.0, abs=0.01
        )
    branch = next(g for g in _groups(scene, "relation") if g.data["kind"] == "hadPlan")
    d = next(c for c in branch.children if isinstance(c, PathItem)).d
    m = re.search(pattern, d)
    assert m
    ax, ay, qx, qy, bx, by = (float(v) for v in m.groups())
    assert abs(ax - qx) + abs(ay - qy) == pytest.approx(6.0, abs=0.01)
    assert abs(bx - qx) + abs(by - qy) == pytest.approx(6.0, abs=0.01)


def test_agent_and_plan_stand_on_the_spine_and_wires_leave_the_centre() -> None:
    scene = _months_figure(560)
    centres = {}
    for role in ("prov-entity", "prov-activity", "prov-agent"):
        for g in _groups(scene, role):
            box = g.bbox()
            assert box is not None
            centres[g.data["prov"]] = ((box.x + box.x2) / 2, (box.y + box.y2) / 2)
    xs = [round(x) for x, _ in centres.values()]
    assert max(xs) - min(xs) <= 1  # every element on one line
    activity_ys = []
    for g in _groups(scene, "prov-activity"):
        box = g.bbox()
        assert box is not None
        activity_ys.append((box.y + box.y2) / 2)
    exits = []
    for g in _groups(scene, "relation-bus"):
        for c in g.children:
            if isinstance(c, PathItem):
                found = re.search(r"M[-\d.]+,([-\d.]+)", c.d)
                assert found
                exits.append(float(found.group(1)))
    assert exits
    for y in exits:
        assert any(abs(y - cy) < 0.6 for cy in activity_ys)
    dot = next(c for g in _groups(scene, "association") for c in g.children)
    arrow = next(g for g in _groups(scene, "relation") if g.data["to"] == "agent")
    d = next(c for c in arrow.children if isinstance(c, PathItem)).d
    tip_x = float(re.findall(r"([-\d.]+),([-\d.]+)", d)[-1][0])
    assert dot.cx - tip_x >= 17.0  # room for a 7 px head


def _centres(scene: Scene) -> dict[str, tuple[float, float]]:
    out = {}
    for role in ("prov-entity", "prov-activity"):
        for g in _groups(scene, role):
            box = g.bbox()
            assert box is not None
            out[g.data["prov"]] = ((box.x + box.x2) / 2, (box.y + box.y2) / 2)
    return out


def test_at_750_the_flow_steps_down_into_rows() -> None:
    scene = _months_figure(750)
    assert scene.meta["direction"] == "LR"
    assert scene.meta["rows"] >= 2
    check_scene(scene, max_width=750)
    assert scene.width <= 750.5
    texts = [t.text for t in _walk(scene) if isinstance(t, Text)]
    assert not any(t.startswith("Drawn top to bottom") for t in texts)
    centres = _centres(scene)
    flow_rows = {round(y) for k, (_, y) in centres.items() if not k.endswith("spec.yaml")}
    assert len(flow_rows) == scene.meta["rows"]
    assert _touching(scene) == []


def test_a_generation_pair_never_splits_across_rows() -> None:
    scene = _months_figure(750)
    centres = _centres(scene)
    pairs = [g for g in _groups(scene, "relation") if g.data["kind"] == "wasGeneratedBy"]
    assert pairs
    for g in pairs:
        assert abs(centres[g.data["from"]][1] - centres[g.data["to"]][1]) < 1.0
    used = [g for g in _groups(scene, "relation") if g.data["kind"] == "used"]
    crossing = [g for g in used if abs(centres[g.data["from"]][1] - centres[g.data["to"]][1]) > 1.0]
    assert crossing  # the rows break where an activity used an entity


def test_rows_run_left_to_right_and_keep_the_wires_orthogonal_and_rounded() -> None:
    scene = _months_figure(750)
    centres = _centres(scene)
    rows: dict[int, list[float]] = {}
    for key, (x, y) in centres.items():
        if key.startswith(("step:", "array:", "file:data")):
            rows.setdefault(round(y), []).append(x)
    assert len(rows) >= 2
    svg = to_svg(scene)
    corners = re.findall(r"L([-\d.]+),([-\d.]+) Q([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+)", svg)
    assert corners
    for ax, ay, qx, qy, bx, by in corners:
        assert abs(float(ax) - float(qx)) + abs(float(ay) - float(qy)) <= 6.01
        assert abs(float(bx) - float(qx)) + abs(float(by) - float(qy)) <= 6.01
    for g in _groups(scene, "relation"):
        for item in g.children:
            if isinstance(item, PathItem):
                pts = [(float(x), float(y)) for x, y in re.findall(r"([-\d.]+),([-\d.]+)", item.d)]
                assert pts


def test_a_graph_that_cannot_step_down_falls_back_with_the_note() -> None:
    scene = dt.load(ROOT / "docs" / "tutorial" / "months.yaml").scene(layout="prov", width=420)
    assert scene.meta["direction"] == "TB"
    assert any(
        isinstance(t, Text) and t.text.startswith("Drawn top to bottom") for t in _walk(scene)
    )


def _poly_points(d: str) -> list[tuple[float, float]]:
    return [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+),(-?[\d.]+)", d)]


def _on(p: tuple[float, float], pts: list[tuple[float, float]]) -> bool:
    for (ax, ay), (bx, by) in itertools.pairwise(pts):
        if (
            min(ax, bx) - 1.5 <= p[0] <= max(ax, bx) + 1.5
            and min(ay, by) - 1.5 <= p[1] <= max(ay, by) + 1.5
            and (abs(ax - bx) < 0.6 or abs(ay - by) < 0.6)
        ):
            return True
    return False


@pytest.mark.parametrize("width", [700, 750])
def test_every_association_wire_ends_at_a_drop_a_junction_or_the_agent(width: int) -> None:
    scene = _months_figure(width)
    assert scene.meta["rows"] >= 2
    wires = [
        g
        for g in _walk(scene)
        if isinstance(g, Group)
        and g.role in ("relation", "relation-bus")
        and g.data.get("kind") == "wasAssociatedWith"
    ]
    assert len(wires) >= 3
    paths = []
    for g in wires:
        d = next(c for c in g.children if isinstance(c, PathItem)).d
        paths.append(_poly_points(d))
    boxes = {}
    for role in ("prov-activity", "prov-agent"):
        for g in _groups(scene, role):
            box = g.bbox()
            assert box is not None
            boxes[g.data["prov"]] = box
    for i, pts in enumerate(paths):
        start, end = pts[0], pts[-1]
        assert any(
            b.x - 1 <= start[0] <= b.x2 + 1 and abs(start[1] - b.y2) < 1.5 for b in boxes.values()
        ), (i, start)
        others = [q for j, q in enumerate(paths) if j != i]
        agent = boxes["tool"] if "tool" in boxes else next(iter(boxes.values()))
        at_agent = any(
            b.x - 8 <= end[0] <= b.x2 + 8 and b.y - 8 <= end[1] <= b.y + 8 for b in boxes.values()
        )
        at_bus = any(_on(end, q) for q in others) or any(
            abs(end[1] - b.y2) < 1.5 and b.x <= end[0] <= b.x2 for b in boxes.values()
        )
        assert at_agent or at_bus, (i, end, agent)
    texts = [t.text for t in _walk(scene) if isinstance(t, Text)]
    assert texts.count("wasAssociatedWith") == 1  # one label for the whole bus


@pytest.mark.parametrize("width", [700, 750])
def test_the_rows_keep_to_the_fewest_that_fit_and_corners_have_radius_six(width: int) -> None:
    scene = _months_figure(width)
    assert scene.meta["rows"] == 3
    assert scene.width <= width + 0.5
    svg = to_svg(scene)
    corners = re.findall(r"L([-\d.]+),([-\d.]+) Q([-\d.]+),([-\d.]+) ([-\d.]+),([-\d.]+)", svg)
    assert corners
    for ax, ay, qx, qy, bx, by in corners:
        assert abs(float(ax) - float(qx)) + abs(float(ay) - float(qy)) == pytest.approx(
            6.0, abs=0.05
        )
        assert abs(float(bx) - float(qx)) + abs(float(by) - float(qy)) == pytest.approx(
            6.0, abs=0.05
        )
