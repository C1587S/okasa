# 1. Monthly means of three cities

You will learn to describe a computation as a spec, read it as text, and draw it.

## Data

Daily temperature for three cities, reduced to monthly means. The cities are A, B and C. The file `data/daily.csv` holds 365 days of 2025 for each city. That is 1,095 rows. The numbers are synthetic and the values are illustrative.

<!-- head: data/daily.csv 4 -->
```text
city,date,temp_c
A,2025-01-01,8.5
A,2025-01-02,5.9
A,2025-01-03,10.5
```

The computation gives the mean temperature of each city in each month.

## Spec

A **spec** is a YAML file that describes a computation. The spec of this chapter is `monthly.yaml`. It describes how the daily temperatures become monthly means.

<!-- file: monthly.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: monthly
title: Monthly mean temperature in three cities
subtitle: Synthetic data. Values are illustrative.
dimensions:
  city: {size: 3}
  day: {size: 365, role: time}
  month: {size: 12, role: time}
nodes:
  - id: daily
    kind: data
    label: daily temperature
    symbol: T
    dims: [city, day]
  - id: monthly_mean
    kind: op
    label: monthly mean
    symbol: "mean[d ∈ m]"
    transform: {contract: {day: month}}
  - id: monthly
    kind: data
    label: monthly mean temperature
    symbol: M
    dims: [city, month]
edges:
  - {source: daily, target: monthly_mean}
  - {source: monthly_mean, target: monthly}
```

- A **flow** is a set of data, steps and the edges between them. `kind: flow` says that the spec describes a flow.
- A **dimension** is a named axis with a size. Its `role` says what kind of axis it is. `role: time` marks an axis of time.
- A **data node** is an array. Its `dims` list its dimensions.
- An **op node** is a step. Its `transform` says what it does to the dimensions. `contract: {day: month}` puts the days of each month into that month. The dimension `day` goes away and `month` takes its place.
- An **edge** links a data node to a step, or a step to a data node.
- A `symbol` is the short name used in formulas. `mean[d ∈ m]` is the mean over the days `d` of each month `m`. okasa gives each dimension a one-letter symbol: `c`, `d` and `m`.

## Commands

`okasa show` prints the spec as text. This is the **text view**. `okasa render` draws the spec as an SVG file.

<!-- run -->
```bash
okasa show monthly.yaml
okasa render monthly.yaml -o monthly.svg
```

## Text view

<!-- output -->
```text
monthly spec 0.6 · monthly.yaml (adf7ded8) · concept

DIMS
  sym  name   meaning  size or values  set by
  c    city            3
  d    day             365
  m    month           12

ARRAYS
  sym  name     meaning
  T    daily    daily temperature
  M    monthly  monthly mean temperature

OPS
  ←            read from the file
  mean[d ∈ m]  mean over d ∈ m

1.0 INGEST
  1.1  load      T ← ?               3 c × 365 d                      ?

2.0 COMPUTE
  2.1  contract  M = mean[d ∈ m](T)  3 c × 365 d → 3 c × 12 m  d → m  ?

TRACK         1.1  2.1
  c      city     ●    ●
  d      day      ●  ↘ m
  m      month    ·    ●

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

- The first line names the spec and its file. `adf7ded8` is the start of the SHA-256 hash of the file. `concept` is the mode: okasa read the spec and no data.
- `DIMS`, `ARRAYS` and `OPS` list the dimensions, the data nodes and the symbols of the steps.
- Each row under `INGEST` and `COMPUTE` is a step: its number, its verb, its formula, its shape before and after, the change of dimensions and the size in bytes. `3 c × 365 d` reads "3 cities by 365 days".
- `TRACK` shows which dimensions each step holds. `↘ m` marks where `d` goes into `m`.

## Figure

A **layout** is a way to draw a flow. `okasa render` uses the layout `lanes` unless you pass `--layout`. `lanes` draws one line, called a lane, for each dimension. The `day` lane ends at the step and the `month` lane starts there. The numbers 3, 365 and 12 are the sizes from the spec. The shapes do not grow with the sizes.

![One line per dimension. The day line ends at the monthly mean and the month line starts there. Synthetic data.](figures/ch1-lanes.svg)

## In Python

You can build the same flow in Python. `flow.to_yaml()` gives it back as a spec. That spec differs from `monthly.yaml` only in `schema_version` and in the dimensions of the output, which okasa infers.

<!-- run -->
```python
import okasa as dt

flow = dt.Flow(
    "Monthly mean temperature in three cities",
    id="monthly",
    subtitle="Synthetic data. Values are illustrative.",
    dimensions={
        "city": {"size": 3},
        "day": {"size": 365, "role": "time"},
        "month": {"size": 12, "role": "time"},
    },
)
daily = flow.data("daily temperature", id="daily", dims=["city", "day"], symbol="T")
mean = flow.op(
    "monthly mean", [daily], id="monthly_mean", contract={"day": "month"}, symbol="mean[d ∈ m]"
)
flow.data("monthly mean temperature", id="monthly", inputs=[mean], symbol="M")
flow.to_svg("monthly.svg")
```

## Key points

- okasa read only the spec. It ran nothing and read no data. This is **concept mode**, and the header says `concept`.
- `T ← ?`: the spec names no file, so okasa prints `?`. okasa prints `?` for anything it does not know. It never guesses.
- The **plan** is the numbered list of steps that okasa reads from the spec. The text view prints the plan and the figure draws it. Each of them is a **view** of the plan.

Next: [weighted mean of ten towns](2-weighted-mean.md).
