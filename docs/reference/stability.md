# Stability

This page states what okasa 1.x keeps stable and what it may change.

## Versions

okasa follows [Semantic Versioning](https://semver.org/).

| Release | May do |
| --- | --- |
| Patch, 1.0.x | Fix defects. A figure or a text view changes only to fix a defect |
| Minor, 1.x | Add names, commands, flags and fields. Change figures and wording. Change experimental surfaces |
| Major, 2.0 | Remove or change what this page freezes |

Within one version, output is deterministic: the same input gives the same bytes.

## Frozen in 1.0

A frozen part keeps working the same way in every 1.x release.

**Python.** A name is public when it is in the `__all__` of one of these modules:

- `okasa`
- `okasa.spec`, `okasa.semantics`
- `okasa.layouts`, `okasa.scene`, `okasa.glyphs`, `okasa.backends`, `okasa.testing`
- `okasa.themes`, `okasa.icons`, `okasa.nodetypes`
- `okasa.adapters`, `okasa.provenance`
- `okasa.data`, `okasa.widget`

Methods, attributes and fields of a public class are public unless their name starts with `_`.

**Command line.** Every command, flag and documented exit code, except `gallery`. The values a flag accepts, and the names of the built-in layouts, themes, presets, icon packs, glyphs and adapters. Errors go to standard error with the prefix `okasa: `.

**Files and formats.**

| What | Frozen value |
| --- | --- |
| Plan | format `okasa.plan` 1, schema `urn:x-okasa:plan:1` ([plan format](plan-format.md)) |
| Needs report | format `okasa.needs` 1, schema `urn:x-okasa:needs:1` |
| Stamps | `okasa_plan` in Zarr, NetCDF, Parquet and pandas. `<metadata id="okasa-plan">` in SVG. `<file>.plan.json` beside other files. The CF `history` line |
| PROV | prefix `okasa` for `urn:x-okasa:ns#`, and the `file`, `array`, `step`, `software` and `run` prefixes |
| RO-Crate | the software entity `#okasa` |
| Spec | every `schema_version` this build reads, `0.1`, `0.2`, `0.3`, `0.5` and `0.6`, reads and means the same |
| View state | the JSON of version 0.3 in links, pages and the widget, and a state without a version as 0.2 |
| Icon packs | `pack.yaml` format 1 |
| Themes | a theme file that loads in 1.0 loads in 1.x |

A plan of another format or version is refused.

A JSON output is frozen only when it has a format name and a schema `$id`. The JSON of `diff`, `inspect`, `layouts` and `adapters` is not frozen.

**Plugins.** The entry-point groups `okasa.layouts`, `okasa.icon_packs`, `okasa.glyphs`, `okasa.adapters` and `okasa.node_types`, and the base classes and decorators they use.

**Settings.** The variable `OKASA_SITES`. The site files `okasa.sites.toml` and `~/.config/okasa/sites.toml`, their keys and their lookup order.

## Not frozen in 1.0

- Pixels and bytes of figures and exports. Layout geometry, colours, fonts and wrapping.
- Ids and classes inside SVG output.
- The wording of figures, text views and messages. This includes the methods paragraph. A change of its wording is listed in the changelog.
- The viewer, its look and its controls. The view payload and its schema, `okasa schema --kind view`.
- Every module not listed above, and every name that starts with `_`. Their docstrings say they are internal.
- Experimental surfaces.

## Experimental surfaces

An experimental surface is a part of okasa that is not frozen yet. It warns once per process, at its first use, with `okasa.ExperimentalWarning`. The CLI prints `okasa: experimental: <text>` on standard error. It may change or be removed in any minor release.

| Surface | Why |
| --- | --- |
| Reading run documents: `okasa.adapters.cil_documents`, `okasa.adapters.contracts`, the document hooks of `Adapter`, `detect_document`, any command on a manifest or a dry run, `okasa schema --kind cil-manifest` and `cil-dryrun` | cil_regionalization has not published the document format they read |
| The worked-example kind: `okasa.WorkedExample`, `okasa.worked`, the layout `worked-example`, `okasa schema --kind worked-example` | Its format is not settled |
| The layout `rupestre`: its look, glyphs and options | A new design |
| Trace motion in the viewer | The viewer is not frozen. No warning |

The plan format stays frozen, including the fields that only a run document fills.

To silence the warning:

```python
import warnings

import okasa

warnings.filterwarnings("ignore", category=okasa.ExperimentalWarning)
```

An experimental surface can become frozen in a minor release. Then the warning stops, the changelog says so, and this page lists it as frozen.

## Deprecation

A frozen name, command, flag or key is removed only in 2.0. Until then it keeps working and warns that it will go. Python code warns with `FutureWarning`. The CLI prints `okasa: deprecated: <text>` on standard error. The changelog names the replacement.

A Python version is dropped in a minor release after its end of life, and the changelog says so.
