"""The follow-up job: combine the twelve months into result.zarr and stamp it. Synthetic data."""

import pandas as pd

from okasa.provenance import spec_plan

parts = pd.concat(pd.read_csv(f"scratch/parts/2025-{m:02d}.csv") for m in range(1, 13))
ds = parts.set_index(["city", "month"]).to_xarray()
ds = spec_plan("months.yaml").stamp(ds)
ds.to_zarr("result.zarr", mode="w", zarr_format=2)
