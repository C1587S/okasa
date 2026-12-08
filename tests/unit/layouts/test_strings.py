"""The strings layout: one wire per dimension."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import available_layouts, get_layout, layouts_for
from okasa.provenance import PlanDocument, plan, plan_for
from okasa.scene import Scene, dimflow
from okasa.scene.primitives import Group, Line
from okasa.testing import check_scene, check_svg
from tests.unit.adapter_paths import CIL, CIL_DIR, DSCIM, DSCIM_DIR, RUN_TIME
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
DIRS = {"cil": CIL_DIR, "dscim": DSCIM_DIR}
SPEC_NAMES = {"cil": "aggregation", "dscim": "damages"}
CONFIGS = {"cil": (CIL, "cil_regionalization"), "dscim": (DSCIM, "dscim")}
KINDS = ["cil", "dscim"]
WHICH = ["inspect", "run", "concept", "spec"]
COMBOS = [(n, w) for n in KINDS for w in WHICH if (n, w) != ("dscim", "spec")]


def load_plan(name: str, kind: str) -> PlanDocument:
    path = DIRS[name] / f"plan.{kind}.synthetic.json"
    return PlanDocument.model_validate_json(path.read_text(encoding="utf-8"))


def concept_plan(name: str) -> PlanDocument:
    config, adapter = CONFIGS[name]
    return plan(config, adapter=adapter, run_time=RUN_TIME)


def flow_with(name: str, document: PlanDocument | None) -> dt.Flow:
    spec = dt.load(example_spec(SPEC_NAMES[name])).spec
    assert isinstance(spec, dt.FlowSpec)
    flow = dt.Flow.from_spec(spec)
    return flow.bind_plan(document) if document is not None else flow


def plan_of(name: str, which: str) -> PlanDocument:
    if which == "concept":
        return concept_plan(name)
    if which == "spec":
        return plan_for(flow_with(name, None).model())
    return load_plan(name, which)


def scene_of(name: str, which: str, **options: Any) -> Scene:
    document = None if which == "spec" else plan_of(name, which)
    return flow_with(name, document).scene(layout="strings", **options)


def facts(scene: Scene) -> dict[str, Any]:
    return scene.meta["strings"]  # type: ignore[no-any-return]


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


# ------------------------------------------------------------------ registry


def test_registered_with_the_contract() -> None:
    cls = get_layout("strings")
    assert cls.supports == frozenset({"flow"})
    assert cls.tracks is False and not cls.faces and not cls.needs
    assert {"output": None, "pitch": 32}.items() <= cls.option_defaults().items()
    assert "strings" in available_layouts() and "strings" in layouts_for("flow")


def test_unknown_output_and_small_pitch_are_refused() -> None:
    with pytest.raises(ValueError, match="output"):
        scene_of("cil", "spec", output="nope")
    with pytest.raises(ValueError, match="pitch"):
        scene_of("cil", "spec", pitch=10)


# ------------------------------------------------------------------ structure


def test_cil_inspect_has_ten_wires_in_seven_rows_and_six_boxes() -> None:
    """The round 7 plan: the mean and the quantiles are two steps, the stack joins them, and
    the share of the weight basis reads the leaves. The spine takes the mean."""
    data = facts(scene_of("cil", "inspect"))
    assert data["rows"] == 7
    assert len(data["wires"]) == 10
    assert [b["number"] for b in data["boxes"]] == ["2.1", "2.2", "2.3", "3.1", "3.3", "3.5"]
    rows = {w["dim"]: w["row"] for w in data["wires"]}
    assert rows["target"] == rows["hierid"] and rows["window"] == rows["year"]
    assert rows["statistic"] == rows["batch"]
    sides = {s["array"]: s for b in data["boxes"] for s in b["sides"]}
    assert sides["hist"]["wires"] == "7 wires"
    assert sides["wts"]["dims"] == ["hierid", "target"]
    assert sides["smme"]["dims"] == ["gcm"]
    assert sides["stat_quantiles"]["wires"] == "6 wires"  # the quantiles join at the stack
    mean = next(b for b in data["boxes"] if b["number"] == "3.1")
    assert mean["runs"] == [[2, 2], [4, 4]], "3.1 is split on b and g with p between"
    assert mean["touched"] == ["batch", "gcm", "statistic"]


def test_dscim_inspect_has_twelve_rows() -> None:
    data = facts(scene_of("dscim", "inspect"))
    assert data["rows"] == 12
    rows = {w["dim"]: w["row"] for w in data["wires"]}
    assert rows["fair_aggregation"] == rows["simulation"]
    assert rows["weitzman_parameter"] == 11
    starts = {w["dim"]: w["start"] for w in data["wires"]}
    assert starts["discount_type"] == "4.1"
    assert starts["weitzman_parameter"] == "5.4"
    assert starts["fair_aggregation"] == "5.5"
    sides = [s["array"] for b in data["boxes"] if b["number"] == "5.5" for s in b["sides"]]
    assert sorted(sides) == ["c_pulse", "conversion", "dfc", "fair_prep"]


def _outputs_on_spine(document: PlanDocument, place: dimflow.Placement) -> list[Any]:
    arrays = {o.name: o for s in document.steps for o in s.outputs}
    out = []
    for k, step in enumerate(place.spine):
        if k + 1 < len(place.spine):
            nxt = dimflow.spine_input(document, place.spine[k + 1], place)
        else:
            nxt = place.output
        out.append(arrays[nxt] if nxt in arrays else step.outputs[0])
    return out


@pytest.mark.parametrize(("name", "which"), COMBOS)
def test_methods_check(name: str, which: str) -> None:
    """Wires on each side of a box are the plan's dimensions. A box touches what 3.6 says."""
    document = plan_of(name, which)
    data = facts(scene_of(name, which))
    place = dimflow.place(document)
    outs = _outputs_on_spine(document, place)
    for b in data["boxes"]:
        step = next(s for s in place.spine if s.number == b["number"])
        k = place.spine.index(step)
        assert set(b["after"]) == {d.name for d in outs[k].dims}
        if k:
            assert set(b["before"]) == {d.name for d in outs[k - 1].dims}
        entries = dimflow.changes(step, document, spine=place)
        wanted = {c.dim for c in entries if c.dim and c.kind != "none"}
        wanted |= {c.into for c in entries if c.into}
        assert wanted <= set(b["touched"]), b["number"]
        assert set(b["touched"]) <= set(b["before"]) | set(b["after"])
        joins = {c.dim for c in entries if c.kind == "joins"}
        assert joins <= set(b["touched"])


@pytest.mark.parametrize("name", KINDS)
def test_concept_and_inspect_give_the_same_wires_and_boxes(name: str) -> None:
    a, b = facts(scene_of(name, "inspect")), facts(scene_of(name, "concept"))
    for key in ("rows", "wires", "drawn", "not_drawn", "off"):
        assert a[key] == b[key], key
    for x, y in zip(a["boxes"], b["boxes"], strict=True):  # words of a resize exist in inspect only
        assert {**x, "changes": 0} == {**y, "changes": 0}, x["number"]


@pytest.mark.parametrize(("name", "which"), COMBOS)
def test_rows_never_swap(name: str, which: str) -> None:
    """A dimension keeps its row. Wires of one row never overlap along the flow."""
    data = facts(scene_of(name, which))
    numbers = [b["number"] for b in data["boxes"]]

    def pos(n: str | None, none: int) -> int:
        return none if n is None else numbers.index(n)

    by_row: dict[int, list[dict[str, Any]]] = {}
    for w in data["wires"]:
        by_row.setdefault(w["row"], []).append(w)
    for wires in by_row.values():
        spans = sorted((pos(w["start"], -1), pos(w["end"], 10**6)) for w in wires)
        assert all(a[1] <= b[0] for a, b in itertools.pairwise(spans))
    assert len({w["dim"] for w in data["wires"]}) == len(
        {(w["dim"], w["row"]) for w in data["wires"]}
    ), "a dimension never changes row"


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("which", WHICH)
def test_every_output_is_drawn_or_named_in_the_footer(name: str, which: str) -> None:
    scene = scene_of(name, which)
    data = facts(scene)
    footer_text = " ".join(texts(scene))
    for step in plan_of(name, which).steps:
        for o in step.outputs:
            named = f"{o.name} ({step.number})" in footer_text
            assert o.name in data["drawn"] or named, (o.name, step.number)


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("which", WHICH)
def test_all_four_plans_render_and_fall_back_at_700(name: str, which: str) -> None:
    for detail in ("full", "minimal"):
        scene = scene_of(name, which, detail=detail)
        check_scene(scene)
        check_svg(to_svg(scene))
    narrow = scene_of(name, which, width=700)
    check_scene(narrow, max_width=700)
    assert facts(narrow)["direction"] == "TB"
    assert facts(scene_of(name, which))["direction"] == "LR"
    assert to_svg(narrow) == to_svg(scene_of(name, which, width=700))


# ------------------------------------------------------------------ marks


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("width", [None, 700])
def test_text_size_dashes_and_opacity(name: str, width: int | None) -> None:
    scene = scene_of(name, "inspect", width=width)
    assert all(t.size >= 11 for t, _ in scene.texts())
    svg = to_svg(scene)
    assert "opacity" not in svg
    assert set(re.findall(r'stroke-dasharray="([^"]*)"', svg)) <= {"2 2"}


def test_minimal_has_no_sizes_and_no_step_numbers_on_side_boxes() -> None:
    minimal = texts(scene_of("cil", "inspect", detail="minimal"))
    assert "24,378" not in minimal and " · 1.2" not in minimal
    full = texts(scene_of("cil", "inspect"))
    assert "24,378" in full and " · 1.2" in full


def test_concept_legend_prints_unknown_sizes() -> None:
    found = texts(scene_of("cil", "concept"))
    assert "24,378" not in found and "?" in found


def test_legend_prints_every_size_of_a_dimension() -> None:
    assert "82, 90, 281, 283" in texts(scene_of("dscim", "inspect"))


def test_pitch_option_sets_the_distance_between_wires() -> None:
    assert facts(scene_of("cil", "inspect", pitch=40))["pitch"] == 40.0


# ------------------------------------------------------------------ the fix pass


def _rows(data: dict[str, Any]) -> dict[str, int]:
    return {w["dim"]: w["row"] for w in data["wires"]}


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("which", WHICH)
@pytest.mark.parametrize("width", [None, 700])
def test_every_connector_ends_on_a_piece_that_holds_one_of_its_wires(
    name: str, which: str, width: int | None
) -> None:
    data = facts(scene_of(name, which, width=width))
    rows = _rows(data)
    for b in data["boxes"]:
        for s in b["sides"]:
            known = [rows[d] for d in s["dims"] if d in rows]
            a, z = b["runs"][s["run"]]
            if known:
                assert any(a <= r <= z for r in known), (b["number"], s["array"])
        assert 0 <= b["symbol_run"] < len(b["runs"])


def test_cil_omega_enters_the_piece_that_holds_g_not_b() -> None:
    data = facts(scene_of("cil", "inspect"))
    rows = _rows(data)
    box = next(b for b in data["boxes"] if b["number"] == "3.1")
    side = next(s for s in box["sides"] if s["array"] == "smme")
    assert box["runs"][side["run"]] == [rows["gcm"], rows["gcm"]]


def test_dscim_side_inputs_enter_the_piece_that_holds_their_wires() -> None:
    data = facts(scene_of("dscim", "inspect"))
    rows = _rows(data)
    seen = 0
    for box in data["boxes"]:
        for side in box["sides"]:
            if side["array"] in ("socioec", "fair_prep") and len(box["runs"]) > 1:
                seen += 1
                a, z = box["runs"][side["run"]]
                assert any(a <= rows[d] <= z for d in side["dims"]), box["number"]
                assert side["run"] == len(box["runs"]) - 1, "the larger piece, not the first"
    assert seen >= 2


def test_the_symbol_sits_in_the_piece_with_the_changed_wires() -> None:
    data = facts(scene_of("dscim", "inspect"))
    rows = _rows(data)
    box = next(b for b in data["boxes"] if b["number"] == "2.1")
    a, z = box["runs"][box["symbol_run"]]
    assert a <= rows["batch"] <= z, "R_b is drawn on the batch piece"
    assert len(box["runs"]) == 2


def test_connectors_are_whole_and_crossed_wires_are_drawn_over_a_halo() -> None:
    svg = to_svg(scene_of("dscim", "inspect"))
    assert set(re.findall(r'stroke-dasharray="([^"]*)"', svg)) <= {"2 2"}
    assert "crossings" in svg


def test_other_outputs_of_a_step_leave_as_stubs() -> None:
    data = facts(scene_of("dscim", "inspect"))
    stubs = {s["array"] for b in data["boxes"] for s in b["sides"] if s["out"]}
    assert {"dffit", "c_pulse"} <= stubs
    assert "dffit" in data["drawn"]


def test_spec_only_legend_marks_inferred_roles_and_unknown_sizes() -> None:
    """The spec states no role: each one is inferred from the name, and the key says so."""
    found = texts(scene_of("dscim", "spec"))
    roles = [t for t in found if t.endswith(", inferred")]
    assert roles and "other" not in found
    assert "?" in found  # a size the spec does not fix
    note = "A name alone: the spec states no role and no size for that wire."
    assert note not in found  # every wire has a role


def _thin_lines(scene: Scene) -> list[tuple[float, float, float, float]]:
    """Lines thinner than a wire, outside the crossings group, with the offset applied."""
    found: list[tuple[float, float, float, float]] = []

    def visit(items: Any, dx: float, dy: float) -> None:
        for item in items:
            if isinstance(item, Group):
                if item.role != "crossings":
                    visit(item.children, dx + item.dx, dy + item.dy)
            elif isinstance(item, Line) and item.style.stroke_width < 2.0:
                found.append((item.x1 + dx, item.y1 + dy, item.x2 + dx, item.y2 + dy))

    visit(scene.children, 0.0, 0.0)
    return found


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("which", ["inspect", "spec"])
@pytest.mark.parametrize("width", [None, 700])
def test_no_joiner_or_leader_is_split(name: str, which: str, width: int | None) -> None:
    lines = _thin_lines(scene_of(name, which, width=width))
    for i, a in enumerate(lines):
        for b in lines[i + 1 :]:
            for axis in (0, 1):  # a vertical pair shares x, a horizontal pair shares y
                same = abs(a[axis] - a[axis + 2]) < 0.01 and abs(b[axis] - b[axis + 2]) < 0.01
                if not same or abs(a[axis] - b[axis]) > 0.01:
                    continue
                other = 1 - axis
                a_lo, a_hi = sorted((a[other], a[other + 2]))
                b_lo, b_hi = sorted((b[other], b[other + 2]))
                gap = max(a_lo, b_lo) - min(a_hi, b_hi)
                assert not 0.0 < gap <= 14.0, f"{a} and {b} are one line split by a gap"


def test_a_box_touches_the_wires_it_changes_or_joins_and_no_stub_wires() -> None:
    data = facts(scene_of("dscim", "inspect"))
    box = next(b for b in data["boxes"] if b["number"] == "5.4")
    gc = ["ssp", "model", "year", "discount_type"]
    assert sorted(box["touched"]) == sorted([*gc, "weitzman_parameter"])
    for stub_only in ("gas", "simulation", "emission_scenario"):
        assert stub_only not in box["touched"]


def test_a_stub_is_labelled_as_its_side_box_is() -> None:
    svg = to_svg(scene_of("dscim", "inspect"))
    assert "c_pulse" not in svg
    assert "pulse" in svg


def test_spec_only_legend_prints_a_stated_role_plain_and_an_inferred_one_marked() -> None:
    found = texts(scene_of("cil", "spec"))
    assert "other" not in found
    assert "spatial, inferred" in found
