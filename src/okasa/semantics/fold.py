"""Fold function groups of a flow into one node each (static ``--collapse``).

A folded group becomes one node that keeps the group's number, title, level
and a child count. Edges into and out of the group are rewired to it. Every
layout draws the folded flow as it draws any flow. The viewer folds and
unfolds the same groups in place.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from okasa.spec.io import from_dict, to_dict
from okasa.spec.models import FlowSpec

__all__ = ["FOLD_META", "fold_groups", "group_members", "parse_collapse"]

#: Key in ``meta`` of a folded node: ``{"group": "2.0", "title": ..., "members": [...]}``.
FOLD_META = "folded"


def parse_collapse(text: str | Sequence[str] | None) -> tuple[str, ...]:
    """``"2.0,3.0"`` or ``["2", "3.0"]`` as ``("2.0", "3.0")``.

    Raises
    ------
    ValueError
        When an item is not a group number.
    """
    if not text:
        return ()
    items = text.split(",") if isinstance(text, str) else list(text)
    out: list[str] = []
    for raw in items:
        item = str(raw).strip()
        if not item:
            continue
        head = item[:-2] if item.endswith(".0") else item
        if not head.isdigit() or int(head) < 1:
            raise ValueError(f"--collapse: {item!r} is not a group number such as 2.0")
        number = f"{int(head)}.0"
        if number not in out:
            out.append(number)
    return tuple(out)


def group_members(spec: FlowSpec, plan: Any = None) -> dict[str, list[str]]:
    """Group number (``"2.0"``) to the ids of its nodes, in spec order.

    A node that states ``group`` is in it. Else the plan decides: each step is
    in the group of its number, and a data node is in the group of the step
    that writes it. A node no step covers joins the group of its ``one_of``
    siblings, else the one group all its neighbours share, else no group.
    """
    from okasa.provenance import plan_for
    from okasa.semantics.resolve import resolve

    model = resolve(spec, strict=False)
    document = plan if plan is not None else plan_for(model)
    group_of: dict[str, str] = {}
    for step in document.steps:
        number = f"{step.group}.0"
        group_of.setdefault(step.id, number)
        for output in step.outputs:
            group_of.setdefault(output.name, number)
    for node in spec.nodes:
        if node.group:
            group_of[node.id] = node.group
    # A node no step covers, such as an alternative the plan does not follow, joins
    # the group of its one_of siblings, else the one group all its neighbours share.
    changed = True
    while changed:
        changed = False
        for node in spec.nodes:
            if node.id in group_of:
                continue
            found = {
                group_of[m]
                for g in spec.groups
                if g.kind == "one_of" and node.id in g.members
                for m in g.members
                if m in group_of
            }
            if not found:
                found = {
                    group_of.get(e.target if e.source == node.id else e.source, "?")
                    for e in spec.edges
                    if node.id in (e.source, e.target)
                }
            if len(found) == 1 and "?" not in found:
                group_of[node.id] = found.pop()
                changed = True
    out: dict[str, list[str]] = {}
    for node in spec.nodes:
        if node.id in group_of:
            out.setdefault(group_of[node.id], []).append(node.id)
    return out


def _title(document: Any, number: str) -> str:
    wanted = int(number.split(".")[0])
    for group in getattr(document, "groups", ()):
        if group.number == wanted:
            return str(group.title).capitalize()
    return f"Group {number}"


def _ordered(names: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(names))


def fold_groups(spec: FlowSpec, groups: Sequence[str], *, plan: Any = None) -> FlowSpec:
    """Return the spec with each named function group folded into one node.

    Parameters
    ----------
    spec
        The flow.
    groups
        Group numbers such as ``["2.0", "3.0"]``.
    plan
        The plan of the flow. By default the bound or concept plan.

    Raises
    ------
    ValueError
        When a group number is not in the flow.
    """
    numbers = parse_collapse(list(groups))
    if not numbers:
        return spec
    from okasa.provenance import plan_for
    from okasa.semantics.resolve import resolve

    model = resolve(spec, strict=False)
    document = plan if plan is not None else plan_for(model)
    members = group_members(spec, document)
    missing = [n for n in numbers if n not in members]
    if missing:
        known = ", ".join(sorted(members, key=lambda n: int(n.split(".")[0]))) or "none"
        raise ValueError(f"--collapse: no group {', '.join(missing)} in this flow. Groups: {known}")
    raw = to_dict(spec)
    nodes = {n["id"]: n for n in raw["nodes"]}
    folded_into: dict[str, str] = {}
    new_nodes: dict[str, dict[str, Any]] = {}
    footer: list[str] = []
    synthetic: dict[str, dict[str, Any]] = {}
    for number in numbers:
        ids = members[number]
        fold_id = f"group_{number.split('.')[0]}"
        while fold_id in nodes and fold_id not in ids:
            fold_id += "_"
        inside = set(ids)
        # An array that leaves the group stays drawn, so what the group hands on keeps
        # its shape. An operation that feeds a step outside gets an array of its own.
        leaving = {e.source for e in spec.edges if e.source in inside and e.target not in inside}
        read_inside = {e.source for e in spec.edges if e.source in inside and e.target in inside}
        kept = {i for i in leaving if model.node(i).kind != "op" and i not in read_inside}
        ids = [i for i in ids if i not in kept]
        inside = set(ids)
        for kept_id in kept:
            # Its dims came from a step now folded. They are written down, so they stay.
            if not nodes[kept_id].get("dims"):
                dims = [d.name for d in (model.node(kept_id).dims or ())]
                if dims:
                    nodes[kept_id]["dims"] = dims
        if not any(model.node(i).kind == "op" for i in ids):
            raise ValueError(
                f"--collapse: group {number} holds only arrays that leave it. "
                "There is no step to fold"
            )
        for node_id in ids:
            folded_into[node_id] = fold_id
        for source in sorted(leaving - kept):
            dims = [d.name for d in (model.node(source).dims or ())]
            label = nodes[source].get("label") or source
            is_op = model.node(source).kind == "op"
            synthetic[source] = {
                "id": f"{fold_id}_{source}",
                "kind": "data",
                "label": f"result of {label}" if is_op else label,
                "symbol": None if is_op else nodes[source].get("symbol"),
                "dims": dims or None,
            }
        title = _title(document, number)
        levels = _ordered(str(nodes[i]["level"]) for i in ids if nodes[i].get("level") is not None)
        step_ids = [s.id for s in document.steps if s.id in inside]
        count = len(step_ids) or len(ids)
        steps_word = f"{count} {'step' if count == 1 else 'steps'}"
        node: dict[str, Any] = {
            "id": fold_id,
            "label": f"{number} {title} · {steps_word}",
            "short": title,
            "group": number,
            "group_title": title,
            "meta": {
                FOLD_META: {
                    "group": number,
                    "title": title,
                    "steps": count,
                    "members": list(ids),
                }
            },
        }
        footer.append(f"{number} {title} ({steps_word})")
        if levels:
            node["level"] = levels[-1]
        node["kind"] = "op"
        # One node stands for several steps whose outputs differ in shape. Its
        # output cannot be derived, so the declared dims of what it feeds win.
        node["transform"] = {"unknown": True}
        new_nodes[fold_id] = {k: v for k, v in node.items() if v is not None}
    order: list[dict[str, Any]] = []
    placed: set[str] = set()
    for node in raw["nodes"]:
        target = folded_into.get(node["id"])
        if target is None:
            order.append(node)
        elif target not in placed:
            order.append(new_nodes[target])
            placed.add(target)
        if node["id"] in synthetic:
            order.append({k: v for k, v in synthetic[node["id"]].items() if v is not None})
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    raw_edges: list[dict[str, Any]] = []
    for edge in raw.get("edges", []):
        made = synthetic.get(edge["source"])
        if made is not None and edge["target"] not in folded_into:
            raw_edges.append({"source": edge["source"], "target": made["id"]})
            raw_edges.append({**edge, "source": made["id"]})
        else:
            raw_edges.append(edge)
    for edge in raw_edges:
        source = folded_into.get(edge["source"], edge["source"])
        target = folded_into.get(edge["target"], edge["target"])
        if source == target:
            continue
        kind = edge.get("kind", "data")
        key = (source, target, kind)
        if key in seen:
            continue
        seen.add(key)
        moved = source != edge["source"] or target != edge["target"]
        item = {**edge, "source": source, "target": target}
        if moved:
            item.pop("port", None)
            item.pop("label", None)
        edges.append(item)
    out_groups: list[dict[str, Any]] = []
    for group in raw.get("groups", []):
        remaining = _ordered(folded_into.get(m, m) for m in group["members"])
        if group.get("kind") == "one_of" and len(remaining) < 2:
            continue
        if not remaining:
            continue
        item = {**group, "members": remaining}
        if item.get("default") is not None and item["default"] not in remaining:
            item.pop("default")
        out_groups.append(item)
    raw["nodes"] = order
    raw["edges"] = edges
    raw["groups"] = _unique_stages(out_groups)
    raw.pop("main_path", None)  # the folded flow takes the main path layouts derive
    raw["notes"] = [*raw.get("notes", []), f"Folded: {', '.join(footer)}."]
    raw.pop("layout_hints", None)
    raw.pop("schema_version", None)
    result = from_dict(raw, origin=f"{spec.id} folded {', '.join(numbers)}")
    assert isinstance(result, FlowSpec)
    return result


def _unique_stages(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A node may be in one stage group only. A folded node stays in the first."""
    staged: set[str] = set()
    out: list[dict[str, Any]] = []
    for group in groups:
        if group.get("kind") == "stage":
            members = [m for m in group["members"] if m not in staged]
            staged.update(members)
            if not members:
                continue
            group = {**group, "members": members}
        out.append(group)
    return out
