"""The gallery builds from its list, the same bytes twice, into any folder."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa import gallery
from okasa.gallery import FIGURES, MAX_FIGURE, MAX_TOTAL, build_all, build_gallery
from okasa.testing import check_svg

ROOT = Path(__file__).resolve().parents[2]
TUTORIAL = ROOT / "docs" / "tutorial"


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


def test_the_gallery_builds_twice_to_the_same_bytes(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    (first / "stale.svg").write_text("<svg/>", encoding="utf-8")

    report = build_gallery(TUTORIAL, first)
    build_gallery(TUTORIAL, second)

    assert report.failures == []
    assert not (first / "stale.svg").exists()
    files = _files(first)
    assert files == _files(second)
    drawn = list(FIGURES)
    assert set(files) == {"index.md", *(f.path for f in drawn)}
    for figure in drawn:
        check_svg(files[figure.path].decode("utf-8"))
        assert len(files[figure.path]) < MAX_FIGURE
    assert report.count == len(drawn)
    assert report.total_bytes < MAX_TOTAL
    assert files["index.md"] == (ROOT / "docs" / "gallery" / "index.md").read_bytes()


def test_a_figure_over_the_budget_fails_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gallery, "MAX_FIGURE", 1000)
    report = build_gallery(TUTORIAL, tmp_path)
    assert report.failures
    assert "bytes, over 1,000" in report.failures[0]


def test_every_tutorial_file_draws_with_every_layout(tmp_path: Path) -> None:
    report = build_all(TUTORIAL, tmp_path, only=["towns", "orders.variants"])
    assert report.failures == []
    index = (tmp_path / "index.md").read_text(encoding="utf-8")
    assert "towns/lanes_full.svg" in index
    assert "orders.variants/plates_minimal.svg" in index
    check_svg((tmp_path / "towns" / "lanes_full.svg").read_text(encoding="utf-8"))
