"""The adapter protocol and registry."""

from __future__ import annotations

from pathlib import Path

import pytest

import okasa.adapters as adapters
from okasa.adapters import (
    Adapter,
    AdapterError,
    AdapterResult,
    ConfigFile,
    available_adapters,
    get_adapter,
    read,
    register_adapter,
)
from okasa.flow import Flow
from tests.unit.adapters.helpers import CIL


@register_adapter("test-ini")
class IniAdapter(Adapter):
    """Synthetic INI files of a test tool."""

    suffixes = (".ini",)
    follows = "test-tool@0000000"

    def read(self, path: Path, *, inspect: bool = False, call: Path | None = None) -> AdapterResult:
        flow = Flow("Plan of a synthetic INI file")
        flow.data("cfg", dims=["key"])
        flow.check("one check", "ok", node="cfg", key="section.key")
        return AdapterResult(
            flow=flow,
            checks=(),
            config=ConfigFile(str(path), "0" * 64, "ini"),
            adapter=self.name,
            follows=self.follows,
        )


def test_builtins_are_listed_with_what_they_follow() -> None:
    found = available_adapters()
    assert list(found)[:2] == ["cil_regionalization", "dscim"]
    assert found["cil_regionalization"].follows == "cil_regionalization@70c4ab5"
    assert found["dscim"].follows == "dscim@e900e00"
    assert found["dscim"].calls and found["cil_regionalization"].calls
    assert found["cil_regionalization"].describe().startswith("Monte Carlo pipeline TOML")


def test_register_and_read(tmp_path: Path) -> None:
    assert get_adapter("test-ini") is IniAdapter and IniAdapter.name == "test-ini"
    target = tmp_path / "x.ini"
    target.write_text("[section]\nkey = 1\n")
    result = read(target, adapter="test-ini")
    assert result.adapter == "test-ini" and result.config.format == "ini"
    assert "test-ini" in available_adapters()


def test_registering_the_same_class_again_is_allowed() -> None:
    assert register_adapter("test-ini")(IniAdapter) is IniAdapter


def test_name_clash_is_an_error() -> None:
    with pytest.raises(ValueError, match="already registered by IniAdapter"):

        @register_adapter("test-ini")
        class Other(Adapter):
            """Another adapter."""

            suffixes = (".ini",)
            follows = "x@1"

            def read(self, path, *, inspect=False, call=None):  # type: ignore[no-untyped-def]
                raise NotImplementedError


def test_docstring_is_required() -> None:
    with pytest.raises(ValueError, match="needs a docstring"):

        @register_adapter("test-nodoc")
        class NoDoc(Adapter):
            suffixes = (".x",)
            follows = "x@1"

            def read(self, path, *, inspect=False, call=None):  # type: ignore[no-untyped-def]
                raise NotImplementedError


@pytest.mark.parametrize(
    ("follows", "suffixes", "message"),
    [("no-sha", (".x",), "repo@sha"), ("x@1", ("x",), "suffixes"), ("x@1", (), "suffixes")],
)
def test_follows_and_suffixes_are_checked(
    follows: str, suffixes: tuple[str, ...], message: str
) -> None:
    cls = type("Bad", (Adapter,), {"__doc__": "Bad.", "follows": follows, "suffixes": suffixes})
    with pytest.raises(ValueError, match=message):
        register_adapter("test-bad")(cls)


def test_only_adapter_subclasses_register() -> None:
    with pytest.raises(TypeError, match="subclass of okasa.adapters.Adapter"):
        register_adapter("test-plain")(object)  # type: ignore[type-var]


def test_unknown_name_lists_the_known_ones() -> None:
    with pytest.raises(
        AdapterError, match="unknown adapter 'nope'. Adapters: cil_regionalization, dscim"
    ):
        get_adapter("nope")


def test_call_file_only_for_adapters_that_take_one() -> None:
    with pytest.raises(
        AdapterError,
        match="takes no call file. Adapters with call arguments: cil_regionalization, dscim",
    ):
        read(CIL, adapter="test-ini", call="x.call.yaml")


def test_missing_config_names_the_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="does not exist"):
        read(tmp_path / "none.toml", adapter="cil_regionalization")


def test_entry_points_are_loaded_and_broken_ones_warn(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded: list[str] = []

    class Good:
        name = "test-entry"

        def load(self) -> None:
            @register_adapter("test-entry")
            class EntryAdapter(Adapter):
                """Adapter of an entry point."""

                suffixes = (".e",)
                follows = "entry@1"

                def read(self, path, *, inspect=False, call=None):  # type: ignore[no-untyped-def]
                    raise NotImplementedError

            loaded.append("test-entry")

    class Broken:
        name = "a-broken"

        def load(self) -> None:
            raise RuntimeError("boom")

    monkeypatch.setattr(adapters, "_entry_points_loaded", False)
    monkeypatch.setattr(
        adapters,
        "entry_points",
        lambda group: [Good(), Broken()] if group == "okasa.adapters" else [],
    )
    with pytest.warns(RuntimeWarning, match="adapter plugin 'a-broken' could not be loaded: boom"):
        cls = get_adapter("test-entry")
    assert loaded == ["test-entry"] and cls.follows == "entry@1"
    adapters._REGISTRY.pop("test-entry")
