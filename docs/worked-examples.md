# Worked examples

This page shows how to draw a worked example: a small array operation with toy values that a reader can check in their head.

A worked example is its own document kind, `kind: worked-example`. It has no nodes and no edges. Its arrays are drawn as grids of cells. One cell is outlined and explained. The invariants, the formula and an optional code line sit below. An invariant is a fact that must hold, such as "each row sums to 1".

**Experimental.** The worked-example kind warns once with `okasa.ExperimentalWarning` and may change in a minor release. See [stability](reference/stability.md).

## Draw a worked example

`towns.worked.yaml` of the tutorial draws a weighted mean. Each town's July mean `X` is multiplied by its population `W`. The products are summed by region and divided by the summed population. The values are synthetic. The commands run from the folder `docs/tutorial/`.

```bash
okasa render towns.worked.yaml -o towns.svg
```

```text
okasa: experimental: The worked-example kind is experimental. It may change in a minor release.
wrote towns.svg (58,692 bytes)
```

```python
import okasa as dt

example = dt.load("towns.worked.yaml")
example.to_svg("towns.svg", detail="minimal", width=700)
```

![Seven arrays with toy values. The weighted mean July temperature is 23 in the north and 28 in the south. Synthetic data. Values are illustrative.](tutorial/figures/ch2-worked.svg)

`order.worked.yaml` shows why the order of two steps matters. It draws two commutative squares. A commutative square compares the two orders of two steps. The median of the sums is 120 and the sum of the medians is 100, so they differ. The mean gives 120 in both orders. Chapter 3 of the [tutorial](tutorial/3-order.md) explains it.

![Two squares. For the median the two orders give 120 and 100. For the mean both orders give 120. Synthetic data. Values are illustrative.](tutorial/figures/ch3-worked.svg)

## Fields of a worked example

```yaml
# Toy values from data/towns.csv. Synthetic data. Values are illustrative.
schema_version: "0.1"
kind: worked-example
id: towns_weighted
title: A weighted mean, step by step
subtitle: Multiply by the weight, sum per region, divide by the sum of the weights.
dimensions:
  t: {name: town, role: spatial, labels: [A, B, C, D, E, F, G, H, I, J]}
  r: {name: region, role: target, labels: [north, south]}
arrays:
  X: {name: July mean, dims: [t], quantity: temperature,
      values: [26, 21, 20, 19, 19, 31, 26, 25, 24, 24]}
  W: {name: population, dims: [t], quantity: people,
      values: [50, 20, 10, 10, 10, 25, 10, 5, 5, 5]}
  Z: {name: X times W, dims: [t], quantity: product,
      result: {op: multiply, input: X, other: W},
      values: [1300, 420, 200, 190, 190, 775, 260, 125, 120, 120]}
  M: {name: region of each town, dims: [t, r], quantity: membership,
      values: [[1, 0], [1, 0], [1, 0], [1, 0], [1, 0], [0, 1], [0, 1], [0, 1], [0, 1], [0, 1]]}
  S: {name: sum of Z, dims: [r], quantity: product,
      result: {op: contract, input: Z, weights: M, over: t}, values: [2300, 1400]}
  N: {name: sum of W, dims: [r], quantity: people,
      result: {op: contract, input: W, weights: M, over: t}, values: [100, 50]}
  Y: {name: weighted mean, dims: [r], quantity: temperature,
      result: {op: divide, input: S, other: N}, values: [23, 28]}
invariants:
  - {kind: sums_to, array: M, over: r, value: 1, note: each town is in one region}
  - {kind: same_total, arrays: [Z, S]}
  - {kind: same_total, arrays: [W, N]}
arrange: {kind: row, order: [X, W, Z, M, S, N, Y]}
highlight:
  array: Y
  cell: {r: north}
  note: >-
    A plain mean counts each town once. Town A is the warmest town of the north and
    holds half its people, so the weighted mean is above the plain one.
code: Y = (X * W) @ M / (W @ M)
caption: The weighted mean July temperature of each region. Synthetic data. Values are illustrative.
```

| Field | Rule |
| --- | --- |
| `dimensions` | A letter, a name, a role and the labels. Unknown keys are errors |
| `arrays.<key>.values` | Nested lists in the order of `dims`. A number or a quoted decimal |
| `arrays.<key>.result` | The operation that makes the array. `values` is still required |
| `quantity` | Arrays of one quantity share one shade scale |
| `arrange` | `row` or `squares`. Without it every array is drawn in a row |
| `result.other` | The second array of `multiply` and `divide`. These take `input` and `other` and no `over` |
| `highlight.note` | Prose. It may hold no number other than a declared label |
| `code` | One line of at most 72 characters. Shown, never run |
| `illustrates` | Optional `{spec, step}`. Text only. okasa does not look it up or check it |

- Quote a value whose trailing zeros matter. A YAML float loses them. `"0.50"` prints `0.50`, and `0.50` prints `0.5`.
- Quote a note that holds a comma when it sits inside braces.

## Values are illustrative and checked

Every figure says ILLUSTRATIVE in the badge and in the footer. The author declares every number and okasa checks it. If a check fails, the figure is not drawn.

- A result is declared in `values` and computed from its `result`. The two must be equal. The arithmetic is exact, on the decimal text, with no floats.
- A declared result that differs stops the render. The message names the cell, for example `Y[a1, 2020]: declared 8, computed 7`.
- A result that is not a finite decimal, such as 1/3, stops the render.
- A failed invariant stops the render and names the invariant and the slice.
- The formula, the arithmetic line and the words of each invariant are generated from the document. Only the note and the code line are written by the author. The code line carries the label `code, not run by okasa`.
- An operation or a quantile method outside the lists below prints `?` in its cells. One line says `okasa cannot check <op>. Its values are not shown.`

The operations are `contract`, `sum`, `mean`, `quantile` (methods `inverted_cdf` and `linear`), `min`, `max`, `multiply` and `divide`. The invariants are `sums_to`, `nonnegative`, `same_total`, `agree` and `differ`. `same_total` keeps the total of each label of `keep`. With no `keep`, or `keep: []`, it compares the totals of the whole arrays.

- `multiply` and `divide` work cell by cell on `input` and `other`. The result has the dimensions of `input`.
- `other` may lack some of them. Its values are then repeated along the missing ones. A population per town times a value per town is one example, as in `Z` above.
- A quotient that is not a finite decimal, or a division by zero, stops the render and names the cell.
- The formulas are drawn with `·` and `/`.
- A regroup by region is a `contract` with a 0/1 membership array. The array shows which towns go where.

## Limits, detail, width and themes

A worked example is for toy values. okasa refuses a document beyond these limits. Use the other layouts for real data.

| Part | Limit |
| --- | --- |
| Grid | 12 × 12 cells |
| Value | 6 characters |
| Array | 3 dimensions. The third is drawn as at most 4 small multiples |
| Figure | 8 arrays in a row, or 2 squares. A row wraps to the width |

- `--detail minimal` draws no shade and no code line.
- `--width 700` wraps the row of arrays and stacks the squares. Squares that share their input and its total draw them once, at the top, with one band per square below.
- When a figure does not fit the width, the cells and the arrows get narrower.
- The themes are `paper`, `print`, `dark` and `math`. Other themes are refused with the reason.

How to read a cell:

- The digit carries the value. The shade repeats it and has no hue, so one footer line explains it and there is no key.
- The explained cell has a bold outline. The cells it comes from have a thin one.
- A quantile, a minimum or a maximum takes the value of one member, and which member depends on all of them. Its outline marks that member and stops there.
- A shape prints as the text view prints it: `10 t`, `5 m × 10 y`.
