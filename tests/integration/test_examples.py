"""Examples: the Python path and the spec file agree, and the scripts run."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import okasa as dt
from okasa.gallery import load_module
from okasa.spec import to_dict

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = sorted(p.parent.name for p in (ROOT / "examples").glob("*/spec.yaml"))
#: Examples that also build their spec with the Python API. The toy examples of the docs
#: have one data script instead.
BUILT = [n for n in EXAMPLES if (ROOT / "examples" / n / "build.py").exists()]


def canonical(spec: Any) -> dict[str, Any]:
    """Spec as plain data, with edges grouped by target in their order."""

    def group(edges: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for edge in edges:
            out.setdefault(edge["target"], []).append(
                {k: v for k, v in edge.items() if k != "target"}
            )
        return out

    data = to_dict(spec)
    # A new dt.Flow is 0.3, a stored file may say 0.2. The content must agree.
    data.pop("schema_version")
    if "edges" in data:
        data["edges"] = group(data["edges"])
    for variant in data.get("variants", []):
        variant["edges"] = group(variant.get("edges", []))
    return data


@pytest.mark.parametrize("name", BUILT)
def test_build_script_matches_the_spec_file(name: str) -> None:
    built = load_module(ROOT / "examples" / name / "build.py").build()
    loaded = dt.load(ROOT / "examples" / name / "spec.yaml")
    assert type(built) is type(loaded)
    assert canonical(built.spec) == canonical(loaded.spec)


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_has_provenance_or_is_generic(name: str) -> None:
    spec = dt.load(ROOT / "examples" / name / "spec.yaml").spec
    if name == "quickstart":
        return
    if spec.provenance is not None and spec.provenance.repository:
        assert spec.provenance.commit and len(spec.provenance.commit) == 40
        assert spec.provenance.paths


@pytest.mark.parametrize("name", BUILT)
def test_build_script_runs_as_a_program(name: str) -> None:
    script = ROOT / "examples" / name / "build.py"
    done = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("schema_version:")


INSPECT = [n for n in EXAMPLES if (ROOT / "examples" / n / "inspect.py").exists()]


@pytest.mark.parametrize("name", INSPECT)
def test_inspect_script_runs_as_a_program(name: str, tmp_path: Path) -> None:
    """The file is called inspect.py, like a standard library module. It must still run."""
    pytest.importorskip("xarray")
    script = ROOT / "examples" / name / "inspect.py"
    env = {**os.environ, "OKASA_EXAMPLE_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=env,
        cwd=ROOT,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert "checks" in done.stdout.lower()
    assert list(tmp_path.rglob("*.svg")), "the script wrote no figure"


@pytest.mark.parametrize("name", INSPECT)
def test_fixtures_are_synthetic_and_small(name: str, tmp_path: Path) -> None:
    pytest.importorskip("xarray")
    module = load_module(ROOT / "examples" / name / "fixtures.py")
    paths = module.write(tmp_path)
    assert paths, "no fixture files"
    total = sum(f.stat().st_size for f in tmp_path.rglob("*") if f.is_file())
    assert total < 8_000_000, f"fixtures use {total:,} bytes"
    for path in paths.values():
        assert "synthetic" in Path(path).name


@pytest.mark.parametrize("name", INSPECT)
def test_bound_flow_has_checks_and_reads_no_data(name: str, tmp_path: Path) -> None:
    pytest.importorskip("xarray")
    import dask
    from dask.callbacks import Callback

    class NoCompute(Callback):
        def _start(self, dsk: Any) -> None:
            raise AssertionError("inspect mode computed a dask graph")

    module = load_module(ROOT / "examples" / name / "inspect.py")
    load_module(ROOT / "examples" / name / "fixtures.py").write(tmp_path)
    with NoCompute(), dask.config.set(scheduler="synchronous"):
        flow = module.bound(tmp_path)
        model = flow.model()
        flow.to_svg(layout="lanes")
    assert model.mode == "inspect"
    assert any(n.bound is not None for n in model.nodes)
    assert len(model.checks) >= 3
    assert {c.status for c in model.checks} <= {"ok", "warn", "fail", "unknown"}


RUNS = [
    (n, gen.stem)
    for n in EXAMPLES
    for gen in sorted((ROOT / "examples" / n).glob("runs*.py"))
    if gen.with_suffix(".json").exists()
]


@pytest.mark.parametrize(("name", "stem"), RUNS)
def test_run_records_match_their_generator(name: str, stem: str) -> None:
    folder = ROOT / "examples" / name
    made = load_module(folder / f"{stem}.py").runs()
    stored = dt.load_runs(folder / f"{stem}.json")
    assert made == stored
    assert stored.synthetic is True
    assert stored.flow == name
    flow = dt.load(folder / "spec.yaml")
    assert isinstance(flow, dt.Flow)
    model = flow.bind_runs(stored).model()
    assert model.runs is stored
    ops = {n.id for n in model.nodes if n.is_op}
    assert {r.node for r in stored.records} <= ops


ADAPTERS = ROOT / "tests" / "fixtures" / "adapters"
INSPECT_PLANS = [
    ADAPTERS / name / "plan.inspect.synthetic.json" for name in ("cil_regionalization", "dscim")
]


@pytest.mark.parametrize("plan", INSPECT_PLANS, ids=lambda p: p.parent.name)
def test_an_inspect_plan_loads_and_holds_no_absolute_path(
    plan: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The stored plan reads in every view, and names no folder of any machine."""
    from okasa.cli import main
    from okasa.provenance import PlanDocument
    from okasa.provenance.files import absolute_paths

    text = plan.read_text(encoding="utf-8")
    document = PlanDocument.from_json(text)
    assert absolute_paths(document) == []
    for marker in ("/Users", "/private", "/home", "/Volumes", "_review"):
        assert marker not in text
    assert main(["show", str(plan), "--brief"]) == 0
    assert capsys.readouterr().out.strip()
    assert main(["methods", str(plan)]) == 0
    assert capsys.readouterr().out.strip()


@pytest.mark.parametrize("plan", INSPECT_PLANS, ids=lambda p: p.parent.name)
def test_an_inspect_plan_renders(plan: Path, tmp_path: Path) -> None:
    from okasa.cli import main

    out = tmp_path / "plan.svg"
    assert main(["render", str(plan), "--layout", "sankey", "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("<svg")
