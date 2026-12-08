"""The code examples in the documentation must run.

Blocks are found by an HTML comment on the line before a fenced block:
``<!-- example: layout -->``, ``<!-- example: python -->`` and
``<!-- example: nodetype -->``. The README quickstart is checked by its commands.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest

import okasa as dt
from okasa.cli import main
from okasa.layouts import _REGISTRY
from okasa.testing import check_scene, check_svg
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
TUTORIAL = ROOT / "docs" / "tutorial"
EXAMPLES = sorted((ROOT / "examples").glob("*/spec.yaml"))


def blocks(path: Path, name: str) -> list[str]:
    """Return the Python code blocks that follow ``<!-- example: name -->``."""
    text = path.read_text(encoding="utf-8")
    pattern = rf"<!-- example: {re.escape(name)} -->\s*\n```python\n(.*?)```"
    return re.findall(pattern, text, flags=re.DOTALL)


def flow_specs() -> list[Path]:
    flows = []
    for spec in EXAMPLES:
        if "kind: flow" in spec.read_text(encoding="utf-8"):
            flows.append(spec)
    return flows


@pytest.fixture(scope="module")
def guide_layout() -> str:
    """Run the layout of the guide and return its name."""
    found = blocks(ROOT / "docs" / "write-a-layout.md", "layout")
    assert len(found) == 1, "docs/write-a-layout.md needs exactly one layout example"
    lines = found[0].strip().splitlines()
    assert 30 <= len(lines) <= 50, f"the layout example has {len(lines)} lines"
    exec(compile(found[0], "write-a-layout.md", "exec"), {"__name__": "docs_layout"})
    name = "steps"
    assert name in dt.available_layouts()
    yield name
    _REGISTRY.pop(name, None)


def test_there_are_flow_examples() -> None:
    assert len(flow_specs()) >= 2


@pytest.mark.parametrize("spec", flow_specs(), ids=lambda p: p.parent.name)
def test_layout_guide_renders_every_example(spec: Path, guide_layout: str) -> None:
    flow = dt.load(spec)
    assert isinstance(flow, dt.Flow)
    check_scene(flow.scene(layout=guide_layout))
    check_scene(flow.scene(layout=guide_layout, detail="minimal"))
    check_svg(flow.to_svg(layout=guide_layout))


@pytest.mark.parametrize("spec", flow_specs(), ids=lambda p: p.parent.name)
def test_layout_guide_respects_width(spec: Path, guide_layout: str) -> None:
    # The guide prints operation symbols as text. 0.3 symbols are notation, so this width
    # test reads the frozen v0.2 copies of the examples that moved to 0.3.
    flow = dt.load(example_spec(spec.parent.name))
    check_scene(flow.scene(layout=guide_layout, width=700), max_width=700)


def test_readme_quickstart_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The README quickstart needs no clone: its spec is chapter 1 of the tutorial."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    found = re.findall(r"## Quickstart\n.*?```yaml\n(.*?)```.*?```bash\n(.*?)```", text, re.DOTALL)
    assert len(found) == 1, "README.md needs one quickstart with a spec and commands"
    spec, bash = found[0]
    assert "git clone" not in text.split("## Quickstart", 1)[1].split("## ", 1)[0]
    commands = [shlex.split(line) for line in bash.splitlines() if line.strip()]
    assert [c[0] for c in commands] == ["okasa"] * 2
    monkeypatch.chdir(tmp_path)
    (tmp_path / "monthly.yaml").write_text(spec, encoding="utf-8")
    written, chapter = dt.load(tmp_path / "monthly.yaml"), dt.load(TUTORIAL / "monthly.yaml")
    assert written.to_yaml() == chapter.to_yaml()
    for command in commands:
        assert main(command[1:]) in (0, None), command
    assert (tmp_path / "monthly.svg").read_text(encoding="utf-8").startswith("<svg")


def test_python_page_examples_run_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    found = blocks(ROOT / "docs" / "python.md", "python")
    assert len(found) >= 3, "docs/python.md needs its examples marked"
    monkeypatch.chdir(tmp_path)
    namespace: dict[str, object] = {"__name__": "python_page"}
    for number, code in enumerate(found, start=1):
        exec(compile(code, f"python block {number}", "exec"), namespace)
    assert list(tmp_path.glob("*.svg")), "the page wrote no SVG file"


def test_node_type_example_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from okasa import nodetypes

    found = blocks(ROOT / "docs" / "write-a-node-type.md", "nodetype")
    assert len(found) == 1, "docs/write-a-node-type.md needs exactly one marked example"
    code = found[0].strip().splitlines()
    assert len(code) < 20, f"the node type example has {len(code)} lines"
    monkeypatch.setattr(nodetypes, "_REGISTRY", {})
    monkeypatch.setattr(nodetypes, "_entry_points_loaded", True)
    monkeypatch.chdir(tmp_path)
    exec(compile(found[0], "write-a-node-type.md", "exec"), {"__name__": "nodetype"})
    assert (tmp_path / "stations.html").exists()


def test_node_type_yaml_gives_the_same_face(tmp_path: Path) -> None:
    text = (ROOT / "docs" / "write-a-node-type.md").read_text(encoding="utf-8")
    match = re.search(r"<!-- example: nodetype-yaml -->\s*\n```yaml\n(.*?)```", text, re.DOTALL)
    assert match, "docs/write-a-node-type.md needs the marked YAML example"
    path = tmp_path / "stations.yaml"
    path.write_text(match.group(1), encoding="utf-8")
    flow = dt.load(path)
    node = flow.view_payload()["nodes"][0]
    assert node["shape"] == "hexagon"
    assert [(r["key"], r["value"]) for r in node["face"]] == [
        ("Network", "synthetic"),
        ("Elevation", "120 m"),
    ]


def test_export_example_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("resvg_py", reason="the export extra is not installed")
    found = blocks(ROOT / "docs" / "export.md", "export")
    assert len(found) == 1, "docs/export.md needs exactly one marked example"
    spec = str(TUTORIAL / "monthly.yaml")
    code = found[0].replace('"monthly.yaml"', f'"{spec}"')
    monkeypatch.chdir(tmp_path)
    exec(compile(code, "export.md", "exec"), {"__name__": "export"})
    suffixes = {p.suffix for p in tmp_path.iterdir()}
    assert {".png", ".pdf", ".excalidraw", ".mmd", ".dot", ".html"} <= suffixes
