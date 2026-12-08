"""Loading a pack folder: pack.yaml, files, warnings, ids, limits, the storms example."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

import okasa as dt
from okasa.icons import (
    IconError,
    IconWarning,
    available_packs,
    get_pack,
    icon_resolver,
    load_pack,
    read_pack,
)
from okasa.icons import registry as reg
from okasa.view import build_view

from .conftest import BOX, RING, STORMS, icon_svg, write_pack


def test_load_pack() -> None:
    pack = load_pack(STORMS)
    assert (pack.id, pack.name, pack.version, pack.fallback) == (
        "storms",
        "Storm icons",
        1,
        "geometric",
    )
    assert list(pack.icons) == ["storm", "track", "gauge"]
    assert pack.icons["storm"].title == "Tropical cyclone"
    assert pack.icons["track"].tags == ("path", "position", "time")
    assert pack.icon("cyclone") is pack.icons["storm"]
    assert pack.source == "folder" and pack.path == STORMS and pack.warnings == ()
    assert list(available_packs()) == ["geometric", "math", "open", "storms"]
    assert get_pack("storms") is pack
    svg = pack.icons["storm"].svg
    assert svg.startswith('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"')
    assert "currentColor" in svg and "<title>" not in svg


def test_storms_example_renders_a_node_with_its_icon() -> None:
    load_pack(STORMS)
    flow = dt.Flow("Synthetic storm ensemble (synthetic)", id="storms")
    flow.data("storms", dims=["storm", "time"], icon="storms:storm")
    flow.data("grid", dims=["lat", "lon"], concept="raster")
    flow.data("gauges", dims=["gauge", "time"], icon="gauge")
    svg = flow.to_svg(None, "graph", icons="storms")
    assert svg.startswith("<svg")
    model = flow.model()
    resolve = icon_resolver(model, "storms")
    assert resolve(model.node("storms")).ref == "storms:storm"  # type: ignore[union-attr]
    assert resolve(model.node("grid")).ref == "geometric:raster"  # type: ignore[union-attr]
    assert resolve(model.node("gauges")).ref == "storms:gauge"  # type: ignore[union-attr]
    payload = build_view(model, icons="storms")
    node = next(n for n in payload.nodes if n.id == "storms")
    assert node.icon is not None and node.icon.ref == "storms:storm"
    art = {payload.assets[key] for key in node.icon.art.values()}
    assert art == {get_pack("storms").icons["storm"].svg}


def test_a_folder_given_as_icons_is_loaded_and_made_active() -> None:
    flow = dt.Flow("Folder pack (synthetic)", id="folder")
    flow.data("a", dims=["x"], icon="storm")
    flow.to_svg(None, "lanes", icons=str(STORMS))
    assert "storms" in available_packs()
    flow.to_svg(None, "lanes", icons=str(STORMS))  # the same folder loads again


def test_listed_missing_file_error(tmp_path: Path) -> None:
    folder = write_pack(tmp_path / "p", {"box": BOX}, listed={"box": {}, "gone": {}})
    with pytest.raises(IconError, match=re.escape(f"{folder / 'gone.svg'}: missing. Icon 'gone'")):
        load_pack(folder)


def test_unlisted_svg_warns(tmp_path: Path) -> None:
    folder = write_pack(tmp_path / "p", {"box": BOX, "extra": RING}, listed={"box": {}})
    with pytest.warns(IconWarning, match="extra.svg: ignored. It is not listed under icons"):
        pack = load_pack(folder)
    assert list(pack.icons) == ["box"] and len(pack.warnings) == 1


def test_taken_id_needs_replace(tmp_path: Path) -> None:
    folder = write_pack(tmp_path / "geo", id="geometric")
    with pytest.raises(IconError, match=r"icon pack id 'geometric' is taken \(built in\)"):
        load_pack(folder)
    other = write_pack(tmp_path / "a", id="mine")
    load_pack(other)
    with pytest.raises(IconError, match=r"'mine' is taken \(folder\). Pass replace=True"):
        load_pack(write_pack(tmp_path / "b", id="mine"))
    replaced = load_pack(folder, replace=True)
    assert get_pack("geometric") is replaced
    assert list(available_packs())[:3] == ["geometric", "math", "open"]  # keeps its place


def test_format_must_be_1(tmp_path: Path) -> None:
    with pytest.raises(IconError, match="format: icon pack format 2 is not supported"):
        load_pack(write_pack(tmp_path / "p", format=2))
    folder = write_pack(tmp_path / "q")
    text = (folder / "pack.yaml").read_text("utf-8").replace("format: 1\n", "")
    (folder / "pack.yaml").write_text(text, "utf-8")
    with pytest.raises(IconError, match="format: Field required"):
        load_pack(folder)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"id": "Bad_Id"}, "id: pack id 'Bad_Id' is not valid"),
        ({"id": "x" * 33}, "id: String should have at most 32 characters"),
        ({"aliases": {"csv": "nope"}}, "aliases: 'csv' points to 'nope'"),
        ({"aliases": {"box": "ring"}}, "'box' is also an icon id"),
        ({"fallback": "synthetic"}, "cannot fall back to itself"),
        ({"license": ""}, "license: String should have at least 1 character"),
        ({"colour": "red"}, "colour: Extra inputs are not permitted"),
        ({"listed": {"Box": {}}}, "icon id 'Box' is not valid"),
        ({"listed": {"box": {"title": "x", "size": 3}}}, "icons.box.size: Extra inputs"),
    ],
)
def test_pack_yaml_errors(tmp_path: Path, fields: dict[str, object], message: str) -> None:
    folder = write_pack(tmp_path / "p", **fields)  # type: ignore[arg-type]
    with pytest.raises(IconError, match=re.escape(message)):
        load_pack(folder)


def test_folder_and_yaml_errors(tmp_path: Path) -> None:
    with pytest.raises(IconError, match="not a folder"):
        load_pack(tmp_path / "nothing")
    (tmp_path / "empty").mkdir()
    with pytest.raises(IconError, match="no pack.yaml. A pack folder holds pack.yaml"):
        load_pack(tmp_path / "empty")
    folder = write_pack(tmp_path / "p")
    (folder / "pack.yaml").write_text("- a list\n", "utf-8")
    with pytest.raises(IconError, match="must be a mapping"):
        load_pack(folder)
    (folder / "pack.yaml").write_text("format: 1\nid: &x synthetic\nname: *x\n", "utf-8")
    with pytest.raises(IconError, match="YAML anchors and aliases"):
        load_pack(folder)


def test_every_problem_is_listed(tmp_path: Path) -> None:
    bad = {"a": icon_svg("<script/>"), "b": icon_svg('<rect width="1" height="1" fill="#000"/>')}
    folder = write_pack(tmp_path / "p", bad)
    with pytest.raises(IconError) as caught:
        load_pack(folder)
    text = str(caught.value)
    assert "has 2 problems" in text and "a.svg" in text and "b.svg" in text
    result = read_pack(folder)
    assert result.pack is None and len(result.errors) == 2


def test_title_from_the_file_when_pack_yaml_has_none(tmp_path: Path) -> None:
    folder = write_pack(tmp_path / "p", listed={"box": {}, "ring": {"title": "from yaml"}})
    pack = load_pack(folder)
    assert pack.icons["box"].title == "synthetic box"
    assert pack.icons["ring"].title == "from yaml"


def test_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = {f"i{n}": {} for n in range(1001)}
    with pytest.raises(IconError, match="1001 icons. The limit is 1,000"):
        load_pack(write_pack(tmp_path / "many", {}, listed=listed))
    huge = BOX.replace("<title>", "<desc>" + "synthetic " * 4000 + "</desc><title>")
    with pytest.raises(IconError, match=r"huge.svg: the file has 40,\d+ bytes. The limit is 32 KB"):
        load_pack(write_pack(tmp_path / "huge", {"huge": huge}))
    monkeypatch.setitem(reg.PACK_LIMITS, "bytes", len(BOX) + 10)  # the second file goes over
    with pytest.raises(IconError, match="the icon files hold more than 4 MB"):
        load_pack(write_pack(tmp_path / "big"))


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need rights on Windows")
def test_a_file_outside_the_folder_is_refused(tmp_path: Path) -> None:
    (tmp_path / "outside.svg").write_text(BOX, "utf-8")
    folder = write_pack(tmp_path / "p", {"box": BOX}, listed={"box": {}, "link": {}})
    (folder / "link.svg").symlink_to(tmp_path / "outside.svg")
    with pytest.raises(IconError, match="points outside the pack folder"):
        load_pack(folder)


def test_unknown_fallback_warns(tmp_path: Path) -> None:
    with pytest.warns(IconWarning, match="fallback pack 'nowhere' is not available"):
        load_pack(write_pack(tmp_path / "p", fallback="nowhere"))


def test_icon_items_are_new_each_time() -> None:
    icon = get_pack("geometric").icons["raster"]
    first = icon.items()
    first.clear()
    assert len(icon.items()) == 5
