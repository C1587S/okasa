"""Nesting of groups. The spec keeps flat groups. Consumers that draw frames need a tree.

One rule gives the tree, so every consumer agrees:

- A group is a child of the smallest group whose members strictly contain its own.
- A node belongs to the smallest group that contains it.
- Ties break by the order of the groups in the spec.

Two groups that overlap without containment cannot both frame the shared
nodes. The smaller group gets them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from okasa.semantics.model import SemanticModel

__all__ = ["GroupTree", "nest_groups"]


@dataclass(frozen=True)
class GroupTree:
    """Groups of a flow as a tree.

    Attributes
    ----------
    node_parent
        Node id to the id of the group that frames it, or ``None``.
    group_parent
        Group id to the id of the group that frames it, or ``None``.
    children
        Group id to its direct children: node ids and group ids, in flow order.
        Nodes come first, then groups.
    roots
        Ids of the groups without a parent, in spec order.
    """

    node_parent: dict[str, str | None]
    group_parent: dict[str, str | None]
    children: dict[str, tuple[str, ...]] = field(default_factory=dict)
    roots: tuple[str, ...] = ()

    def descendants(self, group_id: str) -> tuple[str, ...]:
        """Ids of the nodes inside a group, at any depth, in flow order."""
        out: list[str] = []
        for child in self.children.get(group_id, ()):
            if child in self.children:
                out.extend(self.descendants(child))
            else:
                out.append(child)
        return tuple(out)

    def ancestors(self, node_id: str) -> tuple[str, ...]:
        """Ids of the groups around a node, innermost first."""
        out: list[str] = []
        parent = self.node_parent.get(node_id)
        while parent is not None:
            out.append(parent)
            parent = self.group_parent.get(parent)
        return tuple(out)


def nest_groups(model: SemanticModel) -> GroupTree:
    """Return the groups of a flow as a tree. See the module text for the rule."""
    order = {g.id: k for k, g in enumerate(model.groups)}
    members = {g.id: frozenset(g.members) for g in model.groups}

    def smallest(candidates: list[str]) -> str | None:
        return min(candidates, key=lambda i: (len(members[i]), order[i])) if candidates else None

    group_parent: dict[str, str | None] = {}
    for g in model.groups:
        holders = [o for o in members if o != g.id and members[g.id] < members[o]]
        group_parent[g.id] = smallest(holders)
    node_parent: dict[str, str | None] = {}
    for node in model.nodes:
        node_parent[node.id] = smallest([i for i, m in members.items() if node.id in m])

    children: dict[str, list[str]] = {g.id: [] for g in model.groups}
    for node in model.nodes:
        parent = node_parent[node.id]
        if parent is not None:
            children[parent].append(node.id)
    for g in model.groups:
        parent = group_parent[g.id]
        if parent is not None:
            children[parent].append(g.id)
    roots = tuple(g.id for g in model.groups if group_parent[g.id] is None)
    return GroupTree(node_parent, group_parent, {k: tuple(v) for k, v in children.items()}, roots)
