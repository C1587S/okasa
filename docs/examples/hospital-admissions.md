# Hospital admissions

Daily admissions of four hospitals, summed into weekly counts of two districts in one step.


The files are in the folder `examples/hospital_admissions/` of the [repository](https://github.com/C1587S/okasa/tree/master/examples/hospital_admissions). Run every command from that folder.
## Data

Four hospitals count their admissions each day for two weeks, from Monday 3 March to Sunday 16 March 2025. The data are synthetic and the values are illustrative. The file `data/admissions.csv` has one row per hospital and day. These are its first two days.

<!-- head: data/admissions.csv 9 -->
```text
date,hospital,admissions
2025-03-03,H1,13
2025-03-03,H2,3
2025-03-03,H3,6
2025-03-03,H4,2
2025-03-04,H1,8
2025-03-04,H2,6
2025-03-04,H3,9
2025-03-04,H4,4
```

The file `data/hospitals.csv` gives the district of each hospital.

<!-- file: data/hospitals.csv -->
```text
hospital,district
H1,A
H2,A
H3,B
H4,B
```

## Spec

The spec `spec.yaml` counts the admissions of each district in each week.

<!-- file: spec.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: hospital_admissions
title: Weekly hospital admissions by district
subtitle: Synthetic data. Values are illustrative.
dimensions:
  hospital: {size: 4, role: spatial, symbol: h}
  day: {size: 14, role: time, symbol: t}
  district: {size: 2, role: spatial, symbol: d}
  week: {size: 2, role: time, symbol: w}
nodes:
  - id: daily
    kind: data
    label: admissions per hospital and day
    symbol: A
    dims: [hospital, day]
  - id: lookup
    kind: data
    label: district of each hospital
    symbol: M
    dims: [hospital, district]
  - id: calendar
    kind: data
    label: week of each day
    symbol: C
    dims: [day, week]
  - id: roll_up
    kind: op
    label: sum per week and district
    symbol: "Σ_{h,t}"
    transform: {contract: {day: week, hospital: district}}
  - id: weekly
    kind: data
    label: admissions per district and week
    symbol: B
    dims: [district, week]
edges:
  - {source: daily, target: roll_up}
  - {source: lookup, target: roll_up, port: weights}
  - {source: calendar, target: roll_up, port: weights}
  - {source: roll_up, target: weekly}
```

- One `contract` maps two dimensions: `day` to `week`, and `hospital` to `district`.
- `M` gives the district of each hospital. `C` gives the week of each day: the first seven days, Monday to Sunday, are week 1.
- The symbols `h`, `t`, `d` and `w` are the short names of the dimensions. The text view uses them.

## Commands

The script `data.py` writes the two data files. The second command prints the text view. The third draws the flow with the layout `lanes`.

<!-- run -->
```bash
python data.py
okasa show spec.yaml --brief
okasa render spec.yaml --layout lanes -o admissions.svg
```

## Text view

<!-- output -->
```text
hospital_admissions spec 0.6 · spec.yaml (535fe1e8) · concept

1.0 INGEST
  1.1  load      A ← ?             4 h × 14 t                         ?
  1.2  load      M ← ?             4 h × 2 d                          ?
  1.3  load      C ← ?             14 t × 2 w                         ?

2.0 COMPUTE
  2.1  contract  B = Σ[h,t] A M C  4 h × 14 t → 2 d × 2 w  h t → d w  ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

The change column prints `h t → d w`: two dimensions go, and two come.

## Figure

The layout `lanes` draws one lane per dimension. The lanes of `hospital` and `day` end at the sum. `district` and `week` enter with `M` and `C`, and become the axes of the result at the sum.

![The lanes of one step. Hospital and day end. District and week enter with M and C and stay in the result. Synthetic data.](figures/hospital-admissions.svg)

## Key points

- A sum keeps the total. The 56 daily counts add up to 346 admissions, and so do the four weekly counts.
- District A had 104 admissions in week 1 and 112 in week 2. District B had 66 and 64.
- Each day is in one week and each hospital is in one district. So the two contractions can run in either order and give the same counts.
