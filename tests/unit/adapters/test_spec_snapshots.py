"""Snapshot of the derived spec YAML for each synthetic config.

The adapters read the configs by their path relative to the repository root, so
the records name ``tests/fixtures/adapters/...``. Regenerate the stored copies only on purpose:

    python -c "from tests.unit.adapters import test_spec_snapshots as t; t.write_snapshots()"
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from okasa.adapters import read
from tests.unit.adapters.helpers import ROOT

STORE = Path(__file__).resolve().parent / "snapshots"
CASES = {
    "cil_regionalization.synthetic": (
        "tests/fixtures/adapters/cil_regionalization/config.synthetic.toml",
        "cil_regionalization",
    ),
    "cil_regionalization.warming_levels.synthetic": (
        "tests/fixtures/adapters/cil_regionalization/config.warming_levels.synthetic.toml",
        "cil_regionalization",
    ),
    "dscim_scc.run.synthetic": ("tests/fixtures/adapters/dscim/run.synthetic.yaml", "dscim"),
}


def derived(name: str) -> str:
    """The derived spec YAML of one case, read from the repository root."""
    path, adapter = CASES[name]
    here = Path.cwd()
    os.chdir(ROOT)
    try:
        return read(path, adapter=adapter).flow.to_yaml()
    finally:
        os.chdir(here)


def write_snapshots() -> None:
    """Write the stored copies. Run this only when a change of the plans is intended."""
    STORE.mkdir(exist_ok=True)
    for name in CASES:
        (STORE / f"{name}.yaml").write_text(derived(name), encoding="utf-8")


@pytest.mark.parametrize("name", list(CASES))
def test_derived_spec_snapshot(name: str) -> None:
    stored = (STORE / f"{name}.yaml").read_text(encoding="utf-8")
    assert derived(name) == stored, f"the plan of {name} changed. See the module docstring"
