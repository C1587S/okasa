"""The method-steps layout: a numbered table of operations, read from the scene."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.layouts import get_layout
from okasa.scene import Group, Scene, Text
from okasa.spec import from_dict
from okasa.testing import check_scene, check_svg
from okasa.themes import load_theme

# v0.2 layout tests read the frozen v0.2 copies of the examples that moved to 0.3
# (tests/unit/v02_copies.py). tests/integration covers the 0.3 examples.
from tests.unit.layouts.cil_plans import ratio_with_a_step
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
THEMES = ("light", "dark", "print")
LAYOUT = "method-steps"


def load(name: str) -> dt.Flow:
    flow = dt.load(example_spec(name))
    assert isinstance(flow, dt.Flow)
    return flow


def build(flow: dt.Flow, *, detail: str = "full", theme: str = "light", **options: Any) -> Scene:
    model = flow.model()
    return get_layout(LAYOUT)(**options).build(model, detail=detail, theme=load_theme(theme))


def groups(scene: Scene) -> list[Group]:
    return [g for g, _, _ in scene.walk() if isinstance(g, Group)]


def row_groups(scene: Scene, model: Any) -> list[Group]:
    ops = {n.id for n in model.nodes if not n.is_data}
    return [g for g in groups(scene) if g.role == "node" and g.node in ops]


def texts(group: Group | Scene) -> list[Text]:
    if isinstance(group, Scene):
        return [t for t, _ in group.texts()]
    holder = Scene()
    holder.children.append(group)
    return [t for t, _ in holder.texts()]


def plain(group: Group | Scene) -> list[str]:
    return [t.plain for t in texts(group)]


def row(scene: Scene, node: str) -> Group:
    found = [g for g in groups(scene) if g.role == "node" and g.node == node]
    assert len(found) == 1
    return found[0]


def top(scene: Scene, node: str) -> float:
    return min(t.y for t in texts(row(scene, node)))


def flow_of(nodes: list[dict[str, Any]], edges: list[dict[str, Any]] | None = None) -> dt.Flow:
    spec = {
        "schema_version": "0.2",
        "kind": "flow",
        "id": "t",
        "title": "T",
        "nodes": nodes,
        "edges": edges or [],
    }
    return dt.Flow.from_spec(from_dict(spec))


@pytest.mark.parametrize("example", ["method_stages", "surge_array"])
@pytest.mark.parametrize("detail", ["full", "minimal"])
@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("width", [None, 700])
def test_renders_cleanly(example: str, detail: str, theme: str, width: int | None) -> None:
    flow = load(example)
    scene = build(flow, detail=detail, theme=theme, width=width)
    check_scene(scene, max_width=width)
    extra: dict[str, Any] = {"width": width} if width else {}
    check_svg(flow.to_svg(layout=LAYOUT, detail=detail, theme=theme, **extra))


SIDE = "Side outputs: steps that nothing later depends on"


def step_marks(scene: Scene, model: Any) -> dict[str, str]:
    return {g.node: g.data["step"] for g in row_groups(scene, model)}


def test_numbered_rows_follow_the_main_path_and_their_dependencies() -> None:
    """MS-3: the mesh refinement that the time step reads from is numbered before it."""
    flow = load("method_stages")
    model = flow.model()
    scene = build(flow)
    rows = row_groups(scene, model)
    numbered = ["winds", "regrid", "step", "sample", "peak", "collect", "rp"]
    assert [g.node for g in rows[:7]] == numbered
    assert [g.data["step"] for g in rows[:7]] == [str(i + 1) for i in range(7)]
    assert [g.node for g in rows[7:]] == ["write", "monitor"]
    assert [g.data["step"] for g in rows[7:]] == ["a", "b"]
    assert SIDE in plain(scene) and "Also" not in plain(scene)
    ys = [top(scene, i) for i in numbered]
    assert ys == sorted(ys)


@pytest.mark.parametrize(
    "name",
    ["method_stages", "surge_array", "aggregation"],
)
@pytest.mark.parametrize("options", [{}, {"numbers": "flow"}, {"also": False}])
@pytest.mark.parametrize("width", [None, 700])
def test_a_step_never_reads_from_a_later_row(
    name: str, options: dict[str, Any], width: int | None
) -> None:
    flow = load(name)
    model = flow.model()
    scene = build(flow, width=width, **options)
    marks = step_marks(scene, model)
    where = {m: top(scene, n) for n, m in marks.items()}
    for node, mark in marks.items():
        for text in plain(row(scene, node)):
            for ref in re.findall(r"(?:from|after|result of) step (\w+)", text):
                assert ref in where, (name, node, text)
                assert where[ref] < where[mark], (name, node, text)


def test_solver_time_step_reads_patches_from_a_step_printed_above() -> None:
    scene = build(load("method_stages"))
    assert "from step 2" in " ".join(plain(row(scene, "step")))
    assert top(scene, "regrid") < top(scene, "step")


def test_every_node_has_one_group_and_no_edges() -> None:
    for name in ("method_stages", "surge_array", "aggregation"):
        flow = load(name)
        scene = build(flow)
        ids = sorted(g.node for g in groups(scene) if g.role == "node" and g.node)
        assert ids == sorted(n.id for n in flow.model().nodes)
        assert not [g for g in groups(scene) if g.role == "edge"]


def test_step_row_reads_one_of_and_from_step() -> None:
    scene = build(load("method_stages"))
    words = plain(row(scene, "step"))
    assert any(w.startswith("from step") for w in words)
    assert "one of:" in words
    assert "default" in " ".join(words)
    assert "Wind, pressure" in words
    assert "dtopo (tsunami)" in words


def test_changes_are_printed() -> None:
    scene = build(load("method_stages"))
    sample = plain(row(scene, "sample"))
    assert "x → gauge" in sample and "y → gauge" in sample
    assert "time → frame" in plain(row(scene, "write"))
    assert "no change" in plain(row(scene, "step"))
    assert "+ x, y" in plain(row(scene, "winds"))


def test_slurm_exec_and_dependency() -> None:
    scene = build(load("surge_array"))
    surge = " | ".join(plain(row(scene, "surge")))
    assert "array 0-199 %20" in surge
    assert "after step" in surge and "afterok" in surge
    assert "afternotok" in " ".join(plain(row(scene, "triage")))


def test_minimal_has_less_text() -> None:
    flow = load("surge_array")
    full = build(flow)
    minimal = build(flow, detail="minimal")
    assert len(" ".join(plain(minimal))) < len(" ".join(plain(full)))
    assert not any("array 0-199" in t for t in plain(minimal))
    model = flow.model()
    for n in model.nodes:
        if n.is_op:
            assert n.short in plain(row(minimal, n.id))
    notes = [note for n in model.nodes if n.is_op for note in n.spec.notes]
    assert notes and not set(notes) & set(plain(minimal))
    joined = " ".join(plain(minimal))
    for caveat in model.spec.caveats:
        assert caveat.split()[0] in joined


def test_numbers_flow_has_no_side_block() -> None:
    flow = load("method_stages")
    scene = build(flow, numbers="flow")
    assert SIDE not in plain(scene)
    ops = [n.id for n in flow.model().nodes if n.is_op]
    assert [g.node for g in row_groups(scene, flow.model())] == ops


def test_also_false_omits_block() -> None:
    flow = load("method_stages")
    scene = build(flow, also=False)
    assert SIDE not in plain(scene)
    assert len(row_groups(scene, flow.model())) == 7


def test_narrow_moves_columns_under_the_operation() -> None:
    scene = build(load("method_stages"), width=700)
    ts = texts(row(scene, "sample"))
    label = next(t for t in ts if t.plain == "Sample at gauges")
    for word in ("reads", "writes"):
        t = next(t for t in ts if t.plain == word)
        assert abs(t.x - label.x) < 3
        assert t.y > label.y


def test_inspect_renders() -> None:
    flow = load("surge_array").bind_runs(
        ROOT / "tests" / "fixtures" / "flows" / "surge_array.synthetic" / "runs.json"
    )
    check_scene(build(flow))


def test_options_are_validated() -> None:
    with pytest.raises(ValueError, match="numbers"):
        get_layout(LAYOUT)(numbers="x")
    with pytest.raises(ValueError, match="also"):
        get_layout(LAYOUT)(also="yes")
    with pytest.raises(ValueError, match="legend"):
        get_layout(LAYOUT)(legend=1)
    with pytest.raises(ValueError, match="no option"):
        get_layout(LAYOUT)(bogus=1)


def test_deterministic() -> None:
    a = load("method_stages").to_svg(layout=LAYOUT)
    assert a == load("method_stages").to_svg(layout=LAYOUT)


def test_small_flows_render() -> None:
    one = flow_of([{"id": "a", "kind": "op", "label": "Only step"}])
    none = flow_of([{"id": "d", "kind": "data", "label": "Data", "dims": ["x"]}])
    unknown = flow_of(
        [
            {"id": "d", "kind": "data", "label": "In"},
            {"id": "o", "kind": "op", "label": "Do", "transform": {"unknown": True}},
            {"id": "e", "kind": "external", "label": "Tool"},
            {"id": "r", "kind": "data", "label": "Out"},
        ],
        [
            {"source": "d", "target": "o"},
            {"source": "o", "target": "e"},
            {"source": "e", "target": "r"},
        ],
    )
    for flow in (one, none, unknown):
        for detail in ("full", "minimal"):
            for width in (None, 700):
                scene = build(flow, detail=detail, width=width)
                check_scene(scene, max_width=width)
                ids = {g.node for g in groups(scene) if g.role == "node" and g.node}
                assert ids == {n.id for n in flow.model().nodes}
    assert "not derived" in plain(row(build(unknown), "o"))
    assert "external" in plain(row(build(unknown), "e"))
    assert "Not used by an operation" in plain(build(none))


def one_of_groups(scene: Scene) -> list[Group]:
    return [g for g in groups(scene) if g.role == "group" and g.data.get("kind") == "one_of"]


def test_ports_are_lowercase_and_every_stage_has_a_heading() -> None:
    """MS-4."""
    scene = build(load("method_stages"))
    words = plain(row(scene, "regrid"))
    assert "topography" in words and "parameters" in words
    assert not any(w.isupper() and len(w) > 3 for w in words)
    headings = [t for t in plain(scene) if re.match(r"^\d  [A-Z]", t)]
    assert headings[:6] == [
        "1  Inputs",
        "2  Configuration",
        "3  Forcing · storm or tsunami",
        "4  Solver · xsolver",
        "5  Outputs",
        "6  Post-processing · outside the solver",
    ]
    assert plain(scene).count("Sources") == 2
    assert top(scene, "topo") < top(scene, "regrid")
    assert top(scene, "setrun") < top(scene, "regrid")


def test_failure_handler_has_its_own_last_block() -> None:
    """MS2-1: a step reached only through afternotok edges is not a side output."""
    flow = load("surge_array")
    model = flow.model()
    scene = build(flow)
    words = plain(scene)
    assert "Runs only on failure" in words and SIDE not in words
    marks = step_marks(scene, model)
    assert marks["triage"] == "a"
    assert top(scene, "triage") > top(scene, "copy")
    assert words.index("Runs only on failure") < words.index("List failed storms")


def test_source_data_stage_is_a_sources_band_not_a_pseudo_operation() -> None:
    """MS2-2: no "inputs" word in a reads column, every node still has one group."""
    flow = load("method_stages")
    model = flow.model()
    scene = build(flow)
    words = plain(scene)
    assert "inputs" not in words and "Sources" in words
    for node in model.nodes:
        owners = [g for g in groups(scene) if g.node == node.id]
        assert len(owners) == 1 if not (node.is_op or node.is_external) else owners
    sources = [n.id for n in model.nodes if n.is_data and not n.inputs]
    readers = [r.node for r in row_groups(scene, model)]
    assert all(top(scene, s) < top(scene, readers[0]) for s in sources[:2])


# ------------------------------------------------------------------ round 7: the cil plans

CIL_DIR = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
RATIO = CIL_DIR / "config.ratio_joined.synthetic.toml"


def cil_scene(config: Path) -> Scene:
    from okasa.adapters import read
    from okasa.provenance import build_plan

    result = read(config, adapter="cil_regionalization")
    flow = result.flow.bind_plan(build_plan(result, run_time="2026-11-29T06:00:00Z"))
    return build(flow)


def by_height(scene: Scene, pattern: str) -> list[str]:
    """Texts that match ``pattern``, from the top of the figure down."""
    found = [(b.y, b.x, t.plain) for t, b in scene.texts() if re.match(pattern, t.plain)]
    return [text for _, _, text in sorted(found)]


def order_notes(scene: Scene) -> list[str]:
    """The order notes of the figure, each joined with the line it wraps onto."""
    found = scene.texts()
    notes = []
    for first, box in found:
        if not first.plain.startswith("Does not commute with"):
            continue
        # the lines that wrap under it: same left edge, below it, a line apart
        rest, bottom = [], box.y2
        for t, b in sorted(found, key=lambda tb: tb[1].y):
            if abs(b.x - box.x) < 1 and 0 < b.y - bottom < 6 and b.y > box.y:
                rest.append(t.plain)
                bottom = b.y2
                if t.plain.endswith(("them.", "both.")):
                    break
        notes.append(" ".join([first.plain, *rest]))
    return notes


def test_a_gap_marks_the_row_it_touches_and_the_head_of_the_figure(tmp_path: Path) -> None:
    scene = cil_scene(ratio_with_a_step(tmp_path))
    # the join, the step that uses it and the leaves made before the tool (the step is added
    # by the helper to keep the join a gap)
    head = by_height(scene, r"INCOMPLETE · 3 gaps")
    assert head and "may leave out or misplace" in head[0]
    rows = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "gap-row"]
    assert len(rows) == 2  # one for the join and one for the step, each on its own row
    # the dashed row states the gap, so the step does not state it again
    assert not by_height(scene, r"INCOMPLETE · not modelled")
    kinds = [t.plain for t, _ in scene.texts() if "Pass 1" in t.plain]
    assert kinds


# ------------------------------------------------------------------ round 7, critic of M6

RATIO = (
    ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "config.ratio_joined.synthetic.toml"
)


def test_b5_the_join_is_a_dashed_gap_row_before_its_step(tmp_path: Path) -> None:
    scene = cil_scene(ratio_with_a_step(tmp_path))
    rows = [g for g, _, _ in scene.walk() if isinstance(g, Group) and g.role == "gap-row"]
    assert [r.data["key"] for r in rows] == ["join", "step"]  # the step is the one the helper adds
    rows = rows[:1]
    gap = next(b for t, b in scene.texts() if t.plain == "join · not modelled")
    step = next(b for t, b in scene.texts() if t.plain == "plan step 2.1")
    assert gap.y < step.y  # the gap comes before the step it touches
    from okasa.scene.primitives import Rect

    assert any(c.style.dash for c in rows[0].children if isinstance(c, Rect))
