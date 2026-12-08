# okasa

> *okasa*: "truth" in Muisca  
> *Sis gue okasa*: "This is the truth"  
> *Fes wa okasa?*: "What is the truth?"

Like its name, okasa is about the truth of a result: where it came from, how it was made, and what is still unknown. You describe your computation once, in a short YAML file called a spec. okasa prints it as text or draws it as a figure, checks the steps on toy numbers, and records the plan inside the files your run makes. okasa does not run your pipeline. Tools like Snakemake do that. okasa explains what happens to the data inside each step, whether the computation runs on a laptop or as Slurm jobs on a cluster, and keeps each run's job ids, times and inputs with its outputs.

## Install

```bash
pip install okasa
pip install "okasa[all]"
```

The first command installs the core. The second installs every extra. okasa needs Python 3.10 or later. See [Install](install.md) for each extra.

## Documentation

- [Tutorial](tutorial/index.md): seven short chapters on small synthetic data.
- [Examples](examples/grid-regions.md): three small examples, each with one new idea.
- [Gallery](gallery/index.md): one figure for each layout.
- [Reference](reference/cli.md): the commands, the spec format and the plan format.
