"""Command line: every command has help and a happy path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from okasa._version import __version__
from okasa.cli import main
from okasa.testing import check_svg
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
SPEC = str(example_spec("aggregation"))
VARIANTS = str(example_spec("pipeline_variants"))


@pytest.mark.parametrize(
    "command", [[], ["render"], ["inspect"], ["gallery"], ["schema"], ["layouts"], ["glyphs"]]
)
def test_help(command: list[str], capsys) -> None:
    with pytest.raises(SystemExit) as info:
        main([*command, "--help"])
    assert info.value.code == 0
    assert "usage: okasa" in capsys.readouterr().out


def test_version_and_bare_call(capsys) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.startswith(f"okasa {__version__}")
    assert main([]) == 0
    assert "render" in capsys.readouterr().out


def test_layouts_lists_names_and_descriptions(capsys) -> None:
    assert main(["layouts", "--options"]) == 0
    out = capsys.readouterr().out
    assert "lanes" in out and "flow" in out and "options: width=None" in out
    assert main(["layouts", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert any(item["name"] == "lanes" and item["supports"] == ["flow"] for item in data)


def test_glyphs_lists_names(capsys) -> None:
    assert main(["glyphs"]) == 0
    assert "tensor" in capsys.readouterr().out


def test_icons_list_check_sheet(tmp_path, capsys, monkeypatch) -> None:
    from okasa.icons import registry

    monkeypatch.setattr(registry, "_loaded", dict(registry._loaded))  # forget the loaded pack
    storms = str(ROOT / "examples" / "icon_pack_storms")
    assert main(["icons", "list"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].split()[:3] == ["geometric", "63", "icons"]
    assert main(["icons", "list", "--json"]) == 0
    assert [p["id"] for p in json.loads(capsys.readouterr().out)][:3] == [
        "geometric",
        "math",
        "open",
    ]
    assert main(["icons", "list", "--pack", "math"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("raster") and "aliases: vector-polygons -> vector" in out
    assert main(["icons", "list", "--pack", storms, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["pack"] == "storms" and data["aliases"] == {"cyclone": "storm"}
    assert main(["icons", "list", "--pack", "nope"]) == 2
    assert "unknown icon pack 'nope'. Packs: geometric, math, open" in capsys.readouterr().err

    assert main(["icons", "check", storms]) == 0
    out = capsys.readouterr().out
    assert "vocabulary: 0 of 63 ids drawn, 63 from the fallback pack 'geometric'" in out
    assert out.rstrip().endswith("ok")
    packs = ROOT / "src" / "okasa" / "icons" / "packs"
    assert main(["icons", "check", str(packs / "open"), "--strict"]) == 0
    capsys.readouterr()
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "pack.yaml").write_text(
        "format: 1\nid: bad\nlicense: Synthetic.\nicons: {x: {}}\n", encoding="utf-8"
    )
    (bad / "x.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', "utf-8")
    assert main(["icons", "check", str(bad)]) == 1
    assert "error: " in capsys.readouterr().out

    sheet = tmp_path / "sheet.svg"
    assert main(["icons", "sheet", "--pack", "geometric", "-o", str(sheet)]) == 0
    text = sheet.read_text("utf-8")
    check_svg(text)
    assert text.count('class="dn-icon"') == 63 * 3

    library = tmp_path / "lib.excalidrawlib"
    assert main(["glyphs", "--excalidrawlib", str(library), "--icons", storms]) == 0
    names = [i["name"] for i in json.loads(library.read_text("utf-8"))["libraryItems"]]
    assert names[-3:] == ["icon storms:storm", "icon storms:track", "icon storms:gauge"]
    with pytest.raises(SystemExit, match="--icons adds icons to a library"):
        main(["glyphs", "--icons", "math"])


def test_schema_kind_pack_is_fresh(capsys) -> None:
    """Regenerate with: okasa schema --kind pack -o docs/schemas/icon-pack.schema.json"""
    from okasa.icons import pack_schema

    assert main(["schema", "--kind", "pack"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == pack_schema() and data["title"] == "Okasa icon pack"
    stored = ROOT / "docs" / "schemas" / "icon-pack.schema.json"
    assert json.loads(stored.read_text("utf-8")) == data, f"{stored} is stale"
    assert set(data["required"]) == {"format", "id", "license", "icons"}


def test_schema_to_stdout_and_file(tmp_path, capsys) -> None:
    assert main(["schema", "--kind", "flow"]) == 0
    assert "nodes" in json.loads(capsys.readouterr().out)["properties"]
    target = tmp_path / "schema.json"
    assert main(["schema", "-o", str(target)]) == 0
    assert json.loads(target.read_text())["$schema"].startswith("https://json-schema.org")


def test_render_to_file_and_stdout(tmp_path, capsys) -> None:
    target = tmp_path / "out" / "lanes.svg"
    assert main(["render", SPEC, "--layout", "lanes", "-o", str(target)]) == 0
    check_svg(target.read_text())
    args = ["render", SPEC, "--layout", "lanes", "--detail", "minimal", "--width", "700"]
    assert main(args) == 0
    root = check_svg(capsys.readouterr().out)
    assert float(root.get("width", "0")) <= 701


def test_render_html_variant_and_options(tmp_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr("okasa.view.html._load_bundle", lambda: ("", ""))
    page = tmp_path / "flow.html"
    assert main(["render", SPEC, "-o", str(page)]) == 0  # .html selects the interactive viewer
    assert "data-okasa-viewer" in page.read_text()
    args = ["render", VARIANTS, "--variant", "quantreg", "--layout", "lanes", "-O", "legend=false"]
    assert main(args) == 0
    assert "<svg" in capsys.readouterr().out


def test_errors_are_short_and_exit_with_2(capsys) -> None:
    assert main(["render", SPEC, "--layout", "nope"]) == 2
    assert "okasa: unknown layout 'nope'" in capsys.readouterr().err
    assert main(["render", "missing.yaml"]) == 2
    assert "missing.yaml" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="--variant needs a variant set spec"):
        main(["render", SPEC, "--variant", "x"])


def test_inspect_prints_metadata_and_writes_a_card(tmp_path, capsys) -> None:
    pytest.importorskip("xarray")
    from tests.data_fixtures import write_leaves_zarr

    store = write_leaves_zarr(tmp_path)
    card = tmp_path / "card.html"
    svg = tmp_path / "card.svg"
    assert main(["inspect", str(store), "--html", str(card), "--svg", str(svg)]) == 0
    out = capsys.readouterr().out
    assert "ZARR" in out and "array values not loaded" in out and "hierid 40" in out
    assert card.read_text().startswith("<!doctype html>") and "<svg" in card.read_text()
    check_svg(svg.read_text())
    assert main(["inspect", str(store), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)


def test_gallery_writes_figures_and_an_index(tmp_path, capsys) -> None:
    """``--all`` draws every tutorial file with every layout, for developers."""
    out = tmp_path / "gallery"
    tutorial = ROOT / "docs" / "tutorial"
    args = ["gallery", "--all", "--source", str(tutorial), "--out", str(out)]
    assert main([*args, "--only", "towns"]) == 0
    index = (out / "index.md").read_text()
    assert "# Gallery of every combination" in index and "towns/lanes_full.svg" in index
    check_svg((out / "towns" / "lanes_full.svg").read_text())
    check_svg((out / "towns" / "lanes_minimal.svg").read_text())
    assert "towns" in capsys.readouterr().out
    assert main([*args, "--only", "nope"]) == 2


def test_an_option_with_its_own_flag_names_the_flag() -> None:
    """``-O width=700`` once raised a TypeError from deep inside. It names ``--width`` now."""
    with pytest.raises(SystemExit) as raised:
        main(["render", SPEC, "-O", "width=700", "-o", "-"])
    assert "width has its own flag. Use --width 700" in str(raised.value)
