"""The words that say what a step does, in one place.

Layouts and the text view print these words and never write their own. The change words are
``year → window, overlapping``, ``couples r, c``, ``⊂ m by G`` and ``broadcast r m``. The
caveat lines state what the change words cannot carry: the condition of a step that commutes
with a sum only under a condition, and the step that made an input before the tool.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from okasa.semantics.model import DimChange, NodeView, SemanticModel

__all__ = [
    "OVERLAPPING",
    "OVERLAP_TAIL",
    "UNCHOSEN_HEADING",
    "broadcast_dims",
    "broadcast_words",
    "condition_words",
    "conditional_caveats",
    "couples_words",
    "decider_name",
    "node_caveat_lines",
    "op_caveats",
    "overlap_suffix",
    "producer_lines",
    "select_by_words",
    "select_key_word",
    "unchosen_heading",
]

#: What follows ``year → window`` when one cell may fall into two windows.
OVERLAPPING = "overlapping"
#: The words after ``year → window`` for a contraction whose windows overlap.
OVERLAP_TAIL = f", {OVERLAPPING}"


#: The words before the titles of the nodes of a config plan that the config did not choose.
UNCHOSEN_HEADING = "Alternatives the config did not choose:"


def unchosen_heading(model: SemanticModel) -> str:
    """The heading of the list of nodes a plan leaves out, the same in every layout.

    A plan of a config says ``Alternatives the config did not choose:``. A figure of a spec alone
    says ``Not in the plan:``.
    """
    meta = model.spec.meta
    return UNCHOSEN_HEADING if isinstance(meta, dict) and meta.get("plan") else "Not in the plan:"


def overlap_suffix(node: NodeView) -> str:
    """``, overlapping`` for a contraction whose cells may fall into two targets, else empty."""
    return OVERLAP_TAIL if node.overlaps else ""


def decider_name(model: SemanticModel, array_id: str) -> str:
    """The name of the array that decides a select: its symbol, else its short label."""
    return _decider(model.node(array_id).spec, array_id)


def select_by_words(model: SemanticModel, node: NodeView, dim: str) -> str:
    """``by G`` for a dimension whose labels data decide, else empty."""
    array = node.decided_by(dim)
    return f"by {decider_name(model, array)}" if array else ""


def couples_words(node: NodeView, letters: dict[str, str] | None = None) -> str:
    """``couples r, c`` for an opaque step, else empty. ``letters`` maps names to symbols."""
    if not node.couples:
        return ""
    names = [(letters or {}).get(name, name) for name in node.couples]
    return "couples " + ", ".join(names)


def broadcast_dims(node: NodeView) -> list[str]:
    """The dimensions a step lays over an operand that lacks them."""
    return [c.name for c in node.changes if c.kind == "broadcast"]


def broadcast_words(node: NodeView, letters: dict[str, str] | None = None) -> str:
    """``broadcast r m`` for a step that lays dimensions over an operand, else empty."""
    names = [(letters or {}).get(name, name) for name in broadcast_dims(node)]
    return "broadcast " + " ".join(names) if names else ""


def condition_words(conditions: Iterable[str], known: Mapping[str, str] | None = None) -> str:
    """``commutes with a sum only if <sentence>``, from the sentences of the vocabulary.

    ``known`` replaces the vocabulary: a plan read from a document keeps its own sentences.
    """
    from okasa.vocab import conditions as sentences

    known = sentences() if known is None else known
    clauses = [str(known.get(c, c)).rstrip(".") for c in conditions]
    return f"commutes with a sum only if {' and '.join(clauses)}" if clauses else ""


def _conditions(spec: Any) -> tuple[str, ...]:
    return tuple(getattr(spec, "conditions", None) or ())


def _is_conditional(node: NodeView) -> bool:
    spec = node.spec
    return node.is_op and getattr(spec, "commutes", None) == "when" and bool(_conditions(spec))


def conditional_caveats(model: SemanticModel) -> list[str]:
    """One line for each condition set: the steps that commute with a sum only under it.

    ``Commutes with a sum only if <sentence>: weighted mean, rolling means.``
    """
    groups: dict[tuple[str, ...], list[str]] = {}
    unselected = {  # a run takes one member of a one_of group: the others are not run
        m for g in model.groups if g.kind == "one_of" and model.plan is not None
        for m in g.members if m != g.default
    }  # fmt: skip
    for node in model.nodes:
        if _is_conditional(node) and node.id not in unselected:
            groups.setdefault(_conditions(node.spec), []).append(node.label)
    lines: list[str] = []
    for conditions, names in groups.items():
        text = condition_words(conditions)
        lines.append(f"{text[:1].upper()}{text[1:]}: {', '.join(names)}.")
    return lines


def producer_lines(model: SemanticModel) -> list[str]:
    """One line for each producer a spec declares on a data node, with the name of the node.

    ``Yields: made before the tool: a recentring of the leaves.``
    """
    lines: list[str] = []
    for spec in model.spec.nodes:
        if spec.kind == "op":
            continue
        name = model.node(spec.id).label
        lines.extend(f"{name}: {made.text}." for made in getattr(spec, "produced_by", None) or ())
    return lines


def select_key_word(model: SemanticModel, plain: str) -> str:
    """The key word of the ``⊂`` mark: ``plain`` when every select keeps labels the config names.

    A select decided by data keeps labels no config names, so the key says so.
    """
    selects = [(n, c) for n in model.nodes for c in n.changes if c.kind == "select"]
    by_data = [n.decided_by(c.name) is not None for n, c in selects]
    if not any(by_data):
        return plain
    if all(by_data):
        return "subset, labels decided by data"
    return f"{plain}, fixed or decided by data"


def op_caveats(spec: Any, changes: Iterable[DimChange], nodes: Mapping[str, Any]) -> list[str]:
    """The caveat lines of an operation: what its change words say, and under which condition
    it commutes with a sum.

    ``year → window, overlapping``, ``⊂ member by G``, ``broadcast region member``,
    ``couples region, crop`` and ``Commutes with a sum only if <sentence>.`` A layout that draws
    the caveats of a node draws these, at every detail level. ``nodes`` maps the id of each
    node of the spec to its spec.
    """
    transform = getattr(spec, "transform", None)
    lines: list[str] = []
    if getattr(transform, "overlap", False):
        lines += [f"{c.name} → {c.into}, {OVERLAPPING}" for c in changes if c.kind == "contract"]
    for dim, array in (getattr(transform, "select_by", None) or {}).items():
        lines.append(f"⊂ {dim} by {_decider(nodes.get(array), array)}")
    laid = [c.name for c in changes if c.kind == "broadcast"]
    if laid:
        lines.append("broadcast " + " ".join(laid))
    if getattr(spec, "couples", None):
        lines.append("couples " + ", ".join(spec.couples))
    if getattr(spec, "commutes", None) == "when" and spec.conditions:
        text = condition_words(spec.conditions)
        lines.append(text[:1].upper() + text[1:] + ".")
    return lines


def _decider(spec: Any, array_id: str) -> str:
    """The symbol of the deciding array, else its short label."""
    if spec is None:
        return array_id
    return str(getattr(spec, "symbol", None) or "").strip() or str(spec.short_title)


def node_caveat_lines(model: SemanticModel, conditions: bool = True) -> list[str]:
    """The lines a layout without a place at each node prints in the notes of the figure.

    Producers first, then the condition of each step that commutes with a sum under one.
    """
    return [*producer_lines(model), *(conditional_caveats(model) if conditions else [])]
