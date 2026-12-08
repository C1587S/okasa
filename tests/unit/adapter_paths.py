"""Paths of the synthetic adapter fixtures and the flows their adapters read.

Every file is synthetic and small. The folders are ``tests/fixtures/adapters``.
"""

from __future__ import annotations

from pathlib import Path

import okasa as dt

ROOT = Path(__file__).resolve().parents[2]
ADAPTERS = ROOT / "tests" / "fixtures" / "adapters"
CIL_DIR = ADAPTERS / "cil_regionalization"
DSCIM_DIR = ADAPTERS / "dscim"
CIL = CIL_DIR / "config.synthetic.toml"
DSCIM = DSCIM_DIR / "run.synthetic.yaml"
RUN_TIME = "2026-11-29T06:00:00Z"

#: Adapter fixtures by short name: the config file and the adapter that reads it.
CONFIGS = {"cil": (CIL, "cil_regionalization"), "dscim": (DSCIM, "dscim")}
INSPECT = {
    "cil": CIL_DIR / "plan.inspect.synthetic.json",
    "dscim": DSCIM_DIR / "plan.inspect.synthetic.json",
}
RUN_PLANS = {
    "cil": CIL_DIR / "plan.run.synthetic.json",
    "dscim": DSCIM_DIR / "plan.run.synthetic.json",
}


def adapter_flow(name: str) -> dt.Flow:
    """Return the flow that the adapter reads from the config of ``cil`` or ``dscim``."""
    from okasa.adapters import read

    config, adapter = CONFIGS[name]
    return dt.Flow.from_spec(read(config, adapter=adapter).flow.spec)
