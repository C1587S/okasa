"""okasa show, okasa plan --view plan and prov, and okasa render from a stamped output."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from okasa.cli import main
from okasa.provenance import load_plan
from tests.unit.provenance.conftest import CIL, DSCIM


def test_show_a_config_in_concept_mode(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", str(CIL), "--adapter", "cil_regionalization", "--brief"]) == 0
    out = capsys.readouterr().out
    assert "· concept" in out.splitlines()[0] and "2.2  contract" in out and "DIMS" not in out


def test_show_dscim_with_formulas(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["show", str(DSCIM), "--adapter", "dscim", "--math"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("dscim e900e00 · run.synthetic.yaml")
    assert "SCC" in out and "TRACK" in out


def test_show_a_config_in_inspect_mode(cil_demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = cil_demo / "config.synthetic.toml"
    assert main(["show", str(config), "--adapter", "cil_regionalization", "--inspect"]) == 0
    out = capsys.readouterr().out
    assert "· inspect" in out.splitlines()[0] and "60 r × 10 t" in out


def test_show_a_config_without_an_adapter_reads_it_from_the_sections(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["show", str(CIL), "--brief"]) == 0
    assert capsys.readouterr().out.startswith("cil_regionalization")
    assert main(["show", str(DSCIM), "--brief"]) == 0
    assert capsys.readouterr().out.startswith("dscim")


def test_show_a_config_of_no_adapter_says_how(tmp_path: Path) -> None:
    other = tmp_path / "other.toml"
    other.write_text("[unknown]\nkey = 1\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="--adapter"):
        main(["show", str(other)])


def test_plan_json_and_prov_views(cil_demo: Path, tmp_path: Path) -> None:
    config = str(cil_demo / "config.synthetic.toml")
    target = tmp_path / "plan.json"
    base = ["plan", config, "--adapter", "cil_regionalization", "--inspect"]
    assert main([*base, "--view", "plan", "-o", str(target)]) == 0
    data = json.loads(target.read_text())
    assert data["format"] == "okasa.plan" and data["mode"] == "inspect"
    assert main([*base, "--view", "prov", "-o", str(tmp_path / "prov")]) == 0
    assert sorted(p.name for p in (tmp_path / "prov").iterdir()) == [
        "synthetic_extensive_rcp85_provenance.json",
        "synthetic_extensive_rcp85_provenance.xml",
    ]
    with pytest.raises(SystemExit, match="Name a folder"):
        main([*base, "--view", "prov"])


def test_bind_reads_another_file(cil_demo: Path, tmp_path: Path) -> None:
    leaf = tmp_path / "leaf.nc4"
    xr.Dataset(
        {"rebased": (("region", "year"), np.zeros((3, 4), "float32"))},
        coords={"region": ["a", "b", "c"], "year": [1, 2, 3, 4]},
    ).to_netcdf(leaf, engine="h5netcdf")
    config = str(cil_demo / "config.synthetic.toml")
    target = tmp_path / "plan.json"
    argv = ["plan", config, "--adapter", "cil_regionalization", "--inspect", "--view", "plan"]
    assert main([*argv, "--bind", f"tree={leaf}", "-o", str(target)]) == 0
    tree = load_plan(target).step("tree").outputs[0]
    assert {d.name: d.size for d in tree.dims}["hierid"] == 3
    # A file found outside the config folder keeps only its name.
    assert tree.file == "leaf.nc4"


def test_show_and_render_a_stamped_output(
    cil_demo: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = str(cil_demo / "config.synthetic.toml")
    plan_file = tmp_path / "plan.json"
    main(
        ["plan", config, "--adapter", "cil_regionalization", "--view", "plan", "-o", str(plan_file)]
    )
    output = tmp_path / "stats.nc"
    xr.Dataset({"v": (("x",), np.zeros(2))}).to_netcdf(output, engine="h5netcdf")
    load_plan(plan_file).stamp(output)
    capsys.readouterr()
    assert main(["show", str(output), "--brief"]) == 0
    assert re.search(r"3\.\d  statistic", capsys.readouterr().out)
    figure = tmp_path / "figure.svg"
    assert main(["render", str(output), "--theme", "schema", "-o", str(figure)]) == 0
    assert "Plan of config.synthetic.toml" in figure.read_text()
    assert main(["render", str(plan_file), "-o", str(tmp_path / "again.svg")]) == 0
