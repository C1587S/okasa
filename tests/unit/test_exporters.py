"""Mermaid and DOT exports: structure, escaping, groups and determinism."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

import okasa as dt
from okasa.backends.dot import to_dot
from okasa.backends.mermaid import to_mermaid
from okasa.scene.parts import plan_coverage
from okasa.semantics.nesting import nest_groups

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = sorted(p.parent.name for p in (ROOT / "examples").glob("*/spec.yaml"))
HOSTILE = '"]; end\nsubgraph x["<script>alert(1)</script>"] & # %% --> } ; \\'


FLOWS = ROOT / "tests" / "fixtures" / "flows"


def _model(name: str):
    return dt.load(ROOT / "examples" / name / "spec.yaml").model()


def _hostile() -> dt.Flow:
    flow = dt.Flow(HOSTILE, id="hostile")
    a = flow.data("a", dims=["x"], id="a.b-c", label=HOSTILE)
    op = flow.op("f", [a], id="end", label=HOSTILE, symbol="Σ")
    b = flow.data("b", inputs=[op], id="b", label=HOSTILE)
    flow.connect(a, b, kind="reference", label=HOSTILE)
    flow.group("stage", [a, op], id="s", label=HOSTILE, tag="1")
    return flow


@pytest.mark.parametrize("name", EXAMPLES)
def test_mermaid_lists_every_node_and_edge(name: str) -> None:
    model = _model(name)
    text = to_mermaid(model)
    assert text.startswith("---\ntitle: ")
    assert "flowchart LR" in text
    assert "Glyphs, dimension lanes, role colours and checks are lost" in text
    models = [model] if hasattr(model, "nodes") else [v.model for v in model.variants]
    nodes = sum(len(m.nodes) for m in models)
    edges = sum(len(m.edges) for m in models)
    declared = re.findall(r"^\s*(n_\w+)(?:\[|\()", text, re.M)
    assert len(declared) == nodes
    assert len(set(declared)) == len(declared), "ids must be unique"
    assert len(re.findall(r"(-->|\.->)", text)) == edges
    assert text.count("subgraph ") == len(re.findall(r"^\s*end$", text, re.M))
    assert to_mermaid(model) == text


@pytest.mark.parametrize("name", EXAMPLES)
def test_dot_lists_every_node_and_edge(name: str) -> None:
    model = _model(name)
    text = to_dot(model)
    assert text.startswith("// Exported by okasa.")
    assert f'digraph "{model.id}" {{' in text
    models = [model] if hasattr(model, "nodes") else [v.model for v in model.variants]
    assert len(re.findall(r"\[shape=", text)) == sum(len(m.nodes) for m in models)
    assert text.count(" -> ") == sum(len(m.edges) for m in models)
    assert text.count("{") == text.count("}")
    assert to_dot(model) == text


def test_direction_is_checked() -> None:
    model = _model("quickstart")
    assert "flowchart TB" in to_mermaid(model, direction="TB")
    assert "rankdir=TB" in to_dot(model, direction="TB")
    for export in (to_mermaid, to_dot):
        with pytest.raises(ValueError, match="direction must be"):
            export(model, direction="RL")


def test_mermaid_escapes_hostile_text() -> None:
    text = to_mermaid(_hostile().model())
    body = text.split("flowchart LR\n", 1)[1]
    for line in body.splitlines():
        # one label per line: its quotes are the first and the last on the line
        assert line.count('"') in (0, 2), line
        assert "<script" not in line and "\\" not in line
    assert "#quot;" in body and "#lt;script#gt;" in body and "#35;" in body and "#92;" in body
    assert "<br/>" in body
    assert re.search(r"^\s*n_end\(\[", body, re.M), "the reserved word `end` must not be an id"
    assert re.search(r"^\s*n_a_b_c\[", body, re.M)


def test_dot_escapes_hostile_text() -> None:
    text = to_dot(_hostile().model())
    for line in text.splitlines():
        unescaped = re.sub(r"\\.", "", line)
        assert unescaped.count('"') % 2 == 0, line
    assert '\\"]; end\\nsubgraph' in text


def test_execution_shows_in_both_exports() -> None:
    model = dt.load(FLOWS / "surge_array.synthetic" / "spec.yaml").model()
    mermaid = to_mermaid(model)
    assert '-. "afterok" .->' in mermaid and '-. "afternotok" .->' in mermaid
    assert re.search(r'n_results\[\("Results<br/>gauge, return_period<br/>project"\)\]', mermaid)
    dot = to_dot(model)
    assert '"surge" [shape=box3d' in dot and "array 0-199%20" in dot
    assert '"prep" [shape=tab' in dot
    assert '"results" [shape=cylinder' in dot
    assert '"surge" -> "triage" [label="afternotok", style=dashed];' in dot


def test_groups_nest_by_containment() -> None:
    model = dt.load(FLOWS / "method_stages.synthetic.yaml").model()
    tree = nest_groups(model)
    assert tree.group_parent["source"] == "forcing_stage"
    assert tree.node_parent["forcing"] == "source"
    assert tree.node_parent["winds"] == "forcing_stage"
    assert tree.children["forcing_stage"] == ("winds", "source")
    assert set(tree.descendants("forcing_stage")) == {"winds", "forcing", "dtopo"}
    assert tree.ancestors("dtopo") == ("source", "forcing_stage")
    mermaid = to_mermaid(model)
    inner = mermaid.index('["one of · Source of the waves"]')
    assert mermaid.index('["3 Forcing"]') < inner < mermaid.index("n_dtopo[")


def test_overlapping_groups_give_each_node_one_parent() -> None:
    flow = dt.Flow("Overlap (synthetic)", id="overlap")
    ids = [flow.data(n, dims=["x"]) for n in "abcd"]
    flow.group("each_of", ids[:3], id="big")
    flow.group("each_of", ids[2:], id="small")
    flow.group("each_of", ids[2:], id="twin")
    tree = nest_groups(flow.model())
    assert tree.node_parent == {"a": "big", "b": "big", "c": "small", "d": "small"}
    assert tree.children["twin"] == ()
    assert tree.group_parent == {"big": None, "small": None, "twin": None}


@pytest.mark.skipif(shutil.which("dot") is None, reason="graphviz is not installed")
@pytest.mark.parametrize("name", EXAMPLES)
def test_graphviz_accepts_the_export(name: str) -> None:
    done = subprocess.run(
        ["dot", "-Tsvg"],
        input=to_dot(_model(name)).encode("utf-8"),
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[:400]
    assert done.stdout.lstrip().startswith(b"<?xml")


@pytest.mark.skipif(shutil.which("dot") is None, reason="graphviz is not installed")
def test_graphviz_accepts_hostile_text() -> None:
    done = subprocess.run(
        ["dot", "-Tsvg"],
        input=to_dot(_hostile().model()).encode("utf-8"),
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")[:400]


TUTORIAL = ROOT / "docs" / "tutorial"


def _tutorial(name: str):
    return dt.load(TUTORIAL / name).model()


def test_an_incomplete_plan_says_so_in_mermaid_and_dot() -> None:
    model = _tutorial("unknown.yaml")
    text = to_mermaid(model)
    assert text.splitlines()[1].startswith('title: "INCOMPLETE: 1 gap. ')
    assert 'n_clean(["ƒ clean the readings<br/>?"]):::unknown' in text
    assert "classDef unknown stroke-dasharray" in text
    dot = to_dot(model)
    assert "INCOMPLETE: 1 gap" in dot.splitlines()[3]
    assert '"clean" [shape=ellipse, style="dashed", label="ƒ  clean the readings\\n[?]"]' in dot


def test_a_complete_plan_gets_no_notice() -> None:
    model = _tutorial("monthly.yaml")
    assert "INCOMPLETE" not in to_mermaid(model) + to_dot(model)
    assert "unknown" not in to_mermaid(model)


def test_stated_coverage_prints_the_line_of_the_other_figures() -> None:
    model = _tutorial("stations.yaml")
    line = "Coverage: 2 of 12 stations left out at 2.1: no region in the lookup table."
    assert line in to_mermaid(model)
    assert line in to_dot(model)
    assert line == f"Coverage: {plan_coverage(model)}"


def test_an_unknown_step_without_a_stated_gap_is_dashed(tmp_path: Path) -> None:
    import yaml

    spec = yaml.safe_load((TUTORIAL / "unknown.yaml").read_text(encoding="utf-8"))
    del spec["meta"]
    (tmp_path / "bare.yaml").write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    model = dt.load(tmp_path / "bare.yaml").model()
    text = to_mermaid(model)
    assert ":::unknown" in text and text.splitlines()[1].startswith('title: "INCOMPLETE: 1 gap')
    assert 'style="dashed"' in to_dot(model)
