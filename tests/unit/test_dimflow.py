"""The shared placement and plan reading of the dimension-flow layouts."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import PlanDocument, plan, plan_for
from okasa.provenance.model import Output
from okasa.render import resolve_document
from okasa.scene import dimflow
from okasa.spec.io import load_spec
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
RUN_TIME = "2026-11-29T06:00:00Z"
CASES = {
    "cil": (
        ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml",
        "cil_regionalization",
        ROOT
        / "tests"
        / "fixtures"
        / "adapters"
        / "cil_regionalization"
        / "plan.inspect.synthetic.json",
    ),
    "dscim": (
        ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml",
        "dscim",
        ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "plan.inspect.synthetic.json",
    ),
}
SPEC_SPINES = {
    "cil": ["1.4", "3.1", "3.2", "4.1"],
    "dscim": ["1.1", "2.1", "3.4", "4.1", "4.2", "5.2", "5.3", "5.4", "6.6"],
}
SPINES = {
    "cil": ["1.1", "2.1", "2.2", "2.3", "3.1", "3.3", "3.5"],
    "dscim": ["1.1", "2.1", "3.3", "4.1", "5.3", "5.4", "5.5", "6.5"],
}


@pytest.fixture(scope="module", params=["concept", "inspect"])
def mode(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture(scope="module")
def plans() -> dict[tuple[str, str], PlanDocument]:
    out: dict[tuple[str, str], PlanDocument] = {}
    for name, (config, adapter, inspected) in CASES.items():
        out[(name, "concept")] = plan(config, adapter=adapter, run_time=RUN_TIME)
        out[(name, "inspect")] = PlanDocument.from_json(inspected.read_text(encoding="utf-8"))
        run = inspected.with_name("plan.run.synthetic.json")
        out[(name, "run")] = PlanDocument.from_json(run.read_text(encoding="utf-8"))
        spec = example_spec("aggregation" if name == "cil" else "damages")
        out[(name, "spec")] = plan_for(resolve_document(load_spec(spec)))
    return out


def numbers(steps: object) -> list[str]:
    return [s.number for s in steps]  # type: ignore[attr-defined]


def kinds(plan_: PlanDocument, number: str) -> list[tuple[str, str | None]]:
    step = next(s for s in plan_.steps if s.number == number)
    return [(c.kind, c.dim) for c in dimflow.changes(step, plan_)]


def words(plan_: PlanDocument, number: str) -> list[str]:
    step = next(s for s in plan_.steps if s.number == number)
    return [c.words for c in dimflow.changes(step, plan_)]


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_spine(plans: dict, name: str, mode: str) -> None:
    assert numbers(dimflow.spine(plans[(name, mode)])) == SPINES[name]


def test_spine_of_another_output(plans: dict) -> None:
    p = plans[("dscim", "inspect")]
    assert numbers(dimflow.spine(p, "dfac")) == ["1.1", "2.1", "3.3", "4.1", "5.3", "5.4", "6.1"]
    assert dimflow.spine(p, "nothing") == []


def test_spine_tie_goes_to_lowest_numbers(plans: dict) -> None:
    p = plans[("dscim", "inspect")]
    # 6.5 reads 5.5 and 6.1, both at the end of paths of 7 steps. 5.5 is lower.
    assert numbers(dimflow.spine(p))[-2] == "5.5"
    # 2.1 reads 1.1 and 1.2. 1.1 is lower.
    assert numbers(dimflow.spine(p))[0] == "1.1"


def test_dscim_feeders_sit_next_to_the_spine(plans: dict, mode: str) -> None:
    p = plans[("dscim", mode)]
    place = dimflow.place(p)
    col = {s.number: place.column[s.id] for s in p.steps}
    assert [col[n] for n in SPINES["dscim"]] == list(range(8))
    assert col["5.1"] == 2 and col["5.2"] == 3
    assert col["3.2"] == 2


def test_spine_is_row_zero_and_cells_are_unique(plans: dict, mode: str) -> None:
    for name in CASES:
        p = plans[(name, mode)]
        place = dimflow.place(p)
        assert all(place.row[s.id] == 0 for s in place.spine)
        spots = [place.at(s) for s in p.steps]
        assert len(set(spots)) == len(spots)
        rest = [place.row[s.id] for s in p.steps if s not in place.spine]
        assert all(r != 0 for r in rest)
        assert set(rest) <= {1, -1, 2, -2, 3, -3, 4, -4}


def test_first_fit_rows_cil(plans: dict) -> None:
    p = plans[("cil", "inspect")]
    place = dimflow.place(p)
    row = {s.number: place.row[s.id] for s in p.steps}
    col = {s.number: place.column[s.id] for s in p.steps}
    # 1.2 hist feeds 2.1 (column 1): column 0. 1.3 wts feeds 2.2 (column 2): column 1.
    assert (col["1.2"], col["1.3"], col["1.4"]) == (0, 1, 3)
    assert (row["1.2"], row["1.3"], row["1.4"]) == (1, 1, 1)


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_concept_and_inspect_place_alike(plans: dict, name: str) -> None:
    a = dimflow.place(plans[(name, "concept")])
    b = dimflow.place(plans[(name, "inspect")])
    assert numbers(a.spine) == numbers(b.spine)
    assert a.column == b.column and a.row == b.row and a.side == b.side


@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_change_kinds_agree_between_modes(plans: dict, name: str) -> None:
    for step in plans[(name, "concept")].steps:
        a = [(c.kind, c.dim) for c in dimflow.changes(step, plans[(name, "concept")])]
        other = plans[(name, "inspect")].step(step.id)
        b = [(c.kind, c.dim) for c in dimflow.changes(other, plans[(name, "inspect")])]
        # Only inspect can see a size change that no transform states.
        assert a == [e for e in b if e[0] != "resized"], step.number


def test_side_inputs(plans: dict, mode: str) -> None:
    p = plans[("cil", mode)]
    line = dimflow.spine(p)
    side = dimflow.side_inputs(p, line)
    by = {s.number: side[s.id] for s in line}
    assert by == {
        "1.1": [],
        "2.1": ["hist"],
        "2.2": ["wts"],
        "2.3": [],
        "3.1": ["smme"],
        "3.3": ["stat_quantiles"],
        "3.5": ["share"],
    }
    d = plans[("dscim", mode)]
    dside = dimflow.side_inputs(d, dimflow.spine(d))
    by = {s.number: dside[s.id] for s in dimflow.spine(d)}
    assert by["3.3"] == ["econ", "gmst"]
    assert by["4.1"] == ["gc"]
    assert by["5.3"] == ["fair_prep"]
    assert by["5.5"] == ["fair_prep", "dfc", "conversion"]
    assert by["6.5"] == ["dfac"]


def test_changes_cil_every_spine_step(plans: dict, mode: str) -> None:
    p = plans[("cil", mode)]
    assert dimflow.changes(p.step("tree"), p) == []
    assert kinds(p, "2.1") == [("none", None)]
    assert words(p, "2.1") == ["no change"]
    assert kinds(p, "2.2") == [("replaced", "hierid")]
    assert words(p, "2.2") == ["hierid → target"]
    assert kinds(p, "2.3") == [("replaced", "year")]
    assert words(p, "2.3") == ["year → window"]
    assert kinds(p, "3.1") == [
        ("removed", "batch"),
        ("removed", "gcm"),
        ("introduced", "statistic"),
    ]
    assert words(p, "3.1") == ["− batch", "− gcm", "+ statistic"]
    # the quantile sibling and the step that stacks the rows
    assert kinds(p, "3.2") == kinds(p, "3.1")
    assert kinds(p, "3.3") == [("subset", "statistic")]
    # the share reads the window means and drops the two tree levels they still carry
    assert kinds(p, "3.4") == [("removed", "batch"), ("removed", "gcm")]
    # the step that lays the share on the rows holds the same dimensions
    assert kinds(p, "3.5") == [("none", None)]


def test_changes_carry_sizes_only_when_the_plan_has_them(plans: dict) -> None:
    c = plans[("cil", "concept")]
    i = plans[("cil", "inspect")]

    def sizes(p: PlanDocument, n: str) -> list[int | None]:
        step = next(s for s in p.steps if s.number == n)
        return [e.size for e in dimflow.changes(step, p)]

    assert sizes(c, "2.2") == [None] and sizes(c, "3.1") == [None, None, None]
    assert sizes(i, "2.2") == [222] and sizes(i, "2.3") == [3]
    assert sizes(i, "3.1") == [None, None, 1]  # the mean step writes one statistic
    assert sizes(i, "3.2") == [None, None, 5]  # the quantile step writes the others
    assert sizes(i, "3.3") == [6]  # the stack keeps all six


def test_changes_dscim_steps(plans: dict, mode: str) -> None:
    p = plans[("dscim", mode)]
    # dfpts keeps the years pulse − 2 to 2099 of the 90 in the files
    assert kinds(p, "3.3") == [("removed", "region"), ("subset", "year")]
    assert words(p, "3.3") == ["− region", "⊂ year"]
    assert kinds(p, "5.5") == [("removed", "simulation"), ("introduced", "fair_aggregation")]
    assert words(p, "5.5") == ["− simulation", "+ fair_aggregation"]
    assert kinds(p, "6.5") == [("removed", "year")]
    assert kinds(p, "5.3") == [
        ("joins", "gas"),
        ("joins", "simulation"),
        ("joins", "emission_scenario"),
        ("none", None),
    ]
    assert not dimflow.has_change(dimflow.changes(p.step("dam_fair"), p))


def test_changes_dscim_5_2(plans: dict) -> None:
    c = plans[("dscim", "concept")]
    i = plans[("dscim", "inspect")]
    assert kinds(c, "5.2") == [
        ("subset", "gas"),
        ("subset", "emission_scenario"),
        ("subset", "year"),
        ("chosen", "pulse_year"),
    ]
    assert kinds(i, "5.2") == kinds(c, "5.2")
    got = dimflow.changes(i.step("fair_prep"), i)
    assert [e.words for e in got] == ["⊂ gas", "⊂ emission_scenario", "⊂ year", "− pulse_year"]
    year = got[2]
    assert year.size == 281  # 2020 to 2300, simple_storage.py:122, 164
    assert got[0].size == 1 and got[1].size == 2
    assert dimflow.changes(c.step("fair_prep"), c)[0].size is None


def test_rename_and_reduced_words() -> None:
    from okasa.provenance.model import DimSize, Step, Transform

    def out(dims: list[tuple[str, int]]) -> list[Output]:
        return [Output(name="b", dims=[DimSize(name=n, size=s) for n, s in dims])]

    src = Step(
        id="a", number="1.1", group=1, op="load", title="a", outputs=out([("t", 5), ("k", 2)])
    )
    src = src.model_copy(update={"outputs": [src.outputs[0].model_copy(update={"name": "a"})]})
    step = Step(
        id="b",
        number="2.1",
        group=2,
        op="reduce",
        title="b",
        inputs=["a"],
        outputs=out([("t", 5), ("k", 1)]),
        transform=[Transform(dim="k", kind="reduce")],
    )
    doc = PlanDocument.model_construct(steps=[src, step])
    got = dimflow.changes(step, doc)  # type: ignore[arg-type]
    assert [(e.kind, e.words) for e in got] == [("reduced", "↓ k")]


def test_cells_and_variables(plans: dict) -> None:
    c = plans[("cil", "inspect")]
    wts = c.step("wts").outputs[0]
    tree = c.step("tree").outputs[0]
    assert dimflow.cells(wts) == 24378
    assert dimflow.cells(tree) == 24378 * 80 * 2 * 1 * 2 * 2 * 1
    concept = plans[("cil", "concept")].step("tree").outputs[0]
    assert dimflow.cells(concept) is None
    d = plans[("dscim", "inspect")]
    assert dimflow.variables(d.step("econ").outputs[0]) == ["Y", "L"]
    assert dimflow.variables(d.step("fit").outputs[1]) == ["f(z, β)"]
    assert dimflow.variables(d.step("global_damages").outputs[0]) == []
    assert dimflow.cells(d.step("gmst").outputs[0]) == 540
    assert dimflow.cells(d.step("fair").outputs[0]) is None  # pulse_year has no size


def test_shape_text(plans: dict) -> None:
    c = plans[("cil", "inspect")]
    assert dimflow.shape_text(c.step("tree").outputs[0], "inspect") == (
        "hierid 24,378 × year 80 × batch 2 × rcp 1 × gcm 2 × iam 2 × ssp 1"
    )
    wts = c.step("wts").outputs[0]
    assert dimflow.shape_text(wts, "inspect", table=True) == (
        "hierid 24,378 × target 222 · 24,378 rows"
    )
    assert dimflow.shape_text(wts, "inspect") == "hierid 24,378 × target 222"
    concept = plans[("cil", "concept")].step("wts").outputs[0]
    assert dimflow.shape_text(concept, "concept", table=True) == "hierid ? × target ?"
    fair = plans[("dscim", "inspect")].step("fair").outputs[0]
    assert dimflow.shape_text(fair, "inspect").endswith("year 301 × pulse_year ?")


def test_labels_and_legend_sizes(plans: dict) -> None:
    d = plans[("dscim", "inspect")]
    assert dimflow.array_label(d.step("econ").outputs[0]) == ("Y, L", True)
    assert dimflow.array_label(d.step("fair_prep").outputs[0]) == ("fair_prep", False)
    sizes = dimflow.dim_sizes(d)
    assert sizes["year"] == [82, 90, 281, 283, 301]
    assert sizes["fair_aggregation"] == [1, 3]
    assert sizes["pulse_year"] == [None]
    assert dimflow.dim_sizes(d, ["fair"])["year"] == [301]


# ------------------------------------------------- four plan kinds (3.1)

KINDS = ["concept", "inspect", "run", "spec"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_every_function_works_on_all_four_plan_kinds(plans: dict, name: str, kind: str) -> None:
    p = plans[(name, kind)]
    placed = dimflow.place(p)
    assert dimflow.place(p, placed.output).spine == placed.spine
    for step in p.steps:
        placed.at(step)
        dimflow.changes(step, p)
        dimflow.changes(step, p, spine=placed)
        dimflow.spine_input(p, step, placed)
        for output in step.outputs:
            dimflow.cells(output)
            dimflow.shape_text(output, p.mode)
            dimflow.shape_lines(output, p.mode, 40)
            dimflow.array_label(output)
            dimflow.bytes_text(output.bytes)
    dimflow.dim_sizes(p)
    dimflow.external_note(p)


@pytest.mark.parametrize("kind", ["concept", "inspect", "run"])
@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_adapter_plans_have_no_sets_or_external_inputs(plans: dict, name: str, kind: str) -> None:
    p = plans[(name, kind)]
    assert dimflow.alternatives(p) == []
    assert dimflow.external_inputs(p) == []
    assert dimflow.external_note(p) is None


@pytest.mark.parametrize("kind", ["concept", "inspect", "run"])
@pytest.mark.parametrize("name", ["cil", "dscim"])
def test_pinned_spines_of_adapter_plans(plans: dict, name: str, kind: str) -> None:
    assert numbers(dimflow.spine(plans[(name, kind)])) == SPINES[name]


def test_output_off_main_path_uses_the_fallback(plans: dict) -> None:
    p = plans[("dscim", "inspect")]
    assert numbers(dimflow.spine(p, "umd"))[-1] == "6.2"
    assert numbers(dimflow.spine(p, "dfc")) == ["1.1", "2.1", "3.3", "4.1"]
    assert numbers(dimflow.spine(p, "mdo")) == ["1.1", "2.1", "3.3", "4.1", "5.3", "5.4", "5.5"]


SPEC_SETS = {
    "cil": [("one of 3.2, 3.3, 3.4", "3.2")],
    "dscim": [
        ("one of 3.4, 3.5, 3.6", "3.4"),
        ("one of 6.1, 6.2, 6.3", "6.1"),
        ("one of 6.6, 6.7", "6.6"),
    ],
}


# ------------------------------------------------------- columns (3.5)

DSCIM_GRID = {
    "1.1": (0, 0), "1.2": (0, 1), "1.3": (0, -1), "1.4": (1, 1), "1.5": (5, 1),
    "2.1": (1, 0), "3.1": (1, -1), "3.2": (2, 1), "3.3": (2, 0), "4.1": (3, 0),
    "5.1": (2, -1), "5.2": (3, 1), "5.3": (4, 0), "5.4": (5, 0), "5.5": (6, 0),
    "6.1": (6, 1), "6.2": (6, -1), "6.3": (6, 2), "6.4": (7, 1), "6.5": (7, 0),
}  # fmt: skip
CIL_GRID = {
    "1.1": (0, 0), "1.2": (0, 1), "1.3": (1, 1), "1.4": (3, 1),
    "2.1": (1, 0), "2.2": (2, 0), "2.3": (3, 0), "3.1": (4, 0), "3.2": (4, 1), "3.3": (5, 0),
    "3.4": (5, 1), "3.5": (6, 0),
}  # fmt: skip


@pytest.mark.parametrize("kind", ["concept", "inspect", "run"])
def test_grid_of_adapter_plans(plans: dict, kind: str) -> None:
    for name, grid in (("dscim", DSCIM_GRID), ("cil", CIL_GRID)):
        p = plans[(name, kind)]
        placed = dimflow.place(p)
        assert {s.number: placed.at(s) for s in p.steps} == grid


def test_sink_column_uses_ranks_not_moved_columns(plans: dict) -> None:
    p = plans[("dscim", "inspect")]
    col = {s.number: dimflow.place(p).column[s.id] for s in p.steps}
    # 6.2 feeds the sink 6.4. The sink sits one past the rank of 6.2, which is 6.
    assert col["6.2"] == 6 and col["6.4"] == 7 and col["6.3"] == 6


# -------------------------------------------------- spine input and joins (3.6)


def test_spine_input(plans: dict) -> None:
    d = plans[("dscim", "inspect")]
    placed = dimflow.place(d)
    got = {s.number: dimflow.spine_input(d, s, placed) for s in placed.spine}
    assert got == {
        "1.1": None,
        "2.1": "sector_damages",
        "3.3": "reduced",
        "4.1": "dfpts",
        "5.3": "dfc",
        "5.4": "dam_fair",
        "5.5": "c_ctl",
        "6.5": "mdo",
    }
    assert dimflow.spine_input(d, d.step("dfac"), placed) is None  # off the spine


def test_joins_are_measured_against_the_spine_input(plans: dict, mode: str) -> None:
    p = plans[("dscim", mode)]
    # 5.3 reads fair_prep first and dfc second. dfc is the spine input.
    assert p.step("dam_fair").inputs[0] == "fair_prep"
    assert kinds(p, "5.3") == [
        ("joins", "gas"),
        ("joins", "simulation"),
        ("joins", "emission_scenario"),
        ("none", None),
    ]
    # gc brings no new dimension. It has 283 years, the code keeps the 281 from the pulse year
    assert kinds(p, "5.4") == [("subset", "year"), ("introduced", "weitzman_parameter")]
    # Off the spine, inputs[0] stays the reference.
    # inspect mode also sees year grow from 82 to 283 (the extrapolation to ext_end_year)
    grow = [("resized", "year")] if mode == "inspect" else []
    assert kinds(p, "3.2") == [*grow, ("removed", "region"), ("introduced", "discount_type")]
    placed = dimflow.place(p)
    assert [(c.kind, c.dim) for c in dimflow.changes(p.step("dam_fair"), p, spine=placed)] == (
        kinds(p, "5.3")
    )
    assert [
        (c.kind, c.dim) for c in dimflow.changes(p.step("dam_fair"), p, spine=placed.spine)
    ] == (kinds(p, "5.3"))


def test_reference_changes_with_the_spine_it_is_given(plans: dict) -> None:
    p = plans[("dscim", "inspect")]
    step = p.step("dam_fair")
    off = [(c.kind, c.dim) for c in dimflow.changes(step, p, spine=[])]
    assert off == [("joins", "ssp"), ("joins", "model"), ("joins", "discount_type"), ("none", None)]


def test_changes_dscim_5_2_in_both_modes(plans: dict, mode: str) -> None:
    p = plans[("dscim", mode)]
    got = dimflow.changes(p.step("fair_prep"), p)
    assert [e.words for e in got] == ["⊂ gas", "⊂ emission_scenario", "⊂ year", "− pulse_year"]
    assert [e.kind for e in got] == ["subset", "subset", "subset", "chosen"]


# --------------------------------------------------------- counts (3.7)


def test_shape_lines_wrap_only_after_a_times_sign(plans: dict) -> None:
    tree = plans[("cil", "inspect")].step("tree").outputs[0]
    full = dimflow.shape_text(tree, "inspect")
    lines = dimflow.shape_lines(tree, "inspect", 30)
    assert all(line.endswith(" ×") for line in lines[:-1])
    assert not lines[-1].endswith(" ×")
    assert " ".join(lines) == full
    assert dimflow.shape_lines(tree, "inspect", 1000) == [full]
    wts = plans[("cil", "inspect")].step("wts").outputs[0]
    assert dimflow.shape_lines(wts, "inspect", 80, table=True) == [
        "hierid 24,378 × target 222 · 24,378 rows"
    ]
    concept = plans[("cil", "concept")].step("tree").outputs[0]
    assert dimflow.shape_lines(concept, "concept", 1000)[0].startswith("hierid ? × year ? ×")


def test_bytes_and_variables_text(plans: dict) -> None:
    assert dimflow.bytes_text(None) == "?"
    assert dimflow.bytes_text(62_000_000) == "62 MB"
    assert dimflow.bytes_text(195_000) == "195 kB"
    d = plans[("dscim", "inspect")]
    assert dimflow.variables_text(d.step("econ").outputs[0]) == "2 variables"
    assert dimflow.variables_text(d.step("fit").outputs[1]) == ""
    assert dimflow.variables_text(d.step("global_damages").outputs[0]) == ""
