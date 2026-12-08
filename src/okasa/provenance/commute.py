"""Whether two steps of a plan commute: the index and feedback test.

The verdict comes from declared properties of the plan, never from a case by name:
``commutes``, ``conditions``, ``order_statistic``, the dimensions each step removes,
and the dimensions and ancestry of the fixed operands of a pointwise step.

A pointwise step ``g(X, F)`` commutes with a reduction over ``k`` only when

- ``F`` does not vary along ``k``: no operand holds ``k``,
- ``F`` is not computed by a reduction over ``k``. That is feedback: a reduction over
  ``k`` comes back as an operand of a per-cell step, as a yield cap does,
- and ``g`` commutes with sums, without condition or under the conditions it lists.

A select decided by data counts its deciding array as an operand: ``G`` that decides which
members stay may not hold ``k`` and may not be computed over ``k``.

Two reductions commute when both are sums with fixed weights, whose weights carry no
index the other removes. A sum and an order statistic do not commute.

A plan read from a document of a library takes no verdict from these properties. Two of its
steps differ in general when the document lists them in ``order_constraints``, and the reason is
the document's. A pair the document does not list is not stated: ``?``, never ``=``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from okasa.provenance.model import PlanDocument, Step

__all__ = [
    "SUM_VERBS",
    "Commutation",
    "commutation",
    "computed_over",
    "is_pointwise",
    "is_sum",
    "removed",
]

#: Verbs of a step that can be a sum with fixed weights, when it commutes.
SUM_VERBS = frozenset({"contract", "reduce", "resample", "statistic"})

Glyph = Literal["=", "≠", "?"]


@dataclass(frozen=True)
class Commutation:
    """The verdict on a pair of steps.

    Attributes
    ----------
    glyph
        ``=`` the two orders agree, ``≠`` they differ in general, ``?`` not declared.
    conditions
        For ``=``: ids of the vocabulary conditions under which it holds. Empty means
        it holds without condition.
    reason
        One clause on why: ``F varies with r``, ``B is computed from data over r``, or
        the property that is missing.
    order_statistic
        True when ``≠`` comes from a quantile or rank statistic.
    why
        Where the verdict comes from. ``constraint`` for a pair a document lists in its order
        constraints, ``unstated`` for a pair of a document it does not list.
    """

    glyph: Glyph
    conditions: tuple[str, ...] = ()
    reason: str = ""
    order_statistic: bool = False
    why: str = field(default="", compare=False)

    @property
    def conditional(self) -> bool:
        return self.glyph == "=" and bool(self.conditions)


def removed(step: Step) -> set[str]:
    """The dimensions a step removes: contracted or reduced."""
    return {t.dim for t in step.transform if t.kind in ("contract-into", "reduce")}


def is_pointwise(step: Step) -> bool:
    """True when a step removes no dimension and couples none: a per-cell map or a clip.

    An opaque step that couples dimensions is never pointwise.
    """
    return step.op != "load" and not removed(step) and not step.couples


def is_sum(step: Step) -> bool:
    """A reduction that is a sum with fixed weights: it commutes, maybe under conditions."""
    return (
        bool(removed(step))
        and step.op in SUM_VERBS
        and step.commutes in ("yes", "when")
        and not step.order_statistic
    )


def _made_by(plan: PlanDocument) -> dict[str, Step]:
    return {o.name: s for s in plan.steps for o in s.outputs}


def _dims_of(plan: PlanDocument, name: str) -> set[str]:
    for step in plan.steps:
        for out in step.outputs:
            if out.name == name:
                return {d.name for d in out.dims}
    return set()


def computed_over(plan: PlanDocument, name: str) -> set[str]:
    """Dimensions that some ancestor of an array removed: it was computed over them."""
    made_by = _made_by(plan)
    seen: set[str] = set()
    found: set[str] = set()
    queue = [made_by[name]] if name in made_by else []
    while queue:
        step = queue.pop()
        if step.id in seen:
            continue
        seen.add(step.id)
        found |= removed(step)
        queue += [made_by[i] for i in step.inputs if i in made_by]
    return found


def _symbol(plan: PlanDocument, name: str) -> str:
    for step in plan.steps:
        for out in step.outputs:
            if out.name == name and out.symbol:
                return out.symbol
    return name


def _letters(plan: PlanDocument, dims: Iterable[str]) -> str:
    symbols = {d.name: d.symbol or d.name for d in plan.dims}
    return ", ".join(symbols.get(d, d) for d in sorted(dims))


def fixed_operands(step: Step) -> list[str]:
    """The arrays a per-cell step does not map: its operands and the array that decides a select."""
    decided = [t.decided_by for t in step.transform if t.by == "data" and t.decided_by]
    return list(dict.fromkeys([*step.operands, *decided]))


def _operand_test(plan: PlanDocument, g: Step, over: set[str]) -> str:
    """The reason a fixed operand of ``g`` breaks the swap with a reduction over ``over``."""
    for name in fixed_operands(g):
        varies = _dims_of(plan, name) & over
        if varies:
            return f"{_symbol(plan, name)} varies with {_letters(plan, varies)}"
        back = computed_over(plan, name) & over
        if back:
            return f"{_symbol(plan, name)} is computed from data over {_letters(plan, back)}"
    return ""


def _weights_test(plan: PlanDocument, r: Step, other_removes: set[str]) -> tuple[str, ...]:
    """Indices that the weights of a sum carry and that the other step removes."""
    if not other_removes:
        return ()
    main = _main_input(plan, r)
    carried: set[str] = set()
    for name in r.inputs:
        if name == main:
            continue
        held = _dims_of(plan, name)
        if held & removed(r):
            carried |= held & other_removes
    return tuple(sorted(carried))


def _main_input(plan: PlanDocument, step: Step) -> str | None:
    """The input with most dimensions, which is never a weights array or an operand."""
    candidates = [i for i in step.inputs if i not in step.operands]
    return max(candidates, key=lambda i: len(_dims_of(plan, i)), default=None)


def _pointwise_with(plan: PlanDocument, g: Step, r: Step) -> Commutation:
    over = removed(r)
    reason = _operand_test(plan, g, over)
    if reason:
        return Commutation("≠", reason=reason, why="operand")
    if g.commutes == "no":
        return Commutation(
            "≠",
            reason="the step does not commute with sums",
            order_statistic=bool(g.order_statistic),
        )
    if g.commutes in (None, "unknown"):
        return Commutation("?", reason="commutation not declared", why="unknown")
    if not is_sum(r):
        if r.commutes == "no" or r.order_statistic:
            return Commutation(
                "≠",
                reason="the reduction is not a sum",
                order_statistic=bool(r.order_statistic),
            )
        return Commutation("?", reason="commutation not declared", why="unknown")
    conditions = tuple(dict.fromkeys([*g.conditions, *r.conditions]))
    return Commutation("=", conditions=conditions)


def _two_reductions(plan: PlanDocument, a: Step, b: Step) -> Commutation:
    sums = [s for s in (a, b) if is_sum(s)]
    if not sums:
        stat = any(s.order_statistic for s in (a, b))
        if stat and all(s.commutes == "no" for s in (a, b)):
            return Commutation("?", reason="neither step is a sum", why="no-sum")
        return Commutation("?", reason="neither step is a sum", why="no-sum")
    for mine, other in ((a, b), (b, a)):
        if not is_sum(mine):
            continue
        carried = _weights_test(plan, mine, removed(other))
        if carried:
            return Commutation(
                "?",
                reason=f"the weights of {mine.number} carry {_letters(plan, carried)}",
                why="weights",
            )
    if len(sums) == 2:
        return Commutation("=", conditions=tuple(dict.fromkeys([*a.conditions, *b.conditions])))
    other = b if sums[0] is a else a
    if other.commutes == "no" or other.order_statistic:
        return Commutation(
            "≠",
            reason=(
                "an order statistic is not a sum"
                if other.order_statistic
                else "the step does not commute with sums"
            ),
            order_statistic=bool(other.order_statistic),
        )
    return Commutation("?", reason="commutation not declared", why="unknown")


#: The reason of a pair of document steps with no order constraint.
UNSTATED = "the document states no order for this pair, so the plan is incomplete here"


def _from_document(plan: PlanDocument, a: Step, b: Step) -> Commutation:
    """The verdict a document states for two of its steps, and nothing else.

    A pair in ``order_constraints``, in either order, differs in general, for the reason the
    document gives. Every other pair is not stated. okasa derives no verdict of its own, and the
    steps between the two do not matter.
    """
    for pair in plan.order_constraints:
        if {pair.before, pair.after} == {a.id, b.id}:
            return Commutation("≠", reason=pair.reason, why="constraint")
    return Commutation("?", reason=UNSTATED, why="unstated")


def commutation(plan: PlanDocument, a: Step, b: Step) -> Commutation:
    """Whether running ``a`` then ``b`` gives the same values as ``b`` then ``a``.

    A plan read from a document (``planned`` or ``as-run``) takes the verdict from the
    document alone. An opaque step that couples dimensions (``couples``) is never claimed: ``?``.
    """
    if plan.source in ("planned", "as-run"):
        return _from_document(plan, a, b)
    if a.couples or b.couples:
        return Commutation("?", reason="an opaque step couples cells", why="couples")
    if is_pointwise(a) and is_pointwise(b):
        if a.commutes == "yes" and b.commutes == "yes":
            return Commutation("=")
        return Commutation("?", reason="neither step is a reduction", why="no-sum")
    if is_pointwise(a):
        return _pointwise_with(plan, a, b)
    if is_pointwise(b):
        return _pointwise_with(plan, b, a)
    return _two_reductions(plan, a, b)
