# Write a node type

This page shows how to give a kind of node its own shape, glyph, face fields, badges and inspector sections.

A node type changes how a node looks. It never changes what the node means.

## Define a type

A `station` type in Python:

<!-- example: nodetype -->
```python
import okasa as dt
from okasa.nodetypes import register_node_type

register_node_type(
    "station",
    label="Station",
    shape="hexagon",
    glyph="series",
    face=["Network=meta.network", "Elevation=meta.elevation"],
    badges=["meta.region"],
    inspector={"Station": ["meta.network", "meta.elevation", "meta.region"]},
)
flow = dt.Flow("Synthetic weather stations")
meta = {"network": "synthetic", "elevation": "120 m", "region": "north"}
flow.data("stations", dims=["station", "month"], type="station", meta=meta)
flow.to_html("stations.html")
node = flow.view_payload()["nodes"][0]
print(node["shape"], [(r["key"], r["value"]) for r in node["face"]])
```

Output:

```text
hexagon [('Network', 'synthetic'), ('Elevation', '120 m')]
```

Open `stations.html`. The node is a hexagon with two face rows, one badge and a "Station" section in the inspector.

## Same type in YAML

Put the type under `node_types:`. Then it travels with the spec.

<!-- example: nodetype-yaml -->
```yaml
schema_version: "0.6"
kind: flow
id: stations
title: Synthetic weather stations
node_types:
  station:
    label: Station
    shape: hexagon
    glyph: series
    face: ["Network=meta.network", "Elevation=meta.elevation"]
    badges: [meta.region]
    inspector:
      Station: [meta.network, meta.elevation, meta.region]
nodes:
  - id: stations
    type: station
    dims: [station, month]
    meta: {network: synthetic, elevation: 120 m, region: north}
```

In Python, `flow.node_type("station", shape="hexagon", ...)` declares the type inside one flow.

## Fields of a type

| Field | Use |
| --- | --- |
| `label`, `description` | Name and one sentence |
| `shape` | One of `rect`, `card`, `pill`, `circle`, `diamond`, `hexagon`, `cylinder`, `stack`, `document`, `folder`, `chip`, `frame` |
| `glyph` | A name from `okasa glyphs` |
| `face` | Rows printed on the node below its label |
| `badges` | Short markers on the node |
| `icon` | Icon of nodes of this type, `id` or `pack:id` |
| `inspector` | Extra inspector sections: a map of title to field paths |

## Field paths

A field path names a value of the node.

| Path | Value |
| --- | --- |
| `units` | A field of the node |
| `meta.basin` | A key of `meta` |
| `exec.resources.mem` | A nested field |
| `storage.tier` | A nested field |
| `Memory=exec.resources.mem` | The same, printed with the label `Memory` |

Without `Label=`, the label is the last part of the path, with `_` read as a space. A path with no value on a node is skipped. A wrong path fails when the type is declared.

## Change one node

The `view:` block of a node overrides its type.

```yaml
nodes:
  - id: station_series
    dims: [month]
    inputs: [stations]
    view: {shape: pill, face: []}
```

- It takes the fields `shape`, `glyph`, `face`, `badges` and `icon`.
- A field you leave unset takes the value of the type.
- `[]` shows none.

## Built-in types

A node with no `type` gets one from its execution fields.

| Type | Given to | Shape |
| --- | --- | --- |
| `array` | Operations with `exec.array` | `stack` |
| `job` | Operations with `exec` and no array | `folder` |
| `storage` | Data nodes with `storage` | `cylinder` |

Your own types and the `node_types:` of a spec can replace them.

## Lookup order

okasa looks in this order. The first match wins:

1. `node_types:` of the document.
2. Types registered in Python, also by entry points of the group `okasa.node_types`.
3. Built-in types.

An unknown type is an error that names the node:

```text
node 'a' has unknown type 'statoin'. Known types: array, job, storage. Declare it under node_types: or register it with okasa.register_node_type
```

## Where types show

| Place | Shows |
| --- | --- |
| Interactive viewer | Shape, glyph, face rows, badges and inspector sections |
| Static layouts (`lanes`, `graph` and others) | The glyph only. Shape, face and badges are not drawn |

See the [viewer](viewer.md) and the [spec format](reference/spec.md).
