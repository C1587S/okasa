"""okasa diff: text, JSON and figure, on synthetic configs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from okasa.cli import main
from tests.unit.provenance.conftest import CIL, DSCIM


def _changed(folder: Path) -> Path:
    text = CIL.read_text(encoding="utf-8")
    lines = [
        "quantiles = [0.05, 0.5, 0.95]" if line.startswith("quantiles = ") else line
        for line in text.splitlines()
    ]
    target = folder / "config.b.synthetic.toml"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def test_text_and_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b = _changed(tmp_path)
    assert main(["diff", str(CIL), str(b), "--adapter", "cil_regionalization"]) == 1
    out = capsys.readouterr().out
    assert "[stats].quantiles" in out and "CONFIG" in out
    assert main(["diff", str(CIL), str(CIL), "--adapter", "cil_regionalization"]) == 0
    assert "No difference" in capsys.readouterr().out


def test_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    b = _changed(tmp_path)
    main(["diff", str(CIL), str(b), "--adapter", "cil_regionalization", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["changes"][0]["kind"] == "config"


def test_figure_marks_the_changed_step(tmp_path: Path) -> None:
    b = _changed(tmp_path)
    out = tmp_path / "diff.svg"
    args = ["diff", str(CIL), str(b), "--adapter", "cil_regionalization", "--figure"]
    assert main([*args, "-o", str(out)]) == 1
    svg = out.read_text(encoding="utf-8")
    assert "Δ config" in svg and "Unchanged steps are dimmed" in svg


def test_figure_refuses_a_track(tmp_path: Path) -> None:
    b = _changed(tmp_path)
    args = ["diff", str(CIL), str(b), "--adapter", "cil_regionalization", "--figure"]
    assert main([*args, "-O", "track=dim:batch", "-o", str(tmp_path / "x.svg")]) == 2


def test_a_config_needs_an_adapter(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["diff", str(CIL), str(DSCIM)]) == 2
    assert "--adapter" in capsys.readouterr().err


def test_the_two_cil_configs_draw(tmp_path: Path) -> None:
    """The warming-level config holds paths that grow when written relative."""
    warming = CIL.with_name("config.warming_levels.synthetic.toml")
    for suffix in ("svg", "html"):
        out = tmp_path / f"diff.{suffix}"
        args = ["diff", str(CIL), str(warming), "--adapter", "cil_regionalization", "--figure"]
        assert main([*args, "-o", str(out)]) == 1
        assert out.stat().st_size > 1000


def test_figure_as_interactive_html(tmp_path: Path) -> None:
    b = _changed(tmp_path)
    out = tmp_path / "diff.html"
    args = ["diff", str(CIL), str(b), "--adapter", "cil_regionalization", "--figure"]
    assert main([*args, "-o", str(out)]) == 1
    html = out.read_text(encoding="utf-8")
    assert "Unchanged steps are dimmed" in html and '"diff"' in html


def test_dscim_runs_with_another_pulse_year(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    call = DSCIM.with_name("run.synthetic.call.yaml")
    other = tmp_path / "run.synthetic.call.yaml"
    other.write_text(
        call.read_text(encoding="utf-8").replace("pulse_years: [2020]", "pulse_years: [2030]"),
        encoding="utf-8",
    )
    args = ["diff", str(DSCIM), str(DSCIM), "--adapter", "dscim", "--call-b", str(other)]
    assert main(args) == 1
    out = capsys.readouterr().out
    assert "CONFIG" in out and "2030" in out
    figure = tmp_path / "dscim.svg"
    assert main([*args, "--figure", "-o", str(figure)]) == 1
    assert "Δ config" in figure.read_text(encoding="utf-8")
