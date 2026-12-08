# 3. Order of two steps

You will learn that the order of two steps can change the answer, and how okasa says which order a run takes.

## Data

Yearly hot days in one city from five climate models, 2031 to 2040, summarized over the decade. The file `data/hot_days.csv` holds 50 rows, one for each model and year. The numbers are synthetic and the values are illustrative.

<!-- head: data/hot_days.csv 4 -->
```text
model,year,hot_days
m1,2031,20
m1,2032,10
m1,2033,10
```

Every value is 10, except one year for each model.

| Model | Year with many hot days | Hot days that year |
| --- | --- | --- |
| m1 | 2031 | 20 |
| m2 | 2032 | 25 |
| m3 | 2033 | 30 |
| m4 | 2034 | 35 |
| m5 | 2035 | 40 |

The models do not agree on which year is hot. The goal is one summary of the five models for the decade. There are two ways to get it:

- add up the decade of each model first, then summarize the models,
- or summarize the models year by year first, then add up the years.

## Spec

The spec `ensemble.yaml` summarizes the five models for the decade. It first sums the decade of each model. Then it takes the mean and three percentiles of the five totals.

<!-- file: ensemble.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: ensemble
title: Hot days in one city, five models, 2031 to 2040
subtitle: Synthetic data. Values are illustrative.
dimensions:
  model: {size: 5, role: ensemble}
  year: {size: 10, role: time}
nodes:
  - id: hot_days
    kind: data
    label: hot days per year
    symbol: H
    dims: [model, year]
  - id: decade_total
    kind: op
    label: decade total
    symbol: Σ_y
    transform: {reduce: [year]}
    commutes: "yes"
  - id: totals
    kind: data
    label: hot days in the decade
    symbol: D
    dims: [model]
  - id: model_mean
    kind: op
    label: mean of the models
    symbol: μ_m
    transform: {reduce: [model]}
    commutes: "yes"
  - id: mean
    kind: data
    label: mean
    symbol: A
    dims: []
  - id: model_percentiles
    kind: op
    label: percentiles of the models
    symbol: "Q_{q,m}"
    transform: {reduce: [model], quantiles: [0.1, 0.5, 0.9]}
    commutes: "no"
  - id: percentiles
    kind: data
    label: percentiles
    symbol: P
edges:
  - {source: hot_days, target: decade_total}
  - {source: decade_total, target: totals}
  - {source: totals, target: model_mean}
  - {source: model_mean, target: mean}
  - {source: totals, target: model_percentiles}
  - {source: model_percentiles, target: percentiles}
```

- `role: ensemble` marks the models as the members of an ensemble.
- `reduce: [year]` removes a dimension. The text view calls such a step a **reduce**. In chapter 1, `contract` moved a dimension into another one.
- `dims: []` makes the mean `A` a single number.
- `quantiles: [0.1, 0.5, 0.9]` adds a dimension `q` with three values. A **percentile** is a quantile written in percent. The quantile 0.5 is the 50th percentile, the median. okasa uses the word quantile.
- `commutes` says whether a step gives the same result when it comes before or after a sum over another dimension, weighted or not. Its value is `"yes"`, `"no"`, `"when"` or `"unknown"`. Write the value in quotes, because the YAML reader of okasa reads a bare yes or no as true or false.

## Worked example

The worked example `order.worked.yaml` tries both orders on toy numbers. It takes the median and the mean each way. `method: inverted_cdf` is the rule that picks the median, as in `numpy.quantile`.

<!-- file: order.worked.yaml -->
```yaml
# Toy values from data/hot_days.csv. Synthetic data. Values are illustrative.
schema_version: "0.1"
kind: worked-example
id: order_matters
title: The median of a total need not be the total of the medians
subtitle: Each model has one year with many hot days. The models do not agree on which year.
dimensions:
  m: {name: model, role: ensemble, labels: [m1, m2, m3, m4, m5]}
  y: {name: year, role: time, labels: ["31", "32", "33", "34", "35", "36", "37", "38", "39", "40"]}
arrays:
  H: {name: hot days, dims: [m, y], quantity: days,
      values: [[20, 10, 10, 10, 10, 10, 10, 10, 10, 10],
               [10, 25, 10, 10, 10, 10, 10, 10, 10, 10],
               [10, 10, 30, 10, 10, 10, 10, 10, 10, 10],
               [10, 10, 10, 35, 10, 10, 10, 10, 10, 10],
               [10, 10, 10, 10, 40, 10, 10, 10, 10, 10]]}
  D: {name: decade total, dims: [m], quantity: days,
      result: {op: sum, input: H, over: y}, values: [110, 115, 120, 125, 130]}
  Qy: {symbol: E, name: median per year, dims: [y], quantity: days,
       result: {op: quantile, input: H, over: m, q: "0.5", method: inverted_cdf},
       values: [10, 10, 10, 10, 10, 10, 10, 10, 10, 10]}
  QD: {name: median of the totals, dims: [], quantity: days,
       result: {op: quantile, input: D, over: m, q: "0.5", method: inverted_cdf}, values: 120}
  QyD: {name: total of the medians, dims: [], quantity: days,
        result: {op: sum, input: Qy, over: y}, values: 100}
  My: {symbol: F, name: mean per year, dims: [y], quantity: days,
       result: {op: mean, input: H, over: m},
       values: [12, 13, 14, 15, 16, 10, 10, 10, 10, 10]}
  MD: {name: mean of the totals, dims: [], quantity: days,
       result: {op: mean, input: D, over: m}, values: 120}
  MyD: {name: total of the means, dims: [], quantity: days,
        result: {op: sum, input: My, over: y}, values: 120}
invariants:
  - {kind: differ, arrays: [QD, QyD]}
  - {kind: agree, arrays: [MD, MyD]}
arrange:
  kind: squares
  squares:
    - {title: "Median, q = 0.5", input: H, total: D, summary: Qy, sum_first: QD, summary_first: QyD}
    - {title: Mean, input: H, total: D, summary: My, sum_first: MD, summary_first: MyD}
highlight: {array: QD, cell: {}}
caption: Total first, then the median, gives 120. Median first, then the total, gives 100. The mean gives 120 in both orders. Synthetic data. Values are illustrative.
```

You can check each claim in the numbers of `H`.

- The totals of the models are 110, 115, 120, 125 and 130. Model m1 has nine years of 10 and one year of 20, so its total is 9 × 10 + 20 = 110.
- Total first, then the median. The sorted totals are 110, 115, 120, 125, 130. The middle value is 120, the total of model m3.
- Median first, then the total. Each year has at least four values of 10 and at most one larger value, so every median is 10. The total of the ten medians is 10 × 10 = 100.
- 120 is not 100. The two orders differ for the median. The claim holds with the methods `inverted_cdf` and `linear`.
- The mean per year is 12 for 2031, then 13, 14, 15 and 16, and 10 for each of the years 2036 to 2040. For 2031 that is (20 + 10 + 10 + 10 + 10) / 5 = 12. The total of these means is 12 + 13 + 14 + 15 + 16 + 5 × 10 = 120. The mean of the totals is (110 + 115 + 120 + 125 + 130) / 5 = 120. The two orders agree for the mean.

## Commands

The first command prints the steps of the flow. The second draws the worked example.

<!-- run -->
```bash
okasa show ensemble.yaml --brief
okasa render order.worked.yaml -o order.svg
```

## Text view

<!-- output -->
```text
ensemble spec 0.6 · ensemble.yaml (60dcb616) · concept

1.0 INGEST
  1.1  load    H ← ?          5 m × 10 y               ?

2.0 COMPUTE
  2.1  reduce  D = Σy H       5 m × 10 y → 5 m  y → ∅  ?
  2.2  reduce  A = μm(D)      5 m → 1           m → ∅  ?
  2.3  reduce  P = Q[q,m](D)  5 m → 3 q         m → q  ?  does not commute with 2.1. The run takes it after 2.1

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

Step 2.3 carries a note. The percentiles do not commute with the sum of step 2.1, and this plan takes them after it. The note states what the plan does. Without `commutes`, the text view says nothing about order.

## Figure

The layout `worked-example` with two squares draws `H` and `D` once, at the top. Below them, the median band and the mean band each show the two paths from `H` to a number. okasa checks that the two orders differ for the median and agree for the mean.

`E` and `F`, the median and the mean of each year, exist only in the worked example. The 120 of the median band is the 50th percentile in `P`, and the 120 of the mean band is `A`.

![Two squares. For the median the two orders give 120 and 100. For the mean both orders give 120. Synthetic data. Values are illustrative.](figures/ch3-worked.svg)

## Key points

- Every model has one year with many hot days. A median per year hides each of those years, so the total of the medians is lower than the median of the totals.
- The mean gives the same number in both orders. In general this holds only when every year has the same models, each counted once, and no value is missing. Here those conditions always hold, so `commutes` is `"yes"` for the mean. A flow where they may fail would write `"when"` and list the conditions.
- The median does not give the same number. One example where the orders differ is enough to show that percentiles do not commute in general. That is why `commutes` is `"no"` for the percentiles.
- You state `commutes` in the spec. okasa does not test it on data. The worked example shows it on toy values.

Next: [stations left out of a join](4-stations-left-out.md).
