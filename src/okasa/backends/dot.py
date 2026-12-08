"""DOT export: the graph of a flow in the Graphviz language.

Graphviz places the nodes itself. The export keeps nodes, edges, groups, labels
and dimension names. It loses glyphs, dimension lanes, colours by role, checks
and every layout of okasa. Use it to pass a flow to graph tools.
"""

from __future__ import annotations

import re

from okasa.scene.parts import plan_coverage, plan_gaps, unknown_steps
from okasa.semantics.model import NodeView, SemanticModel, VariantSetModel
from okasa.semantics.nesting import nest_groups

__all__ = ["to_dot"]

_NOTICE = "// Exported by okasa. Glyphs, dimension lanes, role colours and checks are lost."
_LOST = "// Also lost: couples, overlap, ragged sizes, select by data, producers and commutation."
_GROUP_WORDS = {"one_of": "one of", "each_of": "each of"}
_GROUP_STYLE = {"stage": "rounded", "one_of": "rounded,dashed", "each_of": "rounded"}
_CONTROL = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")


def _quote(value: str) -> str:
    """Return a DOT double-quoted string."""
    clean = _CONTROL.sub(" ", value)
    return '"' + clean.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _shape(node: NodeView) -> str:
    if node.is_op:
        exe = node.exec
        if exe is not None:
            return "box3d" if exe.array is not None else "tab"
        return "ellipse"
    if node.is_external:
        return "component"
    return "cylinder" if node.storage is not None else "box"


def _label(node: NodeView, unknown: frozenset[str] = frozenset()) -> str:
    lines = [f"{node.symbol}  {node.label}" if node.is_op and node.symbol else node.label]
    if node.is_op and node.id in unknown:
        lines.append("[?]")
    if not node.is_op:
        if node.dims is None:
            lines.append("[?]")
        elif node.dims:
            lines.append("[" + ", ".join(d.name for d in node.dims) + "]")
    if node.storage is not None:
        lines.append(node.storage.tier)
    exe = node.exec
    if exe is not None and exe.array is not None:
        lines.append(f"array {exe.array.text}")
    return "\n".join(lines)


def _node(node: NodeView, key: str, unknown: frozenset[str] = frozenset()) -> str:
    style = ', style="rounded"' if node.is_data and node.storage is None else ""
    if node.is_op and node.id in unknown:  # a step nobody described: dashed, with a question mark
        style = ', style="dashed"'
    return f"{_quote(key)} [shape={_shape(node)}{style}, label={_quote(_label(node, unknown))}];"


def _body(
    model: SemanticModel, prefix: str, pad: str, unknown: frozenset[str] = frozenset()
) -> list[str]:
    tree = nest_groups(model)
    lines: list[str] = []

    def group(group_id: str, indent: str) -> None:
        g = model.group(group_id)
        words = _GROUP_WORDS.get(g.kind)
        tag = f"{g.tag} " if g.tag else ""
        title = f"{words} · {g.title}" if words else f"{tag}{g.title}"
        lines.append(f"{indent}subgraph {_quote('cluster_' + prefix + g.id)} {{")
        style = _GROUP_STYLE.get(g.kind, "rounded")
        lines.append(f'{indent}  label={_quote(title)}; style="{style}"; labeljust="l";')
        for child in tree.children[group_id]:
            if child in tree.children:
                group(child, indent + "  ")
            else:
                lines.append(f"{indent}  {_node(model.node(child), prefix + child, unknown)}")
        lines.append(f"{indent}}}")

    for node in model.nodes:
        if tree.node_parent[node.id] is None:
            lines.append(pad + _node(node, prefix + node.id, unknown))
    for root in tree.roots:
        group(root, pad)
    for edge in model.edges:
        attrs = []
        label = edge.dependency or edge.label or edge.port
        if label:
            attrs.append(f"label={_quote(label)}")
        if edge.kind == "control":
            attrs.append("style=dashed")
        elif edge.kind == "reference":
            attrs.append("style=dotted")
        tail = f" [{', '.join(attrs)}]" if attrs else ""
        source, target = _quote(prefix + edge.source), _quote(prefix + edge.target)
        lines.append(f"{pad}{source} -> {target}{tail};")
    return lines


def to_dot(model: SemanticModel | VariantSetModel, *, direction: str = "LR") -> str:
    """Return a flow or a variant set as a Graphviz ``digraph``.

    Parameters
    ----------
    direction
        ``LR`` for left to right or ``TB`` for top to bottom.

    Notes
    -----
    The export loses glyphs, dimension lanes, role colours, sizes and checks.
    A variant set becomes one cluster per variant. Node names in a variant set
    are ``variant/node``.
    """
    if direction not in ("LR", "TB"):
        raise ValueError(f"direction must be 'LR' or 'TB', not {direction!r}")
    title = [model.title]
    unknown: frozenset[str] = frozenset()
    if isinstance(model, SemanticModel):
        gaps = len(plan_gaps(model))
        if gaps:  # an incomplete plan says so in its title, where the reader starts
            title.append(f"INCOMPLETE: {gaps} gap{'s' if gaps != 1 else ''}")
        coverage = plan_coverage(model)
        if coverage:
            title.append(f"Coverage: {coverage}")
        unknown = frozenset(unknown_steps(model))
    lines = [_NOTICE, _LOST, f"digraph {_quote(model.id)} {{"]
    lines.append(
        f"  graph [rankdir={direction}, label={_quote(chr(10).join(title))}, labelloc=t, "
        f'fontname="Helvetica", compound=true];'
    )
    lines.append('  node [fontname="Helvetica", fontsize=11];')
    lines.append('  edge [fontname="Helvetica", fontsize=10];')
    if isinstance(model, SemanticModel):
        lines.extend(_body(model, "", "  ", unknown))
    else:
        for variant in model.variants:
            lines.append(f"  subgraph {_quote('cluster_variant_' + variant.id)} {{")
            lines.append(f'    label={_quote(variant.label)}; style="rounded";')
            lines.extend(_body(variant.model, variant.id + "/", "    "))
            lines.append("  }")
    lines.append("}")
    return "\n".join(lines) + "\n"
