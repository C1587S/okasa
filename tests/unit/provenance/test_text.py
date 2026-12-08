"""The text view, in concept and inspect mode, at three levels."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance import plan
from okasa.provenance.text import compact_key, human_bytes
from tests.unit.provenance.conftest import CIL, RUN_TIME


def test_units_and_keys() -> None:
    assert [human_bytes(n) for n in (None, 8, 117_024_000, 1_065_600)] == [
        "?",
        "8 B",
        "117 MB",
        "1.1 MB",
    ]
    assert compact_key("stats.quantiles") == "[stats].quantiles"
    assert compact_key("data") == "[data]"
    assert compact_key("call: menu_discs") == "call: menu_discs"


def test_concept_view() -> None:
    text = plan(CIL, adapter="cil_regionalization", run_time=RUN_TIME).text()
    head = text.splitlines()[0]
    assert head.startswith("cil_regionalization 70c4ab5 · config.synthetic.toml (")
    assert "· 2026-11-29 · concept" in head and head.endswith("incomplete, 2 gaps")
    for part in ("DIMS", "ARRAYS", "1.0 INGEST", "2.0 AGGREGATE", "3.0 STATISTICS", "TRACK"):
        assert part in text
    contract = next(line for line in text.splitlines() if " 2.2 " in line)
    assert "contract" in contract and "Y = Σr X W" in contract and "r → a" in contract
    assert "[data].kind" in contract and "?" in contract
    assert "●" in text and "↘ a" in text and "✕" in text


@pytest.fixture(scope="module")
def inspect_text(cil_demo: Path) -> str:
    document = plan(
        cil_demo / "config.synthetic.toml",
        adapter="cil_regionalization",
        inspect=True,
        run_time=RUN_TIME,
    )
    return document.text()


def test_inspect_view_reads_real_sizes(inspect_text: str) -> None:
    lines = inspect_text.splitlines()
    assert "· inspect" in lines[0]
    load = next(line for line in lines if line.startswith("  1.1 "))
    # 60 regions × 10 years × the tree levels of length 2. float32: 4 bytes per cell
    assert "60 r × 10 t × 2 b × 2 g × 2 i" in load and "19 kB" in load and "[tree].filename" in load
    contract = next(line for line in lines if " 2.2 " in line)
    assert (
        "60 r × 10 t × 2 b × 2 g × 2 i → 7 a × 10 t × 2 b × 2 g × 2 i" in contract
        and "r → a" in contract
    )
    stats = next(line for line in lines if line.startswith("  3.2 "))
    assert (
        "b g → q" in stats
        and "does not commute with 2.2 and 2.3. The run takes it after both" in stats
    )
    assert "[stats].sample_dims" in stats
    weights = next(line for line in lines if line.startswith("  1.3 "))
    assert "60 rows" in weights, "a long table counts its rows"


def test_track_holds_sizes_in_inspect_mode(inspect_text: str) -> None:
    track = inspect_text[inspect_text.index("TRACK") :]
    hierid = next(line for line in track.splitlines() if "hierid" in line)
    cells = hierid.split()
    assert cells[2:4] == ["60", "60"] and "↘" in hierid
    statistic = next(line for line in track.splitlines() if "statistic" in line)
    assert statistic.split()[-1] == "6"


def test_levels(cil_demo: Path) -> None:
    document = plan(
        cil_demo / "config.synthetic.toml",
        adapter="cil_regionalization",
        inspect=True,
        run_time=RUN_TIME,
    )
    brief = document.text("brief")
    assert "DIMS" not in brief and "TRACK" not in brief and "2.2" in brief
    math = document.text("math")
    assert "Y[a,…] = Σr W[r,a] X[r,…]" in math and "TRACK" in math
    with pytest.raises(ValueError, match="unknown level"):
        document.text("loud")


def test_width_wraps_the_shape_column(cil_demo: Path) -> None:
    from okasa.provenance import plan as make_plan
    from okasa.provenance.text import _wrap

    document = make_plan(
        cil_demo / "config.synthetic.toml", adapter="cil_regionalization", inspect=True
    )
    wide = document.text("brief")
    narrow = document.text("brief", width=100)
    assert max(len(line) for line in narrow.splitlines()[2:-3]) < max(
        len(line) for line in wide.splitlines()[2:-3]
    )
    assert narrow.count("\n") > wide.count("\n")
    pieces = _wrap("60 r × 10 t × 2 b → 7 a × 10 t × 2 b", 14)
    assert pieces[0].endswith("×") and any(p.endswith("→") for p in pieces)
    assert all(" " in p or p.isalpha() for p in pieces)
    assert not any(p.split()[-1].isdigit() for p in pieces)


def test_show_wide_and_width_flags(capsys: pytest.CaptureFixture[str]) -> None:
    from okasa.cli import main

    assert main(["show", str(CIL), "--brief", "--wide"]) == 0
    wide = capsys.readouterr().out
    assert main(["show", str(CIL), "--brief", "--width", "90"]) == 0
    assert capsys.readouterr().out.count("\n") >= wide.count("\n")
