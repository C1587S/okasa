"""The page docs/reference/spec.md must name every field of the spec models.

Each model has a section (a ``##`` heading). Every field name must appear in
backticks in that section. Node models also share the section "Every node".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

import okasa as dt
from okasa.spec import (
    ArraySpec,
    CodeRef,
    ContainerSpec,
    DataNode,
    DimensionSpec,
    Edge,
    ExecSpec,
    ExternalNode,
    FlowSpec,
    Group,
    InspectorSection,
    NodeTypeSpec,
    OpNode,
    Provenance,
    Resources,
    RunRecord,
    RunSet,
    StorageSpec,
    Transform,
    ViewHints,
)
from okasa.spec.models import (
    ConfigRef,
    ForceHints,
    FormulaCase,
    FormulaCases,
    LayoutHints,
    SymbolSpec,
    VariableSpec,
)

PAGE = Path(__file__).resolve().parents[2] / "docs" / "reference" / "spec.md"
NODE_FIELDS = "Every node"

#: Model and the sections of the page that may name its fields.
SECTIONS: list[tuple[type[BaseModel], tuple[str, ...]]] = [
    (DataNode, ("Data node", NODE_FIELDS)),
    (OpNode, ("Operation", NODE_FIELDS)),
    (ExternalNode, ("External node", NODE_FIELDS)),
    (Transform, ("Transform",)),
    (CodeRef, ("Code reference",)),
    (Edge, ("Edge",)),
    (Group, ("Group",)),
    (ViewHints, ("View hints",)),
    (NodeTypeSpec, ("Node type",)),
    (InspectorSection, ("Node type",)),
    (ExecSpec, ("exec",)),
    (ArraySpec, ("array",)),
    (Resources, ("resources",)),
    (ContainerSpec, ("container",)),
    (StorageSpec, ("storage",)),
    (DimensionSpec, ("Dimension",)),
    (Provenance, ("Provenance",)),
    (FlowSpec, ("Document",)),
    (VariableSpec, ("Variable",)),
    (ConfigRef, ("Config record",)),
    (FormulaCases, ("Formula cases",)),
    (FormulaCase, ("Formula cases",)),
    (SymbolSpec, ("Symbol",)),
    (LayoutHints, ("Layout hints",)),
    (ForceHints, ("force",)),
    (RunRecord, ("Run record",)),
    (RunSet, ("Run set",)),
]


def sections() -> dict[str, str]:
    """Split the page at its ``##`` headings."""
    text = PAGE.read_text(encoding="utf-8")
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


@pytest.mark.parametrize("model,names", SECTIONS, ids=lambda x: getattr(x, "__name__", ""))
def test_every_field_is_documented(model: type[BaseModel], names: tuple[str, ...]) -> None:
    found = sections()
    for name in names:
        assert name in found, f"docs/reference/spec.md has no section '{name}'"
    text = "\n".join(found[name] for name in names)
    missing = [f for f in model.model_fields if f"`{f}`" not in text]
    assert not missing, (
        f"docs/reference/spec.md: section {names[0]!r} lacks {missing} of {model.__name__}"
    )


def test_the_example_node_file_is_valid(tmp_path: Path) -> None:
    text = PAGE.read_text(encoding="utf-8")
    match = re.search(r"<!-- example: nodes-yaml -->\s*\n```yaml\n(.*?)```", text, flags=re.DOTALL)
    assert match, "docs/reference/spec.md needs the marked YAML example"
    yaml.safe_load(match.group(1))
    path = tmp_path / "demo.yaml"
    path.write_text(match.group(1), encoding="utf-8")
    flow = dt.load(path)
    assert isinstance(flow, dt.Flow)
    assert "hpc-plan" in flow.layouts()


def test_meta_plan_is_documented() -> None:
    """The section meta.plan names the fields of the plan a spec states by hand."""
    text = sections()["meta.plan"]
    for name in (
        "complete",
        "gaps",
        "coverage",
        "kind",
        "text",
        "step",
        "dim",
        "noun",
        "total",
        "left_out",
    ):
        assert f"`{name}`" in text, f"the section meta.plan lacks {name}"
