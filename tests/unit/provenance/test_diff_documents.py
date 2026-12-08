"""okasa diff of plans read from cil_regionalization documents: planned against as-run."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from okasa.cli import main

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "cil_documents" / "draft"
CASES = sorted(p.name.removesuffix(".dryrun.json") for p in FIXTURES.glob("*.dryrun.json"))

Edit = Callable[[dict[str, Any]], None]


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def step_of(data: dict[str, Any], op: str) -> dict[str, Any]:
    return next(s for s in data["steps"] if s["op"] == op)


def write(folder: Path, data: dict[str, Any], name: str) -> Path:
    path = folder / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def changed(folder: Path, edit: Edit, case: str = "default") -> tuple[Path, Path]:
    """The manifest of a case and the same manifest after an edit, in a temporary folder."""
    before = load(f"{case}.manifest.json")
    after = copy.deepcopy(before)
    edit(after)
    return write(folder, before, "a.manifest.json"), write(folder, after, "b.manifest.json")


def run(a: Path, b: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any], str]:
    """The exit code, the JSON and the text of ``okasa diff a b``."""
    code = main(["diff", str(a), str(b), "--json"])
    data = json.loads(capsys.readouterr().out)
    main(["diff", str(a), str(b)])
    return code, data, capsys.readouterr().out


def kinds(data: dict[str, Any]) -> list[str]:
    return [c["kind"] for c in data["changes"]]


def find(data: dict[str, Any], key: str, text: str) -> dict[str, Any]:
    return next(c for c in data[key] if text in c["what"])


# ------------------------------------------------------- planned against as-run


@pytest.mark.parametrize("case", CASES)
def test_a_dry_run_against_its_own_manifest_differs_in_nothing(
    case: str, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = FIXTURES / f"{case}.dryrun.json", FIXTURES / f"{case}.manifest.json"
    code, data, text = run(a, b, capsys)
    assert code == 0 and data["changes"] == [] and data["plan"] == []
    assert f"a: {a.name} · planned · " in text and f"b: {b.name} · as-run · " in text
    assert "No difference: the run took the steps the dry run planned." in text
    assert "cannot hold measurements" in text
    assert "slurm" not in text


def test_the_as_run_coverage_is_printed_beside_a_planned_side(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, _, text = run(FIXTURES / "default.dryrun.json", FIXTURES / "default.manifest.json", capsys)
    assert "Coverage in b (as-run): 33 targets, 3 left out, 2 partial" in text
    assert "at least 89 %" in text
    _, _, text = run(FIXTURES / "default.manifest.json", FIXTURES / "default.dryrun.json", capsys)
    assert "Coverage in a (as-run)" in text


def test_a_manifest_against_itself_says_the_runs_are_the_same(
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = FIXTURES / "default.manifest.json"
    code, _, text = run(path, path, capsys)
    assert code == 0 and "No difference: the two runs took the same steps" in text


# ------------------------------------------------------------------- steps


def test_a_step_removed_and_a_step_added(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def drop(data: dict[str, Any]) -> None:
        data["steps"].pop()

    gone = load("default.manifest.json")["steps"][-1]["op"]
    a, b = changed(tmp_path, drop)
    code, data, text = run(a, b, capsys)
    assert code == 1
    removed = [c for c in data["changes"] if c["kind"] == "step"]
    assert [(c["a"], c["b"]) for c in removed] == [(gone, "")]
    assert "STEPS" in text
    code, data, _ = run(b, a, capsys)
    added = [c for c in data["changes"] if c["kind"] == "step"]
    assert code == 1 and [(c["a"], c["b"]) for c in added] == [("", gone)]
    assert added[0]["steps"] == [gone]


def test_a_param_is_a_config_change_that_touches_its_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        step_of(data, "sample_quantiles")["params"]["method"] = "lower_step"

    a, b = changed(tmp_path, edit)
    code, data, text = run(a, b, capsys)
    change = find(data, "changes", "sample_quantiles · method")
    assert code == 1 and change["kind"] == "config"
    assert (change["a"], change["b"]) == ("inverted_cdf", "lower_step")
    assert change["steps"] == ["sample_quantiles"] and "CONFIG" in text


def test_a_pass_or_a_unit_is_a_step_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        step_of(data, "label_levels")["unit"] = "block"

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    change = next(c for c in data["changes"] if c["kind"] == "step")
    assert code == 1 and (change["a"], change["b"]) == ("aggregate · leaf", "aggregate · block")
    assert change["steps"] == ["label_levels"]


def test_a_kind_is_a_step_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        step_of(data, "sample_mean")["kind"] = "contract"

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    assert code == 1
    assert any(c["kind"] == "step" and "sample_mean" in c["steps"] for c in data["changes"])


def test_rows_differ_only_where_both_plans_record_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        step_of(data, "apply_weights")["rows_out"] += 1

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    change = find(data, "changes", "apply_weights")
    assert code == 1 and change["kind"] == "size" and change["detail"] == "rows out"
    dry = write(tmp_path, load("default.dryrun.json"), "c.dryrun.json")
    code, data, _ = run(dry, b, capsys)
    assert code == 0 and data["changes"] == []


# ------------------------------------------------------------------ config


def test_a_config_value(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["config"]["validated"]["stats"]["summation"] = "naive"
        for op in ("window_mean", "sample_mean", "sample_quantiles"):
            step_of(data, op)["params"]["summation"] = "naive"

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    change = find(data, "changes", "summation")
    assert (
        code == 1
        and change["kind"] == "config"
        and (change["a"], change["b"])
        == (
            "exact",
            "naive",
        )
    )
    assert "window_mean" in change["steps"]


def test_the_config_hash(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["config"]["sha256"] = "0" * 64

    a, b = changed(tmp_path, edit)
    code, data, text = run(a, b, capsys)
    (change,) = data["changes"]
    assert code == 1 and change["kind"] == "config" and change["detail"] == "file hash"
    assert change["b"] == "00000000" and "pipeline.toml" in text


def test_the_library_commit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["library"]["commit"] = "abcdef1"

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    (change,) = data["changes"]
    assert code == 1 and change["kind"] == "config" and change["what"] == "library"
    assert change["a"].startswith("70c4ab5") and change["b"].startswith("abcdef1")


# ---------------------------------------------------------------- measurements


def test_an_input_hash_between_two_manifests(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        next(i for i in data["inputs"] if i.get("sha256"))["sha256"] = "1" * 64

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    (change,) = data["changes"]
    assert code == 1 and change["kind"] == "input" and change["b"] == "sha 11111111"
    assert change["steps"][0].startswith("in.")


def test_a_refusal_that_fired_is_a_change_against_a_planned_plan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    refusal = {
        "check": "refuse_short_window",
        "step": step_of(load("default.manifest.json"), "refuse_short_window")["n"],
        "unit": "leaf",
        "count": 2,
        "reason": "A synthetic leaf has no row for 2099.",
    }

    def edit(data: dict[str, Any]) -> None:
        data["refusals"] = [refusal]

    _, b = changed(tmp_path, edit)
    code, data, text = run(FIXTURES / "default.dryrun.json", b, capsys)
    (change,) = data["changes"]
    assert code == 1 and change["kind"] == "refusal" and change["a"] == ""
    assert change["b"] == "2 leaf" and change["steps"] == ["refuse_short_window"]
    assert "REFUSALS" in text
    code, data, _ = run(FIXTURES / "default.manifest.json", b, capsys)
    assert code == 1 and data["changes"][0]["a"] == ""


def test_refusals_of_two_manifests_compare_by_check_and_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base = {"check": "refuse_short_window", "unit": "leaf", "reason": "No row for a year."}

    def edit(data: dict[str, Any]) -> None:
        data["refusals"] = [{**base, "count": 1}]

    a, b = changed(tmp_path, edit)
    other = load("default.manifest.json")
    other["refusals"] = [{**base, "count": 3}]
    c = write(tmp_path, other, "c.manifest.json")
    code, data, _ = run(b, c, capsys)
    (change,) = data["changes"]
    assert code == 1 and (change["a"], change["b"]) == ("1 leaf", "3 leaf")
    code, data, _ = run(b, b, capsys)
    assert code == 0 and data["changes"] == []
    code, data, _ = run(b, a, capsys)
    assert code == 1 and data["changes"][0]["b"] == ""


def test_coverage_between_two_manifests(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        cover = data["target_coverage"]
        cover["targets"] += 1
        cover["partial"]["count"] += 1
        cover["partial"]["smallest"] = 0.5
        cover["basis_behind"] = 0.9
        cover["left_out"][0]["count"] += 1

    a, b = changed(tmp_path, edit)
    code, data, text = run(a, b, capsys)
    assert code == 1 and set(kinds(data)) == {"coverage"}
    whats = {(c["what"], c["detail"]) for c in data["changes"]}
    assert whats == {
        ("targets", ""),
        ("left out", "no data"),
        ("partial", "targets"),
        ("partial", "smallest share"),
        ("basis behind", "at least"),
    }
    assert all(c["steps"] == ["apply_weights"] for c in data["changes"])
    assert "COVERAGE" in text
    assert "Coverage in" not in text


# ------------------------------------------------------------ plan changes


def test_stated_transforms_is_a_plan_change_with_exit_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        step_of(data, "label_levels")["transforms"] = None

    a, b = changed(tmp_path, edit)
    code, data, text = run(a, b, capsys)
    change = find(data, "plan", "stated transforms")
    assert code == 0 and data["changes"] == []
    assert (change["a"], change["b"]) == ("false", "-") and "PLAN" in text


def test_an_order_constraint_is_named_by_the_numbers_of_both_steps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["order_constraints"] = [
            p for p in data["order_constraints"] if p["before"] != "apply_weights"
        ]

    a, b = changed(tmp_path, edit)
    code, data, text = run(a, b, capsys)
    assert code == 0 and data["changes"] == []
    change = find(data, "plan", "order")
    assert re.fullmatch(r"order \d\.\d+ before \d\.\d+", change["what"])
    assert change["a"].endswith("does not commute with the spatial sum.")
    assert change["b"] == "not stated" and change["steps"] == ["sample_quantiles"]
    assert "not stated" in text


def test_a_new_reason_is_a_plan_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["order_constraints"][0]["reason"] = "A synthetic new reason."

    a, b = changed(tmp_path, edit)
    _, data, _ = run(a, b, capsys)
    assert find(data, "plan", "order")["b"] == "A synthetic new reason."


def test_the_ops_list_version_is_a_plan_change(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["ops_list_version"] = 2

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    change = find(data, "plan", "op list version")
    assert code == 0 and (change["a"], change["b"]) == ("1", "2")


def test_a_document_the_reader_refused_is_a_read_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A newer schema version is refused, so its plan holds no steps. A diff would call every
    step gone, so the command exits 2 and says why. The model still names the version.
    """
    newer = FIXTURES / "newer_version.manifest.json"
    code = main(["diff", str(FIXTURES / "default.manifest.json"), str(newer)])
    err = capsys.readouterr().err
    assert code == 2 and "newer_version.manifest.json was not read" in err and "newer" in err
    from okasa.provenance.diff import diff_plans, read_side

    diff = diff_plans(read_side(FIXTURES / "default.manifest.json"), read_side(newer))
    change = next(c for c in diff.plan if c.what == "document schema version")
    assert (change.a, change.b) == ("draft", "1")


# ----------------------------------------------------------------- the rest


def test_a_config_plan_against_a_document_plan_says_why_the_steps_differ(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from tests.unit.provenance.conftest import CIL

    code = main(
        [
            "diff",
            str(CIL),
            str(FIXTURES / "default.manifest.json"),
            "--adapter",
            "cil_regionalization",
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "A is read from a config and B from a document." in out


def test_the_figure_marks_a_touched_step_without_colour(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        step_of(data, "sample_quantiles")["params"]["method"] = "lower_step"

    _, b = changed(tmp_path, edit)
    out = tmp_path / "diff.svg"
    code = main(["diff", str(FIXTURES / "default.dryrun.json"), str(b), "--figure", "-o", str(out)])
    svg = out.read_text(encoding="utf-8")
    assert code == 1 and "Δ config" in svg and "Unchanged steps are dimmed" in svg
    plain = main(
        [
            "diff",
            str(FIXTURES / "default.dryrun.json"),
            str(FIXTURES / "default.manifest.json"),
            "--figure",
            "-o",
            str(tmp_path / "same.svg"),
        ]
    )
    assert plain == 0
    assert "Δ" not in (tmp_path / "same.svg").read_text(encoding="utf-8").replace(
        "Δ changed from A to B", ""
    )
    capsys.readouterr()


def test_a_refusal_is_a_change_in_either_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["refusals"] = [
            {"check": "refuse_short_window", "unit": "leaf", "count": 2, "reason": "No row."}
        ]

    _, fired = changed(tmp_path, edit)
    dry = FIXTURES / "default.dryrun.json"
    code, data, _ = run(dry, fired, capsys)
    assert code == 1 and (data["changes"][0]["a"], data["changes"][0]["b"]) == ("", "2 leaf")
    code, data, _ = run(fired, dry, capsys)
    assert code == 1 and kinds(data) == ["refusal"]
    assert (data["changes"][0]["a"], data["changes"][0]["b"]) == ("2 leaf", "")


def test_the_stage_is_a_config_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def edit(data: dict[str, Any]) -> None:
        data["stage"] = "aggregate"

    a, b = changed(tmp_path, edit)
    code, data, _ = run(a, b, capsys)
    change = find(data, "changes", "stage")
    assert code == 1 and change["kind"] == "config"
    assert (change["a"], change["b"]) == ("all", "aggregate")
