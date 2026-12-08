# Tutorial

This tutorial teaches okasa in seven short chapters on small synthetic data. You need to know Python. You do not need to know okasa.

## Data

The chapters use four small sets of records:

- daily temperatures of three cities,
- July means of ten towns in two regions,
- yearly hot days from five climate models,
- July means of twelve weather stations.

Each chapter describes one computation on these records. You write down the data, the steps and what each step does to the dimensions. okasa then prints the computation as text, draws it, checks toy numbers, writes the plan into the output files and reads Slurm records. okasa describes a computation. It never runs one.

Every number in the tutorial is synthetic. Every page says so in its data section. Every spec and every figure says that its values are illustrative.

## Install

Install okasa with every extra. See [Install](../install.md) for each extra.

<!-- not run: installs packages -->
```bash
pip install "okasa[all]"
okasa --version
```

## Working folder

The files of the tutorial are in the folder `docs/tutorial/` of the [repository](https://github.com/C1587S/okasa/tree/master/docs/tutorial). Download that folder and run every command from it. It holds the specs, the scripts and the synthetic data of every chapter. So the paths in the commands are short, for example `monthly.yaml` and `data/daily.csv`.

The script `data.py` made the files in `data/` and `scratch/`. Run `python data.py` to make them again. It writes the same bytes every time.

## Chapters

1. [Monthly means of three cities](1-monthly-means.md). Describe a computation as a spec, read it as text and draw it.
2. [Weighted mean of ten towns](2-weighted-mean.md). Draw a weighted mean and let okasa check toy numbers.
3. [Order of two steps](3-order.md). See that the order of two steps can change the answer.
4. [Stations left out of a join](4-stations-left-out.md). State what a step leaves out.
5. [Monthly means on Slurm](5-slurm.md). Describe jobs and attach what Slurm recorded.
6. [Source of a file](6-source-of-a-file.md). Ask a file where it came from.
7. [Steps that nobody described](7-steps-nobody-described.md). See how okasa marks a step that nobody described.

Each chapter has the same parts: what you will learn, the data, a spec or code, the commands with their real output, one figure and the key points.
