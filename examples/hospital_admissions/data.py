"""Make the data of the admissions example. Synthetic data. Values are illustrative.

Four hospitals count their admissions each day for two weeks, from Monday
3 March to Sunday 16 March 2025. Two hospitals are in district A and
two in district B. The counts are drawn from one seed. The script uses the standard
library only, and every run writes the same bytes. Run it from this folder:

    python data.py
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20250303
START = date(2025, 3, 3)
DAYS = 14
# hospital, district, fewest and most admissions in a day
HOSPITALS = (
    ("H1", "A", 8, 14),
    ("H2", "A", 2, 6),
    ("H3", "B", 4, 9),
    ("H4", "B", 1, 4),
)
DISTRICTS = ("A", "B")


def admissions() -> list[tuple[str, str, int]]:
    """Date, hospital and admissions of every day, in date order."""
    rng = random.Random(SEED)
    rows = []
    for day in range(DAYS):
        when = (START + timedelta(days=day)).isoformat()
        for hospital, _, low, high in HOSPITALS:
            rows.append((when, hospital, rng.randint(low, high)))
    return rows


def weekly() -> dict[tuple[str, int], int]:
    """Admissions by district and week. Week 1 holds the first seven days."""
    district = {h: d for h, d, _, _ in HOSPITALS}
    out = {(d, w): 0 for d in DISTRICTS for w in (1, 2)}
    for when, hospital, count in admissions():
        week = 1 + (date.fromisoformat(when) - START).days // 7
        out[district[hospital], week] += count
    return out


def build() -> dict[str, str]:
    """Every file the script writes, by path, as text."""
    rows = ["date,hospital,admissions"]
    rows += [f"{when},{hospital},{count}" for when, hospital, count in admissions()]
    lookup = ["hospital,district"]
    lookup += [f"{hospital},{district}" for hospital, district, _, _ in HOSPITALS]
    return {
        "data/admissions.csv": "\n".join(rows) + "\n",
        "data/hospitals.csv": "\n".join(lookup) + "\n",
    }


def write(folder: Path) -> None:
    """Write every file under ``folder``."""
    for name, content in build().items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    write(Path.cwd())
