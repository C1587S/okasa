"""Shared helpers of the adapter tests. Every config here is synthetic."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import yaml

from okasa.adapters import AdapterResult, read
from okasa.semantics.model import Check

ROOT = Path(__file__).resolve().parents[3]
ADAPTERS = ROOT / "tests" / "fixtures" / "adapters"
CIL = ADAPTERS / "cil_regionalization" / "config.synthetic.toml"
CIL_WL = ADAPTERS / "cil_regionalization" / "config.warming_levels.synthetic.toml"
DSCIM = ADAPTERS / "dscim" / "run.synthetic.yaml"
DSCIM_CALL = ADAPTERS / "dscim" / "run.synthetic.call.yaml"

#: A valid synthetic pipeline config: extensive, windows, SMME weights, subtraction.
CIL_BASE: dict[str, Any] = {
    "weights": {"dir": "/synthetic/weights", "stem": "weights", "weight": "pop"},
    "tree": {
        "root": "/synthetic/tree",
        "levels": ["batch", "rcp", "gcm"],
        "filename": "v.nc4",
        "subtract_filename": "hist.nc4",
        "exclude": [["batch1", "rcp85", "gcm-b"]],
        "expect": {"batch": ["batch0", "batch1"], "rcp": ["rcp85"], "gcm": ["gcm-a", "gcm-b"]},
    },
    "data": {
        "format": "netcdf",
        "region_dim": "region",
        "value_col": "rebased",
        "kind": "extensive",
        "version": "geo-1",
    },
    "stats": {
        "sample_dims": ["batch", "gcm"],
        "time_col": "year",
        "quantile_method": "inverted_cdf",
        "summation": "exact",
        "time_reduction": "window_mean",
        "windows": [[2020, 2039], [2080, 2099]],
        "quantiles": [0.05, 0.5, 0.95],
        "model_weights": "/synthetic/smme.tsv",
        "model_weight_level": "gcm",
    },
    "output": {"dir": "/synthetic/out", "stem": "synthetic_run"},
}

#: The warming-levels form of the base config (note 1.11): no windows, no model weights.
WARMING: dict[str, Any] = {
    "gmst": "/synthetic/gmst.csv",
    "member": ["gcm", "rcp"],
    "reference_period": [1986, 2005],
    "offset": 0.61,
    "levels": [1.5, 2.0],
    "half_width": 0.25,
    "smoothing": "unknown",
    "join": "declared",
    "periods": [{"gmst_span": [2040, 2059], "impact_span": [2040, 2059]}],
}


def cil_base() -> dict[str, Any]:
    """A deep copy of the base pipeline config."""
    return copy.deepcopy(CIL_BASE)


def warming_base() -> dict[str, Any]:
    """The base config turned into a warming-levels run that passes every config check."""
    data = cil_base()
    stats = data["stats"]
    for key in ("windows", "model_weights", "model_weight_level"):
        stats.pop(key)
    stats["sample_dims"] = ["batch", "gcm", "rcp"]
    stats["model_dims"] = ["gcm"]
    stats["warming_levels"] = copy.deepcopy(WARMING)
    data["output"]["write_leaves"] = True
    data["reduce"] = {"pandas": {"memory_gb": 4}}
    data["data"]["kind"] = "intensive"
    return data


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return (
            "{ " + ", ".join(f"{json.dumps(k)} = {_toml_value(v)}" for k, v in value.items()) + " }"
        )
    raise TypeError(f"no TOML form for {value!r}")


def _tables(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def toml(data: dict[str, Any]) -> str:
    """Write a small TOML text: tables, arrays of tables, strings, numbers, lists."""
    lines = ["# synthetic test config"]

    def table(prefix: str, body: dict[str, Any]) -> None:
        if prefix:
            lines.append(f"[{prefix}]")
        for key, value in body.items():
            if not isinstance(value, dict) and not _tables(value):
                lines.append(f"{key} = {_toml_value(value)}")
        for key, value in body.items():
            name = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                table(name, value)
            elif _tables(value):
                for item in value:
                    lines.append(f"[[{name}]]")
                    lines.extend(f"{k} = {_toml_value(v)}" for k, v in item.items())

    table("", data)
    return "\n".join(lines) + "\n"


def declare_synthetic_root(tmp: Path) -> None:
    """Write a site file that shows the placeholder root ``/synthetic`` as written."""
    (tmp / "okasa.sites.toml").write_text(
        '[roots]\n"/synthetic" = "/synthetic"\n', encoding="utf-8"
    )


def write_cil(tmp: Path, data: dict[str, Any], name: str = "run.toml") -> Path:
    """Write a pipeline config and return its path."""
    declare_synthetic_root(tmp)
    path = tmp / name
    path.write_text(toml(data), encoding="utf-8")
    return path


def read_cil(tmp: Path, data: dict[str, Any], *, inspect: bool = False) -> AdapterResult:
    """Write a pipeline config and read it with the adapter."""
    return read(write_cil(tmp, data), adapter="cil_regionalization", inspect=inspect)


def dscim_base() -> tuple[dict[str, Any], dict[str, Any]]:
    """Copies of the synthetic run YAML and its call arguments."""
    run = yaml.safe_load(DSCIM.read_text(encoding="utf-8"))
    call = yaml.safe_load(DSCIM_CALL.read_text(encoding="utf-8"))
    return run, call


def read_dscim(
    tmp: Path,
    run: dict[str, Any],
    call: dict[str, Any] | None,
    *,
    inspect: bool = False,
) -> AdapterResult:
    """Write a run YAML, and its call file beside it when given, and read them."""
    declare_synthetic_root(tmp)
    path = tmp / "run.yaml"
    path.write_text("# synthetic\n" + yaml.safe_dump(run, sort_keys=False), encoding="utf-8")
    if call is not None:
        (tmp / "run.call.yaml").write_text(yaml.safe_dump(call, sort_keys=False), encoding="utf-8")
    return read(path, adapter="dscim", inspect=inspect)


def find(result: AdapterResult, start: str) -> Check:
    """The one check whose label starts with ``start``."""
    found = [c for c in result.checks if c.label.startswith(start)]
    assert len(found) == 1, (start, [c.label for c in result.checks])
    return found[0]
