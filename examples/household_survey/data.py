"""Make the data of the survey example. Synthetic data. Values are illustrative.

Eight households answer a survey: how many people live in the household. Each
household has an expansion factor, the number of households it stands for. Four
households live in district A and four in district B.

The script draws from a seed until each weighted mean has at most one decimal and
is at least half a person away from the plain mean. A reader can check it by hand.
It uses the standard library only, and every run writes the same bytes. Run it from
this folder:

    python data.py
"""

from __future__ import annotations

import random
from fractions import Fraction
from pathlib import Path

SEED = 20250302
HOUSEHOLDS = ("h1", "h2", "h3", "h4", "h5", "h6", "h7", "h8")
DISTRICTS = ("A", "B")
DISTRICT = ("A",) * 4 + ("B",) * 4
FACTORS = (50, 100, 150, 200, 300)


def text(value: Fraction | int) -> str:
    """A value as short decimal text: 3, 3.5."""
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return str(float(value))


def membership() -> list[list[int]]:
    """1 where a household lives in a district, by household and district."""
    return [[int(d == district) for district in DISTRICTS] for d in DISTRICT]


def weighted(size: list[int], factor: list[int]) -> list[Fraction]:
    """People per household in each district: sum of size times factor over sum of factor."""
    m = membership()
    out = []
    for k in range(len(DISTRICTS)):
        people = sum(size[h] * factor[h] * m[h][k] for h in range(len(HOUSEHOLDS)))
        homes = sum(factor[h] * m[h][k] for h in range(len(HOUSEHOLDS)))
        out.append(Fraction(people, homes))
    return out


def plain(size: list[int]) -> list[Fraction]:
    """People per household in each district, each household counted once."""
    m = membership()
    return [
        Fraction(sum(size[h] * m[h][k] for h in range(8)), sum(m[h][k] for h in range(8)))
        for k in range(len(DISTRICTS))
    ]


def draw() -> tuple[list[int], list[int]]:
    """Draw sizes and factors from the seed until the means are easy to check."""
    rng = random.Random(SEED)
    while True:
        size = [rng.randint(1, 6) for _ in HOUSEHOLDS]
        factor = [rng.choice(FACTORS) for _ in HOUSEHOLDS]
        means = weighted(size, factor)
        easy = all((m * 10).denominator == 1 for m in means)
        apart = all(abs(w - p) >= Fraction(1, 2) for w, p in zip(means, plain(size), strict=True))
        if easy and apart and len(set(size)) >= 4:
            return size, factor


def nested(values: object) -> str:
    """Nested lists of values as YAML flow text."""
    if isinstance(values, list):
        return "[" + ", ".join(nested(v) for v in values) + "]"
    return text(values)  # type: ignore[arg-type]


def worked(size: list[int], factor: list[int]) -> str:
    """The worked example: the steps of ``spec.yaml`` on the values of the survey."""
    m = membership()
    n = len(DISTRICTS)
    z = [s * f for s, f in zip(size, factor, strict=True)]
    s = [sum(z[h] * m[h][k] for h in range(8)) for k in range(n)]
    w = [sum(factor[h] * m[h][k] for h in range(8)) for k in range(n)]
    y = [Fraction(s[k], w[k]) for k in range(n)]
    return f"""# Made by data.py from data/households.csv. Synthetic data. Values are illustrative.
schema_version: "0.1"
kind: worked-example
id: household_survey
title: People per household, weighted by the expansion factor
subtitle: Multiply by the factor, sum per district, divide by the sum of the factors. Synthetic data.
dimensions:
  h: {{name: household, role: category, labels: [{", ".join(HOUSEHOLDS)}]}}
  d: {{name: district, role: target, labels: [{", ".join(DISTRICTS)}]}}
arrays:
  X: {{name: people, dims: [h], quantity: people per household,
      values: {nested(size)}}}
  W: {{name: expansion factor, dims: [h], quantity: households,
      values: {nested(factor)}}}
  Z: {{name: X times W, dims: [h], quantity: people,
      result: {{op: multiply, input: X, other: W}},
      values: {nested(z)}}}
  M: {{name: district of each household, dims: [h, d], quantity: membership,
      values: {nested(m)}}}
  S: {{name: estimated people, dims: [d], quantity: people,
      result: {{op: contract, input: Z, weights: M, over: h}}, values: {nested(s)}}}
  N: {{name: estimated households, dims: [d], quantity: households,
      result: {{op: contract, input: W, weights: M, over: h}}, values: {nested(w)}}}
  Y: {{name: weighted mean, dims: [d], quantity: people per household,
      result: {{op: divide, input: S, other: N}}, values: {nested(y)}}}
invariants:
  - {{kind: sums_to, array: M, over: d, value: 1, note: each household is in one district}}
  - {{kind: same_total, arrays: [Z, S]}}
  - {{kind: same_total, arrays: [W, N]}}
arrange: {{kind: row, order: [X, W, Z, M, S, N, Y]}}
highlight:
  array: Y
  cell: {{d: A}}
  note: S and N are estimates of totals. Their ratio is the mean the survey reports.
code: Y = (X * W) @ M / (W @ M)
caption: People per household in two districts. Synthetic data. Values are illustrative.
"""


def build() -> dict[str, str]:
    """Every file the script writes, by path, as text."""
    size, factor = draw()
    rows = ["household,district,people,factor"]
    rows += [
        f"{h},{d},{s},{f}" for h, d, s, f in zip(HOUSEHOLDS, DISTRICT, size, factor, strict=True)
    ]
    return {"data/households.csv": "\n".join(rows) + "\n", "worked.yaml": worked(size, factor)}


def write(folder: Path) -> None:
    """Write every file under ``folder``."""
    for name, content in build().items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    write(Path.cwd())
