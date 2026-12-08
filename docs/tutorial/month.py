"""One array task: the mean temperature of each city for one month. Synthetic data."""

import sys
from pathlib import Path

import pandas as pd

Path("scratch/parts").mkdir(parents=True, exist_ok=True)
for month in map(int, sys.argv[1:]):
    daily = pd.read_csv(f"data/months/2025-{month:02d}.csv")
    mean = daily.groupby("city", as_index=False)["temp_c"].mean().round(2)
    mean.insert(1, "month", month)
    mean.to_csv(f"scratch/parts/2025-{month:02d}.csv", index=False)
