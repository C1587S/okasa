"""`okasa plan` and `okasa adapters`: views, exit codes and the TOML message."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

import okasa as dt
from okasa.adapters import read
from okasa.cli import main
from okasa.spec.io import loads
from okasa.testing import check_svg
from tests.unit.adapters.helpers import CIL, CIL_WL, DSCIM, cil_base, write_cil


@pytest.mark.parametrize("command", [["plan"], ["adapters"]])
def test_help(command: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main([*command, "--help"])
    assert info.value.code == 0
    assert "usage: okasa" in capsys.readouterr().out


def test_adapters_lists_names_and_what_each_follows(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["adapters"]) == 0
    out = capsys.readouterr().out
    assert "cil_regionalization  cil_regionalization@70c4ab5  .toml" in out
    assert "dscim" in out and "dscim@e900e00" in out
    assert main(["adapters", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {d["name"] for d in data} >= {"cil_regionalization", "dscim"}
    assert next(d for d in data if d["name"] == "dscim")["calls"] is True


def test_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plan", str(CIL), "--adapter", "cil_regionalization", "--view", "checks"]) == 0
    capsys.readouterr()
    data = cil_base()
    data["stats"]["quantile_method"] = "linear"
    bad = write_cil(tmp_path, data)
    target = tmp_path / "out" / "plan.svg"
    code = main(
        ["plan", str(bad), "--adapter", "cil_regionalization", "--view", "svg", "-o", str(target)]
    )
    assert code == 1 and target.stat().st_size > 0, "a failed check still writes the output"
    assert "a check failed" in capsys.readouterr().err
    with pytest.raises(SystemExit) as info:
        main(["plan", str(CIL)])
    assert info.value.code == 2, "--adapter is required"
    assert main(["plan", str(CIL), "--adapter", "nope"]) == 2
    assert "unknown adapter 'nope'. Adapters: cil_regionalization, dscim" in capsys.readouterr().err
    assert main(["plan", str(tmp_path / "none.toml"), "--adapter", "cil_regionalization"]) == 2
    assert main(["plan", str(CIL), "--adapter", "cil_regionalization", "--call", "x.yaml"]) == 2
    broken = tmp_path / "broken.toml"
    broken.write_text("[tree\n", encoding="utf-8")
    assert main(["plan", str(broken), "--adapter", "cil_regionalization"]) == 2
    assert "not valid TOML" in capsys.readouterr().err


def test_views(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base = ["plan", str(CIL), "--adapter", "cil_regionalization"]
    assert main([*base, "--view", "svg", "--layout", "graph"]) == 0
    check_svg(capsys.readouterr().out)
    assert main([*base, "--view", "spec"]) == 0
    spec = loads(capsys.readouterr().out)
    assert spec.node("wts").config[0].key == "weights.dir"
    assert main([*base, "--view", "checks"]) == 0
    table = capsys.readouterr().out
    assert table.startswith("cil_regionalization plan of ")
    assert "?       tree" in table and "not read. Pass --inspect" in table
    assert main([*base, "--view", "checks", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["adapter"] == "cil_regionalization" and data["counts"]["fail"] == 0
    assert all({"status", "node", "key", "label", "detail"} <= set(c) for c in data["checks"])
    target = tmp_path / "plan.html"
    assert main([*base, "--view", "canvas", "-o", str(target)]) == 0
    assert target.read_text(encoding="utf-8").lstrip().lower().startswith("<!doctype html")


def test_dscim_plan_with_its_call_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plan", str(DSCIM), "--adapter", "dscim", "--view", "checks"]) == 0
    out = capsys.readouterr().out
    assert "with call arguments from" in out and "run.synthetic.call.yaml" in out


def test_toml_on_310_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without tomllib and tomli the error names the extra."""
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    with pytest.raises(ImportError, match=r"okasa\[adapters\]"):
        read(CIL, adapter="cil_regionalization")
    assert main(["plan", str(CIL), "--adapter", "cil_regionalization", "--view", "checks"]) == 2
    assert "Install the adapters extra" in capsys.readouterr().err


@pytest.mark.parametrize("config", [CIL, CIL_WL, DSCIM], ids=["cil", "cil_wl", "dscim"])
@pytest.mark.parametrize("layout", ["graph", "lanes"])
def test_derived_spec_renders(config: Path, layout: str) -> None:
    adapter = "dscim" if config == DSCIM else "cil_regionalization"
    result = read(config, adapter=adapter)
    check_svg(result.flow.to_svg(None, layout, theme="paper"))
    check_svg(result.flow.to_svg(None, layout, theme="paper", detail="minimal"))
    again = dt.Flow.from_spec(loads(result.flow.to_yaml()))
    check_svg(again.to_svg(None, layout, theme="paper"))


def test_derived_spec_is_a_spec_file(tmp_path: Path) -> None:
    """A derived spec saves, loads and keeps its config records."""
    result = read(DSCIM, adapter="dscim")
    target = tmp_path / "plan.yaml"
    result.flow.save(target)
    loaded = dt.load(target)
    assert isinstance(loaded, dt.Flow)
    assert loaded.spec == result.flow.spec
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert raw["schema_version"] == "0.6"  # produced_by is a field of 0.6
