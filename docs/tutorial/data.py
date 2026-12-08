"""Make every data file of the tutorial. Synthetic data. Values are illustrative.

Nothing here is a measurement. The script uses the standard library only and one
seed, so every run writes the same bytes.

Run it from this folder. It writes `data/` and the two leftovers in `scratch/`.

    python data.py
"""

from __future__ import annotations

import calendar
import random
from datetime import date
from pathlib import Path

SEED = 20250101
YEAR = 2025
HEADER = "city,date,temp_c"

# The monthly means of the three cities, in degrees Celsius. City B is 5 below city A
# and city C is 5 above.
CITY_A = (8, 9, 12, 15, 19, 23, 26, 25, 21, 16, 11, 9)
CITIES = {
    "A": CITY_A,
    "B": tuple(m - 5 for m in CITY_A),
    "C": tuple(m + 5 for m in CITY_A),
}

# town, region, population in thousands, July mean in degrees Celsius
TOWNS = (
    ("A", "north", 50, 26),
    ("B", "north", 20, 21),
    ("C", "north", 10, 20),
    ("D", "north", 10, 19),
    ("E", "north", 10, 19),
    ("F", "south", 25, 31),
    ("G", "south", 10, 26),
    ("H", "south", 5, 25),
    ("I", "south", 5, 24),
    ("J", "south", 5, 24),
)

# model, the year with many hot days, hot days that year. Every other year has 10.
HOT = (("m1", 2031, 20), ("m2", 2032, 25), ("m3", 2033, 30), ("m4", 2034, 35), ("m5", 2035, 40))
HOT_YEARS = range(2031, 2041)
HOT_BASE = 10

STATION_JULY = (20, 22, 21, 19, 18, 26, 25, 27, 24, 23, 23, 15)
# s01 to s05 are north and s06 to s10 are south. s11 and s12 are not in the lookup table.
STATION_REGIONS = tuple((f"s{i:02d}", "north" if i <= 5 else "south") for i in range(1, 11))

README = """# Data of the tutorial

Synthetic data. Values are illustrative.

The script `data.py` makes every file here, and the two files in the folder
`scratch/` of the tutorial. To make them again, run `python data.py` from the
tutorial folder. Every run gives the same bytes.

| File | Columns | Rows | Chapter |
| --- | --- | ---: | --- |
| `daily.csv` | `city, date, temp_c` | 1,095 | 1 |
| `towns.csv` | `town, region, population_k, july_mean_c` | 10 | 2 |
| `hot_days.csv` | `model, year, hot_days` | 50 | 3 |
| `stations.csv` | `station, july_mean_c` | 12 | 4 |
| `station_regions.csv` | `station, region` | 10 | 4 |
| `months/2025-01.csv` to `2025-12.csv` | `city, date, temp_c` | 84 to 93 each | 5, 6 |

The daily values of each city and month average exactly to the monthly mean of that
city, because the noise of each month sums to zero. The three cities are A, B and C.
"""


def _tenths(value: int) -> str:
    """A value in tenths of a degree as text with one decimal."""
    sign = "-" if value < 0 else ""
    return f"{sign}{abs(value) // 10}.{abs(value) % 10}"


def _month_noise(rng: random.Random, days: int) -> list[int]:
    """Noise in tenths of a degree for the days of one month. It sums to zero."""
    half = [round((rng.random() - 0.5) * 60) for _ in range(days // 2)]
    values = half + [-e for e in half] + ([0] if days % 2 else [])
    keys = [rng.random() for _ in values]
    return [v for _, v in sorted(zip(keys, values, strict=True))]


def daily_rows() -> dict[int, list[str]]:
    """The rows of `daily.csv` for each month, in file order."""
    rng = random.Random(SEED)
    rows: dict[int, list[str]] = {m: [] for m in range(1, 13)}
    for city, means in CITIES.items():
        for month in range(1, 13):
            days = calendar.monthrange(YEAR, month)[1]
            noise = _month_noise(rng, days)
            for day, e in enumerate(noise, 1):
                when = date(YEAR, month, day).isoformat()
                rows[month].append(f"{city},{when},{_tenths(means[month - 1] * 10 + e)}")
    return rows


def build() -> dict[str, str]:
    """Every file of the tutorial as text, by path under the tutorial folder."""
    months = daily_rows()
    files: dict[str, str] = {}
    files["data/daily.csv"] = _csv(HEADER, [r for m in range(1, 13) for r in months[m]])
    for month in range(1, 13):
        files[f"data/months/{YEAR}-{month:02d}.csv"] = _csv(HEADER, months[month])
    files["data/towns.csv"] = _csv(
        "town,region,population_k,july_mean_c", [",".join(map(str, t)) for t in TOWNS]
    )
    hot = [
        f"{model},{year},{peak if year == peak_year else HOT_BASE}"
        for model, peak_year, peak in HOT
        for year in HOT_YEARS
    ]
    files["data/hot_days.csv"] = _csv("model,year,hot_days", hot)
    stations = [f"s{i:02d},{t}" for i, t in enumerate(STATION_JULY, 1)]
    files["data/stations.csv"] = _csv("station,july_mean_c", stations)
    regions = [f"{s},{r}" for s, r in STATION_REGIONS]
    files["data/station_regions.csv"] = _csv("station,region", regions)
    files["data/README.md"] = README
    # two files that no plan uses. Chapter 6 finds them.
    files["scratch/july_test.csv"] = _csv("city,temp_c", ["A,26.4", "B,21.2", "C,31.1"])
    files["scratch/old/2025-07.csv"] = _csv(
        "city,month,temp_c", ["A,7,25.9", "B,7,20.8", "C,7,30.7"]
    )
    return files


def _csv(header: str, rows: list[str]) -> str:
    return "\n".join([header, *rows]) + "\n"


def write(root: Path) -> list[Path]:
    """Write every file under ``root``. Return the paths written."""
    paths = []
    for name, text in build().items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        paths.append(path)
    return paths


if __name__ == "__main__":
    print(f"wrote {len(write(Path(__file__).resolve().parent))} files")
