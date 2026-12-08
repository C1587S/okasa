# Household survey

Household size from a survey of eight households, averaged per district with expansion factors, as in the weighted mean of [chapter 2](../tutorial/2-weighted-mean.md).


The files are in the folder `examples/household_survey/` of the [repository](https://github.com/C1587S/okasa/tree/master/examples/household_survey). Run every command from that folder.
## Data

A survey visits eight households in two districts, A and B. Each household says how many people live in it. Each household also has an **expansion factor**: the number of households in the district that it stands for, itself included. The data are synthetic and the values are illustrative.

<!-- file: data/households.csv -->
```text
household,district,people,factor
h1,A,3,100
h2,A,6,50
h3,A,3,50
h4,A,1,300
h5,B,1,100
h6,B,2,50
h7,B,1,150
h8,B,6,200
```

## Spec

The spec `spec.yaml` computes the mean number of people per household in each district. It has the same steps as `towns.yaml` in chapter 2. Only the labels and the sizes change.

<!-- file: spec.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: household_survey
title: People per household by district, weighted by the expansion factor
subtitle: Synthetic data. Values are illustrative.
dimensions:
  household: {size: 8}
  district: {size: 2}
nodes:
  - id: people
    kind: data
    label: people per household
    symbol: X
    dims: [household]
  - id: factor
    kind: data
    label: expansion factor per household
    symbol: W
    dims: [household]
  - id: membership
    kind: data
    label: district of each household
    symbol: M
    dims: [household, district]
  - id: weigh
    kind: op
    label: multiply by the factor
    symbol: X · W
  - id: weighted
    kind: data
    label: people the household stands for
    symbol: Z
    dims: [household]
  - id: sum_z
    kind: op
    label: sum Z over the households
    symbol: Σ_h
    transform: {contract: {household: district}}
  - id: sum_w
    kind: op
    label: sum W over the households
    symbol: Σ_h
    transform: {contract: {household: district}}
  - id: total_z
    kind: data
    label: estimated people per district
    symbol: S
    dims: [district]
  - id: total_w
    kind: data
    label: estimated households per district
    symbol: N
    dims: [district]
  - id: divide
    kind: op
    label: divide by the households
    symbol: S / N
  - id: mean
    kind: data
    label: people per household, per district
    symbol: Y
    dims: [district]
edges:
  - {source: people, target: weigh}
  - {source: factor, target: weigh}
  - {source: weigh, target: weighted}
  - {source: weighted, target: sum_z}
  - {source: membership, target: sum_z}
  - {source: sum_z, target: total_z}
  - {source: factor, target: sum_w}
  - {source: membership, target: sum_w}
  - {source: sum_w, target: total_w}
  - {source: total_z, target: divide}
  - {source: total_w, target: divide}
  - {source: divide, target: mean}
```

- `W` is the expansion factor. `X · W` is the number of people that a household stands for.
- `S` and `N` are estimates of totals: the people and the households of each district.

## Commands

The script `data.py` writes `data/households.csv` and `worked.yaml`, the same steps on the values of the survey. okasa checks every value in it.

<!-- run -->
```bash
python data.py
okasa show spec.yaml --brief
okasa render worked.yaml -o survey.svg
```

## Text view

<!-- output -->
```text
household_survey spec 0.6 · spec.yaml (a41224d1) · concept

1.0 INGEST
  1.1  load      X ← ?       8 h                     ?
  1.2  load      W ← ?       8 h                     ?
  1.3  load      M ← ?       8 h × 2 d               ?

2.0 COMPUTE
  2.1  map       Z = X · W   8 h              =      ?
  2.2  contract  N = Σh W M  8 h × 2 d → 2 d  h → d  ?
  2.3  contract  S = Σh Z M  8 h × 2 d → 2 d  h → d  ?
  2.4  map       Y = S / N   2 d              =      ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

## Figure

![Seven arrays with toy values. The weighted mean is 2.1 people per household in district A and 3.1 in district B. Synthetic data. Values are illustrative.](figures/household-survey.svg)

## Key points

- District A has an estimated 1050 people in 500 households, so the mean is 1050 / 500 = 2.1. District B has 1550 people in 500 households, so the mean is 3.1.
- A plain mean of the answers gives 3.25 for district A and 2.5 for district B. It ranks the districts the other way round.
- Household `h4` has one person and stands for 300 of the 500 households of district A. So it pulls the weighted mean of district A down.
