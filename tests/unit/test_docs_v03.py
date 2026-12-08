"""The v0.3 pages say what the code does.

Every ``okasa`` command line in the pages parses, every repository path a page
names exists, the generated tables equal what the code prints, and the examples
that a page marks run.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import shlex
import warnings
from pathlib import Path
from types import ModuleType

import pytest

from okasa.cli import _parser

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

PAGES = [
    "adapters.md",
    "export.md",
    "icons.md",
    "layouts.md",
    "needs.md",
    "notation.md",
    "own-icons.md",
    "text-view-and-stamps.md",
    "journal-figures.md",
    "python.md",
    "reference/cli.md",
    "reference/spec.md",
    "schema-style.md",
    "slurm-records.md",
    "themes.md",
    "viewer.md",
    "vocabulary.md",
    "worked-examples.md",
    "write-an-adapter.md",
]
REPO_PREFIXES = ("examples/", "docs/", "src/", "scripts/", "tests/")


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "make_docs_figures", ROOT / "scripts" / "make_docs_figures.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _text(page: str) -> str:
    return (DOCS / page).read_text(encoding="utf-8")


def commands(page: str) -> list[list[str]]:
    """Return the arguments of each ``okasa`` command line in the code blocks of a page."""
    found: list[list[str]] = []
    for block in re.findall(r"```(?:bash|sh|console)\n(.*?)```", _text(page), re.DOTALL):
        for line in block.replace("\\\n", " ").splitlines():
            line = line.strip().removeprefix("$ ").removeprefix("uv run ")
            if not line.startswith("okasa "):
                continue
            tokens: list[str] = []
            for token in shlex.split(line, comments=True):
                if token in {"|", ">", "2>", "&&", ";"} or token.startswith(">"):
                    break
                tokens.append(token)
            found.append(tokens[1:])
    return found


CASES = [(page, argv) for page in PAGES for argv in commands(page)]


def test_the_pages_have_commands() -> None:
    assert len(CASES) >= 85


@pytest.mark.parametrize(("page", "argv"), CASES, ids=[" ".join(a)[:60] for _, a in CASES])
def test_every_command_parses(page: str, argv: list[str]) -> None:
    """The subcommand and its options exist."""
    try:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            _parser().parse_args(argv)
    except SystemExit as exit_:
        raise AssertionError(f"{page}: okasa {' '.join(argv)}: {err.getvalue().strip()}") from exit_


def test_paths_named_in_pages_exist() -> None:
    """A repository path in backticks or in a link or an image exists."""
    missing: list[str] = []
    for page in [*PAGES, "index.md"]:
        text = _text(page)
        for name in re.findall(r"`([A-Za-z0-9_./-]+)`", text):
            if name.startswith(REPO_PREFIXES) and "*" not in name:
                path = ROOT / name
                if not path.exists():
                    missing.append(f"{page}: {name}")
        prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)  # text in code is not a link
        for target in re.findall(r"!?\[[^\]]*\]\(([^)#]+)(?:#[^)]*)?\)", prose):
            if "://" in target or target.startswith("mailto:"):
                continue
            if not ((DOCS / page).parent / target).resolve().exists():
                missing.append(f"{page}: link {target}")
    assert missing == []


def _block(page: str, name: str) -> str:
    match = re.search(
        rf"<!-- generated: {name} -->\n(.*?)\n<!-- /generated -->", _text(page), re.DOTALL
    )
    assert match is not None, f"docs/{page} has no generated block {name!r}"
    return match.group(1)


def test_the_vocabulary_table_equals_the_vocabulary() -> None:
    from okasa.vocab import concept_ids

    page = _block("vocabulary.md", "vocab")
    ids = re.findall(r"^\| `([a-z0-9-]+)` \|", page, re.MULTILINE)
    assert ids == concept_ids()
    assert len(ids) == 63
    assert page == _script().block_vocab()


@pytest.mark.parametrize(
    ("page", "name"),
    [
        ("themes.md", "themes"),
        ("notation.md", "commands"),
    ],
)
def test_generated_blocks_are_current(page: str, name: str) -> None:
    assert _block(page, name) == _script().BLOCKS[name]()


def _example(page: str, name: str, language: str = "python") -> str:
    match = re.search(
        rf"<!-- example: {re.escape(name)} -->\n```{language}\n(.*?)```", _text(page), re.DOTALL
    )
    assert match is not None
    return match.group(1)


def test_the_toy_adapter_passes_its_own_test(tmp_path: Path) -> None:
    from okasa import adapters

    code = _example("write-an-adapter.md", "toy-adapter")
    assert len([line for line in code.splitlines() if line.strip()]) <= 40
    exec(compile(code, "write-an-adapter.md", "exec"), {})
    try:
        good = tmp_path / "run.yaml"
        good.write_text("source: data.csv\nscale: 2\n", encoding="utf-8")
        result = adapters.read(good, adapter="toy")
        assert result.counts() == {"ok": 1, "warn": 0, "fail": 0, "unknown": 1}
        assert "toy plan of" in result.report()
        assert {n.id for n in result.flow.model().nodes} >= {"source", "scale", "result"}
        bad = tmp_path / "bad.yaml"
        bad.write_text("source: data.csv\nscale: -1\n", encoding="utf-8")
        assert adapters.read(bad, adapter="toy").failed
        assert "toy" in adapters.available_adapters()
    finally:
        adapters._REGISTRY.pop("toy", None)


def test_the_notation_demo_renders_and_the_bad_formula_warns(tmp_path: Path) -> None:
    import okasa as dt

    source = _example("notation.md", "notation-demo", "yaml")
    spec = tmp_path / "demo.yaml"
    spec.write_text(source, encoding="utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        svg = dt.load(spec).to_svg(theme="math")
    assert "Notation demo" in svg
    bad = re.sub(r"formula: y_\{a,t\}.*", r"formula: y_a = \\frac{\\sum_r x_r}{n}", source)
    assert bad != source
    spec.write_text(bad, encoding="utf-8")
    with pytest.warns(UserWarning, match=r"command \\frac is not allowed"):
        dt.load(spec).to_svg(theme="math")


def test_the_icon_example_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from okasa.icons import registry

    monkeypatch.chdir(ROOT)
    loaded = dict(registry._loaded)
    code = (
        _example("own-icons.md", "own-icons")
        .replace('"storms.html"', repr(str(tmp_path / "s.html")))
        .replace('"storms.yaml"', repr(str(tmp_path / "s.yaml")))
    )
    try:
        exec(compile(code, "own-icons.md", "exec"), {})
    finally:
        registry._loaded.clear()
        registry._loaded.update(loaded)
    assert (tmp_path / "s.html").exists() and (tmp_path / "s.yaml").exists()


def test_the_figures_of_the_pages_are_files() -> None:
    figures = sorted((DOCS / "reference" / "figures").glob("*.svg"))
    assert len(figures) >= 15
    for figure in figures:
        assert figure.read_text(encoding="utf-8").startswith("<svg")
