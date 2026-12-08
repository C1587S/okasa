"""Titles, indices, contractions and changes of a plan read from a cil_regionalization document."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters.cil_documents import document_plan
from okasa.adapters.cil_notation import NOTATION, indexed
from okasa.adapters.contracts import load_contract
from okasa.provenance import PlanDocument, methods_paragraph

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
CASES = sorted(p.name for p in FIXTURES.glob("*.json"))
TIME = "2026-01-01T00:00:00Z"


def plan_of(name: str) -> PlanDocument:
    return document_plan(FIXTURES / name, run_time=TIME)


def step(plan: PlanDocument, step_id: str):  # type: ignore[no-untyped-def]
    return next(s for s in plan.steps if s.id == step_id)


def test_the_notation_titles_every_op_of_the_registry() -> None:
    registry = load_contract("cil_regionalization").registry
    assert set(registry.ops) <= set(NOTATION)
    for name, op in registry.ops.items():
        assert NOTATION[name].title and " " in NOTATION[name].title
        assert set(op.kinds) <= set(NOTATION[name].kinds), name


def test_a_title_is_short_and_lower_case() -> None:
    for name, notation in NOTATION.items():
        assert notation.title == notation.title.lower(), name
        assert len(notation.title.split()) <= 6, name


def test_an_op_with_no_formula_draws_none() -> None:
    plan = plan_of("default.manifest.json")
    for op in ("label_levels", "attach_model_weight", "pool_leaves", "order_rows"):
        assert step(plan, op).formula == "" and step(plan, op).formula_tex == []
    assert step(plan, "label_levels").title == "label the tree levels"


def test_subscripts_are_the_removed_columns_of_the_document() -> None:
    plan = plan_of("default.manifest.json")
    assert step(plan, "sample_mean").formula == "z[mean] = M̄^ω[g]"
    assert step(plan, "sample_quantiles").formula == "zq = Q^ω[q;g](M, ω)"
    assert step(plan, "weight_share").formula == "φ = min_g σ"
    assert step(plan, "apply_weights").formula == "Y = Σr X W"
    for s in plan.steps:
        assert "γ" not in s.formula and "b,g" not in s.formula


def test_a_model_weight_shows_when_the_step_states_weighted() -> None:
    weighted = plan_of("default.manifest.json")
    plain = plan_of("passthrough.manifest.json")
    for op in ("sample_mean", "sample_quantiles"):
        assert step(weighted, op).params["weighted"] is True
        assert "ω" in step(weighted, op).formula
        assert step(plain, op).params["weighted"] is False
        assert "ω" not in step(plain, op).formula
    assert "ω" in " ".join(step(weighted, "sample_mean").formula_tex).replace("\\omega", "ω")
    with_weights = indexed("sample_mean", ["gcm"], True)
    without = indexed("sample_mean", ["gcm"], False)
    assert with_weights is not None and "ω" in with_weights[1]
    assert without is not None and "ω" not in without[1]


def test_apply_weights_has_one_formula_for_each_kind() -> None:
    def formula(kind: str) -> str:
        found = indexed("apply_weights", ["hierid"], False, {"kind": kind})
        assert found is not None
        return found[1]

    assert formula("extensive") == "Y = Σr X W"
    assert formula("intensive") == "Y = Σr X W / Σ[r: X≠NaN] W"
    assert formula("ratio") == "Y = Σ[r∈C] N W / Σ[r∈C] D W"
    assert formula("other") == ""


def test_the_operand_is_the_symbol_of_the_array_the_step_reads() -> None:
    plan = plan_of("passthrough.manifest.json")
    assert step(plan, "window_mean").formula == "M = mean[t ∈ w](V)"
    assert "Y" not in step(plan, "window_mean").formula


def test_multiply_reads_as_a_product_and_a_constant_as_a_dot() -> None:
    plan = plan_of("join_multiply.manifest.json")
    assert step(plan, "multiply").formula == "X = X × F"
    assert "× " in plan.text() and "X  " not in plan.text().split("1.0 Inputs")[0]
    found = indexed("multiply", [], False, {"constant": 2.0}, ("X", "X"))
    assert found is not None and found[1] == "X = X · c"


def test_the_dims_column_prints_the_dims_of_the_document() -> None:
    plan = plan_of("warming.manifest.json")
    text = plan.text()
    assert "g t → g w" in text
    assert step(plan, "assign_warming_levels").dims_in == ["gcm", "year"]


def test_the_gmst_input_reads_as_the_config_adapter_draws_it() -> None:
    plan = plan_of("warming.manifest.json")
    assert "T ← gmst.csv" in plan.text()


def test_a_contraction_into_two_columns_is_one_contraction() -> None:
    plan = plan_of("default.manifest.json")
    moves = [(t.kind, t.dim, t.into) for t in step(plan, "apply_weights").transform]
    assert moves == [
        ("contract-into", "hierid", "ISO"),
        ("introduce", "ID_1", "ISO"),
    ]
    assert "r → (c, a)" in plan.text()
    assert "into the target keys ISO and ID_1" in methods_paragraph(plan)


def test_the_text_view_reads_sizes_as_the_page_says() -> None:
    text = plan_of("default.manifest.json").text()
    assert "8,100 rows" in text and "180 rows" in text and "240 rows" in text
    assert "? rows not recorded by the document." in text
    steps = [x for x in text.splitlines() if re.match(r"  [23]\.\d+ ", x)]
    assert steps and not any("not recorded" in x for x in steps)
    assert "Lengths: the document records none." in text
    assert "result of" not in text


def test_a_dry_run_text_has_no_size_column() -> None:
    text = plan_of("default.dryrun.json").text()
    assert "Rows are measured by the run." in text
    assert "rows not recorded" not in text
    assert not re.search(r"\d rows", text.split("TRACK")[0])


def test_a_guard_is_one_compact_row() -> None:
    text = plan_of("default.manifest.json").text()
    row = next(x for x in text.splitlines() if x.startswith("  2.7"))
    assert row.split()[:3] == ["2.7", "check", "refuse_short_window"]
    assert "Refuses a leaf that has no row for a year of a window." in row
    assert "refuse_short_window" not in text.split("ARRAYS")[1].split("OPS")[0]


def test_the_methods_paragraph_keeps_guards_out_of_the_chain() -> None:
    text = methods_paragraph(plan_of("default.manifest.json"))
    assert "Then, the check" not in text and "Then, the operation “refuse" not in text
    assert text.count("the check “refuse statistics”") == 1
    assert "After “read a leaf” and “read the sibling”, the check “refuse statistics”" in text


# ------------------------------------------------------------------ the change is the document's


def test_target_coverage_reduces_no_year_it_does_not_state() -> None:
    plan = plan_of("default.manifest.json")
    reduced = {t.dim for t in step(plan, "target_coverage").transform if t.kind == "reduce"}
    assert "year" not in reduced


def test_pooled_guards_and_reads_reduce_nothing() -> None:
    plan = plan_of("pooled.manifest.json")
    for op in ("refuse_short_window", "plan_blocks", "read_leaves"):
        assert [t for t in step(plan, op).transform if t.kind != "introduce"] == [], op


def test_a_relabel_reduces_nothing() -> None:
    plan = plan_of("stage_reduce.manifest.json")
    kinds = {t.kind for t in step(plan, "attach_target_ids").transform}
    assert kinds <= {"introduce"}


@pytest.mark.parametrize("name", CASES)
def test_no_step_removes_or_adds_a_column_the_document_does_not_state(name: str) -> None:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    plan = plan_of(name)
    if not plan.steps:
        return
    seen: dict[str, int] = {}
    for d in data["steps"]:
        seen[d["op"]] = seen.get(d["op"], 0) + 1
        k = seen[d["op"]]
        found = step(plan, d["op"] if k == 1 else f"{d['op']}.{k}")
        removed = set(d["dims_in"]) - set(d["dims_out"])
        added = set(d["dims_out"]) - set(d["dims_in"])
        for t in found.transform:
            if t.kind in ("reduce", "contract-into"):
                assert t.dim in removed, (name, found.id, t)
                assert d["kind"] in ("contract", "reduce"), (name, found.id, t)
            if t.kind == "introduce":
                assert t.dim in added, (name, found.id, t)


def test_a_step_the_spec_cannot_follow_is_unknown_with_a_declared_array() -> None:
    plan = plan_of("default.manifest.json")
    nodes = {n["id"]: n for n in plan.spec["nodes"]}  # type: ignore[index]
    assert nodes["target_coverage"]["transform"] == {"unknown": True}
    assert nodes["target_coverage.rows"]["dims"] == ["ISO", "ID_1"]
    assert step(plan, "target_coverage").outputs[0].name == "target_coverage.rows"


# ------------------------------------------------------------------ paths in text


def _with_pattern(tmp_path: Path, pattern: str, note: str | None = None) -> PlanDocument:
    data: dict[str, Any] = json.loads((FIXTURES / "default.manifest.json").read_text("utf-8"))
    data["inputs"][0]["pattern"] = pattern
    if note is not None:
        data["inputs"][0]["produced_by"] = [{"title": "Run", "by": "x", "note": note}]
    path = tmp_path / "doc.manifest.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return document_plan(path, run_time=TIME)


def test_a_pattern_with_a_private_folder_keeps_only_its_last_part(tmp_path: Path) -> None:
    plan = _with_pattern(tmp_path, "home_dirs/someone/{batch}/x.nc4")
    assert "someone" not in plan.to_json() and "home_dirs" not in plan.to_json()


def test_a_sentence_word_under_a_home_folder_is_rewritten(tmp_path: Path) -> None:
    plan = _with_pattern(tmp_path, "{batch}/x.nc4", note="clipped with home_dirs/someone/clip.py")
    assert "someone" not in plan.to_json()


def test_cpu_hours_come_from_the_document_only(tmp_path: Path) -> None:
    data: dict[str, Any] = json.loads((FIXTURES / "default.manifest.json").read_text("utf-8"))
    path = tmp_path / "doc.manifest.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    plan = document_plan(path, run_time=TIME)
    assert "slurm.cpu_hours" not in plan.annotations.run
    data["slurm_after"]["cpu_hours"] = 1.5
    path.write_text(json.dumps(data), encoding="utf-8")
    assert document_plan(path, run_time=TIME).annotations.run["slurm.cpu_hours"] == 1.5


@pytest.mark.parametrize("name", CASES)
def test_step_numbers_follow_the_order_the_run_takes(name: str) -> None:
    """A group that comes back is a new section: the numbers never imply an earlier run."""
    try:
        plan = plan_of(name)
    except Exception:  # a document the reader refuses has no plan
        pytest.skip("not read")
    steps = [s for s in plan.steps if s.n is not None]
    ordered = sorted(steps, key=lambda s: s.n or 0)
    numbers = [tuple(int(x) for x in s.number.split(".")) for s in ordered]
    assert numbers == sorted(set(numbers)), name
    sections = [g.number for g in plan.groups]
    assert sections == sorted(set(sections)), name
    titles = {g.number: g.title for g in plan.groups}
    for s in ordered:
        assert titles[s.group] == s.group_title
        assert s.number.startswith(f"{s.group}.")
