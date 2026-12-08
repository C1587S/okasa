"""The pages of the toy examples run, and every number on them is computed.

Each page of ``docs/examples/`` is run in a copy of its folder under ``examples/``,
with the markers of the tutorial pages (see ``test_docs_tutorial``). Then the
numbers the page states are computed again from the data script of the example,
so no number on a page is written by hand only.
"""

from __future__ import annotations

import shutil
from fractions import Fraction
from pathlib import Path
from types import ModuleType

import pytest

from tests.unit.test_docs_tutorial import blocks_of, clean, module_of, run_block, working_in

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "examples"
EXAMPLES = ROOT / "examples"
#: Each page and the folder of its example.
PAGES = {
    "grid-regions.md": "grid_regions",
    "household-survey.md": "household_survey",
    "hospital-admissions.md": "hospital_admissions",
}


def data_of(folder: str) -> ModuleType:
    return module_of(EXAMPLES / folder / "data.py", f"toy_{folder}")


def page(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def number(value: Fraction | int) -> str:
    """A number as the pages write it: 14, 2.1, 3.25."""
    value = Fraction(value)
    return str(value.numerator) if value.denominator == 1 else f"{float(value):g}"


def markdown_grid(values: list[list[object]], rows: tuple[str, ...], cols: tuple[str, ...]) -> str:
    """A grid as a Markdown table, one row label per line."""
    lines = ["| | " + " | ".join(cols) + " |", "| --- |" + " ---: |" * len(cols)]
    for label, row in zip(rows, values, strict=True):
        lines.append(f"| {label} | " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(lines)


@pytest.mark.parametrize("name", sorted(PAGES))
def test_the_page_runs_and_its_outputs_match(name: str, tmp_path: Path) -> None:
    folder = tmp_path / PAGES[name]
    shutil.copytree(EXAMPLES / PAGES[name], folder, ignore=shutil.ignore_patterns("__pycache__"))
    space: dict[str, object] = {"__name__": "__main__"}
    last: str | None = None
    with working_in(folder):
        for block in blocks_of(DOCS / name):
            where = f"{name}, line {block.line}"
            marker = block.marker or ""
            kind = marker.split(":")[0].split()[:1]
            if kind == ["run"]:
                assert marker == "run", where
                last = run_block(block, 0, space)
            elif kind == ["output"]:
                assert last is not None, f"{where}: no run before"
                assert clean(block.text) == clean(last), f"{where}: the output changed"
            elif kind and kind[0] in ("file", "head"):
                parts = marker.split(":", 1)[1].split()
                text = (folder / parts[0]).read_text(encoding="utf-8")
                if kind[0] == "head":
                    text = "\n".join(text.splitlines()[: int(parts[1])])
                assert clean(block.text) == clean(text), f"{where}: not the text of {parts[0]}"
            else:
                assert block.lang not in ("bash", "python"), f"{where}: this block needs a marker"


@pytest.mark.parametrize("folder", sorted(PAGES.values()))
def test_data_py_gives_the_committed_bytes(folder: str, tmp_path: Path) -> None:
    data = data_of(folder)
    files = data.build()
    assert data.build() == files
    for name, text in files.items():
        assert (EXAMPLES / folder / name).read_bytes() == text.encode("utf-8"), name
    committed = {
        p.relative_to(EXAMPLES / folder).as_posix()
        for p in (EXAMPLES / folder / "data").rglob("*")
        if p.is_file()
    }
    assert committed == {n for n in files if n.startswith("data/")}


@pytest.mark.parametrize("folder", sorted(PAGES.values()))
def test_every_file_says_synthetic(folder: str) -> None:
    for name in ("data.py", "spec.yaml", "README.md"):
        text = (EXAMPLES / folder / name).read_text(encoding="utf-8")
        assert "Synthetic data" in text and "illustrative" in text, f"{folder}/{name}"


def test_the_example_figures_are_current() -> None:
    script = module_of(ROOT / "scripts" / "make_example_figures.py", "example_figures")
    assert script.main(["--check"]) == 0


def test_the_pages_link_figures_that_exist() -> None:
    for name in PAGES:
        for link in ("figures/" + name.replace(".md", ".svg"),):
            assert link in page(name) and (DOCS / link).is_file(), name


def test_the_grid_page_states_computed_numbers() -> None:
    data = data_of("grid_regions")
    grid = data.temperatures()
    west = [[data.text(w) for w in row] for row in data.WEST]
    text = page("grid-regions.md")
    assert markdown_grid(grid, data.ROWS, data.COLUMNS) in text
    assert markdown_grid(west, data.ROWS, data.COLUMNS) in text
    shares = data.shares()
    sums = [sum(shares[r][c][k] * grid[r][c] for r in range(4) for c in range(4)) for k in (0, 1)]
    areas = [sum(shares[r][c][k] for r in range(4) for c in range(4)) for k in (0, 1)]
    means = data.means(grid)
    assert [s / a for s, a in zip(sums, areas, strict=True)] == means
    for s, a, m in zip(sums, areas, means, strict=True):
        assert f"{number(s)} / {number(a)} = {number(m)}" in text
    whole = [grid[r][c] for c in range(4) for r in range(4) if data.WEST[r][c] == 1]
    cut = [grid[r][c] for c in range(4) for r in range(4) if 0 < data.WEST[r][c] < 1]
    assert " + ".join(map(str, whole)) + " for the whole cells" in text
    cells = [
        f"`{data.ROWS[r]} {data.COLUMNS[c]}`"
        for c in range(4)
        for r in range(4)
        if 0 < data.WEST[r][c] < 1
    ]
    halves = " and ".join(number(Fraction(v, 2)) for v in cut)
    named = " and ".join(f"{n} ({v})" for n, v in zip(cells, cut, strict=True))
    assert f"plus {halves}, the halves of {named}." in text
    assert f"its area is {number(areas[0])} cells" in text
    assert f"The east region holds {number(areas[1])}." in text
    assert f"the {16} cells of the grid" in text and sum(areas) == 16
    assert f"would hold {16 + len(cut)} cells of area, not 16" in text


def test_the_survey_page_states_computed_numbers() -> None:
    data = data_of("household_survey")
    size, factor = data.draw()
    text = page("household-survey.md")
    m = data.membership()
    people = [sum(size[h] * factor[h] * m[h][k] for h in range(8)) for k in (0, 1)]
    homes = [sum(factor[h] * m[h][k] for h in range(8)) for k in (0, 1)]
    weighted, plain = data.weighted(size, factor), data.plain(size)
    lake, hill = 0, 1
    assert f"District A has an estimated {people[lake]} people in {homes[lake]} households" in text
    assert f"{people[lake]} / {homes[lake]} = {number(weighted[lake])}" in text
    assert f"District B has {people[hill]} people in {homes[hill]} households" in text
    assert f"the mean is {number(weighted[hill])}." in text
    plains = f"{number(plain[lake])} for district A and {number(plain[hill])} for district B"
    assert f"gives {plains}" in text
    assert (plain[lake] > plain[hill]) != (weighted[lake] > weighted[hill])  # the other way round
    h4 = data.HOUSEHOLDS.index("h4")
    assert size[h4] == 1 and data.DISTRICT[h4] == "A"
    assert f"stands for {factor[h4]} of the {homes[lake]} households of district A" in text
    assert weighted[lake] < plain[lake]  # h4 pulls it down
    for value in weighted:
        assert number(value) in text


def test_the_admissions_page_states_computed_numbers() -> None:
    data = data_of("hospital_admissions")
    rows = data.admissions()
    weekly = data.weekly()
    total = sum(count for *_, count in rows)
    text = page("hospital-admissions.md")
    assert sum(weekly.values()) == total
    assert f"The {len(rows)} daily counts add up to {total} admissions" in text
    river = (weekly["A", 1], weekly["A", 2])
    up = (weekly["B", 1], weekly["B", 2])
    assert f"District A had {river[0]} admissions in week 1 and {river[1]} in week 2" in text
    assert f"District B had {up[0]} and {up[1]}." in text
