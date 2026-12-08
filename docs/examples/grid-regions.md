# Grid to regions

Temperature on a 4 × 4 grid, averaged into two regions whose border cuts two cells in half.


The files are in the folder `examples/grid_regions/` of the [repository](https://github.com/C1587S/okasa/tree/master/examples/grid_regions). Run every command from that folder.
## Data

A 4 × 4 grid holds one temperature per cell, in degrees Celsius. The data are synthetic and the values are illustrative. Rows run from north (`r1`) to south (`r4`), and columns from west (`c1`) to east (`c4`). The file is `data/temperature.csv`.

| | c1 | c2 | c3 | c4 |
| --- | ---: | ---: | ---: | ---: |
| r1 | 12 | 14 | 17 | 20 |
| r2 | 13 | 16 | 18 | 21 |
| r3 | 13 | 14 | 15 | 17 |
| r4 | 15 | 16 | 19 | 20 |

Two regions cover the grid, west and east. In rows `r1` and `r2` the border runs between `c2` and `c3`. In rows `r3` and `r4` it runs through the middle of `c2`, so those two cells are cut in half. The file `data/shares.csv` gives the share of each cell that lies in each region. This is the share in the west region. The east region holds the rest.

| | c1 | c2 | c3 | c4 |
| --- | ---: | ---: | ---: | ---: |
| r1 | 1 | 1 | 0 | 0 |
| r2 | 1 | 1 | 0 | 0 |
| r3 | 1 | 0.5 | 0 | 0 |
| r4 | 1 | 0.5 | 0 | 0 |

## Spec

The spec `spec.yaml` computes the mean temperature of each region. Each cell counts by the share of its area inside the region.

<!-- file: spec.yaml -->
```yaml
# Synthetic data. Values are illustrative.
schema_version: "0.6"
kind: flow
id: grid_regions
title: Mean temperature of two regions from a 4 × 4 grid
subtitle: Synthetic data. Values are illustrative.
dimensions:
  cell: {size: 16, role: spatial}
  region: {size: 2, role: spatial}
nodes:
  - id: temperature
    kind: data
    label: temperature per grid cell
    symbol: X
    dims: [cell]
  - id: share
    kind: data
    label: share of each cell in each region
    symbol: W
    dims: [cell, region]
  - id: sum_xw
    kind: op
    label: sum X times W over the cells
    symbol: Σ_c
    transform: {contract: {cell: region}, overlap: true}
  - id: total
    kind: data
    label: sum of X times W per region
    symbol: S
    dims: [region]
  - id: sum_w
    kind: op
    label: sum W over the cells
    symbol: Σ_c
    transform: {reduce: [cell]}
  - id: area
    kind: data
    label: area of each region, in cells
    symbol: A
    dims: [region]
  - id: divide
    kind: op
    label: divide by the area
    symbol: S / A
  - id: regional
    kind: data
    label: mean temperature per region
    symbol: Y
    dims: [region]
edges:
  - {source: temperature, target: sum_xw}
  - {source: share, target: sum_xw, port: weights}
  - {source: sum_xw, target: total}
  - {source: share, target: sum_w}
  - {source: sum_w, target: area}
  - {source: total, target: divide}
  - {source: area, target: divide}
  - {source: divide, target: regional}
```

- `W` has one row per cell and one column per region. The two shares of a cell add up to 1.
- `overlap: true` says that one cell may count in two regions. Without it, a contraction sends each cell to one region only.
- `A` is the area of each region, counted in cells. The mean divides by it, not by the number of cells the region touches.
- All cells have the same area here. On a latitude and longitude grid, cells shrink toward the poles. There each cell weighs its share times its area.

## Commands

The script `data.py` writes the two data files and `worked.yaml`, the same steps on the values of the grid. The second command prints the text view of the flow. The third draws the worked example. okasa checks every value in it.

<!-- run -->
```bash
python data.py
okasa show spec.yaml --brief
okasa render worked.yaml -o grid.svg
```

## Text view

<!-- output -->
```text
grid_regions spec 0.6 · spec.yaml (6033bed4) · concept

1.0 INGEST
  1.1  load      X ← ?       16 c                                  ?
  1.2  load      W ← ?       16 c × 2 r                            ?

2.0 COMPUTE
  2.1  contract  S = Σc X W  16 c × 2 r → 2 r  c → r, overlapping  ?
  2.2  reduce    A = Σc W    16 c × 2 r → 2 r  c → ∅               ?
  2.3  map       Y = S / A   2 r               =                   ?

Concept: no data file was read. Sizes come from the spec and are ? where it states none. Bytes are ? unless a data node declares a dtype. ● marks a dimension a step holds.
```

The first sum prints `c → r, overlapping`: the cells go into the regions, and a cut cell goes into both.

## Figure

`W` is drawn as two grids, one for each region. The two cut cells hold 0.5 in both. The sums run one dimension at a time, first over the columns and then over the rows.

![Eight arrays with toy values. The mean temperature is 14 in the west and 18 in the east. Synthetic data. Values are illustrative.](figures/grid-regions.svg)

## Key points

- The west region holds six whole cells and two halves, so its area is 7 cells. The east region holds 9. Together they make the 16 cells of the grid.
- The sum of the west is 12 + 13 + 13 + 15 + 14 + 16 for the whole cells, plus 7 and 8, the halves of `r3 c2` (14) and `r4 c2` (16). That is 98, and 98 / 7 = 14. The sum of the east is 162, and 162 / 9 = 18.
- If the cut cells counted in full in both regions, the two regions would hold 18 cells of area, not 16.
