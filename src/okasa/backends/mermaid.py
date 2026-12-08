"""Mermaid export: the graph of a flow as flowchart text.

Mermaid draws its own boxes. The export keeps nodes, edges, groups, labels and
dimension names. It loses glyphs, dimension lanes, colours by role, sizes of
chunks, checks and every layout of okasa. Use it to paste a flow into a wiki or
a README, not as a figure for a paper.
"""

from __future__ import annotations

import json
import re

from okasa.scene.parts import plan_coverage, plan_gaps, unknown_steps
from okasa.semantics.model import NodeView, SemanticModel, VariantSetModel
from okasa.semantics.nesting import GroupTree, nest_groups

__all__ = ["to_mermaid"]

_NOTICE = "%% Exported by okasa. Glyphs, dimension lanes, role colours and checks are lost."
_LOST = "%% Also lost: couples, overlap, ragged sizes, select by data, producers and commutation."
_GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
_ENTITIES = {"#": "#35;", "&": "#amp;", "<": "#lt;", ">": "#gt;", '"': "#quot;", "\\": "#92;"}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029]")


def _text(value: str) -> str:
    """Escape text for a quoted Mermaid label. Line breaks become ``<br/>``."""
    clean = _CONTROL.sub(" ", value)
    lines = ["".join(_ENTITIES.get(ch, ch) for ch in line) for line in clean.split("\n")]
    return "<br/>".join(lines)


class _Ids:
    """Mermaid ids are plain words. Map okasa ids to safe, unique ones."""

    def __init__(self) -> None:
        self.by_key: dict[str, str] = {}
        self.taken: set[str] = set()

    def get(self, key: str) -> str:
        if key not in self.by_key:
            base = "n_" + re.sub(r"[^A-Za-z0-9_]", "_", key)
            name, count = base, 1
            while name in self.taken:
                count += 1
                name = f"{base}_{count}"
            self.taken.add(name)
            self.by_key[key] = name
        return self.by_key[key]


def _dims(node: NodeView) -> str:
    if node.dims is None:
        return "?"
    return ", ".join(d.name for d in node.dims) if node.dims else ""


def _node(node: NodeView, ident: str, unknown: frozenset[str] = frozenset()) -> str:
    label = _text(node.label)
    dims = _text(_dims(node))
    if node.is_op:
        body = f"{_text(node.symbol)} {label}" if node.symbol else label
        if node.id in unknown:  # a step nobody described: dashed, with a question mark
            return f'{ident}(["{body}<br/>?"]):::unknown'
        return f'{ident}(["{body}"])'
    text = f"{label}<br/>{dims}" if dims else label
    if node.is_external:
        return f'{ident}[["{text}"]]'
    if node.storage is not None:
        return f'{ident}[("{text}<br/>{_text(node.storage.tier)}")]'
    return f'{ident}["{text}"]'


def _edges(model: SemanticModel, ids: _Ids, prefix: str, pad: str) -> list[str]:
    out = []
    for edge in model.edges:
        a, b = ids.get(prefix + edge.source), ids.get(prefix + edge.target)
        label = edge.dependency or edge.label or edge.port
        if edge.kind == "data":
            arrow = f'-- "{_text(label)}" -->' if label else "-->"
        else:
            arrow = f'-. "{_text(label)}" .->' if label else "-.->"
        out.append(f"{pad}{a} {arrow} {b}")
    return out


def _body(
    model: SemanticModel,
    ids: _Ids,
    prefix: str,
    pad: str,
    unknown: frozenset[str] = frozenset(),
) -> list[str]:
    tree = nest_groups(model)
    lines: list[str] = []

    def group(group_id: str, indent: str) -> None:
        g = model.group(group_id)
        words = _GROUP_WORDS.get(g.kind)
        tag = f"{g.tag} " if g.tag else ""
        title = f"{words} · {g.title}" if words else f"{tag}{g.title}"
        lines.append(f'{indent}subgraph {ids.get(prefix + "group:" + g.id)}["{_text(title)}"]')
        members(tree, tree.children[group_id], indent + "  ")
        lines.append(f"{indent}end")

    def members(tree: GroupTree, children: tuple[str, ...], indent: str) -> None:
        for child in children:
            if child in tree.children:
                group(child, indent)
            else:
                lines.append(indent + _node(model.node(child), ids.get(prefix + child), unknown))

    for node in model.nodes:
        if tree.node_parent[node.id] is None:
            lines.append(pad + _node(node, ids.get(prefix + node.id), unknown))
    for root in tree.roots:
        group(root, pad)
    lines.extend(_edges(model, ids, prefix, pad))
    return lines


def to_mermaid(model: SemanticModel | VariantSetModel, *, direction: str = "LR") -> str:
    """Return a flow or a variant set as Mermaid flowchart text.

    Parameters
    ----------
    direction
        ``LR`` for left to right or ``TB`` for top to bottom.

    Notes
    -----
    The export loses glyphs, dimension lanes, role colours, sizes and checks.
    A variant set becomes one subgraph per variant.
    """
    if direction not in ("LR", "TB"):
        raise ValueError(f"direction must be 'LR' or 'TB', not {direction!r}")
    ids = _Ids()
    title = model.title
    notices: list[str] = []
    unknown: frozenset[str] = frozenset()
    if isinstance(model, SemanticModel):
        gaps = len(plan_gaps(model))
        if gaps:  # an incomplete plan says so in its title, where the reader starts
            title = f"INCOMPLETE: {gaps} gap{'s' if gaps != 1 else ''}. {title}"
        coverage = plan_coverage(model)
        if coverage:
            notices.append(f'  n__coverage["Coverage: {_text(coverage)}"]:::notice')
        unknown = frozenset(unknown_steps(model))
    lines = ["---", f"title: {json.dumps(title, ensure_ascii=False)}", "---", _NOTICE, _LOST]
    lines.append(f"flowchart {direction}")
    if unknown:
        lines.append("  classDef unknown stroke-dasharray: 5 5")
    if notices:
        lines.append("  classDef notice stroke-dasharray: 2 4")
        lines.extend(notices)
    if isinstance(model, SemanticModel):
        lines.extend(_body(model, ids, "", "  ", unknown))
    else:
        for variant in model.variants:
            name = ids.get("variant:" + variant.id)
            lines.append(f'  subgraph {name}["{_text(variant.label)}"]')
            lines.extend(_body(variant.model, ids, variant.id + "/", "    "))
            lines.append("  end")
    return "\n".join(lines) + "\n"
