"""Make the data of the grid example. Synthetic data. Values are illustrative.

A 4 × 4 grid of temperatures is averaged into two regions, west and east. The
border runs between columns c2 and c3 in rows r1 and r2, and through the middle
of column c2 in rows r3 and r4. So two cells are cut in half.

The temperatures grow to the east and to the south, with seeded noise. The script
draws until both regional means are whole numbers, so a reader can check them by
hand. It uses the standard library only, and every run writes the same bytes.
Run it from this folder:

    python data.py
"""

from __future__ import annotations

import random
from fractions import Fraction
from pathlib import Path

SEED = 20250301
ROWS = ("r1", "r2", "r3", "r4")
COLUMNS = ("c1", "c2", "c3", "c4")
REGIONS = ("west", "east")
# Share of each cell inside the west, by row and column. The east holds the rest.
WEST = (
    (1, 1, 0, 0),
    (1, 1, 0, 0),
    (1, Fraction(1, 2), 0, 0),
    (1, Fraction(1, 2), 0, 0),
)


def text(value: Fraction | int) -> str:
    """A value as short decimal text: 1, 0.5."""
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return str(float(value))


def shares() -> list[list[list[Fraction]]]:
    """The share of each cell in each region, by row, column and region."""
    return [[[Fraction(w), 1 - Fraction(w)] for w in row] for row in WEST]


def means(grid: list[list[int]]) -> list[Fraction]:
    """The mean temperature of each region: the sum of share times value over the area."""
    w = shares()
    out = []
    for k in range(len(REGIONS)):
        total = sum(w[r][c][k] * grid[r][c] for r in range(4) for c in range(4))
        area = sum(w[r][c][k] for r in range(4) for c in range(4))
        out.append(total / area)
    return out


def temperatures() -> list[list[int]]:
    """Draw grids from the seed until both regional means are whole numbers."""
    rng = random.Random(SEED)
    while True:
        grid = []
        for r in range(4):
            row = [10 + r + rng.randint(0, 2)]
            for _ in range(3):
                row.append(row[-1] + rng.randint(1, 3))
            grid.append(row)
        if all(m.denominator == 1 for m in means(grid)):
            return grid


def nested(values: object) -> str:
    """Nested lists of values as YAML flow text."""
    if isinstance(values, list):
        return "[" + ", ".join(nested(v) for v in values) + "]"
    return text(values)  # type: ignore[arg-type]


def worked(grid: list[list[int]]) -> str:
    """The worked example: the steps of ``spec.yaml`` on the values of the grid."""
    w = shares()
    n = len(REGIONS)
    z = [[[w[r][c][k] * grid[r][c] for k in range(n)] for c in range(4)] for r in range(4)]
    p = [[sum(z[r][c][k] for c in range(4)) for k in range(n)] for r in range(4)]
    s = [sum(p[r][k] for r in range(4)) for k in range(n)]
    q = [[sum(w[r][c][k] for c in range(4)) for k in range(n)] for r in range(4)]
    a = [sum(q[r][k] for r in range(4)) for k in range(n)]
    y = [s[k] / a[k] for k in range(n)]
    labels = ", ".join
    return f"""# Made by data.py from the files in data/. Synthetic data. Values are illustrative.
schema_version: "0.1"
kind: worked-example
id: grid_regions
title: A 4 × 4 grid averaged into two regions
subtitle: Each cell counts by the share of its area in a region. Synthetic data.
dimensions:
  y: {{name: row, role: spatial, labels: [{labels(ROWS)}]}}
  x: {{name: column, role: spatial, labels: [{labels(COLUMNS)}]}}
  g: {{name: region, role: target, labels: [{labels(REGIONS)}]}}
arrays:
  X: {{name: temperature, dims: [y, x], quantity: temperature,
      values: {nested(grid)}}}
  W: {{name: share of the cell, dims: [y, x, g], quantity: share,
      values: {nested(w)}}}
  Z: {{name: W times X, dims: [y, x, g], quantity: product,
      result: {{op: multiply, input: W, other: X}},
      values: {nested(z)}}}
  P: {{name: sum of Z per row, dims: [y, g], quantity: product,
      result: {{op: sum, input: Z, over: x}}, values: {nested(p)}}}
  S: {{name: sum of Z, dims: [g], quantity: product,
      result: {{op: sum, input: P, over: y}}, values: {nested(s)}}}
  Q: {{name: area per row, dims: [y, g], quantity: area,
      result: {{op: sum, input: W, over: x}}, values: {nested(q)}}}
  A: {{name: area in cells, dims: [g], quantity: area,
      result: {{op: sum, input: Q, over: y}}, values: {nested(a)}}}
  Y: {{name: mean temperature, dims: [g], quantity: temperature,
      result: {{op: divide, input: S, other: A}}, values: {nested(y)}}}
invariants:
  - {{kind: sums_to, array: W, over: g, value: 1, note: each cell is shared out in full}}
  - {{kind: same_total, arrays: [Z, S]}}
  - {{kind: same_total, arrays: [W, A]}}
arrange: {{kind: row, order: [X, W, Z, P, S, Q, A, Y]}}
highlight:
  array: Y
  cell: {{g: west}}
  note: The two cut cells of column c2 count half in the west. Columns c3 and c4 do not count in the west.
code: Y = (W * X).sum(["y", "x"]) / W.sum(["y", "x"])
caption: Mean temperature of two regions from a 4 × 4 grid. Synthetic data. Values are illustrative.
"""


def build() -> dict[str, str]:
    """Every file the script writes, by path, as text."""
    grid = temperatures()
    temp = ["row,column,temp_c"]
    temp += [f"{ROWS[r]},{COLUMNS[c]},{grid[r][c]}" for r in range(4) for c in range(4)]
    share = ["row,column,region,share"]
    w = shares()
    share += [
        f"{ROWS[r]},{COLUMNS[c]},{REGIONS[k]},{text(w[r][c][k])}"
        for r in range(4)
        for c in range(4)
        for k in range(len(REGIONS))
        if w[r][c][k] > 0
    ]
    return {
        "data/temperature.csv": "\n".join(temp) + "\n",
        "data/shares.csv": "\n".join(share) + "\n",
        "worked.yaml": worked(grid),
    }


def write(folder: Path) -> None:
    """Write every file under ``folder``."""
    for name, content in build().items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    write(Path.cwd())
