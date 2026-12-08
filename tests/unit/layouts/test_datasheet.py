"""Layout ``datasheet``: the flow drawn as a chip."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.svg import to_svg
from okasa.layouts import get_layout, layouts_for
from okasa.provenance import PlanDocument
from okasa.scene.primitives import Group, Scene
from okasa.scene.primitives import Path as ScenePath
from okasa.semantics.fold import fold_groups
from okasa.spec.io import from_dict, load_spec
from okasa.testing import check_scene, check_svg
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples"
PLANS = {
    "cil": ROOT
    / "tests"
    / "fixtures"
    / "adapters"
    / "cil_regionalization"
    / "plan.inspect.synthetic.json",
    "dscim": ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
}
SPECS = {
    "cil": example_spec("aggregation"),
    "dscim": example_spec("damages"),
}
PINS = {"cil": (4, 1), "dscim": (6, 4)}


def _plan(name: str, mode: str | None = None) -> PlanDocument:
    plan = PlanDocument.from_json(PLANS[name].read_text(encoding="utf-8"))
    return plan.model_copy(update={"mode": mode}) if mode else plan


def _flow(name: str, mode: str | None = None, collapse: tuple[str, ...] = ()) -> dt.Flow:
    plan = _plan(name, mode)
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


def _texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def test_layout_is_registered() -> None:
    cls = get_layout("datasheet")
    assert cls.name == "datasheet"
    assert cls.supports == {"flow"}
    assert cls.tracks is False
    assert set(cls.option_defaults()) == {"width", "direction", "functions"}
    assert "datasheet" in layouts_for("flow")
    assert "datasheet" not in layouts_for("variants")


def test_option_direction_is_checked() -> None:
    with pytest.raises(ValueError, match="direction"):
        get_layout("datasheet")(direction="up")


@pytest.mark.parametrize("name", PLANS)
def test_pin_counts(name: str) -> None:
    scene = _flow(name).scene(layout="datasheet")
    check_scene(scene)
    pins = [g for g in _groups(scene, "node") if g.title and g.title.startswith("pin ")]
    plan = _plan(name)
    inputs = sum(len(s.outputs) for s in plan.steps if s.op == "load")
    outputs = {o.name for s in plan.steps for o in s.outputs} - {
        n for s in plan.steps for n in s.inputs
    }
    outputs -= {o.name for s in plan.steps if s.op == "load" for o in s.outputs}
    assert (inputs, len(outputs)) == PINS[name]
    assert len(pins) == sum(PINS[name])
    steps = {s.id for s in plan.steps if s.op != "load"}
    blocks = {g.node for g in _groups(scene, "node") if g.node in steps and not g.title}
    assert blocks == steps


def test_dscim_outputs_are_the_four_sinks() -> None:
    scene = _flow("dscim").scene(layout="datasheet")
    pins = [g for g in _groups(scene, "node") if g.title and g.title.startswith("pin ")]
    outputs = [g.node for g in pins][6:]
    assert sorted(o for o in outputs if o) == ["dffit", "scc", "udf", "usc"]


@pytest.mark.parametrize("name", PLANS)
@pytest.mark.parametrize("width", [None, 700])
def test_slash_count_is_the_number_of_dimensions(name: str, width: int | None) -> None:
    options = {"width": width} if width else {}
    scene = _flow(name).scene(layout="datasheet", detail="minimal", **options)
    plan = _plan(name)
    dims = {o.name: len(o.dims) for s in plan.steps for o in s.outputs}
    counts = sorted(
        int(t.plain)
        for t, _ in scene.texts()
        if t.family == "mono" and t.plain.isdigit() and t.size == 11.0 and int(t.plain) <= 9
    )
    assert counts  # every bus has one
    assert set(counts) <= set(dims.values())
    # every array that a reader takes has its count on a bus
    read = {n for s in plan.steps for n in s.inputs} | {
        o.name for s in plan.steps for o in s.outputs
    } - {n for s in plan.steps for n in s.inputs}
    for array in read:
        assert dims[array] in counts


def test_concept_has_no_size_and_no_date() -> None:
    scene = _flow("cil", mode="concept").scene(layout="datasheet")
    found = _texts(scene)
    assert any("DATE ?" in t for t in found)
    assert not any("2026-11-29" in t for t in found)
    assert not any("24,378" in t for t in found)
    assert not any("62 MB" in t for t in found)
    assert any(t.startswith("hierid ?") for t in found)
    assert not any(re.fullmatch(r"\d[\d,]*(×\d[\d,]*)+", t) for t in found)


def test_inspect_header_date_and_sizes() -> None:
    scene = _flow("cil").scene(layout="datasheet")
    found = _texts(scene)
    assert "REV 70c4ab5 · 2026-11-29" in " ".join(found)
    assert any(t.startswith("SYNTHETIC · cil_regionalization") for t in found)
    assert "24,378×80×2×1×" in found or any("24,378×80" in t for t in found)


def test_numbers_come_from_the_plan() -> None:
    scene = _flow("cil").scene(layout="datasheet")
    text = " ".join(_texts(scene))
    for number in ("24,378", "222", "62 MB", "195 kB", "16 B", "64 kB"):
        assert number in text
    plan = _plan("cil")
    allowed = {str(d.size) for s in plan.steps for o in s.outputs for d in o.dims}
    allowed |= {f"{d.size:,}" for s in plan.steps for o in s.outputs for d in o.dims if d.size}
    for t in _texts(scene):
        if re.fullmatch(r"\d[\d,]*(×\d[\d,]*)+", t.rstrip("×")):
            assert set(t.rstrip("×").split("×")) <= allowed


def test_minimal_drops_sizes_and_function_table() -> None:
    scene = _flow("cil").scene(layout="datasheet", detail="minimal")
    found = " ".join(_texts(scene))
    assert "24,378×80" not in found
    assert "SIZE" not in found
    assert "Function table" not in found


def test_functions_option_drops_the_function_table() -> None:
    scene = _flow("cil").scene(layout="datasheet", functions=False)
    found = _texts(scene)
    assert "Function table" not in found
    assert "Pin configuration" in found


@pytest.mark.parametrize("name", PLANS)
@pytest.mark.parametrize("direction", ["auto", "LR", "TB"])
def test_marks(name: str, direction: str) -> None:
    flow = _flow(name)
    scene = flow.scene(layout="datasheet", direction=direction)
    check_scene(scene)
    svg = to_svg(scene)
    check_svg(svg)
    assert "opacity" not in svg
    dashes = set(re.findall(r'stroke-dasharray="([^"]*)"', svg))
    assert dashes <= {"2 2"}
    for text, _ in scene.texts():
        assert text.size >= 11.0


def test_narrow_width_runs_top_to_bottom() -> None:
    scene = _flow("cil").scene(layout="datasheet", width=700)
    check_scene(scene, max_width=700)
    wide = _flow("cil").scene(layout="datasheet", direction="LR")
    pins = [g for g in _groups(scene, "node") if g.title and g.title.startswith("pin ")]
    assert pins
    assert scene.height > wide.height


def test_auto_turns_to_tb_when_too_wide() -> None:
    narrow = _flow("dscim").scene(layout="datasheet")
    forced = _flow("dscim").scene(layout="datasheet", direction="LR")
    assert narrow.width < forced.width


def test_every_array_a_step_reads_has_a_bus() -> None:
    scene = _flow("dscim").scene(layout="datasheet", direction="TB")
    plan = _plan("dscim")
    buses = {g.node for g in _groups(scene, "node") if g.title and not g.title.startswith("pin ")}
    read = {n for s in plan.steps for n in s.inputs}
    assert read <= buses


@pytest.mark.parametrize("name", PLANS)
def test_collapse_folds_a_group(name: str) -> None:
    scene = _flow(name, collapse=("2.0",)).scene(layout="datasheet")
    check_scene(scene)
    assert any(t.plain == "2.0" for t, _ in scene.texts())
    assert any("Folded: 2.0" in t for t in _texts(scene))


@pytest.mark.parametrize("name", SPECS)
@pytest.mark.parametrize("width", [None, 700])
def test_spec_only_plans_draw(name: str, width: int | None) -> None:
    flow = dt.Flow.from_spec(load_spec(SPECS[name]))
    options = {"width": width} if width else {}
    scene = flow.scene(layout="datasheet", **options)
    check_scene(scene)
    check_svg(to_svg(scene))
    found = _texts(scene)
    assert any("DATE ?" in t for t in found)


def _flow_spec(name: str) -> Scene:
    return dt.Flow.from_spec(load_spec(SPECS[name])).scene(layout="datasheet")


def _verticals(scene: Scene) -> list[tuple[float, float, float, int]]:
    out: list[tuple[float, float, float, int]] = []
    for n, path in enumerate(_walk(scene)):
        if not isinstance(path, ScenePath):
            continue
        pts = [tuple(map(float, m)) for m in re.findall(r"(-?[\d.]+),(-?[\d.]+)", path.d)]
        for (x0, y0), (x1, y1) in itertools.pairwise(pts):
            if abs(x0 - x1) < 0.01 and abs(y0 - y1) > 30:  # the stubs at the ports sit 10 apart
                out.append((x0, min(y0, y1), max(y0, y1), n))
    return out


def test_parallel_buses_keep_one_pitch() -> None:
    from okasa.layouts.datasheet import PITCH

    flow = dt.load(ROOT / "docs" / "tutorial" / "towns.yaml")
    assert isinstance(flow, dt.Flow)
    scene = flow.scene(layout="datasheet", mode="concept", width=700)
    buses = _groups(scene, "buses")
    assert buses
    runs = [r for g in buses for r in _verticals(g)]
    assert len(runs) > 4
    for a, b in itertools.combinations(runs, 2):
        if a[3] != b[3] and a[1] < b[2] - 1 and b[1] < a[2] - 1 and a[0] != b[0]:
            assert abs(a[0] - b[0]) >= PITCH - 0.01 or abs(a[0] - b[0]) < 0.01
