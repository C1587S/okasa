"""The gallery: its list, the committed figures, the page and the command."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from okasa import gallery
from okasa.cli import main
from okasa.gallery import (
    FIGURES,
    MAX_FIGURE,
    MAX_TOTAL,
    PAGES,
    Figure,
    builtin_layouts,
    load_module,
    problems,
    render,
)
from okasa.layouts import available_layouts
from okasa.testing import check_svg

ROOT = Path(__file__).resolve().parents[2]
TUTORIAL = ROOT / "docs" / "tutorial"
GALLERY = ROOT / "docs" / "gallery"
INDEX = GALLERY / "index.md"

#: The layouts that read the files of chapter 5.
CHAPTER_5 = {"hpc-plan", "hpc-swimlanes", "timeline", "slurm-sequence", "slurm-states", "prov"}

DRAWN = list(FIGURES)


@pytest.fixture(scope="module")
def run():
    """Chapter 5 run once in a temporary copy, for the figures that read its output."""
    with gallery.chapter5(TUTORIAL) as made:
        yield made


def _figure(layout: str) -> Figure:
    return next(f for f in FIGURES if f.layout == layout)


def test_the_list_names_only_what_exists() -> None:
    assert problems(TUTORIAL) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"layout": "bricks"}, "layout 'bricks'. Layouts: lanes"),
        ({"file": "nope.yaml"}, "no chapter for 'nope.yaml'"),
        ({"layout": "plates"}, "layout 'plates' does not draw a flow"),
        ({"detail": "some"}, "detail 'some'. Details: full, minimal"),
        ({"options": {"nope": 1}}, "layout 'lanes' has no option 'nope'. Options:"),
        ({"options": {"width": 1}}, "layout 'lanes' has no option 'width'"),
        ({"when": " "}, "no line on when to use the layout"),
    ],
)
def test_a_wrong_entry_is_named_with_the_valid_choices(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, object], message: str
) -> None:
    wrong = dataclasses.replace(_figure("lanes"), **change)
    monkeypatch.setattr(gallery, "FIGURES", (*FIGURES, wrong))
    found = problems(TUTORIAL)
    assert any(message in line for line in found), found


def test_a_missing_file_is_named(tmp_path: Path) -> None:
    found = problems(tmp_path)
    assert any("lanes.svg: no file 'towns.yaml'" in line for line in found)
    assert any("interactive page towns: no file 'towns.yaml'" in line for line in found)


def test_a_layout_with_two_figures_or_none_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    rest = tuple(f for f in FIGURES if f.layout != "blocks")
    monkeypatch.setattr(gallery, "FIGURES", (*rest, _figure("lanes")))
    found = problems(TUTORIAL)
    assert "'blocks' needs one figure, it has 0" in found
    assert "'lanes' needs one figure, it has 2" in found


def test_every_layout_has_exactly_one_figure() -> None:
    layouts = [f.layout for f in FIGURES]
    assert len(layouts) == len(set(layouts))
    assert set(layouts) == set(builtin_layouts())
    assert set(builtin_layouts()) == {
        n for n, c in available_layouts().items() if c.__module__.startswith("okasa.")
    }


def test_a_layout_of_a_plugin_or_a_test_is_not_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    """Other tests and plugins register layouts. The gallery shows the built-in ones."""
    import okasa.layouts as registry

    plugin = type("PluginLayout", (registry.get_layout("lanes"),), {"__module__": "my_plugin"})
    monkeypatch.setitem(registry._REGISTRY, "my-plugin", plugin)
    assert "my-plugin" in available_layouts()
    assert "my-plugin" not in builtin_layouts()
    assert problems(TUTORIAL) == []


def test_towns_is_the_file_wherever_the_layout_fits() -> None:
    assert len([f for f in FIGURES if f.file == "towns.yaml"]) == 17
    assert {f.file for f in FIGURES} == {
        "towns.yaml",
        "towns.worked.yaml",
        "ensemble.yaml",
        "stations.yaml",
        "orders.variants.yaml",
        "months.yaml",
        "result.zarr",
    }


def test_rupestre_is_the_only_experimental_layout() -> None:
    assert [f.layout for f in FIGURES if f.experimental] == ["rupestre"]


def test_the_chapter_5_layouts_read_what_chapter_5_makes() -> None:
    reads = {f.layout for f in FIGURES if f.file in ("months.yaml", "result.zarr")}
    assert reads == CHAPTER_5
    assert (TUTORIAL / "months.yaml").is_file()
    assert not (TUTORIAL / "result.zarr").exists(), "the gallery runs chapter 5 in a copy"


def test_every_figure_is_at_most_700_wide() -> None:
    for figure in FIGURES:
        assert figure.width <= 700.0, figure.layout
        assert figure.detail in ("minimal", "full")
        assert "theme" not in figure.options


@pytest.mark.parametrize("figure", DRAWN, ids=lambda f: f.layout)
def test_a_figure_is_byte_stable_and_matches_the_committed_one(figure: Figure, run) -> None:
    svg = render(figure, TUTORIAL, run)
    check_svg(svg)
    assert svg == render(figure, TUTORIAL, run)
    assert svg == (GALLERY / figure.path).read_text(encoding="utf-8"), (
        f"docs/gallery/{figure.path} is out of date. Run `okasa gallery`"
    )


def test_the_committed_figures_are_the_list() -> None:
    committed = {p.name for p in GALLERY.glob("*.svg")}
    assert committed == {f.path for f in DRAWN}, "Run `okasa gallery` to regenerate docs/gallery"


def test_the_size_budget() -> None:
    sizes = {p.name: p.stat().st_size for p in GALLERY.glob("*.svg")}
    for name, size in sizes.items():
        assert size < MAX_FIGURE, f"docs/gallery/{name} is {size:,} bytes"
    assert sum(sizes.values()) < MAX_TOTAL
    assert (MAX_FIGURE, MAX_TOTAL) == (100_000, 2_000_000)


def test_the_page_lists_every_layout_that_is_drawn() -> None:
    text = INDEX.read_text(encoding="utf-8")
    for figure in DRAWN:
        assert f'<a id="{figure.layout}"></a>`{figure.layout}`' in text
        assert f"]({figure.path})" in text
        assert figure.when in text
        assert f"[`{figure.file}`](../tutorial/{figure.chapter})" in text
    on_page = set(re.findall(r'<a id="([^"]+)"></a>`', text))
    assert on_page == {f.layout for f in DRAWN}
    assert on_page == set(builtin_layouts())


def test_the_page_marks_rupestre_as_experimental() -> None:
    text = INDEX.read_text(encoding="utf-8")
    section = text.split('<a id="rupestre"></a>', 1)[1].split("\n## ", 1)[0]
    assert "experimental" in section
    assert text.lower().count("experimental") == 1


def test_the_page_says_the_data_is_synthetic_and_names_no_old_example() -> None:
    text = INDEX.read_text(encoding="utf-8")
    top = text.split("\n## ", 1)[0]
    assert "synthetic" in top and "illustrative" in top and "tutorial" in top
    assert "Do not edit it by hand" in top
    for word in ("cil", "dscim", "geo" + "claw"):
        assert word not in text.lower(), word
    assert "/Users" not in text


def test_every_link_of_the_page_resolves() -> None:
    text = INDEX.read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', text))
    pages = {p.name for p in PAGES}
    targets = re.findall(r'(?:src|href)="([^"]+)"', text) + re.findall(r"\]\(([^)]+)\)", text)
    assert targets
    for target in targets:
        if target.startswith("#"):
            assert target[1:] in ids, target
        elif target.startswith("../interactive/"):
            assert target.removeprefix("../interactive/").removesuffix(".html") in pages
        else:
            assert (GALLERY / target).resolve().is_file(), target


def test_at_most_two_interactive_pages_from_the_tutorial() -> None:
    assert 1 <= len(PAGES) <= 2
    index = INDEX.read_text(encoding="utf-8")
    linked = set(re.findall(r'href="\.\./interactive/([^"]+)\.html"', index))
    assert linked == {p.name for p in PAGES}
    for page in PAGES:
        assert (TUTORIAL / page.file).is_file()
        assert f'href="../interactive/{page.name}.html"' in index


def test_gallery_all_needs_a_folder_outside_docs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["gallery", "--all"]) == 2
    assert "Name a folder with --out" in capsys.readouterr().err
    assert main(["gallery", "--all", "--out", "docs/every"]) == 2
    assert "never writes into docs/" in capsys.readouterr().err


def test_the_options_of_all_are_refused_without_it(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["gallery", "--only", "towns", "--theme", "dark"]) == 2
    err = capsys.readouterr().err
    assert "--only, --theme works with --all only" in err


def test_the_docs_hook_writes_the_pages_and_reuses_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = load_module(ROOT / "scripts" / "docs_hooks.py", "okasa_docs_hooks")
    assert hooks.page_names() == [p.name for p in PAGES]
    small = PAGES[0]
    calls: list[str] = []

    def fake(page: gallery.Page, source: Path) -> str:
        calls.append(page.name)
        return "<!doctype html>"

    monkeypatch.setattr(hooks, "PAGES", (small,))
    monkeypatch.setattr(hooks, "page_html", fake)
    monkeypatch.setattr(hooks, "_CACHE", {})
    hooks.on_post_build({"site_dir": str(tmp_path)})
    hooks.on_post_build({"site_dir": str(tmp_path)})
    assert (tmp_path / "interactive" / f"{small.name}.html").read_text() == "<!doctype html>"
    assert calls == [small.name]
