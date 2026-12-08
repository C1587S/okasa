"""The DSCIM adapter states completeness and the steps before the tool."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import AdapterError
from okasa.provenance import build_plan
from tests.unit.adapters.helpers import dscim_base, read_dscim


def _gaps(tmp: Path, run: dict[str, Any], call: dict[str, Any] | None) -> list[dict[str, Any]]:
    result = read_dscim(tmp, run, call)
    meta = result.flow.spec.meta["plan"]
    assert meta["complete"] is (not meta["gaps"])
    return list(meta["gaps"])


def _kinds(gaps: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [g for g in gaps if g["kind"] == kind]


def _without_producers(call: dict[str, Any]) -> dict[str, Any]:
    call = copy.deepcopy(call)
    call.pop("produced_by")
    return call


def test_the_synthetic_run_is_complete(tmp_path: Path) -> None:
    run, call = dscim_base()
    assert _gaps(tmp_path, run, call) == []


def test_every_input_without_a_producer_is_an_upstream_gap(tmp_path: Path) -> None:
    run, call = dscim_base()
    gaps = _gaps(tmp_path, run, _without_producers(call))
    assert {g["step"] for g in gaps} == {
        "sector_damages",
        "socioec",
        "econ",
        "gmst",
        "fair",
        "conversion",
    }
    assert {g["kind"] for g in gaps} == {"upstream"}


def test_a_producer_of_unknown_source_is_an_upstream_gap(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["produced_by"]["gmst"] = [{"title": "a rebasing script", "source": "unknown"}]
    (gap,) = _gaps(tmp_path, run, call)
    assert gap["kind"] == "upstream" and gap["step"] == "gmst" and "rebasing" in gap["text"]


def test_a_missing_call_file_leaves_the_run_unselected(tmp_path: Path) -> None:
    run, _ = dscim_base()
    gaps = _gaps(tmp_path, run, None)
    assert len(_kinds(gaps, "upstream")) == 6
    assert any("does not select the run" in g["text"] for g in _kinds(gaps, "not-modelled"))


@pytest.mark.parametrize(
    ("where", "key"),
    [
        ("call", "colour"),
        ("run", "extras"),
        ("paths", "elsewhere"),
        ("econdata", "other_ssp"),
        ("sector", "weights"),
        ("global_parameters", "tolerance"),
        ("climate", "gmst_extra_path"),
    ],
)
def test_an_unknown_key_is_a_gap(tmp_path: Path, where: str, key: str) -> None:
    run, call = dscim_base()
    if where == "call":
        call[key] = 1
    elif where == "run":
        run[key] = 1
    elif where == "sector":
        run["sectors"]["synthetic_sector"][key] = 1
    elif where == "climate":
        run["AR6_ssp_climate"][key] = "/synthetic/x"
    else:
        run[where][key] = 1
    gaps = _kinds(_gaps(tmp_path, run, call), "unknown-key")
    assert len(gaps) == 1 and key in gaps[0]["key"]


def test_a_subset_key_that_is_no_coordinate_is_a_gap_on_econ(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["subset_dict"]["scenario"] = ["SSP2"]
    (gap,) = _gaps(tmp_path, run, call)
    assert gap["kind"] == "unknown-key" and gap["step"] == "econ"


@pytest.mark.parametrize(
    ("edit", "key"),
    [
        (lambda run, call: call.update(menu_discs=[["adding_down", "euler_ramsey"]]), "menu_discs"),
        (lambda run, call: call.update(menu_discs=[["adding_up", "constant_x"]]), "menu_discs"),
        (
            lambda run, call: run["global_parameters"].update(fit_type="lasso"),
            "global_parameters.fit_type",
        ),
        (
            lambda run, call: run["global_parameters"].update(fair_aggregation=["ce", "trimmed"]),
            "global_parameters.fair_aggregation",
        ),
        (
            lambda run, call: run["global_parameters"].update(ext_method="linear"),
            "global_parameters.ext_method",
        ),
    ],
)
def test_a_value_the_adapter_does_not_know_is_an_unknown_op_gap(
    tmp_path: Path, edit: Any, key: str
) -> None:
    run, call = dscim_base()
    edit(run, call)
    gaps = _kinds(_gaps(tmp_path, run, call), "unknown-op")
    assert [g["key"] for g in gaps] == [key]


@pytest.mark.parametrize(
    ("edit", "step"),
    [
        (lambda run, call: call.update(order="damage_function"), "scc"),
        (lambda run, call: call.pop("order"), "scc"),
        (lambda run, call: call.update(fair_dims_list=[["simulation", "gas"]]), "md"),
        (lambda run, call: run["global_parameters"].update(fit_type="quantreg"), "scc"),
        (
            lambda run, call: run["global_parameters"].update(damage_function_path="/synthetic/df"),
            "fit",
        ),
        (lambda run, call: run["global_parameters"].update(clip_gmsl=True), "fit"),
        (lambda run, call: run["global_parameters"].update(fair_aggregation=[]), "md"),
        (
            lambda run, call: call.update(menu_discs=[["adding_up", "naive_ramsey"]]),
            "dfac",
        ),
        (
            lambda run, call: (
                call.update(masks=["synthetic_mask"]),
                run["AR6_ssp_climate"].update(ecs_mask_path="/synthetic/mask.nc4"),
            ),
            "fair_prep",
        ),
    ],
)
def test_a_feature_the_plan_cannot_draw_is_a_not_modelled_gap(
    tmp_path: Path, edit: Any, step: str
) -> None:
    run, call = dscim_base()
    edit(run, call)
    gaps = _gaps(tmp_path, run, call)
    assert {g["kind"] for g in gaps} == {"not-modelled"}
    assert step in {g["step"] for g in gaps}


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("menu_discs", [["adding_up", "euler_ramsey"], ["equity", "euler_ramsey"]]),
        ("pulse_years", []),
    ],
)
def test_a_choice_the_call_leaves_open_is_a_gap(tmp_path: Path, name: str, value: Any) -> None:
    run, call = dscim_base()
    call[name] = value
    gaps = _gaps(tmp_path, run, call)
    assert gaps and {g["kind"] for g in gaps} == {"not-modelled"}
    assert all(g["key"] == name for g in gaps)


def test_the_call_file_checks_its_producers(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["produced_by"]["weights"] = [{"title": "x"}]
    with pytest.raises(AdapterError, match="produced_by names weights"):
        read_dscim(tmp_path, run, call)
    _, call = dscim_base()
    call["produced_by"]["gmst"] = [{"by": "a script"}]
    with pytest.raises(AdapterError, match="has a title"):
        read_dscim(tmp_path, run, call)


def test_the_plan_carries_the_state_and_the_producers(tmp_path: Path) -> None:
    run, call = dscim_base()
    complete = build_plan(read_dscim(tmp_path, run, call))
    assert complete.complete is True and complete.gaps == []
    assert json.loads(complete.to_json())["format_version"] == 1
    assert all(s.produced_by for s in complete.steps if s.id in {"gmst", "fair", "econ"})
    plan = build_plan(read_dscim(tmp_path, run, _without_producers(call)))
    assert plan.complete is False and len(plan.gaps) == 6
    assert {g.step for g in plan.gaps} == {s.id for s in plan.steps if s.op == "load"} - {"reduced"}
    assert "incomplete, 6 gaps" in plan.text()


@pytest.mark.parametrize("layout", ["lanes", "graph", "metro", "datasheet"])
def test_an_incomplete_dscim_plan_is_marked_in_the_figures(tmp_path: Path, layout: str) -> None:
    import okasa

    run, call = dscim_base()
    result = read_dscim(tmp_path, run, _without_producers(call))
    svg = okasa.render_svg(result.flow.spec, layout=layout)
    text = svg if isinstance(svg, str) else svg.decode()
    assert "INCOMPLETE" in text


def test_an_incomplete_dscim_plan_is_marked_in_prov_and_the_crate(tmp_path: Path) -> None:
    from okasa.provenance.rocrate import rocrate_metadata

    run, call = dscim_base()
    plan = build_plan(read_dscim(tmp_path, run, _without_producers(call)))
    assert "Incomplete: the plan has 6 gaps" in json.dumps(rocrate_metadata(plan))
    pytest.importorskip("prov")
    from okasa.provenance.prov import to_prov

    tool = plan.tool.model_copy(update={"version": "0000000"})
    record = to_prov(plan.model_copy(update={"tool": tool})).serialize(format="json")
    assert "okasa:complete" in record and "upstream" in record


def test_keys_of_run_rff_get_a_note_and_no_gap(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["rffdata"] = {"socioec_output": "rff"}
    run["rff_climate"] = {"gmst_path": "g.csv"}
    run["paths"]["rff_results"] = "out"
    run["paths"]["rff_damage_function_library"] = "lib"
    result = read_dscim(tmp_path, run, call)
    meta = result.flow.spec.meta["plan"]
    assert meta["gaps"] == [] and meta["complete"] is True
    notes = " ".join(result.flow.spec.caveats)
    assert "rffdata, rff_climate, paths.rff_results, paths.rff_damage_function_library" in notes
    assert "menu_runs.py:136-167" in notes
    run["mystery"] = 1
    (tmp_path / "x").mkdir()
    (gap,) = _kinds(_gaps(tmp_path / "x", run, call), "unknown-key")
    assert gap["key"] == "mystery"


def test_the_gap_texts_say_no_more_than_the_code_shows(tmp_path: Path) -> None:
    run, call = dscim_base()
    run["global_parameters"]["fair_aggregation"] = []
    text = " ".join(g["text"] for g in _gaps(tmp_path, run, call))
    assert "The uncollapsed SCC, marginal damages and discount factors do." in text
    run, call = dscim_base()
    run["global_parameters"]["subset_dict"] = {"nowhere": [1]}
    (tmp_path / "s").mkdir()
    text = " ".join(g["text"] for g in _gaps(tmp_path / "s", run, call))
    assert "It cuts the damages if they hold that coordinate." in text
    assert "ignores it" not in text


def test_a_constant_type_is_not_said_to_fail(tmp_path: Path) -> None:
    run, call = dscim_base()
    call["menu_discs"] = [["risk_aversion", "constant"]]
    text = " ".join(g["text"] for g in _gaps(tmp_path, run, call))
    assert "has no constant branch (main_recipe.py:331-333, 1269-1343)" in text
    assert "not shown to finish" in text and "makes no factor array" not in text
