"""Build the gallery of the docs from one declarative list.
This module is internal.

``okasa gallery`` renders the figures of :data:`FIGURES` into ``docs/gallery/``
and writes ``docs/gallery/index.md``. There is one figure per layout. Every
figure is drawn from a file of the tutorial (``docs/tutorial/``), the same one
wherever the layout fits, so a reader compares layouts and not data.
:data:`PAGES` lists the interactive pages that the docs build writes into
``interactive/`` (``scripts/docs_hooks.py``). ``okasa gallery --all`` renders
every tutorial file with every layout, for developers, into a folder the
caller names.
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
import tempfile
import time
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from okasa.flow import Flow, VariantSet, load
from okasa.layouts import DETAILS, layouts_for

__all__ = [
    "FIGURES",
    "PAGES",
    "Figure",
    "GalleryReport",
    "Page",
    "build_all",
    "build_gallery",
    "builtin_layouts",
    "chapter5",
    "load_module",
    "page_html",
    "page_sources",
    "problems",
    "render",
]

#: Bytes allowed for one figure, and for the whole gallery.
MAX_FIGURE = 100_000
MAX_TOTAL = 2_000_000

#: Chapter of the tutorial that teaches each file, for the link on the page.
CHAPTERS: dict[str, str] = {
    "towns.yaml": "2-weighted-mean.md",
    "towns.worked.yaml": "2-weighted-mean.md",
    "ensemble.yaml": "3-order.md",
    "orders.variants.yaml": "3-order.md",
    "stations.yaml": "4-stations-left-out.md",
    "months.yaml": "5-slurm.md",
    "result.zarr": "5-slurm.md",
}

#: The files that chapter 5 makes. They are not in the folder: the gallery runs chapter 5
#: in a temporary copy, with the helper of ``scripts/make_tutorial_figures.py``.
MADE = ("result.zarr",)


@dataclass(frozen=True)
class Figure:
    """One figure of the gallery: one layout drawn from one tutorial file.

    Attributes
    ----------
    layout
        The layout. The figure is written to ``<out>/<layout>.svg``.
    file
        The tutorial file it draws, in the tutorial folder.
    when
        One line on when to use the layout.
    detail, width
        As the flags of ``okasa render``. Minimal where the figure still
        reads, full where minimal loses the point.
    options
        Layout options, as ``-O key=value``.
    experimental
        The layout is experimental. The page says so.
    page
        The tutorial page that teaches the figure, when it is not the one of the file.
    """

    layout: str
    file: str
    when: str
    detail: str = "minimal"
    width: float = 700.0
    options: Mapping[str, Any] = field(default_factory=dict)
    experimental: bool = False
    page: str | None = None

    @property
    def path(self) -> str:
        """Path of the figure relative to the gallery folder."""
        return f"{self.layout}.svg"

    @property
    def chapter(self) -> str:
        """The tutorial page that teaches the file."""
        return self.page or CHAPTERS[self.file]


@dataclass(frozen=True)
class Page:
    """One interactive page that the docs build writes into ``interactive/``.

    Attributes
    ----------
    name
        File stem of the page.
    file
        The tutorial file it opens.
    label
        Link text in the gallery.
    theme, layout
        The theme the page opens in, and the layout of its static figure.
    """

    name: str
    file: str
    label: str
    theme: str = "paper"
    layout: str | None = None


TOWNS = "towns.yaml"
ORDERS = "orders.variants.yaml"
MONTHS = "months.yaml"
RESULT = "result.zarr"

#: One figure per layout, in the order of the tutorial. The first seventeen draw ``towns.yaml``.
FIGURES: tuple[Figure, ...] = (
    Figure("lanes", TOWNS, "See which dimensions each step keeps, removes or adds.", detail="full"),
    Figure("graph", TOWNS, "Branches, groups and checks as nodes and links."),
    Figure("tables", TOWNS, "One table per array, one row per dimension."),
    Figure("notation", TOWNS, "The method typeset as math."),
    Figure(
        "editorial",
        TOWNS,
        "A methods figure for a paper, with a ledger of sizes. Stages become lettered panels.",
        detail="full",
    ),
    Figure("blocks", TOWNS, "How array shapes change, block by block."),
    Figure("compute", TOWNS, "Steps as nodes, arrays as edges."),
    Figure("method-panels", TOWNS, "One card per stage, for a talk."),
    Figure("method-anatomy", TOWNS, "The core of a flow, with what goes in and comes out."),
    Figure("method-steps", TOWNS, "A numbered algorithm box.", options={"numbers": "flow"}),
    Figure("mission", TOWNS, "A numbered flow sheet for large flows."),
    Figure("n2", TOWNS, "What each step hands to the next, as a matrix."),
    Figure("metro", TOWNS, "A line per dimension, a station per step."),
    Figure("datasheet", TOWNS, "The flow as a chip with pins and buses."),
    Figure("minard", TOWNS, "One band, as wide as the square root of its cells."),
    Figure(
        "strings",
        TOWNS,
        "A wire per dimension, a box where a step changes wires.",
        detail="full",
    ),
    Figure("rupestre", TOWNS, "The flow as a painted frieze.", experimental=True),
    Figure("worked-example", "towns.worked.yaml", "Toy values on grids, checked by okasa."),
    Figure("reductions", "ensemble.yaml", "Which orders of reductions agree."),
    Figure("sankey", "stations.yaml", "Where data shrinks and what is left out."),
    Figure("plates", ORDERS, "Two versions of one flow, plate by plate."),
    Figure("tensor-network", ORDERS, "Two versions of one flow, as tensors and legs."),
    Figure("cube", ORDERS, "Two versions of one flow, as layers."),
    # Chapter 5. These read the stamped `result.zarr`, which the gallery makes by running
    # chapter 5 in a temporary copy of the tutorial folder.
    Figure(
        "hpc-plan",
        RESULT,
        "Jobs, dependencies and tiers, planned against recorded.",
        detail="full",
    ),
    Figure("hpc-swimlanes", MONTHS, "Data by storage tier, jobs in a compute lane.", detail="full"),
    Figure("timeline", RESULT, "When each job ran and how it ended."),
    Figure("slurm-sequence", RESULT, "The order of submits, starts and ends."),
    Figure("slurm-states", RESULT, "How many jobs and tasks ended in each state."),
    Figure("prov", RESULT, "The W3C PROV graph of a stamped output.", page="6-source-of-a-file.md"),
)

#: The interactive pages, in page order. The docs build writes them. They are not committed.
PAGES: tuple[Page, ...] = (
    Page("towns", "towns.yaml", "towns.yaml, chapter 2"),
    Page("stations", "stations.yaml", "stations.yaml, chapter 4"),
)


@dataclass
class GalleryReport:
    """What a gallery run produced.

    Attributes
    ----------
    index
        The page that was written.
    lines
        One line per figure, for the terminal.
    timings
        One record per figure written: file, bytes, pixels and milliseconds.
    failures
        Figures that raised an error, with the message.
    notes
        Notes of the layouts, one per figure and text.
    seconds
        Time of the whole run.
    """

    index: Path
    lines: list[str] = field(default_factory=list)
    timings: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def count(self) -> int:
        """Number of figures written."""
        return len(self.timings)

    @property
    def total_bytes(self) -> int:
        """Bytes of the figures written."""
        return sum(int(t["bytes"]) for t in self.timings)


def load_module(path: str | Path, name: str | None = None) -> ModuleType:
    """Load a Python file as a module under a unique name.

    Example folders hold files called ``inspect.py`` and ``fixtures.py``. Loading
    them by path keeps them from shadowing the standard library or each other.
    """
    path = Path(path).resolve()
    unique = name or f"okasa_example_{path.parent.name}_{path.stem}"
    spec = importlib.util.spec_from_file_location(unique, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- the list, checked


def builtin_layouts() -> list[str]:
    """Return the names of the layouts that ship with okasa, in registry order.

    The gallery shows each of them once. A layout of a plugin or of a test is
    not in the gallery.
    """
    from okasa.layouts import available_layouts

    return [
        name
        for name, cls in available_layouts().items()
        if cls.__module__ == "okasa.layouts" or cls.__module__.startswith("okasa.layouts.")
    ]


def _figure_problems(figure: Figure, source: Path) -> list[str]:
    """What is wrong with one figure of the list. Empty when nothing is."""
    from okasa.layouts import available_layouts

    name = figure.path
    layouts = available_layouts()
    if figure.layout not in layouts:
        return [f"{name}: layout {figure.layout!r}. Layouts: {', '.join(layouts)}"]
    out: list[str] = []
    if figure.detail not in DETAILS:
        out.append(f"{name}: detail {figure.detail!r}. Details: {', '.join(DETAILS)}")
    if not figure.when.strip():
        out.append(f"{name}: no line on when to use the layout")
    if figure.file not in CHAPTERS:
        out.append(f"{name}: no chapter for {figure.file!r}")
    accepted = layouts[figure.layout].option_defaults()
    for key in figure.options:
        if key not in accepted or key == "width":
            listed = ", ".join(k for k in accepted if k != "width")
            out.append(f"{name}: layout {figure.layout!r} has no option {key!r}. Options: {listed}")
    if figure.file in MADE:
        return out
    if not (source / figure.file).exists():
        return [*out, f"{name}: no file {figure.file!r} in {source}"]
    kind = load(source / figure.file).spec.kind
    if kind not in layouts[figure.layout].supports:
        out.append(f"{name}: layout {figure.layout!r} does not draw a {kind}")
    return out


def problems(source: str | Path = "docs/tutorial") -> list[str]:
    """Check the list of the gallery. Return one line per problem, empty when there is none.

    Every figure must name a layout that draws its file, a detail, options the
    layout has and a file of the tutorial folder. Every built-in layout has
    exactly one figure. The pages name files that exist.
    """
    source = Path(source)
    out: list[str] = []
    seen: dict[str, int] = {}
    for figure in FIGURES:
        seen[figure.layout] = seen.get(figure.layout, 0) + 1
        out += _figure_problems(figure, source)
    for name in builtin_layouts():
        if seen.get(name, 0) != 1:
            out.append(f"{name!r} needs one figure, it has {seen.get(name, 0)}")
    names = [page.name for page in PAGES]
    if len(set(names)) != len(names):
        out.append("interactive pages: a page name is in the list twice")
    for page in PAGES:
        if not (source / page.file).exists():
            out.append(f"interactive page {page.name}: no file {page.file!r} in {source}")
    return out


# ---------------------------------------------------------------- rendering


class _Run:
    """The files chapter 5 makes, in a temporary copy of the tutorial folder, made once."""

    def __init__(self, source: Path) -> None:
        self.source = source.resolve()
        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._folder: Path | None = None

    def __enter__(self) -> _Run:
        return self

    def __exit__(self, *exc: object) -> None:
        if self._tmp is not None:
            self._tmp.cleanup()

    def folder(self) -> Path:
        """The copy where chapter 5 has run. The helper is the one of the tutorial figures."""
        if self._folder is None:
            script = self.source.parents[1] / "scripts" / "make_tutorial_figures.py"
            helper = load_module(script, "okasa_tutorial_figures")
            self._tmp = tempfile.TemporaryDirectory(prefix="okasa-gallery-")
            work = Path(self._tmp.name) / "tutorial"
            here = Path.cwd()
            try:
                helper.run_chapter5(self.source, work)
            finally:
                os.chdir(here)
            self._folder = work
        return self._folder


def _document(figure: Figure, source: Path, run: _Run) -> Any:
    """The document a figure draws: a tutorial file, or what chapter 5 made."""
    if figure.file in MADE:
        from okasa.cli import _render_source

        return _render_source(str(run.folder() / figure.file))
    return load(source / figure.file)


def _svg(figure: Figure, source: Path, run: _Run) -> tuple[str, list[str]]:
    """Render one figure. Return the SVG and the notes of the layout."""
    doc = _document(figure, source, run)
    options: dict[str, Any] = {"detail": figure.detail, "theme": "paper", "width": figure.width}
    options.update(figure.options)
    if isinstance(doc, Flow) and figure.file not in MADE:
        options["mode"] = "concept"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        svg = doc.to_svg(None, figure.layout, **options)
    notes = [
        str(w.message)
        for w in caught
        if (getattr(w.category, "__module__", "") or "").startswith("okasa")
    ]
    return svg, list(dict.fromkeys(notes))


def render(figure: Figure, source: str | Path = "docs/tutorial", run: _Run | None = None) -> str:
    """Return the SVG text of one figure of the list.

    Parameters
    ----------
    figure
        A figure of :data:`FIGURES`, or one like it.
    source
        The tutorial folder.
    run
        The files chapter 5 makes, from :func:`chapter5`. Made for the call when absent.
    """
    if run is not None:
        return _svg(figure, Path(source), run)[0]
    with _Run(Path(source)) as made:
        return _svg(figure, Path(source), made)[0]


def chapter5(source: str | Path = "docs/tutorial") -> _Run:
    """Return the files chapter 5 makes, to share between calls of :func:`render`.

    Use it as a context manager. Chapter 5 runs once, on first use.
    """
    return _Run(Path(source))


def page_html(page: Page, source: str | Path = "docs/tutorial") -> str:
    """Return the interactive page of one entry of :data:`PAGES`.

    Parameters
    ----------
    page
        The page.
    source
        The tutorial folder.
    """
    doc = load(Path(source) / page.file)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return doc.to_html(None, page.layout, interactive=True, mode="concept", theme=page.theme)


def page_sources(page: Page, source: str | Path = "docs/tutorial") -> list[Path]:
    """Return the files a page is made from, for a rebuild when one changes."""
    return [Path(source) / page.file]


# ---------------------------------------------------------------- the page


def _size(svg: str) -> tuple[str, str]:
    """Width and height of an SVG, as written in its root element."""
    head = svg[: svg.find(">") + 1]
    width = re.search(r'\swidth="([^"]+)"', head)
    height = re.search(r'\sheight="([^"]+)"', head)
    return (width.group(1) if width else "?", height.group(1) if height else "?")


_VIEWER = '<a href="../interactive/{name}.html" target="_blank" rel="noopener">{file}</a>'

INTRO = "\n".join(
    [
        "---",
        "hide:",
        "  - navigation",
        "  - toc",
        "---",
        "",
        "<!-- Generated by okasa gallery from the list in src/okasa/gallery.py."
        " Do not edit it by hand. -->",
        "",
        "# Gallery",
        "",
        "One figure per layout, all drawn from the tutorial.",
        "Wherever a layout fits, it draws `towns.yaml`, so you compare layouts and not data.",
        "",
        "Every figure draws synthetic data and its values are illustrative.",
        "",
        "Two files open in the interactive viewer: "
        + " and ".join(_VIEWER.format(name=p.name, file=p.file) for p in PAGES)
        + ".",
        "",
    ]
)


def _entry(figure: Figure, width: str | None = None) -> list[str]:
    """The lines of one entry of the page. ``width`` is the width the figure was drawn at."""
    chapter = figure.chapter
    title = f'## <a id="{figure.layout}"></a>`{figure.layout}`'
    lines = [title, ""]
    lines += [f"**When to use it.** {figure.when}", ""]
    if figure.experimental:
        lines += ["This layout is experimental. Its look and options can change.", ""]
    lines += [
        f"Draws [`{figure.file}`](../tutorial/{chapter}), width {width or f'{figure.width:g}'}, "
        f"detail {figure.detail}.",
        "",
        f"![The {figure.layout} layout drawn from {figure.file}]({figure.path})",
        "",
    ]
    return lines


def _index(done: list[Figure], widths: Mapping[str, str] | None = None) -> str:
    body = [INTRO]
    body += ["Layouts: " + " · ".join(f"[`{f.layout}`](#{f.layout})" for f in done), ""]
    for figure in done:
        body += _entry(figure, (widths or {}).get(figure.path))
    return "\n".join(body).rstrip() + "\n"


def build_gallery(
    source: str | Path = "docs/tutorial",
    out: str | Path = "docs/gallery",
) -> GalleryReport:
    """Render the gallery of :data:`FIGURES` and write ``index.md``.

    Parameters
    ----------
    source
        The tutorial folder.
    out
        Output folder, usually ``docs/gallery``. Figures of earlier runs that
        the list no longer names are removed from it. Folders are left alone.

    Raises
    ------
    ValueError
        When the list names something that does not exist, or a figure is over
        the size budget. The message lists the problems.
    """
    started = time.perf_counter()
    source, out = Path(source), Path(out)
    found = problems(source)
    if found:
        raise ValueError("the gallery list has problems:\n" + "\n".join(found))
    out.mkdir(parents=True, exist_ok=True)
    report = GalleryReport(index=out / "index.md")
    done: list[Figure] = []
    run = _Run(source)
    for figure in FIGURES:
        clock = time.perf_counter()
        try:
            svg, notes = _svg(figure, source, run)
        except Exception as error:
            report.failures.append(f"{figure.path}: {error}")
            report.lines.append(f"{figure.path:<28} FAILED")
            continue
        ms = (time.perf_counter() - clock) * 1000
        (out / figure.path).write_text(svg, encoding="utf-8")
        report.notes += [f"{figure.path}: {note}" for note in notes]
        size = len(svg.encode("utf-8"))
        width, height = _size(svg)
        if size > MAX_FIGURE:
            report.failures.append(f"{figure.path}: {size:,} bytes, over {MAX_FIGURE:,}")
        report.timings.append(
            {
                "file": figure.path,
                "bytes": size,
                "width": width,
                "height": height,
                "ms": round(ms, 1),
            }
        )
        report.lines.append(
            f"{figure.path:<28} {width:>8} x {height:<8} {size:>9,d} B {ms:7.0f} ms"
        )
        done.append(figure)
    run.__exit__()
    if report.total_bytes > MAX_TOTAL:
        report.failures.append(f"gallery: {report.total_bytes:,} bytes, over {MAX_TOTAL:,}")
    keep = {f.path for f in FIGURES}
    for path in sorted(out.glob("*.svg")):
        if path.name not in keep:
            path.unlink()
    widths = {str(t["file"]): str(t["width"]) for t in report.timings}  # as drawn, not as asked
    report.index.write_text(_index(done, widths), encoding="utf-8")
    report.seconds = time.perf_counter() - started
    return report


# ---------------------------------------------------------------- every combination


def build_all(
    source: str | Path,
    out: str | Path,
    *,
    only: list[str] | None = None,
    theme: str = "paper",
) -> GalleryReport:
    """Render every tutorial file with every layout that supports it, and write ``index.md``.

    This is the developer's gallery of ``okasa gallery --all``. It is not
    curated and not committed. It draws the specs of the tutorial folder in
    concept mode and reads no data.

    Parameters
    ----------
    source
        The tutorial folder. Every ``*.yaml`` file that loads is drawn.
    out
        Output folder.
    only
        Names of the files to render, with or without ``.yaml``. All by default.
    theme
        Theme of every figure.
    """
    started = time.perf_counter()
    source, out = Path(source), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    report = GalleryReport(index=out / "index.md")
    files = sorted(source.glob("*.yaml"))
    if only:
        wanted = {name.removesuffix(".yaml") for name in only}
        missing = sorted(wanted - {f.stem for f in files})
        if missing:
            raise ValueError(f"no such file: {', '.join(missing)}")
        files = [f for f in files if f.stem in wanted]
    if not files:
        raise ValueError(f"no tutorial files found in {source}")
    body = [
        "# Gallery of every combination",
        "",
        "Every tutorial file drawn with every layout that supports it.",
        "This page is generated by `okasa gallery --all`. Do not edit it by hand.",
        "",
        "All data are synthetic and all values are illustrative.",
        "",
    ]
    for path in files:
        body += _file_all(report, path, out, theme)
    report.index.write_text("\n".join(body).rstrip() + "\n", encoding="utf-8")
    report.seconds = time.perf_counter() - started
    return report


def _file_all(report: GalleryReport, path: Path, out: Path, theme: str) -> list[str]:
    """Render one file with every layout. Return the lines of its index section."""
    stem = path.name.removesuffix(".yaml")
    target = out / stem
    target.mkdir(parents=True, exist_ok=True)
    doc: Flow | VariantSet = load(path)
    lines = [f"## {doc.spec.title}", "", f"File: `{path.name}`", ""]
    lines += ["| Layout | Full | Minimal |", "| --- | --- | --- |"]
    model = doc.model() if hasattr(doc, "model") else None  # a worked example has no model
    for layout in layouts_for(doc.spec.kind, model):
        cells: list[str] = []
        for detail in DETAILS:
            name = f"{layout}_{detail}.svg"
            clock = time.perf_counter()
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    svg = doc.to_svg(None, layout, detail=detail, theme=theme)
            except Exception as error:
                report.failures.append(f"{stem}/{name}: {error}")
                report.lines.append(f"{stem:<22} {layout:<16} {detail:<8} FAILED")
                cells.append("failed")
                continue
            ms = (time.perf_counter() - clock) * 1000
            (target / name).write_text(svg, encoding="utf-8")
            size = len(svg.encode("utf-8"))
            report.timings.append(
                {"file": f"{stem}/{name}", "detail": detail, "ms": round(ms, 1), "bytes": size}
            )
            report.lines.append(
                f"{stem:<22} {layout:<16} {detail:<8} {ms:7.1f} ms {size:8,d} bytes"
            )
            cells.append(f"[svg]({stem}/{name})")
        lines.append(f"| `{layout}` | {' | '.join(cells)} |")
    lines.append("")
    return lines
