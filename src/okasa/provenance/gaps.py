"""The words every view uses for the completeness of a plan.

A plan states ``complete`` and lists its ``gaps``. Figures, the text
view, the methods paragraph, the stamp, PROV, RO-Crate and ``diff`` all take their
sentences from here, so they say the same thing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from okasa.provenance.model import Gap, PlanDocument
    from okasa.semantics.model import SemanticModel

__all__ = [
    "KIND_WORDS",
    "completeness",
    "gap_line",
    "gap_lines",
    "state_word",
    "unknown_step_gaps",
]

#: What each kind of gap means, in a few words.
KIND_WORDS = {
    "unknown-op": "unknown operation",
    "unknown-key": "unknown key",
    "not-modelled": "not modelled",
    "upstream": "steps before the tool",
    "newer-list": "newer operation list",
    "unknown-version": "document not read",
    "invalid-document": "invalid document",
    "conflict": "conflict with okasa's notation",
}


def state_word(plan: PlanDocument) -> str:
    """``complete``, ``incomplete`` or ``completeness not stated``."""
    if plan.complete is None:
        return "completeness not stated"
    return "complete" if plan.complete else "incomplete"


def completeness(plan: PlanDocument) -> str:
    """One sentence on the completeness of a plan."""
    if plan.complete is None:
        return "The plan does not state whether it is complete."
    if plan.complete:
        return "Complete: the plan states every step the run takes."
    n = len(plan.gaps)
    return f"Incomplete: the plan has {n} gap{'s' if n != 1 else ''}. A figure marks them."


def _step_name(plan: PlanDocument, step_id: str | None) -> str:
    if step_id is None:
        return ""
    for step in plan.steps:
        if step.id == step_id:
            return f"{step.number} {step.title}"
    return step_id


def gap_line(plan: PlanDocument, gap: Gap) -> str:
    """``not modelled · 2.3 window means: <sentence>``, for one gap."""
    where = _step_name(plan, gap.step)
    key = f" [{gap.key}]" if gap.key else ""
    head = f"{KIND_WORDS.get(gap.kind, gap.kind)}"
    if where:
        head += f" · {where}"
    return f"{head}{key}: {gap.text}"


def gap_lines(plan: PlanDocument) -> list[str]:
    """One line per gap, in plan order."""
    return [gap_line(plan, gap) for gap in plan.gaps]


UNKNOWN_STEP = "The spec does not say what this step does to the dimensions."
UNKNOWN_STEP_COMPLETE = (
    "The spec says the plan is complete, but it does not say what this step does to the dimensions."
)


def unknown_step_gaps(model: SemanticModel) -> list[dict[str, Any]]:
    """A gap for each step a spec marks ``unknown`` and gives no output dimensions.

    A step the spec already names in ``meta.plan.gaps`` gets none. Every view of a spec plan
    takes these gaps from here, so a step that is not described is never drawn as understood.
    """
    stated = model.spec.meta.get("plan") if isinstance(model.spec.meta, dict) else None
    stated = stated if isinstance(stated, dict) else {}
    named = {g.get("step") for g in stated.get("gaps") or () if isinstance(g, dict)}
    text = UNKNOWN_STEP_COMPLETE if stated.get("complete") is True else UNKNOWN_STEP
    found = []
    for node in model.nodes:
        if node.id in named or not node.is_op:
            continue
        if not getattr(getattr(node.spec, "transform", None), "unknown", False):
            continue
        kinds = {n.id: n for n in model.nodes}
        out = [
            kinds[e.target]
            for e in model.spec.edges
            if e.source == node.id and e.kind == "data" and e.target in kinds
        ]
        out = [n for n in out if not n.is_op]
        if all(n.dims is None for n in out):
            found.append({"kind": "unknown-op", "step": node.id, "text": text})
    return found
