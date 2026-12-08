"""The lookup order, entry point packs, the active pack and the node resolver."""

from __future__ import annotations

import shutil
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest

import okasa as dt
from okasa.icons import (
    ENTRY_POINT_GROUP,
    IconError,
    IconWarning,
    activate,
    available_packs,
    get_pack,
    icon_resolver,
    load_pack,
    resolve_icon,
)
from okasa.icons import registry as reg
from okasa.view import build_view

from .conftest import STORMS, write_pack


def test_qualified_hit_and_alias() -> None:
    load_pack(STORMS)
    assert resolve_icon("storms:storm", active="math").ref == "storms:storm"  # type: ignore[union-attr]
    assert resolve_icon("storms:cyclone", active="math").id == "storm"  # type: ignore[union-attr]
    assert resolve_icon("open:parquet", active="math").ref == "open:table"  # type: ignore[union-attr]


def test_qualified_miss_is_an_error() -> None:
    with pytest.raises(IconError, match=r"pack 'open' has no icon 'rastr'. Did you mean 'raster'"):
        resolve_icon("open:rastr", active="geometric")
    with pytest.raises(IconError, match=r"unknown icon pack 'nope'. Packs: geometric, math, open"):
        resolve_icon("nope:raster", active="geometric")


def test_qualified_miss_names_the_node() -> None:
    flow = dt.Flow("Missing icon (synthetic)", id="missing")
    flow.data("a", dims=["x"], icon="open:nope")
    model = flow.model()
    with pytest.raises(IconError, match="node 'a': icon 'open:nope': pack 'open' has no icon"):
        icon_resolver(model, "geometric")(model.node("a"))
    with pytest.raises(ValueError, match="node 'a': icon 'open:nope': pack 'open' has no icon"):
        build_view(model)


def test_unqualified_goes_to_the_active_pack_and_its_aliases() -> None:
    assert resolve_icon("raster", active="math").ref == "math:raster"  # type: ignore[union-attr]
    assert resolve_icon("parquet", active="open").ref == "open:table"  # type: ignore[union-attr]
    assert resolve_icon("discounting", active="geometric").id == "discount"  # type: ignore[union-attr]


def test_fallback_then_none(tmp_path: Path) -> None:
    load_pack(STORMS)
    assert resolve_icon("raster", active="storms").ref == "geometric:raster"  # type: ignore[union-attr]
    assert resolve_icon("nothing-like-it", active="storms") is None
    load_pack(write_pack(tmp_path / "alone", id="alone"))
    assert resolve_icon("raster", active="alone") is None


def test_a_missing_unqualified_icon_warns_on_the_node(tmp_path: Path) -> None:
    load_pack(write_pack(tmp_path / "alone", id="alone"))
    flow = dt.Flow("No icon (synthetic)", id="none")
    flow.data("grid", dims=["lat", "lon"], concept="raster")
    flow.data("box", dims=["x"], icon="box")
    model = flow.model()
    resolve = icon_resolver(model, "alone")
    with pytest.warns(IconWarning, match="node 'grid': icon 'raster' is not in pack 'alone'"):
        assert resolve(model.node("grid")) is None
    assert resolve(model.node("box")).ref == "alone:box"  # type: ignore[union-attr]


def test_bad_references_and_packs() -> None:
    with pytest.raises(IconError, match="'Raster' is not an icon reference"):
        resolve_icon("Raster", active="geometric")
    with pytest.raises(IconError, match="unknown icon pack 'nope'. Packs: geometric, math, open"):
        resolve_icon("raster", active="nope")
    with pytest.raises(IconError, match="unknown icon pack 'nope'"):
        icon_resolver(dt.Flow("Empty (synthetic)", id="e").model(), "nope")


def test_fallback_that_is_not_available(tmp_path: Path) -> None:
    with pytest.warns(IconWarning):
        load_pack(write_pack(tmp_path / "p", id="lost", fallback="nowhere"))
    with pytest.raises(
        IconError, match="pack 'lost' falls back to 'nowhere', which is not available"
    ):
        resolve_icon("raster", active="lost")


def test_activate() -> None:
    assert activate("math") == "math"
    assert activate("my-pack") == "my-pack"  # unknown ids are left to the lookup
    assert activate(STORMS) == "storms"
    assert get_pack("storms").path == STORMS


def _fake_distribution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *entries: EntryPoint
) -> None:
    package = tmp_path / "site" / "synthetic_storm_icons"
    shutil.copytree(STORMS, package)
    (package / "__init__.py").write_text('"""Synthetic icon pack package."""\n', "utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "site"))
    monkeypatch.setattr(
        reg, "entry_points", lambda group: list(entries) if group == ENTRY_POINT_GROUP else []
    )
    monkeypatch.setattr(reg, "_entries", None)


def test_entry_point_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = EntryPoint("storms", "synthetic_storm_icons", ENTRY_POINT_GROUP)
    _fake_distribution(tmp_path, monkeypatch, entry)
    packs = available_packs()
    assert list(packs) == ["geometric", "math", "open", "storms"]
    assert packs["storms"].source == "entry point storms (synthetic_storm_icons)"
    assert resolve_icon("storms:gauge", active="geometric").title == "Tide gauge"  # type: ignore[union-attr]


def test_broken_or_misnamed_entry_points_are_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    misnamed = EntryPoint("hurricanes", "synthetic_storm_icons", ENTRY_POINT_GROUP)
    broken = EntryPoint("broken", "synthetic_missing_module", ENTRY_POINT_GROUP)
    _fake_distribution(tmp_path, monkeypatch, misnamed, broken)
    with pytest.warns(RuntimeWarning) as caught:
        packs = available_packs()
    assert list(packs) == ["geometric", "math", "open"]
    text = " ".join(str(w.message) for w in caught)
    assert "'broken' could not be loaded" in text and "differs from 'storms'" in text
