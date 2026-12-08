"""No committed plan, fixture or gallery file holds a path that climbs out of its folder.

None shows a cluster root or a home_dirs folder either."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
#: Markdown and HTML links are legitimate relative references. Plans and figures are not.
_LINK = re.compile(r"\]\([^)]*\)|(?:href|src)=\"[^\"]*\"|(?:href|src)='[^']*'")
_CLIMB = re.compile(r"(?<![\w.])\.\./")


def _tracked() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "examples", "tests/fixtures", "docs"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    files = [ROOT / name for name in out.split("\0") if name]
    keep: list[Path] = []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        if not path.is_file():
            continue
        if rel.startswith("examples/"):
            wanted = path.suffix == ".json" and "plan" in path.name
        elif rel.startswith("tests/fixtures/"):
            wanted = path.suffix == ".json"
        else:
            wanted = path.suffix in {".json", ".svg", ".html", ".md"}
        if wanted:
            keep.append(path)
    return keep


FILES = _tracked()


def test_the_walk_finds_files() -> None:
    assert len(FILES) > 20


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_path_climbs_out_of_its_folder(path: Path) -> None:
    text = _LINK.sub("", path.read_text(encoding="utf-8", errors="ignore"))
    hits = [m.start() for m in _CLIMB.finditer(text)]
    assert not hits, (
        f"{len(hits)} path token(s) start with ../, first: {text[hits[0] : hits[0] + 60]!r}"
    )


_PRIVATE = re.compile(r"/Volumes/|/project/(?:cil|example-share)\b|home_dirs")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_private_cluster_path_in_a_committed_file(path: Path) -> None:
    """A committed plan or figure shows no cluster root and no home_dirs folder."""
    if path.suffix == ".md":  # prose may name a root to explain the rule
        pytest.skip("prose")
    text = path.read_text(encoding="utf-8", errors="ignore")
    match = _PRIVATE.search(text)
    assert match is None, f"private path text {text[match.start() : match.start() + 60]!r}"
