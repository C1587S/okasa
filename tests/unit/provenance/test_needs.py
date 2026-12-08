"""``okasa needs``, ``who-needs`` and ``orphans``. Synthetic plans and files only."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from okasa.cli import _parser, main
from okasa.provenance.files import absolute_paths
from okasa.provenance.model import PlanDocument
from okasa.provenance.needs import (
    Base,
    FileRecord,
    NeedsReport,
    check,
    file_records,
    find_base,
    find_plans,
    load_target,
    needs,
    needs_schema,
    orphans,
    parse_size,
    who_needs,
)

ROOT = Path(__file__).resolve().parents[3]
DRAFT = ROOT / "tests" / "fixtures" / "cil_documents" / "draft"
INSPECT = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization"
PLAN_FILE = "plan.inspect.synthetic.json"
CONFIG_FILE = "config.synthetic.toml"
SCHEMA = ROOT / "docs" / "schemas" / "needs.schema.json"


@pytest.fixture(autouse=True)
def _quiet_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No site file from the environment or the home folder."""
    monkeypatch.delenv("OKASA_SITES", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def step(
    number: str,
    op: str,
    outputs: list[dict[str, Any]],
    inputs: list[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "id": extra.pop("id", outputs[0]["name"]),
        "number": number,
        "group": int(number.split(".")[0]),
        "op": op,
        "title": extra.pop("title", f"{op} {number}"),
        "inputs": inputs or [],
        "outputs": outputs,
        **extra,
    }


def make_plan(
    config: tuple[str, bytes] = ("run.toml", b"x = 1\n"),
    steps: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> PlanDocument:
    """A plan with a load of ``a.csv``, a step that reads it and one output ``out.csv``."""
    body = steps or [
        step("1.1", "load", [{"name": "a", "file": "a.csv", "sha256": sha(b"a\n")}]),
        step(
            "2.1",
            "reduce",
            [{"name": "out", "file": "out.csv", "sha256": sha(b"out\n")}],
            inputs=["a"],
        ),
    ]
    data = {
        "format": "okasa.plan",
        "format_version": 1,
        "tool": {"name": "tool", "version": "1", "follows": "tool@1", "adapter": "tool"},
        "config": {"path": config[0], "sha256": sha(config[1]), "format": "toml"},
        "okasa_version": "0",
        "run_time": "2026-01-01T00:00:00Z",
        "mode": "inspect",
        "steps": body,
        "complete": True,
        **extra,
    }
    return PlanDocument.model_validate(data)


def run_folder(tmp_path: Path, name: str = "run") -> Path:
    """A folder with the config, ``a.csv`` and ``out.csv`` that :func:`make_plan` names."""
    folder = tmp_path / name
    folder.mkdir()
    (folder / "run.toml").write_bytes(b"x = 1\n")
    (folder / "a.csv").write_bytes(b"a\n")
    (folder / "out.csv").write_bytes(b"out\n")
    return folder


def write_plan(folder: Path, plan: PlanDocument, name: str = "plan.json") -> Path:
    path = folder / name
    path.write_text(plan.to_json(), encoding="utf-8")
    return path


def target(path: Path) -> Any:
    """The target as ``okasa needs`` reads it: a plan, or a document through its adapter."""
    data = json.loads(path.read_bytes())
    if data.get("format") == "okasa.plan":
        plan = PlanDocument.model_validate(data)
    else:
        from okasa.provenance import plan as read_plan

        plan = read_plan(path, adapter="cil_regionalization")
    return load_target(path, plan)


def by_path(report: NeedsReport) -> dict[str, Any]:
    return {f.path: f for f in report.files}


# ------------------------------------------------------------------ status


def test_every_file_present_and_matching_exits_0(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    report = needs(target(write_plan(folder, make_plan())))
    assert {f.status for f in report.files} == {"present, hash matches"}
    assert report.certain and report.exit_code == 0 and report.base == "config hash"
    assert [f.role for f in report.files] == ["config", "source", "derived"]
    assert by_path(report)["a.csv"].reads == ["2.1"]
    assert by_path(report)["out.csv"].writes == ["2.1"]


def test_a_changed_file_differs_and_exits_1(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "a.csv").write_bytes(b"changed\n")
    report = needs(target(write_plan(folder, make_plan())))
    assert by_path(report)["a.csv"].status == "present, hash differs"
    assert report.counts.differs == 1 and report.exit_code == 1


def test_missing_file(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "data/a.csv"}])])
    report = needs(target(write_plan(folder, plan)))
    assert by_path(report)["data/a.csv"].status == "missing"
    assert report.counts.missing == 1 and report.exit_code == 1


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("no hash", "the plan holds no hash"),
        ("folder", "a folder"),
        ("limit", "larger than 1 B"),
        ("no-hash", "--no-hash"),
        ("holder", "it holds this plan"),
    ],
)
def test_present_not_hashed_and_its_reason(tmp_path: Path, case: str, reason: str) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan()
    options: dict[str, Any] = {"hash_limit": None}
    if case == "no hash":
        plan = make_plan(
            steps=[step("1.1", "load", [{"name": "a", "file": "a.csv"}])],
        )
    elif case == "folder":
        (folder / "a.csv").unlink()
        (folder / "a.csv").mkdir()
    elif case == "limit":
        options = {"hash_limit": 1}
    elif case == "no-hash":
        options = {"hash_limit": None, "hash_files": False}
    path = write_plan(folder, plan)
    loaded = target(path)
    if case == "holder":
        loaded.holder = folder / "a.csv"
    report = needs(loaded, **options)
    found = by_path(report)["a.csv"]
    assert found.status == "present, not hashed" and found.reason == reason


@pytest.mark.parametrize(
    ("printed", "reason"),
    [
        ("gs://bucket/a.csv", "remote store"),
        ("s3://bucket/a.csv", "remote store"),
        ("$DATA/a.csv", "variable"),
    ],
)
def test_not_checked_reasons(tmp_path: Path, printed: str, reason: str) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": printed}])])
    report = needs(target(write_plan(folder, plan)))
    found = by_path(report)[printed]
    assert found.status == "not checked" and found.reason == reason
    assert report.exit_code == 1


def test_a_bare_name_that_is_not_under_the_base_may_be_private(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "elsewhere.csv"}])])
    found = by_path(needs(target(write_plan(folder, plan))))["elsewhere.csv"]
    assert found.status == "not checked" and found.reason == "private path, or missing"


def test_no_base_gives_not_checked(tmp_path: Path) -> None:
    folder = tmp_path / "bare"
    folder.mkdir()
    path = write_plan(folder, make_plan())
    report = needs(target(path))
    assert report.base is None
    assert {f.status for f in report.files} == {"not checked"}
    assert {f.reason for f in report.files} == {"no base. Pass --root DIR"}
    assert "Pass --root DIR" in main_text(path)


def main_text(path: Path) -> str:
    from okasa.provenance.needs_text import render

    return render(needs(target(path)))


def test_a_pattern_checks_the_folder_only(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "tree").mkdir()
    plan = make_plan(
        steps=[step("1.1", "load", [{"name": "a", "file": "tree/{gcm}/x.nc4"}])],
    )
    found = by_path(needs(target(write_plan(folder, plan))))["tree"]
    assert found.pattern == "{gcm}/x.nc4"
    assert found.status == "present, not hashed" and found.reason == "pattern not expanded"


def test_a_load_written_by_a_step_of_the_plan_is_derived(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(
        steps=[
            step("1.1", "load", [{"name": "back", "file": "out.csv"}]),
            step("2.1", "reduce", [{"name": "out", "file": "out.csv"}], inputs=["back"]),
        ]
    )
    report = needs(target(write_plan(folder, plan)))
    records = [f for f in report.files if f.path == "out.csv"]
    assert [(f.role, f.reads, f.writes) for f in records] == [("derived", ["2.1"], ["2.1"])]


def test_the_hash_of_the_file_is_never_taken_without_a_hash_in_the_plan(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "a.csv"}])])
    report = needs(target(write_plan(folder, plan)))
    assert by_path(report)["a.csv"].sha256 is None


# ------------------------------------------------------------------ the base


def test_the_base_is_found_in_a_parent_folder(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "plans").mkdir()
    path = write_plan(folder / "plans", make_plan())
    report = needs(target(path))
    assert report.base == "config hash" and report.base_file == "run.toml"
    assert report.base_folder is not None and report.base_folder.endswith("run")
    assert {f.status for f in report.files} == {"present, hash matches"}


def test_a_config_with_another_hash_is_no_base(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "run.toml").write_bytes(b"x = 2\n")
    report = needs(target(write_plan(folder, make_plan())))
    assert report.base is None


def test_root_names_the_base_and_is_trusted(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    elsewhere = tmp_path / "plans"
    elsewhere.mkdir()
    path = write_plan(elsewhere, make_plan())
    assert needs(target(path)).base is None
    report = needs(target(path), roots=[folder])
    assert report.base == "--root"
    assert {f.status for f in report.files} == {"present, hash matches"}


def test_a_document_root_is_in_memory_only_and_root_replaces_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    document = DRAFT / "default.manifest.json"
    first = needs(target(document))
    assert first.base == "document root" and first.base_folder is None
    assert any("not on this machine" in n for n in first.notes)
    assert "/synthetic" not in first.model_dump_json()
    mount = tmp_path / "mount"
    (mount / "pipeline_out").mkdir(parents=True)
    (mount / "pipeline_out" / "statistics.parquet").write_bytes(b"x")
    second = needs(target(document), roots=[mount])
    found = {f.path: f for f in second.files}
    assert second.base == "--root"
    assert found["statistics.parquet"].status == "present, hash differs"
    assert found["pipeline.toml"].status == "missing"


def test_a_declared_site_root_with_two_roots_for_one_name(tmp_path: Path) -> None:
    one, two = tmp_path / "one", tmp_path / "two"
    for folder in (one, two):
        folder.mkdir()
    (two / "a.csv").write_bytes(b"a\n")
    sites = tmp_path / "okasa.sites.toml"
    sites.write_text(f'[roots]\n"{one}" = "lab:"\n"{two}" = "lab:"\n', encoding="utf-8")
    folder = run_folder(tmp_path, "run")
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "lab:a.csv"}])])
    from okasa.provenance.files import parse_sites

    records = file_records(
        plan, label="p", base=find_base(plan, None, [folder], None), sites=parse_sites(sites)
    )
    kept = {r.path: r for r in check(records, hash_limit=None)}
    assert kept["lab:a.csv"].status == "present, not hashed"
    assert kept["lab:a.csv"].where == two / "a.csv"


# ------------------------------------------------------------------ who-needs


def test_who_needs_same_path_and_a_moved_copy(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    write_plan(folder, make_plan())
    plans = find_plans([folder])
    same = who_needs(folder / "a.csv", plans)
    assert [(r.match, r.role) for r in same.references] == [("same path", "source")]
    assert same.exit_code == 0
    moved = tmp_path / "moved"
    moved.mkdir()
    shutil.copy(folder / "a.csv", moved / "renamed.csv")
    other = who_needs(moved / "renamed.csv", plans)
    assert [r.match for r in other.references] == ["same bytes, other path"]
    assert other.exit_code == 0


def test_a_same_name_file_is_a_hint_and_never_counted(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    write_plan(folder, make_plan())
    stranger = tmp_path / "other" / "a.csv"
    stranger.parent.mkdir()
    stranger.write_bytes(b"different\n")
    report = who_needs(stranger, find_plans([folder]))
    assert [r.match for r in report.references] == ["same name only"]
    assert report.exit_code == 1
    from okasa.provenance.needs_text import render

    text = render(report)
    assert "SAME NAME ONLY" in text and "not a reference" in text
    assert "No plan references it." in text


def test_who_needs_a_file_inside_a_named_folder(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "tree").mkdir()
    (folder / "tree" / "leaf.nc4").write_bytes(b"leaf")
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "tree/{gcm}/x.nc4"}])])
    write_plan(folder, plan)
    report = who_needs(folder / "tree" / "leaf.nc4", find_plans([folder]))
    assert [r.match for r in report.references] == ["inside a named folder"]


def test_who_needs_exits_1_for_an_incomplete_plan(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(complete=False, gaps=[{"kind": "unknown-op", "text": "x", "step": "out"}])
    write_plan(folder, plan)
    report = who_needs(folder / "a.csv", find_plans([folder]))
    assert report.references and not report.complete and report.exit_code == 1


def test_who_needs_a_folder_is_an_error(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    with pytest.raises(ValueError, match="is a folder"):
        who_needs(folder, find_plans([folder]))


# ------------------------------------------------------------------ incomplete lists


def gap_plan(kind: str, step_id: str = "a") -> PlanDocument:
    return make_plan(complete=False, gaps=[{"kind": kind, "text": "A sentence.", "step": step_id}])


@pytest.mark.parametrize(
    ("kind", "words"),
    [
        ("upstream", "the files that made this input are not listed"),
        ("unknown-op", "the plan does not state this step"),
        ("unknown-key", "the plan does not state this step"),
        ("not-modelled", "the plan does not state this step"),
        ("unknown-version", "not read. A sentence. It names no file."),
        ("invalid-document", "not read. A sentence. It names no file."),
    ],
)
def test_each_gap_kind_gives_its_line_first(tmp_path: Path, kind: str, words: str) -> None:
    folder = run_folder(tmp_path)
    path = write_plan(folder, gap_plan(kind))
    report = needs(target(path))
    assert [i.kind for i in report.incomplete] == [kind]
    assert words in report.incomplete[0].text and not report.complete
    from okasa.provenance.needs_text import render

    lines = render(report).splitlines()
    assert lines[1] == "INCOMPLETE LIST" and "plan.json" in lines[2]
    assert report.exit_code == 1


def test_an_upstream_line_names_the_step(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    report = needs(target(write_plan(folder, gap_plan("upstream"))))
    assert report.incomplete[0].text.startswith("plan.json · 1.1 load 1.1: ")


def test_a_conflict_gap_adds_no_line(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    report = needs(target(write_plan(folder, gap_plan("conflict"))))
    assert report.incomplete == []


def test_a_plan_that_does_not_say_is_incomplete(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan()
    data = json.loads(plan.to_json())
    del data["complete"]
    data["format_version"] = 1
    path = folder / "plan.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = needs(target(path))
    assert [i.kind for i in report.incomplete] == ["unstated"]
    assert "does not say whether it is complete" in report.incomplete[0].text
    assert report.exit_code == 1


def test_a_config_plan_tree_names_one_leaf() -> None:
    report = needs(target(INSPECT / PLAN_FILE))
    assert [i.kind for i in report.incomplete] == ["upstream", "upstream", "tree-leaf"]
    assert report.incomplete[2].text.endswith(
        "1.1 Monte Carlo tree leaves: the plan names one leaf of the tree. "
        "The other leaves are not listed."
    )


def test_an_unread_document_is_named_and_exits_1(tmp_path: Path) -> None:
    folder = tmp_path / "plans"
    folder.mkdir()
    shutil.copy(DRAFT / "no_version.manifest.json", folder)
    shutil.copy(DRAFT / "default.manifest.json", folder)
    found = find_plans([folder])
    unread = [p for p in found.plans if p.error is not None]
    assert unread == [] or all(p.plan is None for p in unread)
    report = who_needs(folder / "default.manifest.json", found)
    assert report.references and report.exit_code == 1
    kinds = {i.kind for i in report.incomplete}
    assert kinds & {"unknown-version", "not-read"}
    labels = {p.label for p in report.plans}
    assert labels == {"default.manifest.json", "no_version.manifest.json"}


def test_a_plan_that_fails_to_load_is_not_read(tmp_path: Path) -> None:
    folder = tmp_path / "plans"
    folder.mkdir()
    bad = json.loads(make_plan().to_json())
    bad["format_version"] = 9
    (folder / "future.json").write_text(json.dumps(bad), encoding="utf-8")
    found = find_plans([folder])
    assert [(p.label, p.plan) for p in found.plans] == [("future.json", None)]
    report = orphans(folder, found)
    assert [i.kind for i in report.incomplete] == ["not-read"]
    assert report.plans[0].read is False and report.exit_code == 1


# ------------------------------------------------------------------ private paths


def test_no_absolute_path_is_printed_under_a_home_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "home"
    (home / "someone").mkdir(parents=True)
    folder = run_folder(home / "someone", "work")
    path = write_plan(folder, make_plan())
    for argv in (
        ["needs", str(path), "--root", str(folder)],
        ["needs", str(path), "--json"],
        ["who-needs", str(folder / "a.csv"), "--plans", str(folder)],
        ["who-needs", str(folder / "a.csv"), "--plans", str(folder), "--json"],
        ["orphans", str(folder), "--plans", str(folder)],
        ["orphans", str(folder), "--plans", str(folder), "--json"],
        ["needs", str(DRAFT / "default.manifest.json"), "--root", str(folder), "--json"],
    ):
        main(argv)
        out = capsys.readouterr().out
        assert str(tmp_path) not in out and str(home) not in out, argv
        assert "/Users" not in out and "/private" not in out, argv
        if "--json" in argv:
            assert absolute_paths(json.loads(out)) == []


# ------------------------------------------------------------------ chains


def test_a_chain_follows_a_source_to_the_plan_that_made_it() -> None:
    start = target(DRAFT / "stage_reduce.manifest.json")
    plans = find_plans([DRAFT])
    report = needs(start, plans=plans)
    chained = [f for f in report.files if f.via is not None]
    assert {"montecarlo", "adm1_per_source"} <= {f.path for f in chained}
    assert {f.via for f in chained} == {"leaves"}
    assert "stage_aggregate.manifest.json" in {f.plan for f in chained}
    from okasa.provenance.needs_text import render

    assert "needed through leaves" in render(report)
    off = needs(start, plans=plans, depth=0)
    assert [f for f in off.files if f.via is not None] == []


def test_a_chain_beyond_the_depth_is_said(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    one = make_plan(
        config=("one.toml", b"1"),
        steps=[
            step("1.1", "load", [{"name": "x", "file": "mid.csv", "sha256": sha(b"mid")}]),
            step("2.1", "reduce", [{"name": "o", "file": "out.csv"}], inputs=["x"]),
        ],
    )
    two = make_plan(
        config=("two.toml", b"2"),
        steps=[
            step("1.1", "load", [{"name": "y", "file": "raw.csv", "sha256": sha(b"raw")}]),
            step("2.1", "reduce", [{"name": "m", "file": "mid.csv", "sha256": sha(b"mid")}], ["y"]),
        ],
    )
    three = make_plan(
        config=("three.toml", b"3"),
        steps=[
            step("1.1", "load", [{"name": "z", "file": "src.csv"}]),
            step("2.1", "reduce", [{"name": "r", "file": "raw.csv", "sha256": sha(b"raw")}], ["z"]),
        ],
    )
    plans = folder / "plans"
    plans.mkdir()
    write_plan(plans, one, "one.json")
    write_plan(plans, two, "two.json")
    write_plan(plans, three, "three.json")
    start = target(plans / "one.json")
    shallow = needs(start, plans=find_plans([plans]), depth=1)
    assert {f.plan for f in shallow.files if f.via} == {"two.json"}
    assert any("made by a plan beyond --depth 1" in i.text for i in shallow.incomplete)
    deep = needs(start, plans=find_plans([plans]), depth=2)
    assert {f.plan for f in deep.files if f.via} == {"two.json", "three.json"}
    assert not any("beyond" in i.text for i in deep.incomplete)


def test_a_source_made_by_a_document_is_found_by_its_hash(tmp_path: Path) -> None:
    folder = tmp_path / "plans"
    folder.mkdir()
    maker = make_plan(
        config=("m.toml", b"m"),
        document={
            "sha256": "d" * 64,
            "path": "doc.json",
            "kind": "manifest",
        },
        source="as-run",
    )
    reader = make_plan(
        steps=[
            step(
                "1.1",
                "load",
                [{"name": "leaves", "file": "leaves", "document_sha256": "d" * 64}],
            ),
            step("2.1", "reduce", [{"name": "o", "file": "o.csv"}], ["leaves"]),
        ]
    )
    write_plan(folder, maker, "maker.json")
    write_plan(folder, reader, "reader.json")
    report = needs(target(folder / "reader.json"), plans=find_plans([folder]))
    assert {p.label for p in report.plans} == {"reader.json", "maker.json"}
    lone = needs(target(folder / "reader.json"), plans=find_plans([folder / "reader.json"]))
    assert any("made by no plan under --plans" in i.text for i in lone.incomplete)


def test_a_cycle_of_two_plans_stops_and_says_so(tmp_path: Path) -> None:
    folder = tmp_path / "plans"
    folder.mkdir()
    a = make_plan(
        config=("a.toml", b"a"),
        steps=[
            step("1.1", "load", [{"name": "x", "file": "x.csv", "sha256": sha(b"x")}]),
            step("2.1", "reduce", [{"name": "y", "file": "y.csv", "sha256": sha(b"y")}], ["x"]),
        ],
    )
    b = make_plan(
        config=("b.toml", b"b"),
        steps=[
            step("1.1", "load", [{"name": "y", "file": "y.csv", "sha256": sha(b"y")}]),
            step("2.1", "reduce", [{"name": "x", "file": "x.csv", "sha256": sha(b"x")}], ["y"]),
        ],
    )
    write_plan(folder, a, "a.json")
    write_plan(folder, b, "b.json")
    report = needs(target(folder / "a.json"), plans=find_plans([folder]), depth=5)
    assert "cycle at a.json" in report.notes


# ------------------------------------------------------------------ discovery


def test_discovery_recurses_and_skips_with_reasons(tmp_path: Path) -> None:
    top = tmp_path / "plans"
    (top / "deep" / "deeper").mkdir(parents=True)
    (top / ".hidden").mkdir()
    (top / "node_modules").mkdir()
    (top / "real").mkdir()
    write_plan(top, make_plan(config=("a.toml", b"a")), "a.json")
    write_plan(top / "deep" / "deeper", make_plan(config=("b.toml", b"b")), "b.json")
    write_plan(top / ".hidden", make_plan(config=("c.toml", b"c")), "c.json")
    write_plan(top / "node_modules", make_plan(config=("d.toml", b"d")), "d.json")
    os.symlink(top / "deep", top / "link", target_is_directory=True)
    (top / "notes.json").write_text('{"a": 1}', encoding="utf-8")
    (top / "broken.json").write_text("{not json", encoding="utf-8")
    (top / "readme.md").write_text("text", encoding="utf-8")
    (top / "plain.parquet").write_bytes(b"not parquet")
    found = find_plans([top])
    assert sorted(p.label for p in found.plans) == ["a.json", "b.json"]
    reasons = {Path(s.path).name: s.reason for s in found.skipped}
    assert reasons["notes.json"] == "not a plan" and reasons["broken.json"] == "not a plan"
    assert "readme.md" not in reasons
    assert reasons["plain.parquet"] in ("holds no plan", "needs the parquet extra")
    assert "c.json" not in reasons and "d.json" not in reasons


def test_the_same_plan_found_twice_is_read_once(tmp_path: Path) -> None:
    folder = tmp_path / "plans"
    folder.mkdir()
    plan = make_plan()
    write_plan(folder, plan, "one.json")
    write_plan(folder, plan, "two.json")
    annotated = json.loads(plan.to_json())
    annotated["annotations"] = {"run": {"user.note": "later"}, "steps": {}}
    annotated["format_version"] = 1
    (folder / "three.json").write_text(json.dumps(annotated), encoding="utf-8")
    assert len(find_plans([folder]).plans) == 1


def test_a_missing_plans_path_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        find_plans([tmp_path / "nothing"])


def test_a_sidecar_is_a_plan(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    write_plan(folder, make_plan(), "out.csv.plan.json")
    found = find_plans([folder])
    assert [p.label for p in found.plans] == ["out.csv.plan.json"]


# ------------------------------------------------------------------ orphans


def test_orphans_lists_what_no_plan_references(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "stray.txt").write_bytes(b"stray")
    (folder / "sub").mkdir()
    (folder / "sub" / "copy.csv").write_bytes(b"a\n")
    write_plan(folder, make_plan())
    report = orphans(folder, find_plans([folder]))
    assert [u.path for u in report.unreferenced] == ["stray.txt"]
    assert report.unreferenced[0].size == 5
    assert report.exit_code == 0


def test_orphans_matches_by_name_only_as_a_hint(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "sub").mkdir()
    (folder / "sub" / "out.csv").write_bytes(b"other bytes\n")
    write_plan(folder, make_plan())
    report = orphans(folder, find_plans([folder]))
    assert [(u.path, u.same_name) for u in report.unreferenced] == [("sub/out.csv", ["plan.json"])]


def test_orphans_no_recurse_and_hidden_files(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "sub").mkdir()
    (folder / "sub" / "deep.txt").write_bytes(b"d")
    (folder / ".DS_Store").write_bytes(b"d")
    write_plan(folder, make_plan())
    plans = find_plans([folder])
    assert [u.path for u in orphans(folder, plans).unreferenced] == ["sub/deep.txt"]
    assert orphans(folder, plans, recurse=False).unreferenced == []


def test_orphans_wording_and_footer(tmp_path: Path) -> None:
    from okasa.provenance.needs_text import render

    folder = run_folder(tmp_path)
    (folder / "stray.txt").write_bytes(b"stray")
    write_plan(folder, make_plan())
    text = render(orphans(folder, find_plans([folder])))
    lines = text.splitlines()
    assert lines[0] == "FILES THAT NO KNOWN PLAN REFERENCES · in run"
    assert all("no known plan references it" in line for line in lines[2:3])
    assert lines[-2].endswith("matched by path only.")
    assert lines[-1].startswith("okasa deletes nothing.")
    empty = tmp_path / "empty"
    empty.mkdir()
    again = render(orphans(empty, find_plans([folder])))
    assert again.splitlines()[0].startswith("FILES THAT NO KNOWN PLAN REFERENCES")
    assert "okasa deletes nothing." in again and "matched by path only." in again


def test_orphans_with_no_plan_is_never_certain(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plans = tmp_path / "plans"
    plans.mkdir()
    report = orphans(folder, find_plans([plans]))
    assert len(report.unreferenced) == 3 and report.exit_code == 1


def test_orphans_counts_a_private_record_unmatched(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "gs://b/a.csv"}])])
    write_plan(folder, plan)
    report = orphans(folder, find_plans([folder]))
    assert report.unmatched_records >= 1 and report.exit_code == 1


def test_orphans_counts_files_above_the_limit(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "big.bin").write_bytes(b"x" * 50)
    write_plan(folder, make_plan())
    report = orphans(folder, find_plans([folder]), hash_limit=10)
    assert report.above_limit == 1
    assert "big.bin" in {u.path for u in report.unreferenced}


def test_a_moved_copy_is_not_an_orphan(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    copies = tmp_path / "copies"
    copies.mkdir()
    shutil.copy(folder / "a.csv", copies / "renamed.csv")
    write_plan(folder, make_plan())
    assert orphans(copies, find_plans([folder])).unreferenced == []


# ------------------------------------------------------------------ never deletes


MODULES = [
    ROOT / "src" / "okasa" / "provenance" / "needs.py",
    ROOT / "src" / "okasa" / "provenance" / "needs_text.py",
]
FORBIDDEN = {
    "unlink",
    "remove",
    "rmtree",
    "rmdir",
    "rename",
    "replace",
    "move",
    "write_text",
    "write_bytes",
    "touch",
    "mkdir",
    "symlink",
    "system",
    "run",
    "Popen",
}


@pytest.mark.parametrize("module", MODULES, ids=lambda p: p.name)
def test_the_modules_call_nothing_that_deletes_or_writes(module: Path) -> None:
    tree = ast.parse(module.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = (
            node.func.attr
            if isinstance(node.func, ast.Attribute)
            else node.func.id
            if isinstance(node.func, ast.Name)
            else ""
        )
        assert name not in FORBIDDEN, f"{module.name} calls {name} at line {node.lineno}"
        if name == "open" and len(node.args) > 1:
            mode = node.args[1]
            assert not (isinstance(mode, ast.Constant) and set(str(mode.value)) & set("wax+"))
        for keyword in node.keywords:
            if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                assert not set(str(keyword.value.value)) & set("wax+")


def test_no_option_asks_to_delete() -> None:
    parser = _parser()
    sub = next(a for a in parser._actions if hasattr(a, "choices") and a.choices)
    for name in ("needs", "who-needs", "orphans"):
        flags = [s for a in sub.choices[name]._actions for s in a.option_strings]
        assert flags and not any("delete" in f or "remove" in f for f in flags)


def test_no_line_of_output_is_a_shell_command(tmp_path: Path) -> None:
    from okasa.provenance.needs_text import render

    folder = run_folder(tmp_path)
    (folder / "stray.txt").write_bytes(b"stray")
    write_plan(folder, make_plan())
    plans = find_plans([folder])
    texts = [
        render(orphans(folder, plans)),
        render(who_needs(folder / "a.csv", plans)),
        render(needs(target(folder / "plan.json"))),
    ]
    for text in texts:
        for line in text.splitlines():
            assert not line.lstrip().startswith(("rm ", "mv ", "del ", "rm -", "$ "))


def test_the_commands_leave_every_file_as_it_was(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    write_plan(folder, make_plan())

    def snapshot() -> dict[str, tuple[int, int]]:
        return {
            str(p.relative_to(tmp_path)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(tmp_path.rglob("*"))
            if p.is_file()
        }

    before = snapshot()
    for argv in (
        ["needs", str(folder / "plan.json")],
        ["who-needs", str(folder / "a.csv"), "--plans", str(folder)],
        ["orphans", str(folder), "--plans", str(folder)],
    ):
        main(argv)
    assert snapshot() == before


# ------------------------------------------------------------------ exit codes and JSON


def test_exit_codes_of_the_three_commands(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = run_folder(tmp_path)
    plan = write_plan(folder, make_plan())
    plans = ["--plans", str(folder)]
    assert main(["needs", str(plan)]) == 0
    assert main(["who-needs", str(folder / "a.csv"), *plans]) == 0
    assert main(["orphans", str(folder), *plans]) == 0
    (folder / "a.csv").write_bytes(b"changed\n")
    assert main(["needs", str(plan)]) == 1
    (folder / "stray.txt").write_bytes(b"x")
    assert main(["who-needs", str(folder / "stray.txt"), *plans]) == 1
    assert main(["needs", str(tmp_path / "nothing.json")]) == 2
    assert main(["who-needs", str(tmp_path / "nothing.csv"), *plans]) == 2
    assert main(["orphans", str(tmp_path / "nothing"), *plans]) == 2
    assert main(["orphans", str(folder), "--plans", str(tmp_path / "nothing")]) == 2
    assert main(["needs", str(plan), "--hash-limit", "lots"]) == 2
    assert main(["needs", str(plan), "--root", str(tmp_path / "nothing")]) == 2
    with pytest.raises(SystemExit) as error:
        main(["who-needs", str(folder / "a.csv")])
    assert error.value.code == 2
    capsys.readouterr()


@pytest.mark.parametrize(
    ("text", "size"),
    [("1GiB", 1 << 30), ("500MB", 500_000_000), ("0", 0), ("none", None), ("2 KiB", 2048)],
)
def test_parse_size(text: str, size: int | None) -> None:
    assert parse_size(text) == size


def test_parse_size_refuses_nonsense() -> None:
    with pytest.raises(ValueError, match="not a size"):
        parse_size("lots")


def test_json_validates_against_the_schema(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = run_folder(tmp_path)
    plan = write_plan(folder, make_plan())
    (folder / "stray.txt").write_bytes(b"x")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    for argv in (
        ["needs", str(plan)],
        ["who-needs", str(folder / "a.csv"), "--plans", str(folder)],
        ["orphans", str(folder), "--plans", str(folder)],
    ):
        code = main([*argv, "--json"])
        data = json.loads(capsys.readouterr().out)
        jsonschema.validate(data, schema)
        assert data["format"] == "okasa.needs" and data["format_version"] == 1
        for key in ("incomplete", "plans", "skipped", "files", "references", "unreferenced"):
            assert isinstance(data[key], list)
        assert data["certain"] == (code == 0)


def test_json_goes_to_the_named_file_only(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = write_plan(folder, make_plan())
    out = tmp_path / "answer.json"
    assert main(["needs", str(plan), "--json", "-o", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["command"] == "needs"


def test_the_schema_file_is_fresh() -> None:
    """Regenerate with: okasa schema --kind needs -o docs/schemas/needs.schema.json"""
    assert json.loads(SCHEMA.read_text(encoding="utf-8")) == needs_schema()


def test_the_schema_command_prints_it(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["schema", "--kind", "needs"]) == 0
    assert json.loads(capsys.readouterr().out) == needs_schema()


# ------------------------------------------------------------------ golden text


TREE_LINES = (
    "  plan.inspect.synthetic.json · 1.1 Monte Carlo tree leaves: the files that made this "
    "input are not listed.\n"
    "  plan.inspect.synthetic.json · 1.2 Sibling leaves: the files that made this input are "
    "not listed.\n"
    "  plan.inspect.synthetic.json · 1.1 Monte Carlo tree leaves: the plan names one leaf of "
    "the tree. The other leaves are not listed.\n"
)


def run_text(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = main(list(argv))
    return code, capsys.readouterr().out


MANIFEST_GOLDEN = """\
needs · default.manifest.json · as-run · cil_regionalization 70c4ab5 · list incomplete
INCOMPLETE LIST
  default.manifest.json · 1.1 Tree of leaf files: the files under montecarlo that match {batch}/{rcp}/{gcm}/{iam}/{ssp}/mortality_damages_IR_batch.nc4 are not checked one by one.
  default.manifest.json · 1.2 Sibling files: the files under montecarlo that match {batch}/{rcp}/{gcm}/{iam}/{ssp}/mortality_damages_IR_batch-histclim.nc4 are not checked one by one.
paths from the document's root, which is not shown · hashes up to 1 GiB

  role      path                   steps        hash      status
  document  default.manifest.json  -            90746e45  present, hash matches
  config    pipeline.toml          -            f8c81fb3  missing
  source    montecarlo             reads 2.1    -         missing
              {batch}/{rcp}/{gcm}/{iam}/{ssp}/mortality_damages_IR_batch.nc4
  source    montecarlo             reads 2.3    -         missing
              {batch}/{rcp}/{gcm}/{iam}/{ssp}/mortality_damages_IR_batch-histclim.nc4
  source    adm1_per_source        reads 2.6    -         missing
  source    smme.csv               reads 2.10   160f860c  missing
  derived   statistics.parquet     writes 3.10  7922ea77  missing

7 files: 1 present, 6 missing. The list is incomplete. The root of the document is not on this machine. Pass --root DIR.
"""  # noqa: E501

INSPECT_GOLDEN = """\
needs · plan.inspect.synthetic.json · config · cil_regionalization 70c4ab5 · incomplete, 2 gaps
INCOMPLETE LIST
  plan.inspect.synthetic.json · 1.1 Monte Carlo tree leaves: the files that made this input are not listed.
  plan.inspect.synthetic.json · 1.2 Sibling leaves: the files that made this input are not listed.
  plan.inspect.synthetic.json · 1.1 Monte Carlo tree leaves: the plan names one leaf of the tree. The other leaves are not listed.
no base folder for relative paths. Pass --root DIR · hashes up to 1 GiB

  role     path                                      steps           hash      status
  config   config.synthetic.toml                     -               7ae88880  not checked
  source   montecarlo/batch0/rcp85/gcm-a/high/SSP3/  reads 2.1       45eac4d0  not checked
           synthetic_damages-levels.nc4
  source   montecarlo/batch0/rcp85/gcm-a/high/SSP3/  reads 2.1       e1063def  not checked
           synthetic_damages-histclim-levels.nc4
  source   weights/weights.parquet                   reads 2.2       e5cddfdb  not checked
  source   smme/rcp85_SMME_weights.tsv               reads 3.1, 3.2  f5f125f9  not checked
  derived  out/synthetic_extensive_rcp85.parquet     writes 3.5      -         not checked

6 files: 0 present, 6 not checked. The list is incomplete.
"""  # noqa: E501


def test_golden_needs_of_a_manifest(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    code, out = run_text(
        capsys, "needs", "tests/fixtures/cil_documents/draft/default.manifest.json"
    )
    assert (code, out) == (1, MANIFEST_GOLDEN)


def test_golden_needs_of_a_config_plan(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    code, out = run_text(
        capsys, "needs", f"tests/fixtures/adapters/cil_regionalization/{PLAN_FILE}"
    )
    assert (code, out) == (1, INSPECT_GOLDEN)


def test_a_file_not_under_a_base_okasa_chose_is_not_found_there_and_stays_missing_in_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    inspect_run(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, out = run_text(capsys, "needs", f"plans/{PLAN_FILE}", "--json")
    files = json.loads(out)["files"]
    lost = [f for f in files if f["status"] == "missing"]
    assert code == 1 and lost
    assert all(f["reason"] == "not found under plans. Pass --root DIR" for f in lost)


def inspect_run(tmp_path: Path) -> tuple[Path, Path]:
    """The layout of a synthetic run, with a synthetic statistics file.

    Returns the run folder and a folder of plans: a copy of the inspect plan of the synthetic
    config with the hash of the synthetic files written in.
    """
    lib = tmp_path / "lib"
    lib.mkdir()
    shutil.copy(INSPECT / CONFIG_FILE, lib / CONFIG_FILE)
    (lib / "out").mkdir()
    stats = b"synthetic statistics\n"
    (lib / "out" / "synthetic_extensive_rcp85.parquet").write_bytes(stats)
    (lib / "out" / "synthetic_extensive_rcp85.manifest.json").write_bytes(b"{" + b" " * 4600 + b"}")
    (lib / "weights").mkdir()
    (lib / "weights" / "weights.parquet").write_bytes(b"weights")
    (lib / "weights" / "weights.manifest.json").write_bytes(b"{}")
    plans = tmp_path / "plans"
    plans.mkdir()
    data = json.loads((INSPECT / PLAN_FILE).read_text(encoding="utf-8"))
    data["config"]["sha256"] = sha((INSPECT / CONFIG_FILE).read_bytes())
    for item in data["steps"]:
        for out in item["outputs"]:
            if out.get("file") == "out/synthetic_extensive_rcp85.parquet":
                out["sha256"] = sha(stats)
            if out.get("file") == "weights/weights.parquet":
                out["sha256"] = sha(b"weights")
    (plans / PLAN_FILE).write_text(json.dumps(data, indent=2), encoding="utf-8")
    shutil.copy(INSPECT / CONFIG_FILE, plans / CONFIG_FILE)
    return lib, plans


def test_golden_who_needs_by_bytes_under_another_base(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    inspect_run(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, out = run_text(
        capsys, "who-needs", "lib/out/synthetic_extensive_rcp85.parquet", "--plans", "plans"
    )
    assert code == 1
    assert out == (
        "INCOMPLETE LIST\n"
        + TREE_LINES
        + "who-needs · synthetic_extensive_rcp85.parquet · 1 plan read under plans · 0 skipped\n"
        "\n"
        "  plan                         role     steps       match\n"
        "  plan.inspect.synthetic.json  derived  writes 3.5  same bytes, other path\n"
        "\n"
        "1 plan references it. 1 plan is incomplete (upstream). Exit 1.\n"
    )


def test_golden_orphans_of_the_output_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    inspect_run(tmp_path)
    monkeypatch.chdir(tmp_path)
    code, out = run_text(capsys, "orphans", "lib/out", "--plans", "plans")
    assert code == 1
    assert out == (
        "INCOMPLETE: 1 of 1 plans read is incomplete, so a file listed here may still be needed.\n"
        + TREE_LINES
        + "\n"
        "FILES THAT NO KNOWN PLAN REFERENCES · in lib/out\n"
        "  path                                     size    note\n"
        "  synthetic_extensive_rcp85.manifest.json  4.6 kB  no known plan references it\n"
        "\n"
        "1 plan read, 1 incomplete, 0 not read. 0 records unmatched for a private or "
        "unresolvable path. 0 files above the hash limit matched by path only.\n"
        "okasa deletes nothing. A file listed here may be needed by a run with no plan, "
        "or by a step a plan does not state.\n"
    )


def test_orphans_shows_the_weights_manifest_the_plan_does_not_name(tmp_path: Path) -> None:
    lib, plans = inspect_run(tmp_path)
    weights = lib / "weights"
    report = orphans(weights, find_plans([plans]), roots=[lib])
    listed = {u.path for u in report.unreferenced}
    assert "weights.manifest.json" in listed
    assert "weights.parquet" not in listed


def test_the_records_hold_no_absolute_path(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    plan = make_plan()
    base = Base((folder,), "--root", "run")
    for record in file_records(plan, label="p", base=base):
        assert isinstance(record, FileRecord)
        assert "/" not in record.path or not record.path.startswith("/")
        assert record.where is not None and record.where.is_absolute()
        assert str(folder) not in repr(record)


def test_a_pattern_folder_never_gives_exit_0(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    (folder / "tree").mkdir()
    plan = make_plan(steps=[step("1.1", "load", [{"name": "a", "file": "tree/{gcm}/x.nc4"}])])
    report = needs(target(write_plan(folder, plan)))
    assert [i.kind for i in report.incomplete] == ["pattern"]
    assert report.incomplete[0].text.endswith(
        "the files under tree that match {gcm}/x.nc4 are not checked one by one."
    )
    assert by_path(report)["tree"].status == "present, not hashed"
    assert report.exit_code == 1


def test_orphans_and_who_needs_say_incomplete_before_the_table(tmp_path: Path) -> None:
    from okasa.provenance.needs_text import render

    folder = run_folder(tmp_path)
    write_plan(folder, gap_plan("upstream"))
    plans = find_plans([folder])
    first = render(orphans(folder, plans)).splitlines()[0]
    assert first == (
        "INCOMPLETE: 1 of 1 plans read is incomplete, so a file listed here may still be needed."
    )
    assert render(who_needs(folder / "a.csv", plans)).startswith("INCOMPLETE LIST\n")


def test_orphans_never_says_a_file_is_unused_or_safe(tmp_path: Path) -> None:
    from okasa.provenance.needs_text import render

    folder = run_folder(tmp_path)
    (folder / "stray.txt").write_bytes(b"x")
    write_plan(folder, gap_plan("upstream"))
    text = render(orphans(folder, find_plans([folder]))).lower()
    for word in ("unused", "safe", "remove", "clean", "unneeded"):
        assert word not in text
    assert text.count("delete") == 1 and "okasa deletes nothing" in text


def test_the_total_says_paths_when_an_entry_is_a_folder(tmp_path: Path) -> None:
    folder = run_folder(tmp_path)
    assert " files: 3 present" in main_text(write_plan(folder, make_plan())).replace("\n", " ")
    (folder / "a.csv").unlink()
    (folder / "a.csv").mkdir()
    text = main_text(write_plan(folder, make_plan(), "other.json"))
    assert "3 paths: 3 present" in text
    assert "files:" not in text
