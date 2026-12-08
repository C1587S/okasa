"""The tutorial pages run: every marked command and block is executed and its output checked.

The pages of ``docs/tutorial/`` are copied to a temporary folder, and each page is
run there, in order, with that folder as the current directory. The copy is shared
by the pages, because chapter 6 reads the file that chapter 5 writes. Run the
whole module, not one page, for the chapters that follow chapter 5.

Marker convention. A marker is an HTML comment on the line just before a fenced block.

``<!-- run -->`` or ``<!-- run exit N -->``
    Before a ``bash`` or ``python`` block. Each line of a ``bash`` block is one command.
    ``uv run okasa ...`` runs in process through ``okasa.cli.main``. ``uv run python
    script.py ...`` runs in a subprocess with the current interpreter. ``uv run`` may be
    left out. A command must exit with 0, or with N when the marker says so. A ``python``
    block runs in one namespace for the page, so a later block sees the names of an earlier one.
``<!-- output -->``
    Before a ``text`` block. The text is the standard output of the last ``run`` block
    of the page. Standard error is not compared, so ``wrote x.svg`` is not shown.
    Trailing spaces and the final newline do not count.
``<!-- file: PATH -->`` and ``<!-- head: PATH N -->``
    Before a block that shows a file of the folder: all of it, or its first N lines.
``<!-- not run: REASON -->``
    Before a ``bash`` or ``python`` block that is shown and not run. ``needs Slurm``
    is one reason. Every ``bash`` and ``python`` block needs a marker.

Outputs do not depend on the date, the machine or the path. The commands run from
the folder with short relative paths, and the spec hash is that of the file bytes.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

from okasa.cli import main

ROOT = Path(__file__).resolve().parents[2]
TUTORIAL = ROOT / "docs" / "tutorial"
PAGES = ["index.md", *sorted(p.name for p in TUTORIAL.glob("[0-9]-*.md"))]

_MARKER = re.compile(r"<!--\s*(.*?)\s*-->")
_FENCE = re.compile(r"^```(\w*)\s*$")


@dataclass
class Block:
    """A fenced block with the marker on the line before it."""

    marker: str | None
    lang: str
    text: str
    line: int


def blocks_of(page: Path) -> list[Block]:
    """The fenced blocks of a page, in order."""
    lines = page.read_text(encoding="utf-8").splitlines()
    found: list[Block] = []
    i = 0
    while i < len(lines):
        fence = _FENCE.match(lines[i])
        if fence is None or not fence.group(1):
            i += 1
            continue
        marker = _MARKER.fullmatch(lines[i - 1].strip()) if i else None
        start = i
        i += 1
        body: list[str] = []
        while not lines[i].startswith("```"):
            body.append(lines[i])
            i += 1
        found.append(
            Block(marker.group(1) if marker else None, fence.group(1), "\n".join(body), start + 1)
        )
        i += 1
    return found


def clean(text: str) -> str:
    """Text without trailing spaces and without the final newline."""
    return "\n".join(line.rstrip() for line in text.rstrip("\n").splitlines())


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the tutorial folder where the pages run."""
    target = tmp_path_factory.mktemp("tutorial") / "tutorial"
    ignore = shutil.ignore_patterns("__pycache__", "result.zarr", "parts")
    shutil.copytree(TUTORIAL, target, ignore=ignore)
    return target


@contextlib.contextmanager
def working_in(path: Path) -> Iterator[None]:
    here = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(here)


def run_command(line: str) -> tuple[int, str, str]:
    """Run one command of a bash block. Return its exit code, standard output and error."""
    words = shlex.split(line, comments=True)
    if words[:2] == ["uv", "run"]:
        words = words[2:]
    if words[0] == "okasa":
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = int(main(words[1:]))
            except SystemExit as stop:
                code = int(stop.code or 0)
        return code, out.getvalue(), err.getvalue()
    if words[0] == "python":
        done = subprocess.run(
            [sys.executable, *words[1:]], capture_output=True, text=True, check=False
        )
        return done.returncode, done.stdout, done.stderr
    raise AssertionError(f"the tutorial runs okasa and python only, not {line!r}")


def run_block(block: Block, expect: int, space: dict[str, object]) -> str:
    """Run a block. Return its standard output."""
    if block.lang == "python":
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(compile(block.text, f"line {block.line}", "exec"), space)
        return out.getvalue()
    shown = ""
    for line in block.text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        code, out, err = run_command(line)
        assert code == expect, f"{line!r} exited {code}, not {expect}\n{err}"
        shown += out
    return shown


@pytest.mark.parametrize("name", PAGES)
def test_the_page_runs_and_its_outputs_match(name: str, folder: Path) -> None:
    space: dict[str, object] = {"__name__": "__main__"}
    last: str | None = None
    with working_in(folder):
        for block in blocks_of(folder / name):
            where = f"{name}, line {block.line}"
            word = (block.marker or "").split(":")[0].split()[:1]
            kind = word[0] if word else ""
            if kind == "run":
                found = re.fullmatch(r"run(?: exit (\d+))?", block.marker or "")
                assert found, f"{where}: bad marker {block.marker!r}"
                assert block.lang in ("bash", "python"), where
                last = run_block(block, int(found.group(1) or 0), space)
            elif kind == "output":
                assert block.marker == "output" and last is not None, f"{where}: no run before"
                assert clean(block.text) == clean(last), f"{where}: the output changed"
            elif kind in ("file", "head"):
                parts = (block.marker or "").split(":", 1)[1].split()
                text = (folder / parts[0]).read_text(encoding="utf-8")
                if kind == "head":
                    text = "\n".join(text.splitlines()[: int(parts[1])])
                assert clean(block.text) == clean(text), f"{where}: not the text of {parts[0]}"
            elif kind == "not":
                assert (block.marker or "").startswith("not run: "), f"{where}: bad marker"
            else:
                assert block.lang not in ("bash", "python"), f"{where}: this block needs a marker"


def test_the_pages_link_figures_that_exist() -> None:
    for name in PAGES:
        text = (TUTORIAL / name).read_text(encoding="utf-8")
        for link in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text):
            assert (TUTORIAL / link).is_file(), f"{name}: {link} is missing"


def module_of(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_data_py_gives_the_committed_bytes(tmp_path: Path) -> None:
    data = module_of(TUTORIAL / "data.py", "tutorial_data")
    files = data.build()
    assert data.build() == files
    for name, text in files.items():
        assert (TUTORIAL / name).read_bytes() == text.encode("utf-8"), name
    data.write(tmp_path)
    for name, text in files.items():
        assert (tmp_path / name).read_bytes() == text.encode("utf-8"), name
    committed = {
        p.relative_to(TUTORIAL).as_posix()
        for folder in ("data", "scratch")
        for p in (TUTORIAL / folder).rglob("*")
        if p.is_file() and "parts" not in p.relative_to(TUTORIAL).parts
    }
    assert committed == set(files)


def test_the_months_hold_the_rows_of_daily_csv() -> None:
    daily = (TUTORIAL / "data" / "daily.csv").read_text(encoding="utf-8").splitlines()
    rows = daily[1:]
    assert len(rows) == 1095 and daily[0] == "city,date,temp_c"
    months: list[str] = []
    for month in range(1, 13):
        part = (TUTORIAL / "data" / "months" / f"2025-{month:02d}.csv").read_text().splitlines()
        assert part[0] == daily[0] and 84 <= len(part) - 1 <= 93
        months += part[1:]
    assert sorted(months) == sorted(rows)


def test_the_tutorial_figures_are_current(tmp_path: Path) -> None:
    script = module_of(ROOT / "scripts" / "make_tutorial_figures.py", "tutorial_figures")
    copy = tmp_path / "tutorial"
    shutil.copytree(TUTORIAL, copy, ignore=shutil.ignore_patterns("__pycache__", "*.svg"))
    shutil.copytree(TUTORIAL / "figures", copy / "figures", dirs_exist_ok=True)
    assert script.main(["--check", "--root", str(copy)]) == 0
    assert script.main(["--check"]) == 0
