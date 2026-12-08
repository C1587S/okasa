# Vocabulary

This page lists the 63 concepts that name what a node is, and shows how to set one.

## Type a node

```yaml
nodes:
  - id: grid
    label: Basis grid
    dims: [lat, lon]
    concept: raster
```

```python
import okasa as dt

flow = dt.Flow("Concept demo")
flow.data("grid", dims=["lat", "lon"], concept="raster")
```

A concept is a short id such as `raster` or `contract`. It names what a node is and chooses its default [icon](icons.md). A concept id uses lower case letters, digits and `-`, and starts with a letter or a digit (`[a-z0-9][a-z0-9-]*`).

## Infer a concept

A node without `concept` gets one by a fixed rule. The first match wins.

| Node | Rule |
| --- | --- |
| Operation | `contract` set: `contract`. A list of quantiles: `statistic`. `reduce`: `reduce`. `select`: `select`. Only `rename`: `rename` |
| Data | Format `parquet` or `csv`: `table`. `zarr`, `nc` or `h5`: `array-store`. `tif`: `raster`. `shp`: `vector`. `toml`, `yaml` or `json`: `config` |
| Data | Glyph `matrix` with a `normalization`: `sparse-matrix` |
| External | None |

- Other spellings of a format work: `netcdf` is `nc`, `geotiff` is `tif`, `hdf5` is `h5`.
- An id also matches by alias or format. `discounting` gives `discount`. `parquet` gives `table`.
- Set `concept` to override the rule.

## Unknown id

An unknown concept gives a warning. The node is drawn without it. The message names the node, suggests close ids and lists the vocabulary.

```python
flow = dt.Flow("Concept demo")
flow.data("grid", dims=["lat", "lon"], concept="rastr")
[issue.message for issue in flow.model().issues]
```

```text
["node 'grid': concept 'rastr' is not in the vocabulary and is ignored. Did you mean 'raster', 'array-store', 'draws'? Concepts: raster, vector, table, ..."]
```

The text is cut here. Because this is a warning and not an error, a newer spec with a new id still draws in an older okasa.

## All 63 ids

Each built-in pack draws every id. The `Formats` column lists the file formats that infer the concept.

<!-- generated: vocab -->
### Data (15)

| Id | Meaning | Aliases | Formats |
| --- | --- | --- | --- |
| `raster` | values on a regular grid |  | `tif` |
| `vector` | vector geometry, polygons | `vector-polygons` | `shp` |
| `table` | rows and columns |  | `parquet`, `csv` |
| `array-store` | chunked N-d array store |  | `zarr`, `nc`, `h5` |
| `sparse-matrix` | sparse matrix, also weights |  |  |
| `time-series` | values along time | `discount-factors` |  |
| `ensemble` | ensemble members or samples |  |  |
| `distribution` | distribution or summary statistics |  |  |
| `model` | fitted model or coefficients |  |  |
| `curve` | curve or function |  |  |
| `config` | configuration file | `constant` | `toml`, `yaml`, `json` |
| `manifest` | manifest or provenance record |  |  |
| `script` | script or code |  |  |
| `archive` | archive or external service | `file-tree` |  |
| `document` | document or figure |  |  |

### Operation (19)

| Id | Meaning | Aliases | Formats |
| --- | --- | --- | --- |
| `load` | load or fetch |  |  |
| `select` | select or subset |  |  |
| `rename` | rename or relabel |  |  |
| `join` | join or align |  |  |
| `intersect` | intersect or overlay |  |  |
| `regrid` | regrid or reproject |  |  |
| `contract` | weighted sum over an axis |  |  |
| `reduce` | mean or sum over an axis |  |  |
| `statistic` | quantile, certainty equivalent |  |  |
| `resample` | resample in time |  |  |
| `transform` | elementwise transform |  |  |
| `clip` | clip or cap at a bound | `cap`, `clamp`, `winsorize`, `censor` |  |
| `fit` | fit or estimate |  |  |
| `simulate` | simulate or project | `extrapolate` |  |
| `difference` | difference, pulse minus control |  |  |
| `discount` | discount and integrate | `discounting` |  |
| `validate` | validate or check |  |  |
| `write` | write or serialize |  |  |
| `publish` | publish |  |  |

### Domain (29)

| Id | Meaning | Aliases | Formats |
| --- | --- | --- | --- |
| `impact-regions` | impact regions, source geography |  |  |
| `admin-units` | administrative units, target geography |  |  |
| `basis-raster` | population or area basis raster |  |  |
| `fragments` | intersection fragments of sources and targets |  |  |
| `weights-per-source` | weights that sum to 1 for each source |  |  |
| `weights-per-destination` | weights that sum to 1 for each target |  |  |
| `draws` | Monte Carlo draws or batches |  |  |
| `gcm-ensemble` | climate model ensemble |  |  |
| `scenarios` | scenarios (RCP, SSP, IAM) |  |  |
| `years` | years |  |  |
| `time-window` | time window |  |  |
| `warming-levels` | warming levels |  |  |
| `quantiles` | quantiles |  |  |
| `mean` | mean |  |  |
| `model-weights` | SMME model weights |  |  |
| `cli-stage` | CLI command or pipeline stage |  |  |
| `sector-damages` | sector damages |  |  |
| `econ-vars` | GDP, population, GDP per capita | `consumption` |  |
| `certainty-equivalent` | certainty equivalent |  |  |
| `recipe` | recipe |  |  |
| `recipe-adding-up` | recipe, adding-up |  |  |
| `recipe-risk-aversion` | recipe, risk aversion |  |  |
| `recipe-equity` | recipe, equity |  |  |
| `damage-function` | damage function |  |  |
| `gmst` | global mean surface temperature |  |  |
| `gmsl` | global mean sea level |  |  |
| `climate-pulse` | FaIR climate pulse and control |  |  |
| `marginal-damages` | marginal damages |  |  |
| `scc` | social cost of carbon |  |  |
<!-- /generated -->

Read next: [icon packs](icons.md) and [spec format](reference/spec.md).
