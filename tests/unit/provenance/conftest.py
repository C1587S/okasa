"""Synthetic demo folders for the provenance tests. Small sizes keep them quick."""

from __future__ import annotations

from pathlib import Path

import pytest

from okasa.provenance.demo import write_cil, write_dscim

ROOT = Path(__file__).resolve().parents[3]
CIL = ROOT / "tests" / "fixtures" / "adapters" / "cil_regionalization" / "config.synthetic.toml"
DSCIM = ROOT / "tests" / "fixtures" / "adapters" / "dscim" / "run.synthetic.yaml"
RUN_TIME = "2026-11-29T06:00:00Z"


@pytest.fixture(scope="session")
def cil_demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with the cil config and synthetic files: 60 regions, 7 targets, 10 years."""
    return write_cil(tmp_path_factory.mktemp("cil"), regions=60, targets=7, years=10).parent


@pytest.fixture(scope="session")
def dscim_demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with the DSCIM run YAML, its call file and synthetic inputs."""
    return write_dscim(tmp_path_factory.mktemp("dscim"), regions=40, simulations=5).parent
