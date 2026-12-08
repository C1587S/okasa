# 2. Weighted mean of ten towns

You will learn how a weighted mean is drawn, and how a worked example lets okasa check every number in it.

## Data

July temperature for ten towns, averaged into two regions and weighted by population. The towns are A to J and the regions are north and south. The file `data/towns.csv` gives the region of each town, its population in thousands and its mean July temperature. The numbers are synthetic and the values are illustrative.

<!-- file: data/towns.csv -->
```text
town,region,population_k,july_mean_c
A,north,50,26
B,north,20,21
C,north,10,20
D,north,10,19
E,north,10,19
F,south,25,31
G,south,10,26
H,south,5,25
I,south,5,24
J,south,5,24
```

The goal is one July temperature for each region. A plain mean of the towns would treat town A, with 50 thousand people, like town J, with 5 thousand. So each town is weighted by its population.

## Spec

The spec `towns.yaml` computes the weighted mean July temperature of each region. It reads three arrays, `X`, `W` and `M`, and has four steps.

<!-- file: towns.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: towns
title: July temperature by region, weighted by population
subtitle: Synthetic data. Values are illustrative.
dimensions:
  town: {size: 10}
  region: {size: 2}
nodes:
  - id: temperature
    kind: data
    label: mean July temperature per town
    symbol: X
    dims: [town]
  - id: population
    kind: data
    label: population per town
    symbol: W
    dims: [town]
  - id: membership
    kind: data
    label: region of each town
    symbol: M
    dims: [town, region]
  - id: weigh
    kind: op
    label: multiply by the weight
    symbol: X · W
  - id: weighted
    kind: data
    label: temperature times population
    symbol: Z
    dims: [town]
  - id: sum_z
    kind: op
    label: sum Z over the towns
    symbol: Σ_t
    transform: {contract: {town: region}}
  - id: sum_w
    kind: op
    label: sum W over the towns
    symbol: Σ_t
    transform: {contract: {town: region}}
  - id: total_z
    kind: data
    label: sum of Z per region
    symbol: S
    dims: [region]
  - id: total_w
    kind: data
    label: population per region
    symbol: N
    dims: [region]
  - id: divide
    kind: op
    label: divide by the population
    symbol: S / N
  - id: regional
    kind: data
    label: weighted mean July temperature per region
    symbol: Y
    dims: [region]
edges:
  - {source: temperature, target: weigh}
  - {source: population, target: weigh}
  - {source: weigh, target: weighted}
  - {source: weighted, target: sum_z}
  - {source: membership, target: sum_z}
  - {source: sum_z, target: total_z}
  - {source: population, target: sum_w}
  - {source: membership, target: sum_w}
  - {source: sum_w, target: total_w}
  - {source: total_z, target: divide}
  - {source: total_w, target: divide}
  - {source: divide, target: regional}
```

- `M` has one row per town and one column per region. It holds 1 where the town is in the region and 0 elsewhere. The two sums use it to send each town to its region.
- The subscript of a symbol names the dimension the step takes away: `Σ_t` takes away `town`.
- `weigh` and `divide` have no `transform`, so they keep every dimension. A step that keeps every dimension is a **map**.

## Worked example

A flow has no numbers. A **worked example** runs the same steps on a few toy values, so that a reader can follow them. It is a separate small file. okasa computes every result in it and stops if a stated value is wrong. The file `towns.worked.yaml` repeats the steps of `towns.yaml` on the values of `data/towns.csv`. okasa does not compare the two files.

<!-- file: towns.worked.yaml -->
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

- `values` holds the toy values of an array. `result` says how okasa computes it from other arrays.
- An **invariant** is a rule that okasa checks on the toy values. Here each town is in one region, and regrouping loses nothing: `Z` and `S` have the same total, and so do `W` and `N`.
- Arrays with the same `quantity` share one shade scale. `highlight` picks the cell to explain. `code` is shown and never run.

## Commands

The first command prints the text view of the flow. `--brief` leaves out the tables and prints only the steps. The second command draws the worked example, not the flow.

<!-- run -->
```bash
okasa show towns.yaml --brief
okasa render towns.worked.yaml -o towns.svg
```

## Text view

<!-- output -->
```text
towns spec 0.6 · towns.yaml (3b3b1e39) · concept

1.0 INGEST
  1.1  load      X ← ?       10 t                     ?
  1.2  load      W ← ?       10 t                     ?
  1.3  load      M ← ?       10 t × 2 r               ?

2.0 COMPUTE
  2.1  map       Z = X · W   10 t              =      ?
  2.2  contract  N = Σt W M  10 t × 2 r → 2 r  t → r  ?
  2.3  contract  S = Σt Z M  10 t × 2 r → 2 r  t → r  ?
  2.4  map       Y = S / N   2 r               =      ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

The two maps print `=` in the change column. The two sums print `t → r`: the towns go into their regions.

## Figure

The layout `worked-example` draws the arrays in rows that wrap to the width of the page. One cell of `Y` is explained under its array: north is 2300 divided by 100, which is 23. A check mark under an array means that an invariant holds. The badge **ILLUSTRATIVE** says that the values are toy values.

![Seven arrays with toy values. The weighted mean July temperature is 23 in the north and 28 in the south. Synthetic data. Values are illustrative.](figures/ch2-worked.svg)

## Check by hand

| Region | Sum of Z | Sum of W | Weighted mean | Plain mean of X |
| --- | --- | --- | --- | --- |
| north | 1300 + 420 + 200 + 190 + 190 = 2300 | 50 + 20 + 10 + 10 + 10 = 100 | 2300 / 100 = 23 | (26 + 21 + 20 + 19 + 19) / 5 = 21 |
| south | 775 + 260 + 125 + 120 + 120 = 1400 | 25 + 10 + 5 + 5 + 5 = 50 | 1400 / 50 = 28 | (31 + 26 + 25 + 24 + 24) / 5 = 26 |

`Z` sums to 3700 over the towns and `S` sums to 3700 over the regions. `W` and `N` both sum to 150.

## Key points

- The flow says what each step does to the dimensions. The worked example shows the same steps on numbers, and okasa checked all of them: 4 results and 3 invariants, as the footer says.
- The plain mean gives 21 for the north. The weighted mean gives 23. Town A is warm and holds half of the people of the north, so it pulls the weighted mean up.

## Survey mean

The same flow estimates a survey mean with expansion factors. See the example [household survey](../examples/household-survey.md).

Next: [order of two steps](3-order.md).
