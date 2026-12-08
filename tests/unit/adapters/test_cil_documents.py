"""The reader of cil_regionalization documents: version, rules, paths, commutation, dispatch."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from okasa.adapters import AdapterError, detect_document
from okasa.adapters.cil_documents import NOTATION, document_plan
from okasa.adapters.contracts import load_contract
from okasa.cli import main
from okasa.provenance import PlanDocument
from okasa.provenance.commute import commutation
from okasa.provenance.files import absolute_paths

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
CASES = sorted(p.name for p in FIXTURES.glob("*.json"))
TIME = "2026-01-01T00:00:00Z"
HOME_ROOT = str(Path.home() / "cil_work" / "run")


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def write(folder: Path, data: dict[str, Any], name: str = "doc.manifest.json") -> Path:
    path = folder / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def plan_of(folder: Path, data: dict[str, Any]) -> PlanDocument:
    return document_plan(write(folder, data), run_time=TIME)


def step(plan: PlanDocument, op: str):  # type: ignore[no-untyped-def]
    return next(s for s in plan.steps if s.id == op)


def view_texts(plan: PlanDocument) -> dict[str, str]:
    from okasa.flow import Flow
    from okasa.spec.io import from_dict

    assert plan.spec is not None
    flow = Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)
    return {
        "json": plan.to_json(),
        "text": plan.text(),
        "methods": __import__("okasa.provenance", fromlist=["x"]).methods_paragraph(plan),
        "svg": flow.to_svg(None, "graph"),
    }


# ------------------------------------------------------------------ every fixture reads


@pytest.mark.parametrize("name", CASES)
def test_every_fixture_reads_and_survives_a_round_trip(name: str) -> None:
    plan = document_plan(FIXTURES / name, run_time=TIME)
    assert plan.format_version == 1
    assert PlanDocument.from_json(plan.to_json()).to_json() == plan.to_json()
    assert plan.text() and plan.text("brief")


def test_fixtures_read_without_the_vocabulary_or_the_config_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("not for a document")

    import okasa.provenance.build as build
    import okasa.vocab

    monkeypatch.setattr(okasa.vocab, "commutes_of", boom)
    monkeypatch.setattr(build, "commutes_of", boom)
    from okasa.adapters.cil_regionalization import _Cil

    monkeypatch.setattr(_Cil, "__init__", boom)
    for name in CASES:
        plan = document_plan(FIXTURES / name, run_time=TIME)
        plan.text()
    out = FIXTURES / "default.manifest.json"
    assert main(["plan", str(out), "--adapter", "cil_regionalization", "--view", "svg"]) == 0


# ------------------------------------------------------------------ version


def _refused(plan: PlanDocument, kind: str = "unknown-version") -> None:
    assert plan.steps == []
    assert plan.complete is False
    assert [g.kind for g in plan.gaps] == [kind]


@pytest.mark.parametrize("name", ["no_version.manifest.json", "newer_version.manifest.json"])
def test_unread_versions_give_one_gap(name: str) -> None:
    plan = document_plan(FIXTURES / name, run_time=TIME)
    _refused(plan)
    for text in view_texts(plan).values():
        assert plan.gaps[0].text.split(". ")[0][:40] in text or "not read" in text


@pytest.mark.parametrize("value", ["1", 0, 1.0, True, None, 1, 2, -1, "Draft"])
def test_a_version_that_is_not_the_draft_is_not_read(tmp_path: Path, value: Any) -> None:
    data = load("default.manifest.json")
    data["schema_version"] = value
    _refused(plan_of(tmp_path, data))


def test_a_failing_field_is_an_invalid_document(tmp_path: Path) -> None:
    data = load("default.manifest.json")
    data["steps"][0]["transforms"] = "maybe"
    plan = plan_of(tmp_path, data)
    _refused(plan, "invalid-document")
    assert "fails the draft schema" in plan.gaps[0].text
    assert "1 failure" in plan.gaps[0].text


def _mutate(tmp_path: Path, change: Any) -> PlanDocument:
    data = copy.deepcopy(load("default.manifest.json"))
    change(data)
    return plan_of(tmp_path, data)


def _index(data: dict[str, Any], op: str) -> int:
    return next(i for i, s in enumerate(data["steps"]) if s["op"] == op)


RULES = {
    "a step reads a check": lambda d: d["steps"][_index(d, "apply_weights")]["reads"].append(
        d["steps"][_index(d, "refuse_statistics")]["n"]
    ),
    "an id used twice": lambda d: d["steps"][_index(d, "subtract")].update(id="read_leaf"),
    "an id that looks like an input": lambda d: d["steps"][0].update(id="in.tree"),
    "a constraint on a missing step": lambda d: d["order_constraints"][0].update(after="nothing"),
    "a constraint in the wrong order": lambda d: d["order_constraints"][0].update(
        before="sample_quantiles", after="subtract"
    ),
    "a constraint stated twice": lambda d: d["order_constraints"].append(
        dict(d["order_constraints"][0])
    ),
    "a constraint with a check": lambda d: d["order_constraints"][0].update(
        before="refuse_statistics"
    ),
    "both at_step and at_input": lambda d: d["target_coverage"].update(at_input="tree"),
    "neither at_step nor at_input": lambda d: d["target_coverage"].pop("at_step"),
    "a gap in n": lambda d: d["steps"][3].update(n=40),
}


@pytest.mark.parametrize("rule", sorted(RULES))
def test_the_rules_the_schema_cannot_state_are_enforced(tmp_path: Path, rule: str) -> None:
    _refused(_mutate(tmp_path, RULES[rule]), "invalid-document")


# ------------------------------------------------------------------ paths


@pytest.mark.parametrize("root", ["/synthetic/cil", HOME_ROOT])
def test_the_root_reaches_no_output(tmp_path: Path, root: str) -> None:
    data = load("default.manifest.json")
    data["root"] = root
    data["steps"][0]["params"]["note"] = f"{root}/home_dirs/user/leaf.nc"
    data["steps"][0]["params"]["path"] = "home_dirs/user/data.nc"
    plan = plan_of(tmp_path, data)
    for name, text in view_texts(plan).items():
        assert root not in text, name
        assert "home_dirs" not in text, name
    assert absolute_paths(json.loads(plan.to_json())) == []


def test_a_site_file_names_the_root(tmp_path: Path) -> None:
    (tmp_path / "okasa.sites.toml").write_text('[roots]\n"/synthetic" = "SYN"\n', encoding="utf-8")
    plan = plan_of(tmp_path, load("default.manifest.json"))
    assert "SYN/cil/weights/adm1_per_source" in plan.to_json()


def test_a_climbing_or_absolute_path_fails_the_schema(tmp_path: Path) -> None:
    for bad in ("../x", "/etc/x"):
        data = load("default.manifest.json")
        data["inputs"][0]["path"] = bad
        _refused(plan_of(tmp_path, data), "invalid-document")


def test_no_config_file_is_read(tmp_path: Path) -> None:
    assert not (FIXTURES / "pipeline.toml").exists()
    plan = plan_of(tmp_path, load("default.manifest.json"))
    assert plan.complete is True


# ------------------------------------------------------------------ commutation


def test_the_pairs_a_document_states() -> None:
    plan = document_plan(FIXTURES / "default.manifest.json", run_time=TIME)
    apply_, window = step(plan, "apply_weights"), step(plan, "window_mean")
    quant, mean = step(plan, "sample_quantiles"), step(plan, "sample_mean")
    for a, b in ((quant, apply_), (apply_, quant), (quant, window), (window, quant)):
        found = commutation(plan, a, b)
        assert found.glyph == "≠" and found.why == "constraint"
        assert found.reason.startswith("A quantile is not linear in the pooled draws")
    # no entry: not stated, never commuting, even for a mean and a sum
    for a, b in ((window, apply_), (mean, apply_), (mean, window)):
        found = commutation(plan, a, b)
        assert found.glyph == "?" and found.why == "unstated" and "incomplete" in found.reason
    load_step, check = plan.steps[0], step(plan, "refuse_statistics")
    assert commutation(plan, load_step, apply_).glyph == "?"
    assert commutation(plan, check, step(plan, "write_statistics")).glyph == "?"


def test_a_step_added_between_keeps_the_constraint(tmp_path: Path) -> None:
    """The constraint names ids, so a step put between the two changes nothing."""
    data = load("default.manifest.json")
    at = _index(data, "pool_leaves")
    extra = copy.deepcopy(data["steps"][at])
    extra.update(id="pool_again", n=extra["n"] + 1, reads=[extra["n"]])
    data["steps"].insert(at + 1, extra)
    for later in data["steps"][at + 2 :]:
        later["n"] += 1
        later["reads"] = [r + 1 if r > extra["n"] - 1 else r for r in later["reads"]]
    data["steps"][at + 2]["reads"] = [extra["n"]] if data["steps"][at + 2]["reads"] else []
    plan = plan_of(tmp_path, data)
    assert plan.steps and plan.order_constraints, plan.gaps
    quant, apply_ = step(plan, "sample_quantiles"), step(plan, "apply_weights")
    assert commutation(plan, apply_, quant).glyph == "≠"


def test_kind_and_flags_are_kept_and_say_nothing_of_order() -> None:
    plan = document_plan(FIXTURES / "default.manifest.json", run_time=TIME)
    quant = step(plan, "sample_quantiles")
    assert quant.stated_linear is False and quant.stated_transforms is True
    assert step(plan, "apply_weights").stated_linear is True
    assert step(plan, "pool_leaves").stated_transforms is False
    assert all(s.commutes in ("unknown", None) for s in plan.steps)
    assert all(s.linear is None for s in plan.steps)


def test_order_notes_name_the_earlier_partners_and_quote_the_reason() -> None:
    plan = document_plan(FIXTURES / "default.manifest.json", run_time=TIME)
    note = step(plan, "sample_quantiles").note or ""
    assert note.startswith("keeps its order after ")
    assert step(plan, "apply_weights").number in note
    assert step(plan, "window_mean").number in note
    assert "not linear in the pooled draws" in note
    assert step(plan, "apply_weights").note is None
    assert step(plan, "sample_mean").note is None


def test_the_reductions_layout_prints_the_pairs_the_document_states() -> None:
    from okasa.flow import Flow
    from okasa.spec.io import from_dict

    plan = document_plan(FIXTURES / "default.manifest.json", run_time=TIME)
    assert plan.spec is not None
    flow = Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)
    svg = flow.to_svg(None, "reductions")
    assert "Pairs the document states" in svg
    assert "commute with the spatial sum." in svg
    assert "agree under a condition" not in svg and "same cells" not in svg


# ------------------------------------------------------------------ gaps


def test_a_conflict_with_the_notation_is_a_gap(tmp_path: Path) -> None:
    data = load("default.manifest.json")
    data["steps"][_index(data, "subtract")]["linear"] = False
    plan = plan_of(tmp_path, data)
    assert [g.kind for g in plan.gaps] == ["conflict"]
    assert step(plan, "subtract").stated_linear is False and plan.complete is False


def test_a_kind_the_notation_does_not_draw_is_a_gap(tmp_path: Path) -> None:
    data = load("default.manifest.json")
    data["steps"][_index(data, "apply_weights")]["kind"] = "map"
    plan = plan_of(tmp_path, data)
    assert "conflict" in {g.kind for g in plan.gaps}
    assert step(plan, "apply_weights").formula == ""  # okasa invents no call


def test_an_unknown_op_is_a_gap_and_is_drawn(tmp_path: Path) -> None:
    data = load("default.manifest.json")
    data["steps"][_index(data, "order_rows")]["op"] = "mystery_step"
    plan = plan_of(tmp_path, data)
    # the id is the document's, so it stays when the op changes
    assert [(g.kind, g.step) for g in plan.gaps] == [("unknown-op", "order_rows")]
    from okasa.flow import Flow
    from okasa.spec.io import from_dict

    assert plan.spec is not None
    flow = Flow.from_spec(from_dict(plan.spec)).bind_plan(plan)
    for layout in ("graph", "method-steps", "reductions"):
        assert "mystery_step" in flow.to_svg(None, layout) or layout == "reductions"


def test_null_linear_against_a_concept_is_no_gap(tmp_path: Path) -> None:
    data = load("default.manifest.json")
    data["steps"][_index(data, "subtract")]["linear"] = None
    assert plan_of(tmp_path, data).complete is True


def test_upstream_gap_for_a_tree_with_no_producer(tmp_path: Path) -> None:
    plan = document_plan(FIXTURES / "passthrough.manifest.json", run_time=TIME)
    assert any(g.kind == "upstream" for g in plan.gaps)


# ------------------------------------------------------------------ not recorded


def test_a_manifest_prints_not_recorded_and_a_dry_run_does_not() -> None:
    manifest = document_plan(FIXTURES / "default.manifest.json", run_time=TIME).text()
    dry = document_plan(FIXTURES / "default.dryrun.json", run_time=TIME).text()
    assert "not recorded" in manifest
    assert "not recorded" not in dry.split("COVERAGE")[0]  # a dry run holds no measurement
    assert "planned from default.dryrun.json" in dry
    assert "as-run from default.manifest.json" in manifest
    assert "  per year          not recorded." in manifest


def test_a_missing_optional_measurement_adds_no_gap(tmp_path: Path) -> None:
    data = load("default.manifest.json")
    data["passes"][0].pop("peak_worker_bytes")
    data.pop("slurm_after")
    plan = plan_of(tmp_path, data)
    assert plan.complete is True
    assert "peak worker memory not recorded" in plan.text()


# ------------------------------------------------------------------ dispatch and Slurm


def test_the_cli_reads_a_document_without_an_adapter(capsys: pytest.CaptureFixture[str]) -> None:
    path = str(FIXTURES / "default.manifest.json")
    assert main(["show", path, "--brief"]) == 0
    assert "as-run from default.manifest.json" in capsys.readouterr().out
    assert main(["methods", path]) == 0
    assert "This paragraph describes a run of cil_regionalization" in capsys.readouterr().out
    dry, man = str(FIXTURES / "default.dryrun.json"), path
    assert main(["diff", dry, man]) in (0, 1)


def test_plan_of_an_unread_document_exits_1_and_writes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "plan.json"
    path = str(FIXTURES / "no_version.manifest.json")
    code = main(
        ["plan", path, "--adapter", "cil_regionalization", "--view", "plan", "-o", str(out)]
    )
    assert code == 1 and json.loads(out.read_text())["gaps"][0]["kind"] == "unknown-version"
    assert main(["show", path]) == 0


@pytest.mark.parametrize("flag", ["--inspect"])
def test_a_document_takes_no_inspect(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(FIXTURES / "default.manifest.json")
    assert main(["show", path, flag]) == 2
    assert "a document holds its own measurements" in capsys.readouterr().err


def test_a_json_file_no_adapter_claims_keeps_its_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = write(tmp_path, {"hello": 1}, "other.json")
    assert detect_document(other) is None
    with pytest.raises(SystemExit) as raised:
        main(["show", str(other)])
    assert "holds no okasa plan" in str(raised.value)


def test_slurm_ids_become_annotations() -> None:
    plan = document_plan(FIXTURES / "default.manifest.json", run_time=TIME)
    run = plan.annotations.run
    assert run["slurm.source"] == "manifest"
    assert run["slurm.job_id"] == "4100000" and run["slurm.array_task"] == 1
    assert run["slurm.state"] == "COMPLETED"


def test_a_planned_plan_holds_no_coverage_and_a_manifest_holds_it() -> None:
    assert document_plan(FIXTURES / "default.dryrun.json", run_time=TIME).coverage is None
    cov = document_plan(FIXTURES / "default.manifest.json", run_time=TIME).coverage
    assert cov is not None and cov.step == "apply_weights"
    reduce = document_plan(FIXTURES / "stage_reduce.manifest.json", run_time=TIME).coverage
    assert reduce is not None and reduce.step == "in.leaves"
    none = document_plan(FIXTURES / "passthrough.manifest.json", run_time=TIME).coverage
    assert none is not None and none.weighted is False


# ------------------------------------------------------------------ contract


def test_every_notation_key_is_a_registry_name_and_kind() -> None:
    registry = load_contract("cil_regionalization").registry
    for name, entry in NOTATION.items():
        assert name in registry.ops
        assert set(entry.kinds) <= set(registry.kinds)
        assert set(entry.kinds) <= set(registry.ops[name].kinds)


def test_not_json_and_not_a_document_are_refused(tmp_path: Path) -> None:
    bad = tmp_path / "x.json"
    bad.write_text("{", encoding="utf-8")
    from okasa.adapters.cil_documents import read_document

    with pytest.raises(AdapterError):
        read_document(bad)
    with pytest.raises(AdapterError):
        read_document(write(tmp_path, {"a": 1}, "y.json"))
