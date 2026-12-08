# Write an adapter

This page shows how to add an adapter that turns the config file of your tool into a plan with checks.

## A minimal adapter

An adapter is one class and one decorator. This one reads a synthetic YAML file with a `source` and a `scale`.

<!-- example: toy-adapter -->
```python
import hashlib
from pathlib import Path

import yaml

import okasa as dt
from okasa.adapters import Adapter, AdapterResult, ConfigFile, register_adapter


@register_adapter("toy")
class Toy(Adapter):
    """Toy tool: a YAML file with a source and a scale."""

    suffixes = (".yaml",)
    follows = "toy_tool@0123abc"

    def read(self, path, *, inspect=False, call=None):
        raw = Path(path).read_bytes()
        cfg = yaml.safe_load(raw) or {}

        def record(key):
            return {"file": str(path), "key": key, "value": str(cfg.get(key))}

        flow = dt.Flow(f"Plan of {Path(path).name}", dimensions={"row": {}})
        src = flow.data("source", dims=["row"], config=[record("source")])
        scaled = flow.op("scale", [src], symbol="×", config=[record("scale")])
        flow.data("result", inputs=[scaled])
        scale = cfg.get("scale")
        ok = isinstance(scale, (int, float)) and scale > 0
        flow.check("scale is a positive number", ok, node="scale", key="scale")
        flow.check("the source file exists", None, key="source", detail="not read. Pass --inspect")
        file = ConfigFile(str(path), hashlib.sha256(raw).hexdigest(), "yaml")
        return AdapterResult(flow, tuple(flow.model().checks), file, "toy", self.follows)
```

Use it:

```python
from okasa.adapters import read

result = read("run.yaml", adapter="toy")
print(result.report())
result.flow.to_svg("plan.svg", theme="schema")
```

## Parts of an adapter

Every adapter has these parts.

| Part | Rule |
| --- | --- |
| Name | Given to `@register_adapter`. A taken name is an error |
| Docstring | Required. Its first line is the description in `okasa adapters` |
| `suffixes` | File suffixes it reads, such as `(".toml",)` |
| `follows` | The upstream schema, as `repository@commit`. It is shown as a badge |
| `calls` | `True` when the config does not hold every choice of a run. The adapter then takes `call`, a side file of call arguments. Default `False` |
| `read(path, *, inspect=False, call=None)` | Parses the file and returns an `AdapterResult` |

`AdapterResult` holds `flow`, `checks`, `config`, `adapter`, `follows`, `call`, `files`, `sites`, `plan` and `dim_values`. It has `failed`, `counts()`, `report()` and `checks_json()`.

## Config records

A node lists the keys that produced it in `config`. Each entry is a record.

| Field | Meaning |
| --- | --- |
| `file` | The config path as given to the adapter |
| `key` | The dotted key path, such as `stats.quantiles` |
| `line` | The first line of the key, when known |
| `value` | The value as short text, at most 200 characters |
| `dim` | The row the key concerns |
| `argument` | `true` for a call argument that is not a key of the file |

Each key is also the track `config:KEY` in the viewer. See the [spec format](reference/spec.md#config-record).

## Add checks

`flow.check(label, status, node=None, key=None, detail=None)` adds a check.

| `status` | Result |
| --- | --- |
| `True` | `ok` |
| `False` | `fail` |
| `"warn"` | `warn` |
| `None` | `unknown`. Use it when the plan cannot decide |

A check that needs a file and runs without `inspect` has status `unknown` and the detail `not read. Pass --inspect`. A check names a node, a key, both or neither.

## What an adapter may do

| Allowed | Refused |
| --- | --- |
| Read the config file | Import the tool you describe |
| Test that a path exists, only when `inspect=True` | Run a command, a subprocess or the tool |
| Read file metadata, only when `inspect=True` | Open a network connection |
| | Read array values |

- Without `inspect`, touch no file but the config and the call file. Equal input then gives equal bytes.
- Keep every alternative of a `one_of` group. Mark the member that the config chose as the default.
- Test the adapter against synthetic configs that follow the real schema. Never commit a real config.

## Completeness

A plan says whether it states every step the run takes. The adapter writes it in the spec it derives, under `meta.plan`.

```python
meta = {"plan": {"complete": not gaps, "gaps": gaps}}
```

Each gap is a mapping with a `kind`, a `text` and optionally the `step` it touches, the `key` it comes from and a `cite`.

| Kind | Use it when |
| --- | --- |
| `unknown-key` | The config sets a key the adapter does not know |
| `unknown-op` | The config names an operation or a value the adapter does not know |
| `not-modelled` | The adapter knows the feature and cannot draw its order |
| `upstream` | An input was made by steps nobody declared |

- Never skip a key in silence.
- Never draw a wrong order.
- Where a step exists and its work is not known, draw it with an unknown transform and add the gap.
- A gap whose step id is not in the plan is dropped.

An input made before the tool ran needs a producer: the steps that made it. Read `produced_by` from the call file, keyed by node id, and put it on the data node. Add an `upstream` gap for each input that has none.

A spec with no adapter states the same fields by hand in `meta.plan`. In a spec, a gap that names a missing step is an error. The Python API has `Flow.completeness(complete, gaps)`. A flow that states nothing has `complete: null`.

## Register it

Use the entry point group `okasa.adapters`. The value is a module that registers the class when it loads.

```toml
[project.entry-points."okasa.adapters"]
toy = "my_package.toy"
```

Then `okasa adapters` lists it and `okasa plan run.yaml --adapter toy` runs it. okasa loads a built-in adapter only when you name it. A plugin that fails to load is a warning and does not break the others.

See [adapters](adapters.md) for the command.
