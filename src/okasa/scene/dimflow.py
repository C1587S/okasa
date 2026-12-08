"""Placement and plan reading shared by the dimension-flow layouts.

``minard``, ``strings``, ``metro`` and the patent family of ``mission`` read the
same facts from a plan: the spine of the flow, the column and row of every step,
what each step changes on each dimension, and the counts of an array. They live
here because no layout may import another.

Nothing here
estimates a size or a change. A fact the plan does not hold is ``None`` and prints
as ``?``.

This module imports only the plan model.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import prod
from typing import Any, Literal

from okasa.provenance.model import Output, PlanDocument, Step

__all__ = [
    "AlternativeSet",
    "Change",
    "ChangeKind",
    "Placement",
    "alternatives",
    "array_label",
    "bytes_text",
    "cells",
    "changes",
    "columns",
    "dim_sizes",
    "external_inputs",
    "external_note",
    "format_count",
    "has_change",
    "output_name",
    "place",
    "producers",
    "ragged_dims",
    "rows",
    "shape_lines",
    "shape_text",
    "side_inputs",
    "size_text",
    "spine",
    "spine_input",
    "step_dims",
    "variables",
    "variables_text",
]

ChangeKind = Literal[
    "replaced",
    "removed",
    "reduced",
    "introduced",
    "subset",
    "chosen",
    "renamed",
    "unstated",
    "resized",
    "joins",
    "couples",
    "none",
]

#: Kinds that say a step does not change the dimension set of its data.
_NOT_CHANGES = frozenset({"joins", "none"})
#: Row offsets tried in order: +1, -1, +2, -2, ...
_MAX_ROW = 10_000


def _number(step: Step) -> tuple[int, ...]:
    """Sort key of a step number such as ``2.10``."""
    return tuple(int(part) if part.isdigit() else 0 for part in step.number.split("."))


# ------------------------------------------------------------------ graph


def producers(plan: PlanDocument) -> dict[str, Step]:
    """Map every array name to the step that makes it. The first maker wins."""
    out: dict[str, Step] = {}
    for step in plan.steps:
        for output in step.outputs:
            out.setdefault(output.name, step)
    return out


def output_name(plan: PlanDocument, output: str | None = None) -> str | None:
    """The array the flow ends in.

    The ``output`` argument, else the first output of the last step that has one.
    ``None`` when the plan has no output.
    """
    if output is not None:
        return output
    for step in reversed(plan.steps):
        if step.outputs:
            return step.outputs[0].name
    return None


def _spec(plan: PlanDocument) -> dict[str, Any]:
    spec = getattr(plan, "spec", None)
    return spec if isinstance(spec, dict) else {}


@dataclass(frozen=True)
class AlternativeSet:
    """Steps that stand for one node.

    Attributes
    ----------
    members
        The steps, in plan step order.
    drawn
        The member that minard, strings and metro draw: the group ``default``,
        else the member on ``main_path``, else the first member whose output a
        step reads, else the first member.
    """

    members: tuple[Step, ...]
    drawn: Step

    @property
    def text(self) -> str:
        """``one of 3.2, 3.3, 3.4``."""
        return "one of " + ", ".join(m.number for m in self.members)


def _reads_each_other(group: Sequence[Step]) -> bool:
    written = {o.name: s.id for s in group for o in s.outputs}
    return any(written.get(name, s.id) != s.id for s in group for name in s.inputs)


def alternatives(plan: PlanDocument) -> list[AlternativeSet]:
    """The alternative sets of a plan, in plan step order.

    A set holds the step members of one spec ``one_of`` group, or the steps that
    write the same array. Steps of which one reads the output of another are not
    alternatives. A plan from an adapter has none, since one member only runs.
    """
    by_id = {s.id: s for s in plan.steps}
    spec = _spec(plan)
    on_path = [n for n in (spec.get("main_path") or []) if n in by_id]
    candidates: list[tuple[list[str], str | None]] = []
    for group in spec.get("groups") or []:
        if group.get("kind") != "one_of":
            continue
        ids = [m for m in group.get("members") or [] if m in by_id]
        if len(ids) > 1:
            candidates.append((ids, group.get("default")))
    writers: dict[str, list[str]] = {}
    for step in plan.steps:
        for output in step.outputs:
            if step.id not in writers.setdefault(output.name, []):
                writers[output.name].append(step.id)
    candidates += [(ids, None) for ids in writers.values() if len(ids) > 1]
    parent = {s.id: s.id for s in plan.steps}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    defaults: list[str] = []
    for ids, default in candidates:
        if _reads_each_other([by_id[i] for i in ids]):
            continue
        for i in ids[1:]:
            parent[find(i)] = find(ids[0])
        if default:
            defaults.append(default)
    clusters: dict[str, list[Step]] = {}
    for step in plan.steps:
        clusters.setdefault(find(step.id), []).append(step)
    read = {name for s in plan.steps for name in s.inputs}
    out: list[AlternativeSet] = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        member_ids = {m.id for m in members}
        chosen = (
            next((by_id[d] for d in defaults if d in member_ids), None)
            or next((m for m in members if m.id in on_path), None)
            or next((m for m in members if any(o.name in read for o in m.outputs)), None)
            or members[0]
        )
        out.append(AlternativeSet(tuple(members), chosen))
    return sorted(out, key=lambda a: plan.steps.index(a.members[0]))


@dataclass
class _Graph:
    """The plan with every alternative set as one node. Keys are the first member's id."""

    plan: PlanDocument
    node_of: dict[str, str]
    members: dict[str, list[Step]]
    drawn: dict[str, Step]
    index: dict[str, int]
    before: dict[str, list[str]]
    after: dict[str, list[str]]


def _graph(plan: PlanDocument) -> _Graph:
    node_of = {s.id: s.id for s in plan.steps}
    members = {s.id: [s] for s in plan.steps}
    drawn = {s.id: s for s in plan.steps}
    for alt in alternatives(plan):
        rep = alt.members[0].id
        members[rep] = list(alt.members)
        drawn[rep] = alt.drawn
        for m in alt.members:
            node_of[m.id] = rep
            if m.id != rep:
                members.pop(m.id, None)
                drawn.pop(m.id, None)
    nodes = [s.id for s in plan.steps if node_of[s.id] == s.id]
    index = {n: i for i, n in enumerate(nodes)}
    writers: dict[str, list[str]] = {}
    for step in plan.steps:
        for output in step.outputs:
            writers.setdefault(output.name, []).append(node_of[step.id])
    before: dict[str, list[str]] = {n: [] for n in nodes}
    after: dict[str, list[str]] = {n: [] for n in nodes}
    for n in nodes:
        for m in members[n]:
            for name in m.inputs:
                for w in writers.get(name, []):
                    if w != n and w not in before[n]:
                        before[n].append(w)
                        after[w].append(n)
    return _Graph(plan, node_of, members, drawn, index, before, after)


def _step_nodes(g: _Graph, steps: Sequence[Step]) -> list[str]:
    out: list[str] = []
    for s in steps:
        n = g.node_of.get(s.id)
        if n is not None and n not in out:
            out.append(n)
    return out


def _spine_nodes(g: _Graph, output: str | None) -> list[str]:
    """Spine as node keys: ``main_path`` when it holds the output, else the longest path."""
    plan = g.plan
    name = output_name(plan, output)
    if name is None:
        return []
    made = [s for s in plan.steps if any(o.name == name for o in s.outputs)]
    if not made:
        return []
    target = g.node_of[made[0].id]
    by_id = {s.id: s for s in plan.steps}
    path = _step_nodes(g, [by_id[n] for n in _spec(plan).get("main_path") or [] if n in by_id])
    if target in path:
        return path[: path.index(target) + 1]
    best: dict[str, list[str]] = {}

    def path_to(n: str) -> list[str]:
        if n in best:
            return best[n]
        best[n] = [n]  # guards a cycle, which a plan does not hold
        options = [path_to(p) for p in g.before[n]]
        if options:
            top = max(len(o) for o in options)
            pick = min(
                (o for o in options if len(o) == top),
                key=lambda o: [g.index[x] for x in o],
            )
            best[n] = [*pick, n]
        return best[n]

    return path_to(target)


def spine(plan: PlanDocument, output: str | None = None) -> list[Step]:
    """The spine of the flow.

    With ``spec.main_path``, its nodes mapped to steps by id. An alternative set
    stands once, as its drawn member. When ``output`` names an array off
    ``main_path``, or there is no ``main_path``, the longest path in steps from a
    source to the step that makes the output. A tie goes to the path whose first
    differing step comes first in plan step order. Empty when no step makes the
    output.
    """
    g = _graph(plan)
    return [g.drawn[n] for n in _spine_nodes(g, output)]


_spine_of = spine


def _topological(g: _Graph) -> list[str]:
    """Nodes with producers first. Plan order is kept where it already holds."""
    done: set[str] = set()
    out: list[str] = []

    def visit(n: str) -> None:
        if n in done:
            return
        done.add(n)
        for p in g.before[n]:
            visit(p)
        out.append(n)

    for n in g.index:
        visit(n)
    return out


def _ranks(g: _Graph) -> dict[str, int]:
    rank: dict[str, int] = {}
    for n in _topological(g):
        rank[n] = max((rank.get(p, 0) + 1 for p in g.before[n]), default=0)
    return rank


def columns(plan: PlanDocument, spine: Sequence[Step]) -> dict[str, int]:
    """The column of every step, by step id.

    1. Spine steps take columns 0 to L.
    2. Every node gets its longest-path rank from the sources.
    3. A sink off the spine takes 1 plus the largest rank of its producers. A
       producer on the spine counts at its column.
    4. A feeder off the spine, in reverse topological order, takes the smallest
       column of its readers minus 1, and not below 0.

    The members of an alternative set share one column.
    """
    g = _graph(plan)
    order = _topological(g)
    rank = _ranks(g)
    line = _step_nodes(g, spine)
    col: dict[str, int] = {n: i for i, n in enumerate(line)}

    def producer_column(p: str) -> int:
        return col[p] if p in line else rank[p]

    for n in order:
        if n not in col and not g.after[n]:
            col[n] = max((producer_column(p) + 1 for p in g.before[n]), default=0)
    for n in reversed(order):
        if n not in col:
            col[n] = max(0, min(col.get(r, rank[r]) for r in g.after[n]) - 1)
    return {s.id: col[g.node_of[s.id]] for s in plan.steps}


def rows(plan: PlanDocument, spine: Sequence[Step], cols: dict[str, int]) -> dict[str, int]:
    """The row of every step, by step id.

    The spine is row 0. The other nodes take rows in step order, first fit,
    trying +1, -1, +2, -2 and so on. Positive rows are below. Two nodes never
    share a row and a column. The members of an alternative set share one cell.
    """
    g = _graph(plan)
    line = _step_nodes(g, spine)
    taken: set[tuple[int, int]] = set()
    row: dict[str, int] = {}
    for n in line:
        row[n] = 0
        taken.add((cols[n], 0))
    for n in g.index:
        if n in row:
            continue
        for k in range(1, _MAX_ROW):
            free = next((r for r in (k, -k) if (cols[n], r) not in taken), None)
            if free is not None:
                row[n] = free
                taken.add((cols[n], free))
                break
    return {s.id: row[g.node_of[s.id]] for s in plan.steps}


@dataclass(frozen=True)
class Placement:
    """Spine, columns and rows of a plan, as :func:`place` returns them.

    ``alternatives`` and ``external`` are the alternative sets and the arrays
    that no step writes (3.3). ``alt_of`` maps a step id of a set member to its set.
    """

    output: str | None
    spine: tuple[Step, ...]
    column: dict[str, int]
    row: dict[str, int]
    side: dict[str, list[str]]
    alternatives: tuple[AlternativeSet, ...] = ()
    external: tuple[Output, ...] = ()

    def at(self, step: Step) -> tuple[int, int]:
        """Column and row of a step."""
        return self.column[step.id], self.row[step.id]

    def alt_of(self, step: Step) -> AlternativeSet | None:
        """The alternative set a step belongs to, else ``None``."""
        return next((a for a in self.alternatives if step in a.members), None)


def place(plan: PlanDocument, output: str | None = None) -> Placement:
    """Run the whole placement of section 3 for a plan."""
    line = spine(plan, output)
    cols = columns(plan, line)
    return Placement(
        output=output_name(plan, output),
        spine=tuple(line),
        column=cols,
        row=rows(plan, line, cols),
        side=side_inputs(plan, line),
        alternatives=tuple(alternatives(plan)),
        external=tuple(external_inputs(plan)),
    )


def external_inputs(plan: PlanDocument) -> list[Output]:
    """Arrays that a step reads and no step writes, in first-read order.

    Each is an input with unknown dimensions and count, drawn as a side input
    labelled with its name and ``?``.
    """
    made = {o.name for s in plan.steps for o in s.outputs}
    names: list[str] = []
    for step in plan.steps:
        for name in step.inputs:
            if name not in made and name not in names:
                names.append(name)
    return [Output(name=n) for n in names]


def external_note(plan: PlanDocument) -> str | None:
    """``External: gc_ext, written by no step of the plan.``, or ``None`` when there is none."""
    names = [o.name for o in external_inputs(plan)]
    if not names:
        return None
    return f"External: {', '.join(names)}, written by no step of the plan."


def _spine_sets(g: _Graph, line: Sequence[Step]) -> list[list[Step]]:
    return [g.members[n] for n in _step_nodes(g, line)]


def _previous_outputs(sets: list[list[Step]], step: Step) -> set[str]:
    """Outputs of the spine node before the one that holds ``step``. Empty off the spine."""
    for i, members in enumerate(sets):
        if any(m.id == step.id for m in members):
            return {o.name for m in sets[i - 1] for o in m.outputs} if i > 0 else set()
    return set()


def spine_input(
    plan: PlanDocument, step: Step, spine: Sequence[Step] | Placement | None = None
) -> str | None:
    """The array a spine step reads from the spine step before it, else ``None``.

    The first of its ``inputs`` that the previous spine step writes. ``None`` for
    a step off the spine, for the first spine step, and for a step that reads
    nothing from the one before. ``spine`` defaults to :func:`spine` of the plan.
    """
    g = _graph(plan)
    line = _as_spine(plan, spine)
    previous = _previous_outputs(_spine_sets(g, line), step)
    return next((n for n in step.inputs if n in previous), None)


def _as_spine(plan: PlanDocument, spine_: Sequence[Step] | Placement | None) -> Sequence[Step]:
    if spine_ is None:
        return _spine_of(plan)
    if isinstance(spine_, Placement):
        return spine_.spine
    return spine_


def side_inputs(plan: PlanDocument, spine: Sequence[Step]) -> dict[str, list[str]]:
    """For each spine step, by step id, the arrays it reads other than its spine input.

    The spine's own is any output of the spine step before it. An array that no
    step writes is a side input too.
    """
    g = _graph(plan)
    sets = _spine_sets(g, spine)
    return {s.id: [n for n in s.inputs if n not in _previous_outputs(sets, s)] for s in spine}


# ---------------------------------------------------------------- changes


@dataclass(frozen=True)
class Change:
    """What a step does to one dimension.

    Attributes
    ----------
    kind
        One of :data:`ChangeKind`.
    dim
        The dimension. ``None`` for ``none``, a step that changes nothing, and for an
        ``unstated`` change of a step whose arrays list no dimensions: the words are ``?``.
    into
        The new dimension of ``replaced``, or the new name of ``renamed``.
    size
        The length after the step, when the plan states it. ``None`` otherwise.
    before
        For ``resized``, the length before the step.
    words
        The words a figure prints: ``hierid → target``, ``− batch``, ``↓ batch``,
        ``+ statistic``, ``⊂ year``, ``− gas``, ``t ↦ τ``, ``? year``, or
        ``no change``. Empty for ``joins``.
    """

    kind: ChangeKind
    dim: str | None
    into: str | None = None
    size: int | None = None
    before: int | None = None
    words: str = ""


def has_change(entries: Sequence[Change]) -> bool:
    """Whether any entry is a change of the step rather than a join or ``none``."""
    return any(e.kind not in _NOT_CHANGES for e in entries)


def _dim_map(output: Output) -> dict[str, int | None]:
    return {d.name: d.size for d in output.dims}


def _array(plan: PlanDocument, name: str) -> Output | None:
    step = producers(plan).get(name)
    if step is None:
        return None
    return next((o for o in step.outputs if o.name == name), None)


def step_dims(step: Step) -> dict[str, int | None]:
    """Dimensions of what a step makes, with sizes, in order.

    The dimensions of every output, the first output's first. A name keeps the
    first size found.
    """
    out: dict[str, int | None] = {}
    for output in step.outputs:
        for name, size in _dim_map(output).items():
            if name not in out or out[name] is None:
                out[name] = size
    return out


def _reference(
    plan: PlanDocument, step: Step, spine_: Sequence[Step] | Placement | None
) -> str | None:
    """Name of the reference input: the spine input on the spine, else the first array known."""
    names = [n for n in step.inputs if _array(plan, n) is not None]
    if not names:
        return None
    wanted = spine_input(plan, step, spine_)
    return wanted if wanted in names else names[0]


def _input_dims(
    plan: PlanDocument, step: Step, reference: str | None
) -> tuple[dict[str, int | None], set[str]]:
    """Dimensions of the reference array, then those that other inputs bring.

    The second value holds the names of the dimensions that other inputs bring and the
    reference lacks. They join.
    """
    dims: dict[str, int | None] = {}
    joined: set[str] = set()
    names = ([reference] if reference else []) + [n for n in step.inputs if n != reference]
    for name in names:
        array = _array(plan, name)
        if array is None:
            continue
        for dim, size in _dim_map(array).items():
            if dim not in dims:
                dims[dim] = size
                if name != reference:
                    joined.add(dim)
            elif dims[dim] is None:
                dims[dim] = size
    return dims, joined


def changes(
    step: Step, plan: PlanDocument, *, spine: Sequence[Step] | Placement | None = None
) -> list[Change]:
    """One entry per dimension that the step changes or takes from another input.

    The reference array is the spine input of a
    spine step, else ``inputs[0]``. A dimension of another input that the
    reference lacks joins, and a join is not a change. Entries come in the order
    of the reference dimensions, then the joined ones, then the dimensions that
    only the output has. A step that changes nothing returns its joins and one
    ``none`` entry. A step with no known input array returns an empty list.

    ``spine`` is the spine or the placement of the plan, as :func:`spine` or
    :func:`place` return it. Default: the spine of the plan.
    """
    made = {o.name: o for s in plan.steps for o in s.outputs}
    if any(o.dims_unknown for o in [*step.outputs, *(made[i] for i in step.inputs if i in made)]):
        return [Change("unstated", None, words="?")]  # the config lists no dimensions: say so
    ins, joined = _input_dims(plan, step, _reference(plan, step, spine))
    if not step.inputs or not ins:
        return []
    outs = step_dims(step)
    transforms = {t.dim: t for t in step.transform}
    into = {t.into for t in step.transform if str(t.kind) == "contract-into" and t.into}
    entries: list[Change] = []

    def known(size: int | None, fallback: str | None = None) -> int | None:
        if size is not None:
            return size
        return outs.get(fallback) if fallback else None

    for dim in ins:
        tr = transforms.get(dim)
        kind = str(tr.kind) if tr else ""
        if kind == "contract-into" and tr is not None and tr.into:
            # a document contracts one column into several added ones, read as one key
            targets = [tr.into] + [
                t.dim for t in step.transform if t.kind == "introduce" and t.into == tr.into
            ]
            entries.append(
                Change(
                    "replaced",
                    dim,
                    into=tr.into,
                    size=outs.get(tr.into),
                    words=f"{dim} → {', '.join(str(t) for t in targets)}"
                    + (", overlapping" if tr.overlap else ""),
                )
            )
        elif kind == "rename" and tr is not None:
            new = getattr(tr, "into", None)
            entries.append(
                Change("renamed", dim, into=new, size=outs.get(new or ""), words=f"{dim} ↦ {new}")
            )
        elif kind == "reduce":
            if dim in outs:
                entries.append(Change("reduced", dim, size=outs[dim], words=f"↓ {dim}"))
            else:
                entries.append(Change("removed", dim, words=f"− {dim}"))
        elif kind == "select":
            if dim in outs:
                entries.append(
                    Change(
                        "subset",
                        dim,
                        size=known(tr.size if tr else None, dim),
                        words=_subset_words(plan, tr),
                    )
                )
            else:
                entries.append(Change("chosen", dim, words=f"− {dim}"))
        elif dim in into:
            continue  # the new side of a replacement, drawn by that entry
        elif dim not in outs:
            entries.append(Change("unstated", dim, words=f"? {dim}"))
        elif dim in joined:
            entries.append(Change("joins", dim))
        elif ins[dim] is not None and outs[dim] is not None and ins[dim] != outs[dim]:
            entries.append(
                Change("resized", dim, size=outs[dim], before=ins[dim], words=f"? {dim}")
            )
    for name, tr in transforms.items():
        if name in ins:
            continue
        if str(tr.kind) == "introduce" and tr.into in into:
            continue  # a column of the key a contraction goes into, drawn by that entry
        if str(tr.kind) == "introduce":
            entries.append(Change("introduced", name, size=known(tr.size, name), words=f"+ {name}"))
        elif str(tr.kind) == "reduce" and name not in outs:
            entries.append(Change("removed", name, words=f"− {name}"))
        elif str(tr.kind) == "select":
            entries.append(
                Change("subset", name, size=known(tr.size, name), words=_subset_words(plan, tr))
            )
    renamed = {getattr(t, "into", None) for t in step.transform if str(t.kind) == "rename"}
    stated = set(ins) | set(transforms) | into | renamed
    for dim in outs:
        if dim not in stated:
            entries.append(Change("unstated", dim, words=f"? {dim}"))
    if step.couples:
        entries.append(Change("couples", None, words=f"couples {', '.join(step.couples)}"))
    if not has_change(entries):
        entries.append(Change("none", None, words="no change"))
    return entries


def _subset_words(plan: PlanDocument, tr: Any) -> str:
    """``⊂ year``, or ``⊂ m by G`` when an array decides which labels stay."""
    if tr is not None and tr.by == "data" and tr.decided_by:
        array = next((a for a in plan.arrays if a.name == tr.decided_by), None)
        return f"⊂ {tr.dim} by {(array.symbol if array and array.symbol else tr.decided_by)}"
    return f"⊂ {tr.dim}"


# ----------------------------------------------------------------- counts


def cells(output: Output) -> int | None:
    """Cells of an output.

    ``rows`` when it is not null, else the product of the sizes. ``None`` when
    any size is unknown or the output has no dimension.
    """
    if output.rows is not None:
        return output.rows
    if not output.dims or any(d.size is None for d in output.dims):
        return None
    return prod(d.size for d in output.dims if d.size is not None)


def variables(output: Output) -> list[str]:
    """The variables named by the symbol of an output, split at top-level commas.

    ``Y, L`` gives two. ``f(z, β)`` gives one. Empty without a symbol.
    """
    text = output.symbol or ""
    parts: list[str] = []
    depth, start = 0, 0
    for i, ch in enumerate(text):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    parts.append(text[start:].strip())
    return [p for p in parts if p]


def format_count(value: int | None) -> str:
    """A count with thousands commas, or ``?``."""
    return "?" if value is None else f"{value:,}"


def size_text(size: int | None) -> str:
    """A dimension size as text: ``24,378`` or ``?``."""
    return format_count(size)


def _dim_part(d: Any, inspect: bool) -> str:
    """``year 80``, ``year ?`` in concept mode, or ``crop ragged by region`` in either."""
    return f"{d.name} {d.size_text if d.ragged_over else size_text(d.size if inspect else None)}"


def shape_text(output: Output, mode: str, *, table: bool = False) -> str:
    """The shape of an output: ``hierid 24,378 × year 80 × ...``.

    In ``concept`` mode every size prints as ``?``. With ``table`` and a known
    ``rows``, ``· 24,378 rows`` follows.
    """
    inspect = mode == "inspect"
    parts = [_dim_part(d, inspect) for d in output.dims]
    text = " × ".join(parts)
    if table and inspect and output.rows is not None:
        text += f" · {format_count(output.rows)} rows"
    return text


def shape_lines(output: Output, mode: str, width: int, *, table: bool = False) -> list[str]:
    """The shape text wrapped to ``width`` characters, only after `` ×``.

    Every line but the last ends with `` ×``. A part longer than ``width`` stays whole.
    """
    inspect = mode == "inspect"
    parts = [_dim_part(d, inspect) for d in output.dims]
    if table and inspect and output.rows is not None:
        parts[-1:] = [f"{parts[-1]} · {format_count(output.rows)} rows"] if parts else []
    lines: list[str] = []
    line = ""
    for i, part in enumerate(parts):
        piece = part + (" ×" if i < len(parts) - 1 else "")
        if line and len(line) + 1 + len(piece) > width:
            lines.append(line)
            line = piece
        else:
            line = f"{line} {piece}" if line else piece
    if line:
        lines.append(line)
    return lines


def bytes_text(value: int | None) -> str:
    """Bytes as ``62 MB``, ``195 kB`` or ``?`` (``okasa.provenance.text.human_bytes``)."""
    from okasa.provenance.text import human_bytes

    return human_bytes(value)


def variables_text(output: Output) -> str:
    """``2 variables`` when the symbol lists several variables, else the empty string."""
    count = len(variables(output))
    return f"{count} variables" if count > 1 else ""


def array_label(output: Output) -> tuple[str, bool]:
    """The label of an array and whether it is a symbol: the symbol, else the name."""
    if output.symbol:
        return output.symbol, True
    return output.name, False


def dim_sizes(
    plan: PlanDocument, arrays: Sequence[str] | None = None
) -> dict[str, list[int | None]]:
    """Every size each dimension has on the drawn arrays, ascending, ``None`` last.

    ``arrays`` limits the arrays. A legend prints ``90, 301``, never the size of
    ``plan.dims``.
    """
    found: dict[str, set[int | None]] = {}
    for step in plan.steps:
        for output in step.outputs:
            if arrays is not None and output.name not in arrays:
                continue
            for d in output.dims:
                found.setdefault(d.name, set()).add(d.size)
    return {
        name: sorted(s for s in sizes if s is not None) + ([None] if None in sizes else [])
        for name, sizes in found.items()
    }


def ragged_dims(plan: PlanDocument) -> dict[str, str]:
    """Dimension name to ``ragged by <dims>`` for each dimension of the plan that is ragged.

    A ragged dimension has no one size. A figure prints these words where a size would be.
    """
    found: dict[str, str] = {}
    for step in plan.steps:
        for output in step.outputs:
            for d in output.dims:
                if d.ragged_over:
                    found.setdefault(d.name, d.size_text)
    return found
