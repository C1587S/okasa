# Adapters

An adapter lets okasa draw the run of a research tool from the config of that tool. The adapters read files and run nothing. `okasa adapters` lists them. `okasa plan CONFIG --adapter NAME` draws the plan of a config.

## cil_regionalization

It reads the Monte Carlo pipeline TOML of cil_regionalization. A call file named `<config stem>.call.yaml` beside the config selects the run.

## DSCIM

It reads the run YAML of DSCIM. A call file named `<config stem>.call.yaml` beside the config selects the run.

## GeoClaw

okasa has no GeoClaw adapter. A spec written by hand can describe a GeoClaw run.

See [write an adapter](write-an-adapter.md) and the [plan format](reference/plan-format.md).
