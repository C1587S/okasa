# 4. Stations left out of a join

You will learn to state what a step leaves out, so that the text view and every figure show it.

## Data

July temperature for twelve weather stations, averaged into two regions through a lookup table. The file `data/stations.csv` holds the mean July temperature of each station. The file `data/station_regions.csv` says which region each station is in. The numbers are synthetic and the values are illustrative.

Two stations, `s11` and `s12`, are not in the lookup table, so they have no region.

<!-- head: data/station_regions.csv 4 -->
```text
station,region
s01,north
s02,north
s03,north
```

## Code that loses them

A common way to get the mean of each region is to join the two tables and group by region. This code does it with pandas.

<!-- run -->
```python
import pandas as pd

readings = pd.read_csv("data/stations.csv")
lookup = pd.read_csv("data/station_regions.csv")
joined = readings.merge(lookup, on="station", how="left")
print(joined.groupby("region").july_mean_c.mean())
print(joined.region.isna().sum(), "of", len(joined), "stations have no region")
```

<!-- output -->
```text
region
north    20.0
south    25.0
Name: july_mean_c, dtype: float64
2 of 12 stations have no region
```

The means look complete, but they are not. `groupby` has `dropna=True` by default, so pandas leaves out the rows that have no region. It gives no warning. The code can count the 2 stations. okasa reads no values, so you write that number in the spec.

## Spec

The spec `stations.yaml` computes the mean July temperature of each region from its stations. The block `meta.plan.coverage` states what the step leaves out.

<!-- file: stations.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: stations
title: July temperature from stations to regions
subtitle: Synthetic data. Values are illustrative.
dimensions:
  station: {size: 12}
  region: {size: 2}
meta:
  plan:
    coverage:
      - step: region_mean
        dim: station
        noun: stations
        total: 12
        left_out:
          - {count: 2, reason: no region in the lookup table}
nodes:
  - id: readings
    kind: data
    label: mean July temperature per station
    symbol: X
    dims: [station]
  - id: lookup
    kind: data
    label: region of each station
    symbol: M
    dims: [station, region]
  - id: region_mean
    kind: op
    label: region mean
    symbol: "mean[s ∈ r]"
    transform: {contract: {station: region}}
  - id: regional
    kind: data
    label: mean July temperature per region
    symbol: Y
    dims: [region]
edges:
  - {source: readings, target: region_mean}
  - {source: lookup, target: region_mean}
  - {source: region_mean, target: regional}
```

- **Coverage** is the share of the input that reaches the output. In this spec 10 of 12 stations **arrive** and 2 are **left out**.
- `meta.plan` holds what you state by hand about the plan.
- An entry names the step (`step`), the dimension that is counted (`dim`), the `total`, and the stations left out with a `count` and a `reason`. The `noun` is the word the views use for the count.
- The spec gives `M` all 12 stations of `X`, but the lookup table lists only 10 of them. That is the point of this chapter.

## Commands

The first command prints the text view. The second draws the plan with the layout `sankey`.

<!-- run -->
```bash
okasa show stations.yaml --brief
okasa render stations.yaml --layout sankey -o stations.svg
```

## Text view

<!-- output -->
```text
stations spec 0.6 · stations.yaml (940d839c) · concept

1.0 INGEST
  1.1  load      X ← ?                  12 s                     ?
  1.2  load      M ← ?                  12 s × 2 r               ?

2.0 COMPUTE
  2.1  contract  Y = mean[s ∈ r](X, M)  12 s × 2 r → 2 r  s → r  ?

COVERAGE  stated in the spec. okasa did not measure it
  step             counts   total  arrive  left out  reason
  2.1 region mean  station     12      10         2  no region in the lookup table

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

The section `COVERAGE` follows the steps. It says that the spec stated the numbers and that okasa did not measure them. It gives the total, how many arrive, how many are left out and why.

The command `okasa methods` writes the plan as a paragraph for the methods section of a paper. It states the coverage too.

<!-- run -->
```bash
okasa methods stations.yaml
```

<!-- output -->
```text
This paragraph describes a run of stations (spec 0.6) as the spec file stations.yaml states it. okasa 1.0.0 wrote it in concept mode from that file alone, without reading the input files, so the text states no sizes. The run reads the mean July temperature per station with the dimensions station, and the region of each station with the dimensions station and region. It first averages the stations of each region (Y = mean[s ∈ r](X, M)). The spec states that 2 of the 12 stations are left out at the region mean, for the reason “no region in the lookup table”. okasa did not measure this. The spec file is identified by the first 12 characters of its SHA-256 hash, 940d839ce661.
```

## Figure

The layout `sankey` draws each array as a band. The spec declares no dtype, the type of the values, so okasa knows no size in bytes. So every band has the same width, except the band that the coverage splits. The band of `X` is wider, so that the split can be seen. At step 2.1, a thin band of 2/12 of it leaves the flow and ends in a bar: "2 of 12 stations left out". The band of `Y` that continues is 10/12 wide.

![A sankey. Two bands enter step 2.1. One band of 10 twelfths leaves it as the regional mean. A thin band of 2 twelfths ends in a bar: 2 of 12 stations left out, no region in the lookup table. Synthetic data. Values are illustrative.](figures/ch4-sankey.svg)

## Key points

- The text view, the methods paragraph and every figure show the coverage. A figure with no room for a split prints one line under its title.
- okasa does not say how much the means would change. It says how many stations did not arrive, and why.
- okasa did not count the stations. You did, and the views say so.

Next: [monthly means on Slurm](5-slurm.md).
