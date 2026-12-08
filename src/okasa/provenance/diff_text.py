"""The text view of a plan diff, in the style of the text view of a plan."""

from __future__ import annotations

from okasa.provenance.diff import _HEADINGS, KINDS, PlanDiff, PlanSide
from okasa.provenance.text import _table

__all__ = ["render_diff"]


def render_diff(diff: PlanDiff) -> str:
    """Return the text view of a diff: a header, one table per kind of change, a footer."""
    a, b = diff.a, diff.b
    lines = [
        f"a: {a.label} · {_state(a)} · {a.steps} steps",
        f"b: {b.label} · {_state(b)} · {b.steps} steps",
        "",
    ]
    if diff.same:
        lines += _same(diff)
        tail = _notes(diff) + _annotations(diff, blank=True) + _plan(diff)
        return "\n".join(lines + tail).rstrip("\n") + "\n"
    for kind in KINDS:
        changes = diff.of_kind(kind)
        if not changes:
            continue
        rows = [["", "", "a", "b"]]
        for change in changes:
            rows.append([change.what, change.detail, change.a or "-", change.b or "-"])
        lines += [_HEADINGS[kind], *_table(rows), ""]
    touched = diff.changed_steps()
    count = len(diff.changes)
    noun = "change" if count == 1 else "changes"
    lines.append(
        f"{count} {noun}. Nodes of b touched: {len(touched)}. "
        "- marks a value absent on that side. The figure marks the touched nodes."
    )
    if a.mode != b.mode:
        lines.append(f"a is {a.mode} and b is {b.mode}: sizes known on one side only differ.")
    if {a.source, b.source} == {"planned", "as-run"}:
        lines.append(
            f"a is {a.source} and b is {b.source}: a measurement is compared only when "
            "both sides record it."
        )
    lines += _notes(diff)
    lines += _annotations(diff, blank=True)
    lines += _plan(diff)
    return "\n".join(lines) + "\n"


def _state(side: PlanSide) -> str:
    """The word after the file name: planned or as-run for a document, else the mode."""
    return side.mode if side.source == "config" else side.source


def _same(diff: PlanDiff) -> list[str]:
    a, b = diff.a.source, diff.b.source
    if {a, b} == {"planned", "as-run"}:
        return [
            "No difference: the run took the steps the dry run planned.",
            "A planned side cannot hold measurements: rows, hashes, coverage, refusals fired "
            "or times. None is compared.",
        ]
    if a == b == "as-run":
        return ["No difference: the two runs took the same steps and measured the same."]
    return ["No difference in config, inputs, shapes, sizes or steps."]


def _notes(diff: PlanDiff) -> list[str]:
    return ["", *diff.notes] if diff.notes else []


def _plan(diff: PlanDiff) -> list[str]:
    """Changes of the plan, not of the run. They do not change the exit code."""
    if not diff.plan:
        return []
    rows = [["", "", "a", "b"]]
    for change in diff.plan:
        rows.append([change.what, change.detail, change.a or "-", change.b or "-"])
    count = len(diff.plan)
    note = (
        f"{count} change{'s' if count != 1 else ''} of the plan, not of the run: its format, "
        "its completeness or what it knows of a step. They do not change the exit code."
    )
    return ["", "PLAN", *_table(rows), "", note]


def _annotations(diff: PlanDiff, blank: bool = False) -> list[str]:
    """The last table: annotation keys that differ. It does not change the exit code."""
    if not diff.annotations:
        return []
    rows = [["scope", "key", "a", "b"]]
    for change in diff.annotations:
        rows.append([change.detail, change.what, change.a or "-", change.b or "-"])
    count = len(diff.annotations)
    note = (
        f"{count} annotation{'s' if count != 1 else ''} differ. "
        "They do not change the exit code and the figure does not mark them."
    )
    return [*([""] if blank else []), "ANNOTATIONS", *_table(rows), "", note]
