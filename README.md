<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/C1587S/okasa/master/docs/assets/brand/logo-dark.svg">
    <img alt="okasa" src="https://raw.githubusercontent.com/C1587S/okasa/master/docs/assets/brand/logo-light.svg" width="360">
  </picture>
</p>

> *okasa*: "truth" in Muisca  
> *Sis gue okasa*: "This is the truth"  
> *Fes wa okasa?*: "What is the truth?"

Like its name, okasa is about the truth of a result: where it came from, how it was made, and what is still unknown. You describe your computation once, in a short YAML file called a spec. okasa prints it as text or draws it as a figure, checks the steps on toy numbers, and records the plan inside the files your run makes. okasa does not run your pipeline. Tools like Snakemake do that. okasa explains what happens to the data inside each step, whether the computation runs on a laptop or as Slurm jobs on a cluster, and keeps each run's job ids, times and inputs with its outputs.

## Install

```bash
pip install okasa
pip install "okasa[all]"
```

The first command installs the core. The second installs every extra. okasa needs Python 3.10 or later. See [Install](https://c1587s.github.io/okasa/install.html) for each extra.

To develop okasa, clone the repository and install it with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/C1587S/okasa && cd okasa
uv sync --all-extras
```

## Quickstart

Save this spec as `monthly.yaml`. It describes daily temperature for three cities, reduced to monthly means. It is chapter 1 of the [tutorial](https://c1587s.github.io/okasa/tutorial/index.html).

```yaml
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
  - {id: daily, kind: data, label: daily temperature, symbol: T, dims: [city, day]}
  - {id: monthly_mean, kind: op, label: monthly mean, symbol: "mean[d ∈ m]",
     transform: {contract: {day: month}}}
  - {id: monthly, kind: data, label: monthly mean temperature, symbol: M, dims: [city, month]}
edges:
  - {source: daily, target: monthly_mean}
  - {source: monthly_mean, target: monthly}
```

The first command prints the spec as text. The second draws it as an SVG file.

```bash
okasa show monthly.yaml
okasa render monthly.yaml -o monthly.svg
```

## Documentation

The documentation is at https://c1587s.github.io/okasa.

- [Tutorial](https://c1587s.github.io/okasa/tutorial/index.html): seven short chapters on small synthetic data.
- [Examples](https://c1587s.github.io/okasa/examples/grid-regions.html): three small examples, each with one new idea.
- [Gallery](https://c1587s.github.io/okasa/gallery/index.html): one figure for each layout.
- [Reference](https://c1587s.github.io/okasa/reference/cli.html): the commands, the spec format and the plan format.
- [Adapters](https://c1587s.github.io/okasa/adapters.html), [contributing](https://github.com/C1587S/okasa/blob/master/CONTRIBUTING.md) and [changelog](https://github.com/C1587S/okasa/blob/master/CHANGELOG.md).

Every example in the documentation uses synthetic values, and says so.
