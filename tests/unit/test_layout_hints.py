"""``Flow.layout_hints``: stored in the spec, read by the viewer only."""

from __future__ import annotations

import json
import re
from dataclasses import fields
from pathlib import Path

import pytest
import yaml

import okasa as dt
from okasa.semantics.model import SemanticModel
from okasa.spec import LayoutHints, SpecError
from okasa.view.html import page_payload
from tests.unit.v02_copies import example_spec

ROOT = Path(__file__).resolve().parents[2]
HINTS = {
    "arrange": "force",
    "direction": "TB",
    "force": {"seed": 7, "charge": -300, "link": 120, "collide": 1.0},
    "positions": {"wts": [420, 80], "apply": [700, 300]},
}


def cil() -> dt.Flow:
    flow = dt.load(example_spec("aggregation"))
    assert isinstance(flow, dt.Flow)
    return flow


def test_unknown_node_is_error() -> None:
    flow = cil()
    with pytest.raises(SpecError, match=r"positions names unknown node 'ghost'\. Nodes: geoms, "):
        flow.layout_hints({"positions": {"ghost": [1, 2], "wts": [0, 0]}})
    assert flow.spec.layout_hints is None, "a refused block is not stored"
    with pytest.raises(SpecError, match=r"layout_hints: arrange: .*'layered', 'force', 'radial'"):
        flow.layout_hints({"arrange": "grid"})
    with pytest.raises(SpecError, match="layout_hints: positions.wts"):
        flow.layout_hints({"positions": {"wts": [1, "x"]}})


def test_unknown_node_in_a_file_is_error(tmp_path: Path) -> None:
    raw = cil().layout_hints(HINTS).to_dict()
    raw["layout_hints"]["positions"]["ghost"] = [1, 2]
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    with pytest.raises(SpecError, match="unknown node 'ghost'"):
        dt.load(path)


def test_stored_saved_and_loaded(tmp_path: Path) -> None:
    flow = cil().layout_hints(HINTS)
    hints = flow.spec.layout_hints
    assert isinstance(hints, LayoutHints)
    assert (hints.arrange, hints.direction) == ("force", "TB")
    assert hints.positions == {"wts": (420.0, 80.0), "apply": (700.0, 300.0)}
    assert flow.spec.schema_version == "0.3"
    path = flow.save(tmp_path / "cil.yaml")
    text = path.read_text(encoding="utf-8")
    assert text.count("layout_hints:") == 1
    again = dt.load(path)
    assert isinstance(again, dt.Flow) and again.spec.layout_hints == hints
    assert again.layout_hints(None).spec.layout_hints is None
    assert flow.layout_hints(hints).spec.layout_hints == hints  # a record is taken as it is


def model_without_spec(model: SemanticModel) -> dict[str, object]:
    return {f.name: getattr(model, f.name) for f in fields(model) if f.compare and f.name != "spec"}


def hash_of(flow: dt.Flow) -> str:
    """The short hash the prov layout prints for the config of a concept plan."""
    from okasa.provenance import plan_for

    return plan_for(flow.model()).config.sha256[:7]


@pytest.mark.parametrize("example", ["aggregation", "quickstart", "damages"])
def test_hints_change_nothing_static(example: str) -> None:
    plain = dt.load(example_spec(example))
    hinted = dt.load(example_spec(example))
    assert isinstance(plain, dt.Flow) and isinstance(hinted, dt.Flow)
    ids = [n.id for n in plain.spec.nodes]
    hinted.layout_hints(
        {"arrange": "manual", "direction": "TB", "positions": {ids[0]: [1, 2], ids[-1]: [3, 4]}}
    )
    assert hinted.spec.layout_hints is not None
    assert model_without_spec(plain.model()) == model_without_spec(hinted.model())
    for layout in plain.layouts():
        for detail in ("full", "minimal"):
            a = plain.to_svg(layout=layout, detail=detail)
            b = hinted.to_svg(layout=layout, detail=detail)
            # Hints raise a 0.2 file to 0.3. A title block that prints the version may differ.
            stated = f">{plain.spec.id} {plain.spec.schema_version}<"
            b = b.replace(f">{plain.spec.id} {hinted.spec.schema_version}<", stated)
            # The prov agent of a concept plan names the spec version, as id@spec X and spec X.
            # The datasheet header names it as SPEC X.
            for form in ("@spec {}", ">spec {}<", "SPEC {} ·"):
                b = b.replace(
                    form.format(hinted.spec.schema_version), form.format(plain.spec.schema_version)
                )
            # Its config entity is the spec text, whose version the hints raise: so is its hash.
            if plain.spec.schema_version != hinted.spec.schema_version:
                b = b.replace(hash_of(hinted), hash_of(plain))
            a, b = (re.sub(r"dn[0-9a-f]{8}", "dn", s) for s in (a, b))
            assert a == b, f"layout {layout!r} ({detail}) reads the layout hints"


def test_hints_open_state() -> None:
    flow = cil().layout_hints(HINTS)
    state = flow.view_payload()["state"]
    assert (state["arrange"], state["direction"]) == ("force", "TB")
    assert state["force"]["seed"] == 7 and state["force"]["charge"] == -300
    assert state["positions"] == {"wts": [420.0, 80.0], "apply": [700.0, 300.0]}
    page = flow.to_html(themes=["paper"])
    block = re.search(r"data-okasa-payload>(.*?)</script>", page, re.S)
    assert block and json.loads(block.group(1))["state"]["positions"] == state["positions"]
    assert page_payload(flow.view_payload())["state"] == state
