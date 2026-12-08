# 7. Steps that nobody described

You will learn how okasa marks a step that nobody described, and why it never draws that step as understood.

## Data

Daily temperature for three cities, cleaned by a step that nobody described and then reduced to monthly means. The data is that of chapter 1. The numbers are synthetic and the values are illustrative. The cleaning script may remove readings, and the spec does not say which.

## Principle

okasa draws what you state. When a step is not described, okasa marks it, and every view says that the plan is incomplete. It never fills the hole with a guess. A figure that looks complete must be complete.

## Spec

The spec `unknown.yaml` computes the monthly means of chapter 1, with a cleaning step first.

<!-- file: unknown.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: unknown
title: Monthly mean temperature, with a step nobody described
subtitle: Synthetic data. Values are illustrative.
dimensions:
  city: {size: 3}
  day: {size: 365, role: time}
  month: {size: 12, role: time}
meta:
  plan:
    complete: false
    gaps:
      - step: clean
        kind: unknown-op
        text: The cleaning script is not described. okasa does not know which readings it removes.
nodes:
  - id: daily
    kind: data
    label: daily temperature
    symbol: T
    dims: [city, day]
  - id: clean
    kind: op
    label: clean the readings
    transform: {unknown: true}
  - id: cleaned
    kind: data
    label: cleaned daily temperature
    symbol: C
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
  - {source: daily, target: clean}
  - {source: clean, target: cleaned}
  - {source: cleaned, target: monthly_mean}
  - {source: monthly_mean, target: monthly}
```

- `transform: {unknown: true}` says that you do not know what the step does to the dimensions. The array `cleaned` lists no `dims` for the same reason.
- A **gap** is a part of the run that the plan does not describe. `meta.plan.gaps` lists the gaps. Each gap names a step and says why. `complete: false` says that the plan is not complete.

## Commands

The first command prints the steps. The second draws the flow with the layout `lanes`.

<!-- run -->
```bash
okasa show unknown.yaml --brief
okasa render unknown.yaml --layout lanes -o unknown.svg
```

## Text view

<!-- output -->
```text
unknown spec 0.6 · unknown.yaml (e5ab2e74) · concept · incomplete, 1 gap

GAPS
  Incomplete: the plan has 1 gap. A figure marks them.
  unknown operation · 2.1 clean the readings: The cleaning script is not described. okasa does not know which readings it removes.

1.0 INGEST
  1.1  load      T ← ?               3 c × 365 d         ?

2.0 COMPUTE
  2.1  ?         C = clean(T)        3 c × 365 d → ?  ?  ?
  2.2  contract  M = mean[d ∈ m](C)  ? → 3 c × 12 m   ?  ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

- The header says `incomplete, 1 gap`. The section `GAPS` gives the text of the gap.
- The cleaning step prints `3 c × 365 d → ?`. okasa does not say what it leaves. The next step starts from `?`, because it cannot know the size of its input.
- The cleaning step prints the verb `?`, because the spec says nothing of what it does. The monthly mean prints `contract`, because the spec states that contraction, even though its input is unknown.

## Figure

The layout `lanes` is the same as in chapter 1. The reader sees the same flow with a hole in it. A banner says **INCOMPLETE** and gives the gap text. The cleaning step is dashed and says that its change of dimensions is not described. The monthly mean is dashed too, because its input is in doubt. It still states `day → month`, as the spec does. The array `C` says "dimensions not listed".

![The lanes of chapter 1 with a banner that says INCOMPLETE. The cleaning step is dashed and says that the change of dimensions is not described. The monthly mean is dashed and states day → month, with its input dimensions not listed. The cleaned array says dimensions not listed. Synthetic data.](figures/ch7-lanes.svg)

## Key points

- With a gap, every view says that the plan is incomplete. The text view says `incomplete, 1 gap`, the methods paragraph says "The plan is not complete", every figure says INCOMPLETE, and `okasa needs` prints `INCOMPLETE LIST`.
- okasa finds an undescribed step even without `meta.plan`. The plan is then incomplete, and its gap reads "The spec does not say what this step does to the dimensions." Your own gap says why.
- When every step is described, write `meta.plan: {complete: true}`. The header then says `complete`, and the methods paragraph says "The plan states every step the run takes."
- A plan that describes every step but does not say `complete`, as in chapter 6, says that completeness is not stated.

That is the end of the tutorial. The three [examples](../examples/grid-regions.md) each add one idea. The [gallery](../gallery/index.md) shows more layouts, and the [layouts page](../layouts.md) lists them all.
