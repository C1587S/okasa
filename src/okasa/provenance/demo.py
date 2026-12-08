"""Write synthetic files that the synthetic adapter configs can read.

Inspect mode reads sizes from files. The fixture configs name files under
``/synthetic``, which do not exist. :func:`write_demo` writes a folder with a copy
of a config whose paths are relative, and small synthetic files at those paths.
Every array is zeros: only the shapes and the element types are real. Needs the
``data`` and ``parquet`` extras.

    python -m okasa.provenance.demo cil_regionalization DIR
    okasa show DIR/config.synthetic.toml --adapter cil_regionalization --inspect
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["write_demo"]

_FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "adapters"


def _zeros(shape: tuple[int, ...], dtype: str) -> Any:
    import numpy as np

    return np.zeros(shape, dtype=dtype)


def _netcdf(
    path: Path, data: dict[str, tuple[tuple[str, ...], str]], coords: dict[str, Any]
) -> None:
    import xarray as xr

    sizes = {k: len(v) for k, v in coords.items()}
    ds = xr.Dataset(
        {
            name: (dims, _zeros(tuple(sizes[d] for d in dims), dtype))
            for name, (dims, dtype) in data.items()
        },
        coords=coords,
    )
    ds.attrs["synthetic"] = "true"
    ds.attrs["file"] = path.name  # a tree and its sibling are not the same bytes
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = {name: {"zlib": True} for name in data}
    ds.to_netcdf(path, engine="h5netcdf", encoding=encoding)


def _zarr(path: Path, data: dict[str, tuple[tuple[str, ...], str]], coords: dict[str, Any]) -> None:
    import xarray as xr

    sizes = {k: len(v) for k, v in coords.items()}
    ds = xr.Dataset(
        {
            name: (dims, _zeros(tuple(sizes[d] for d in dims), dtype))
            for name, (dims, dtype) in data.items()
        },
        coords=coords,
    )
    ds.attrs["synthetic"] = "true"
    import warnings

    with warnings.catch_warnings():  # zarr 3 warns that consolidated metadata is not in its spec
        warnings.simplefilter("ignore")
        ds.to_zarr(path, mode="w", consolidated=True)


def _labels(prefix: str, n: int) -> list[str]:
    return [f"{prefix}{i:05d}" for i in range(n)]


def write_cil(folder: Path, *, regions: int = 24_378, targets: int = 222, years: int = 80) -> Path:
    """The cil_regionalization demo. Returns the config path."""
    import numpy as np
    import pandas as pd

    from okasa.adapters._config import parse_toml

    folder.mkdir(parents=True, exist_ok=True)
    source = _FIXTURES / "cil_regionalization" / "config.synthetic.toml"
    text = source.read_text(encoding="utf-8")
    for old, new in (
        ('"/synthetic/weights/ir_adm1_per_source"', '"weights"'),
        ('"/synthetic/montecarlo"', '"montecarlo"'),
        ('"/synthetic/smme/rcp85_SMME_weights.tsv"', '"smme/rcp85_SMME_weights.tsv"'),
        ('"/synthetic/out/adm1"', '"out"'),
    ):
        text = text.replace(old, new)
    config = folder / source.name
    config.write_text(text, encoding="utf-8")
    data = parse_toml(text, str(config))
    tree = data["tree"]
    region_ids = _labels("R", regions)
    weights = pd.DataFrame(
        {
            "hierid": region_ids,
            "GID_1": [f"A{i % targets:03d}" for i in range(regions)],
            "pop": np.ones(regions, dtype="float64"),
        }
    )
    (folder / "weights").mkdir(exist_ok=True)
    weights.to_parquet(folder / "weights" / "weights.parquet", index=False)
    manifest = {
        "synthetic": True,
        "normalization": "per_source",
        "source_version": data["data"].get("version", "synthetic"),
        "regions_version": "synthetic",
        "id_fields": ["GID_1"],
        "source_key_columns": ["hierid"],
        "weight_names": ["pop"],
        "partial_coverage": 0,
    }
    (folder / "weights" / "weights.manifest.json").write_text(json.dumps(manifest, indent=2))
    coords = {"region": region_ids, "year": list(range(2020, 2020 + years))}
    levels = tree["levels"]
    excluded = {tuple(row) for row in tree.get("exclude", [])}
    combos: list[tuple[str, ...]] = [()]
    for level in levels:
        combos = [(*c, v) for c in combos for v in tree["expect"][level]]
    for combo in combos:
        if combo in excluded:
            continue
        leaf = folder / "montecarlo" / Path(*combo)
        for name in (tree["filename"], tree["subtract_filename"]):
            _netcdf(leaf / name, {"rebased": (("region", "year"), "float32")}, coords)
    smme = folder / "smme" / "rcp85_SMME_weights.tsv"
    smme.parent.mkdir(exist_ok=True)
    models = tree["expect"][data["stats"]["model_weight_level"]]
    smme.write_text("model\tweight\n" + "".join(f"{m}\t1.0\n" for m in models))
    return config


def write_dscim(folder: Path, *, regions: int = 2_000, simulations: int = 2_237) -> Path:
    """The DSCIM demo. Returns the config path. The call file is copied beside it.

    Regions are fewer than the 24,378 impact regions, so the sector damages stay small.
    """
    folder.mkdir(parents=True, exist_ok=True)
    source = _FIXTURES / "dscim" / "run.synthetic.yaml"
    text = source.read_text(encoding="utf-8")
    for old, new in (
        ("/synthetic/damages/synthetic_sector.zarr", "damages/synthetic_sector.zarr"),
        ("/synthetic/econ/integration-econ.zarr", "econ/integration-econ.zarr"),
        ("/synthetic/climate/gmst.csv", "climate/gmst.csv"),
        ("/synthetic/climate/fair_temps_sims.nc4", "climate/fair_temps_sims.nc4"),
        ("/synthetic/climate/conversion.nc4", "climate/conversion.nc4"),
        ("/synthetic/", ""),
    ):
        text = text.replace(old, new)
    config = folder / source.name
    config.write_text(text, encoding="utf-8")
    call = source.with_name("run.synthetic.call.yaml")
    (folder / call.name).write_text(call.read_text(encoding="utf-8"), encoding="utf-8")
    region_ids = _labels("R", regions)
    ssp = ["SSP2", "SSP3", "SSP4"]
    model = ["IIASA GDP", "OECD Env-Growth"]
    years = list(range(2010, 2100))
    _zarr(
        folder / "damages" / "synthetic_sector.zarr",
        {
            "delta": (("batch", "rcp", "gcm", "ssp", "model", "region", "year"), "float32"),
            "histclim": (("batch", "rcp", "gcm", "ssp", "model", "region", "year"), "float32"),
        },
        {
            "batch": [f"batch{i}" for i in range(2)],
            "rcp": ["rcp45", "rcp85"],
            "gcm": ["gcm-a", "gcm-b", "gcm-c"],
            "ssp": ssp,
            "model": model,
            "region": region_ids,
            "year": years,
        },
    )
    _zarr(
        folder / "econ" / "integration-econ.zarr",
        {
            "gdp": (("ssp", "model", "region", "year"), "float64"),
            "pop": (("ssp", "model", "region", "year"), "float64"),
        },
        {"ssp": ssp, "model": model, "region": region_ids, "year": years},
    )
    climate = folder / "climate"
    climate.mkdir(exist_ok=True)
    rows = ["gcm,rcp,year,anomaly"]
    rows += [
        f"{g},{r},{y},0.0"
        for g in ("gcm-a", "gcm-b", "gcm-c")
        for r in ("rcp45", "rcp85")
        for y in years
    ]
    (climate / "gmst.csv").write_text("\n".join(rows) + "\n")
    _netcdf(
        climate / "fair_temps_sims.nc4",
        {
            "control_temperature": (("gas", "simulation", "rcp", "year"), "float32"),
            "pulse_temperature": (("gas", "simulation", "rcp", "year"), "float32"),
        },
        {
            "gas": ["CO2_Fossil"],
            "simulation": list(range(simulations)),
            "rcp": ["ssp245", "ssp370"],
            "year": list(range(2000, 2301)),
        },
    )
    _netcdf(
        climate / "conversion.nc4", {"emissions": (("gas",), "float64")}, {"gas": ["CO2_Fossil"]}
    )
    return config


def write_demo(kind: str, folder: str | Path, **sizes: int) -> Path:
    """Write the demo of ``cil_regionalization`` or ``dscim`` into a folder. Return the config."""
    target = Path(folder)
    if kind == "cil_regionalization":
        return write_cil(target, **sizes)
    if kind == "dscim":
        return write_dscim(target, **sizes)
    raise ValueError(f"unknown demo {kind!r}. Demos: cil_regionalization, dscim")


if __name__ == "__main__":  # pragma: no cover
    if len(sys.argv) != 3:
        raise SystemExit("usage: python -m okasa.provenance.demo cil_regionalization|dscim DIR")
    print(write_demo(sys.argv[1], sys.argv[2]))
