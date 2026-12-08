"""Folding function groups into one node each (static --collapse)."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

import okasa as dt
from okasa.semantics.fold import FOLD_META, fold_groups, group_members, parse_collapse
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
CIL = example_spec("aggregation")
DSCIM = example_spec("damages")


@pytest.mark.parametrize(
    ("text", "groups"),
    [("2.0,3.0", ("2.0", "3.0")), ("2, 3.0,2", ("2.0", "3.0")), ("", ()), (["4"], ("4.0",))],
)
def test_parse_collapse(text: str | list[str], groups: tuple[str, ...]) -> None:
    assert parse_collapse(text) == groups


@pytest.mark.parametrize("bad", ["2.1", "x", "0"])
def test_parse_collapse_refuses(bad: str) -> None:
    with pytest.raises(ValueError, match="group number"):
        parse_collapse(bad)


def test_every_operation_of_dscim_has_a_group() -> None:
    spec = dt.load(DSCIM).spec
    covered = {i for ids in group_members(spec).values() for i in ids}
    assert {n.id for n in spec.nodes if n.kind == "op"} <= covered


@pytest.mark.parametrize("path", [CIL, DSCIM])
def test_fold_each_group_with_steps(path: Path) -> None:
    spec = dt.load(path).spec
    for number in group_members(spec):
        try:
            folded = fold_groups(spec, [number])
        except ValueError as error:
            assert "no step to fold" in str(error)
            continue
        node = next(n for n in folded.nodes if n.meta.get(FOLD_META))
        meta = node.meta[FOLD_META]
        assert meta["group"] == number and meta["steps"] >= 1
        assert node.label is not None and node.label.startswith(f"{number} ")
        assert folded.notes[-1].startswith("Folded: ")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert "<svg" in dt.Flow.from_spec(folded).to_svg(layout="lanes")


def test_unknown_group_is_named() -> None:
    with pytest.raises(ValueError, match="no group 9.0 in this flow. Groups: 1.0"):
        fold_groups(dt.load(CIL).spec, ["9.0"])


@pytest.mark.parametrize(
    ("config", "adapter", "groups"),
    [
        (
            "tests/fixtures/adapters/dscim/run.synthetic.yaml",
            "dscim",
            ["2.0", "3.0", "4.0", "5.0", "6.0"],
        ),
        (
            "tests/fixtures/adapters/cil_regionalization/config.synthetic.toml",
            "cil_regionalization",
            ["2.0"],
        ),
    ],
)
def test_adapter_flows_fold_every_group(config: str, adapter: str, groups: list[str]) -> None:
    from okasa.adapters import read
    from okasa.provenance import build_plan

    result = read(ROOT / config, adapter=adapter)
    document = build_plan(result)
    for number in groups:
        folded = fold_groups(result.flow.spec, [number], plan=document)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert "<svg" in dt.Flow.from_spec(folded).to_svg(layout="lanes")
    everything = fold_groups(result.flow.spec, groups, plan=document)
    assert len(everything.nodes) < len(result.flow.spec.nodes)
