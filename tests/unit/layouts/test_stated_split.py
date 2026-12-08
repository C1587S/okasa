"""Stated coverage in ``sankey`` and ``minard``: the band splits, and declared sizes reach them.

The widths are read from ``scene.meta``, not from the picture. The data are synthetic.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

import okasa
from okasa.layouts.minard import CONCEPT_W, K
from okasa.layouts.minard import band_width as cell_width
from okasa.layouts.sankey import SPLIT_BASE, SPLIT_GAP, band_width
from okasa.scene import Scene
from tests.unit.provenance.test_stated_coverage import ENTRY, SPEC, entry, write

REASON = "no region in the lookup table"


def texts(scene: Scene) -> list[str]:
    return [t.plain for t, _ in scene.texts()]


def drawn(path: Path, layout: str, **options: Any) -> Scene:
    flow = okasa.load(path)
    assert isinstance(flow, okasa.Flow)
    return flow.scene(layout=layout, **options)


def in_memory(layout: str, entries: Any = ...) -> Scene:
    body = copy.deepcopy(SPEC)
    if entries is not ...:
        body["meta"]["plan"]["coverage"] = entries
    return okasa.Flow.from_spec(okasa.spec.io.from_dict(body)).scene(layout=layout)  # type: ignore[attr-defined]


def with_dtype(folder: Path, dtype: str = "float64") -> Path:
    body = copy.deepcopy(SPEC)
    for node in body["nodes"]:
        if node["kind"] == "data":
            node["dtype"] = dtype
    path = folder / "typed.yaml"
    path.write_text(yaml.safe_dump(body, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


# ------------------------------------------------------------------ sankey


def test_sankey_splits_the_entering_band_by_count(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path), "sankey")
    data = scene.meta["sankey"]
    widths = {b["array"]: b["width"] for b in data["bands"]}
    (split,) = data["splits"]
    # an 8 px band split by 2 of 12 cannot be seen: the band that splits is wider
    assert widths["readings"] == SPLIT_BASE == 30.0
    assert widths["lookup"] == 8.0
    assert split["step"] == "2.1" and split["kind"] == "split"
    assert split["width"] == pytest.approx(SPLIT_BASE * 2 / 12)
    assert widths["regional"] == pytest.approx(SPLIT_BASE * 10 / 12)
    assert split["width"] + widths["regional"] == pytest.approx(widths["readings"])


def test_sankey_split_follows_the_counts(tmp_path: Path) -> None:
    left = [{"count": 3, "reason": "a"}, {"count": 3, "reason": "b"}]
    data = drawn(write(tmp_path, [entry(left_out=left)]), "sankey").meta["sankey"]
    widths = {b["array"]: b["width"] for b in data["bands"]}
    assert data["splits"][0]["width"] == pytest.approx(SPLIT_BASE / 2)
    assert widths["regional"] == pytest.approx(SPLIT_BASE / 2)


def test_sankey_words(tmp_path: Path) -> None:
    found = texts(drawn(write(tmp_path), "sankey"))
    assert "2 of 12 stations left out" in found
    assert REASON in found
    assert "Coverage is stated in the spec. okasa did not measure it." in found
    assert "there the band that enters is wider and splits by count" in " ".join(found)
    for word in ("targets", "weight basis", "manifest"):
        assert not any(word in t for t in found)


def test_sankey_several_reasons_print_with_their_counts(tmp_path: Path) -> None:
    left = [{"count": 1, "reason": "a buoy"}, {"count": 1, "reason": "opened this year"}]
    found = texts(drawn(write(tmp_path, [entry(left_out=left)]), "sankey"))
    assert "2 of 12 stations left out" in found
    assert any("a buoy 1" in t and "opened this year 1" in t for t in found)


def test_sankey_not_recorded_draws_the_dashed_stub(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path, [entry(left_out=None)]), "sankey")
    data = scene.meta["sankey"]
    widths = {b["array"]: b["width"] for b in data["bands"]}
    assert [s["kind"] for s in data["splits"]] == ["unrecorded"]
    assert widths["regional"] == 8.0  # no count: no split
    found = texts(scene)
    assert "stations left out" in found and "? · not recorded" in found
    assert "Coverage is stated in the spec. okasa did not measure it." in found


def test_sankey_none_left_out_draws_no_split(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path, [entry(left_out=[])]), "sankey")
    assert "sankey" not in scene.meta or not scene.meta["sankey"]["splits"]
    assert not any("left out" in t for t in texts(scene))


def test_sankey_without_declared_sizes_still_splits(tmp_path: Path) -> None:
    scene = in_memory("sankey")  # no file: the sizes of the spec do not reach the layout
    (split,) = scene.meta["sankey"]["splits"]
    assert split["width"] == pytest.approx(SPLIT_BASE * 2 / 12)
    assert "Sizes are unknown in concept mode. Every band has one width, except" in " ".join(
        texts(scene)
    )
    assert "there the band that enters is wider and splits by count." in " ".join(texts(scene))


def test_sankey_without_coverage_keeps_its_words(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path, None), "sankey")
    assert "sankey" not in scene.meta
    found = texts(scene)
    assert not any("Coverage is stated" in t for t in found)
    assert any("every band has one width" in t.lower() or "same width" in t for t in found)


def test_sankey_declared_sizes_give_the_log_rule(tmp_path: Path) -> None:
    scene = drawn(with_dtype(tmp_path), "sankey")
    widths = {b["array"]: b["width"] for b in scene.meta["sankey"]["bands"]}
    assert widths["readings"] == pytest.approx(band_width(12 * 8))
    assert widths["regional"] == pytest.approx(band_width(2 * 8))
    found = texts(scene)
    assert "Sizes come from the spec." in " ".join(found)
    assert not any("Sizes read from" in t for t in found)


def test_sankey_declared_sizes_keep_the_split_as_a_fraction(tmp_path: Path) -> None:
    data = drawn(with_dtype(tmp_path), "sankey").meta["sankey"]
    widths = {b["array"]: b["width"] for b in data["bands"]}
    assert data["splits"][0]["width"] == pytest.approx(widths["readings"] * 2 / 12)


def test_sankey_split_continues_the_band_it_splits_from(tmp_path: Path) -> None:
    """What goes on leaves level with the top of the entering band, what is left out below."""
    data = drawn(write(tmp_path), "sankey").meta["sankey"]
    bands = {b["array"]: b for b in data["bands"]}
    (split,) = data["splits"]
    enter, out = bands["readings"], bands["regional"]
    assert out["out"] - out["width"] / 2 == pytest.approx(
        enter["in"] - enter["width"] / 2, abs=0.01
    )
    assert split["at"] + split["width"] / 2 == pytest.approx(
        enter["in"] + enter["width"] / 2 + SPLIT_GAP, abs=0.01
    )


def test_sankey_at_700_px_keeps_the_numbers(tmp_path: Path) -> None:
    data = drawn(write(tmp_path), "sankey", width=700).meta["sankey"]
    assert data["splits"][0]["width"] == pytest.approx(SPLIT_BASE * 2 / 12)


# ------------------------------------------------------------------ minard


def test_minard_splits_the_spine_by_count(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path), "minard")
    data = scene.meta["minard"]
    stations = {s["number"]: s for s in data["stations"]}
    (stub,) = data["stubs"]
    before = stations["1.1"]["width"]
    assert before == pytest.approx(cell_width(12))
    assert stub["station"] == "2.1" and stub["kind"] == "split"
    assert stub["width"] == pytest.approx(before * 2 / 12)
    assert stations["2.1"]["width"] == pytest.approx(before * 10 / 12)
    assert stub["width"] + stations["2.1"]["width"] == pytest.approx(before)


def test_minard_declared_sizes_give_counts(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path), "minard")
    cells = {s["number"]: s["cells"] for s in scene.meta["minard"]["stations"]}
    assert cells == {"1.1": 12, "2.1": 2}
    found = texts(scene)
    assert "12" in found and "2" in found
    joined = " ".join(found)
    assert "Sizes come from the spec." in joined and "a band splits by count" in joined
    assert "Coverage is stated in the spec. okasa did not measure it." in found
    assert "2 of 12 stations left out" in found and REASON in found


def test_minard_without_declared_sizes_splits_the_concept_width() -> None:
    scene = in_memory("minard")
    data = scene.meta["minard"]
    widths = {s["number"]: s["width"] for s in data["stations"]}
    assert widths["2.1"] == pytest.approx(CONCEPT_W * 10 / 12)
    assert data["stubs"][0]["width"] == pytest.approx(CONCEPT_W * 2 / 12)
    joined = " ".join(texts(scene))
    assert "Counts are unknown in concept mode. Every band has one width, except" in joined
    assert "there a band splits by count." in joined


def test_minard_not_recorded_draws_the_dashed_stub(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path, [entry(left_out=None)]), "minard")
    data = scene.meta["minard"]
    assert [s["kind"] for s in data["stubs"]] == ["unrecorded"]
    assert "? · not recorded" in texts(scene)
    widths = {s["number"]: s["width"] for s in data["stations"]}
    assert widths["2.1"] == pytest.approx(cell_width(2))


def test_minard_without_coverage_has_no_stub_and_keeps_its_rule(tmp_path: Path) -> None:
    scene = drawn(write(tmp_path, None), "minard")
    assert "stubs" not in scene.meta["minard"]
    widths = {s["number"]: s["width"] for s in scene.meta["minard"]["stations"]}
    assert widths["1.1"] == pytest.approx(max(1.5, K * 12**0.5))


@pytest.mark.parametrize("width", [None, 700])
def test_minard_labels_stay_inside_the_figure(tmp_path: Path, width: int | None) -> None:
    scene = drawn(write(tmp_path), "minard", **({} if width is None else {"width": width}))
    for text, _ in scene.texts():
        assert text.x >= 0 and text.x <= scene.width + 1


def test_the_entry_of_the_chapter_is_the_one_tested() -> None:
    assert ENTRY["total"] == 12


def test_an_edited_flow_loses_the_sizes_of_its_file_and_hints_do_not(tmp_path: Path) -> None:
    path = write(tmp_path)
    kept = okasa.load(path)
    assert isinstance(kept, okasa.Flow)
    kept.layout_hints({"arrange": "manual", "positions": {"readings": [1, 2]}})
    cells = [s["cells"] for s in kept.scene(layout="minard").meta["minard"]["stations"]]
    assert cells == [12, 2]
    edited = okasa.load(path)
    assert isinstance(edited, okasa.Flow)
    edited.dimension("station", size=13)
    stations = edited.scene(layout="minard").meta["minard"]["stations"]
    assert [s["cells"] for s in stations] == [None, None]


def test_the_cli_render_reads_the_declared_sizes(tmp_path: Path) -> None:
    from okasa.cli import main

    out = tmp_path / "s.svg"
    assert main(["render", str(write(tmp_path)), "--layout", "minard", "-o", str(out)]) == 0
    assert "Sizes come from the spec." in out.read_text(encoding="utf-8")
