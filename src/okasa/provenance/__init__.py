"""Provenance: the plan of a run as data, a text view, stamps on outputs and W3C PROV.
Submodules are internal. Import from this package.

>>> from okasa.provenance import plan
>>> p = plan("tests/fixtures/adapters/cil_regionalization/config.synthetic.toml",
...          adapter="cil_regionalization")  # doctest: +SKIP
>>> print(p.text())  # doctest: +SKIP
>>> p.stamp("statistics.parquet")  # doctest: +SKIP

See ``docs/text-view-and-stamps.md`` and the schema in ``docs/reference/plan-format.md``.
"""

from __future__ import annotations

from okasa.provenance.build import build_plan, concept_plan, plan, plan_for, spec_plan
from okasa.provenance.methods import methods_paragraph
from okasa.provenance.model import (
    PLAN_FORMAT,
    PLAN_FORMAT_VERSION,
    Annotations,
    Output,
    PlanArray,
    PlanDim,
    PlanDocument,
    PlanGroup,
    Step,
    Transform,
    plan_schema,
)
from okasa.provenance.rocrate import rocrate_metadata, write_rocrate
from okasa.provenance.slurm import (
    capture_env,
    parse_sacct,
    record_from_rows,
    run_sacct,
    runs_from_plan,
)
from okasa.provenance.stamp import find_plan, load_plan, private_plan, stamp

__all__ = [
    "PLAN_FORMAT",
    "PLAN_FORMAT_VERSION",
    "Annotations",
    "Output",
    "PlanArray",
    "PlanDim",
    "PlanDocument",
    "PlanGroup",
    "Step",
    "Transform",
    "build_plan",
    "capture_env",
    "concept_plan",
    "find_plan",
    "load_plan",
    "methods_paragraph",
    "parse_sacct",
    "plan",
    "plan_for",
    "plan_schema",
    "private_plan",
    "record_from_rows",
    "rocrate_metadata",
    "run_sacct",
    "runs_from_plan",
    "spec_plan",
    "stamp",
    "write_rocrate",
]
