# Changelog

This file follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [Semantic Versioning](https://semver.org/) and the [stability policy](docs/reference/stability.md).

## [1.0.0] - unreleased

The first stable version. It freezes the public API and the plan format. Outputs stamped by pre-1.0 development versions must be stamped again.

### Added

- A public API, defined by the `__all__` of the listed modules, and a [stability policy](docs/reference/stability.md). Surfaces that are not ready to freeze warn once with `okasa.ExperimentalWarning`.
- Plan format 1 (`okasa.plan`), with the JSON Schema `urn:x-okasa:plan:1`. A plan of another format or version is refused.
- Layouts, themes, icon packs, math notation, an interactive viewer, export to SVG, PNG, PDF, Excalidraw, Mermaid and DOT, and a text view, a methods paragraph and W3C PROV for a plan.
- Adapters that read the config of `cil_regionalization` and of DSCIM, and a guide to write your own.
- The okasa mark, the wordmark and their lockups, in `docs/assets/brand/`.
- `okasa --version` and a bare `okasa` print the block toad on a terminal. Piped output is unchanged.
- An experimental layout, `rupestre`: a computation painted as a frieze.
- `LICENSE` (Apache-2.0), `NOTICE`, `THIRD_PARTY_NOTICES.md` and `CITATION.cff`.
- `okasa annotate --retry` and `--retry-of TASK` add a job that ran tasks of a step again. It is stored as `slurm.retries` and shown in the RUN section, `slurm-sequence`, `slurm-states`, `timeline` and `hpc-plan`.
- `Output.dims_unknown` in the plan: the text view prints `?` for the shape and the change of an array with no listed dimensions.
- `needs` and `orphans` count the `storage.path` of an intermediate data node of a spec as a derived file.
- The experimental reader of `cil_regionalization` manifests and dry runs follows a draft schema, named `draft` until the library publishes its own. Each step has a stable `id`, and the document lists `order_constraints`: pairs of step ids whose order must stay, each with its reason. The text view, the figures, `okasa diff` and the methods paragraph quote that reason. A pair with no constraint is not stated and is never drawn as commuting. The old fields `commutes_with_next`, `commutes_if` and `commutes_with_earlier` are gone.
