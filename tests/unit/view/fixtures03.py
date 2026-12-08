"""Write the view payload 0.3 fixtures that the viewer builds against. All content is synthetic.

The frontend reads them in its tests. ``test_payload_v03.py`` checks that the
committed files are current. Run this file after a change of the payload
builder, from the repository root::

    uv run python tests/unit/view/fixtures03.py

The v0.2 fixtures in ``tests/fixtures/view/`` stay as they are. They hold
what a v0.2 build gave, for the migration tests and the 0.2 viewer.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import yaml

import okasa as dt
from okasa.spec.models import FlowSpec
from okasa.view import build_view

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "tests" / "fixtures" / "view-0.3"
KIND = ROOT / "tests" / "fixtures" / "specs" / "kind_normalization.synthetic.yaml"

#: The themes of one fixture each, for the two flows of the round.
#: Toy inputs. Name to the folder of the spec and the spec file.
SPECS = {
    "quickstart": ("examples/quickstart", "spec.yaml"),
    "slurm_followup": ("examples/slurm_followup", "spec.yaml"),
    "slurm_stages": ("tests/fixtures/view", "slurm_stages.synthetic.yaml"),
    "towns": ("docs/tutorial", "towns.yaml"),
    "schema_style": ("tests/fixtures/specs", "schema_style.synthetic.yaml"),
    "stations": ("docs/tutorial", "stations.yaml"),
    "ensemble": ("docs/tutorial", "ensemble.yaml"),
    "orders.variants": ("docs/tutorial", "orders.variants.yaml"),
}


def load_example(name: str) -> dt.Flow | dt.VariantSet:
    """Load a toy input with its run records, if the folder has ``runs.json``."""
    folder, file = SPECS[name]
    doc = dt.load(ROOT / folder / file)
    runs = ROOT / folder / "runs.json"
    if isinstance(doc, dt.Flow) and runs.exists():
        doc.bind_runs(runs)
    return doc


#: The ``meta.plan`` an adapter writes. Synthetic names: no adapter made this plan.
SYNTHETIC_PLAN: dict[str, Any] = {
    "adapter": "synthetic",
    "follows": "synthetic-tool@0000000",
    "entry": "synthetic_tool.run",
}


def synthetic_plan() -> dt.Flow:
    """A small plan with every 0.3 part: config records, needs, caveats, variables, symbols.

    Made in Python, not by an adapter. Its spec carries ``meta.plan`` as an
    adapter writes it, with the synthetic names of :data:`SYNTHETIC_PLAN`.
    """
    flow = dt.Flow(
        "Synthetic plan · weighted aggregation",
        id="synthetic_plan",
        subtitle="Synthetic. Made in Python to show the parts of payload 0.3.",
        dimensions={
            "region": {"size": 120, "label": "source region", "symbol": "r"},
            "district": {"size": 12, "role": "target", "label": "district", "symbol": "a"},
            "year": {"size": 30, "symbol": "t", "dtype": "int64"},
            "draw": {"size": 50, "symbol": "b"},
            "quantile": {"role": "statistic", "symbol": "q"},
        },
    )
    toml = "config.synthetic.toml"
    flow.data(
        "x",
        dims=["region", "year", "draw"],
        id="x",
        label="Synthetic projections",
        symbol="x",
        concept="table",
        variables={"value": {"dtype": "float64", "units": "deaths per 100k", "symbol": "v"}},
        config=[{"file": toml, "key": "data.path", "line": 3, "value": "leaves.parquet"}],
        format="parquet",
    )
    flow.data(
        "w",
        dims=["region", "district"],
        id="w",
        label="Synthetic weights",
        symbol="W",
        concept="sparse-matrix",
        normalization="per_destination",
        glyph="matrix",
        config=[{"file": toml, "key": "weights.dir", "line": 7, "value": "weights/v3"}],
    )
    flow.op(
        "aggregate",
        {"values": "x", "weights": "w"},
        id="agg",
        symbol=r"\sum_r",
        contract={"region": "district"},
        op="weighted contraction",
        formula=r"y_{a,t,b} = \sum_r W_{r,a} x_{r,t,b}",
        needs=[r"t \ge 2015", "weights of the same version"],
        needs_normalization="per_source",
        caveats=["extensive values only"],
        config=[
            {"file": toml, "key": "data.kind", "line": 4, "value": "extensive"},
            {"file": "run.synthetic.call.yaml", "key": "menu", "value": "plain", "argument": True},
        ],
    )
    flow.data("y", id="y", label="Aggregated", symbol="y", inputs=["agg"])
    flow.op(
        "quantiles",
        ["y"],
        id="stats",
        symbol="Q_q",
        reduce="draw",
        quantiles=[0.05, 0.5, 0.95],
        caveats=["pointwise, not additive"],
        config=[
            {
                "file": toml,
                "key": "stats.quantiles",
                "line": 12,
                "value": "[0.05, 0.5, 0.95]",
                "dim": "quantile",
            }
        ],
    )
    flow.data("z", id="z", label="Statistics", symbol="z", inputs=["stats"])
    plan = dt.Flow.from_spec(flow.spec.model_copy(update={"meta": {"plan": dict(SYNTHETIC_PLAN)}}))
    plan.check(
        "data.kind is extensive and the weights are per_destination",
        "warn",
        node="agg",
        key="data.kind",
        detail="Synthetic check. weights.normalization is per_destination",
    )
    plan.check("stats.quantiles are sorted", "ok", key="stats.quantiles")
    return plan


def synthetic_concept() -> dt.Flow:
    """A concept with one ``ok`` and one ``warn`` check of kind against normalization.

    Built from the synthetic spec ``kind_normalization.synthetic.yaml``. The
    cil_regionalization concept states no normalization, so it has no check.
    A synthetic note on the document and on the extensive member, and a
    synthetic code path, give the inspector every section it orders.
    """
    data = yaml.safe_load(KIND.read_text(encoding="utf-8"))
    data["notes"] = ["Synthetic note. Nothing was read from a tool."]
    for node in data["nodes"]:
        if node["id"] == "total":
            node["notes"] = ["Synthetic note on the extensive member."]
            node["code"] = {"path": "synthetic_tool/aggregate.py", "language": "Python"}
    return dt.Flow.from_spec(FlowSpec.model_validate(data))


def render(doc: dt.Flow | dt.VariantSet, mode: str | None = "concept", **options: Any) -> str:
    """The payload of a document as indented JSON text. ``mode=None`` keeps the document's mode."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # a theme's preferred layout may be missing on a branch
        payload = build_view(doc.model(mode), **options)  # type: ignore[arg-type]
    return json.dumps(payload.model_dump(mode="json"), indent=1, ensure_ascii=False) + "\n"


def fixtures() -> dict[str, str]:
    """Return every fixture as file name and text."""
    out: dict[str, str] = {}
    # The synthetic schema-style flow carries one theme. The viewer tests mount it
    # with the theme and the state they need (tracks, marks, notes).
    out["schema_style.payload.json"] = render(
        load_example("schema_style"), theme="schema", themes=["schema"]
    )
    out["orders.variants.schema.payload.json"] = render(
        load_example("orders.variants"), theme="schema", themes=["schema"]
    )
    out["synthetic_plan.payload.json"] = render(
        synthetic_plan(), mode=None, theme="schema", themes=["schema", "math"]
    )
    out["kind_normalization.synthetic.payload.json"] = render(
        synthetic_concept(), theme="schema", themes=["schema"]
    )
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in fixtures().items():
        (OUT / name).write_text(text, encoding="utf-8")
        print(f"wrote {name} ({len(text.encode('utf-8')):,} bytes)")


if __name__ == "__main__":
    main()
