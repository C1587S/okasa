"""The difference between two plans: config, inputs, shapes, sizes and steps.

One model serves the text view (``okasa diff A B``) and the figure
(``okasa diff A B --figure``), so both always say the same.
Steps are matched by id. Nothing is read beyond the two plans.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from okasa.provenance.model import RESTAMP, Output, PlanDocument, Step
from okasa.provenance.text import compact_key, human_bytes

__all__ = ["Change", "PlanDiff", "PlanSide", "diff_figure", "diff_plans", "read_side"]

ChangeKind = Literal[
    "config", "input", "shape", "size", "step", "refusal", "coverage", "annotation", "plan"
]
#: Kinds in the order the text view prints them.
KINDS: tuple[str, ...] = ("config", "input", "shape", "size", "step", "refusal", "coverage")
_HEADINGS = {
    "config": "CONFIG",
    "input": "INPUTS",
    "shape": "SHAPES",
    "size": "SIZES",
    "step": "STEPS",
    "refusal": "REFUSALS",
    "coverage": "COVERAGE",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Change(_Model):
    """One difference between plan A and plan B."""

    kind: ChangeKind = Field(description="config, input, shape, size, step, refusal or coverage.")
    what: str = Field(description="The config key, or the step number and array symbol.")
    detail: str = Field("", description="A second line: the file, the dims or the dtype.")
    a: str = Field(description="The value in A, '' when absent.")
    b: str = Field(description="The value in B, '' when absent.")
    steps: list[str] = Field(
        default_factory=list,
        description="Node ids in B this change touches: steps, and the arrays whose shape "
        "or size changed.",
    )


class PlanSide(_Model):
    """What names one side of a diff."""

    label: str = Field(description="The file or the name it was read from.")
    mode: str = Field(description="concept or inspect.")
    source: str = Field("config", description="config, planned or as-run.")
    steps: int = Field(description="Number of steps.")
    config_sha256: str = ""


class PlanDiff(_Model):
    """The changes from plan A to plan B, grouped by kind in a fixed order."""

    a: PlanSide
    b: PlanSide
    changes: list[Change] = Field(default_factory=list)
    annotations: list[Change] = Field(
        default_factory=list,
        description="Annotation keys that differ, on the run or on a step. "
        "They are not in changes: they do not change the exit code and are not marked "
        "in the figure.",
    )
    plan: list[Change] = Field(
        default_factory=list,
        description="Changes of the plan, not of the run: format version, completeness, gaps "
        "and the properties of steps. They do not change the exit code.",
    )
    notes: list[str] = Field(
        default_factory=list,
        description="Lines the text view prints for the reader that are not changes: the "
        "coverage of an as-run side set against a planned one.",
    )

    @property
    def same(self) -> bool:
        """True when nothing differs."""
        return not self.changes

    def changed_steps(self) -> list[str]:
        """Ids of the steps of B that some change touches, in the order of the changes."""
        out: list[str] = []
        for change in self.changes:
            for step in change.steps:
                if step not in out:
                    out.append(step)
        return out

    def of_kind(self, kind: str) -> list[Change]:
        """The changes of one kind."""
        return [c for c in self.changes if c.kind == kind]

    def text(self) -> str:
        """The text view of the diff."""
        from okasa.provenance.diff_text import render_diff

        return render_diff(self)


# ---------------------------------------------------------------- reading


def read_side(
    target: str | Path | PlanDocument,
    *,
    adapter: str | None = None,
    inspect: bool = False,
    call: str | Path | None = None,
    private: bool = False,
) -> PlanDocument:
    """A plan from a stamped output, a ``plan.json`` or a config read with an adapter.

    With ``private=True`` a plan read from a file has any absolute path made private,
    unless a site file next to it declares the root.

    Raises
    ------
    ValueError
        When the target holds no plan and no adapter is named.
    """
    if isinstance(target, PlanDocument):
        return target
    from okasa.provenance.stamp import find_plan, private_plan

    found = find_plan(target)
    if found is not None:
        if not private:
            return found
        return private_plan(found, Path(target).parent)
    if adapter is None:
        from okasa.adapters import detect_document

        adapter = detect_document(target)
    if adapter is None:
        raise ValueError(
            f"{target} holds no okasa plan. {RESTAMP} For a config file, name the adapter with "
            "--adapter"
        )
    from okasa.provenance.build import plan

    return plan(target, adapter=adapter, inspect=inspect, call=call)


# ---------------------------------------------------------------- compare


def _config_values(document: PlanDocument) -> dict[str, tuple[str, list[str]]]:
    """Config key to (value, ids of the steps it sets), from the spec and the dims."""
    steps_of: dict[str, list[str]] = {}
    for step in document.steps:
        for key in step.config_keys:
            steps_of.setdefault(key.removeprefix("call: "), []).append(step.id)
    values: dict[str, str] = {}
    nodes = (document.spec or {}).get("nodes", [])
    for node in nodes:
        for record in node.get("config", None) or ():
            key = str(record.get("key", ""))
            value = record.get("value")
            if key and value is not None:
                values.setdefault(key, str(value))
                if node.get("id") and node["id"] not in steps_of.setdefault(key, []):
                    steps_of[key].append(str(node["id"]))
    for dim in document.dims:
        if dim.key and dim.values is not None:
            values.setdefault(dim.key, ", ".join(dim.values))
    known = {s.id for s in document.steps}
    return {k: (v, [s for s in steps_of.get(k, []) if s in known]) for k, v in values.items()}


def _shape(output: Output) -> str:
    sizes = [d.size for d in output.dims]
    if not sizes:
        return ""
    return " × ".join("?" if s is None else f"{s:,}" for s in sizes)


def _dims(output: Output) -> str:
    return " ".join(d.name for d in output.dims)


def _outputs(document: PlanDocument) -> dict[str, tuple[Step, Output]]:
    return {o.name: (s, o) for s in document.steps for o in s.outputs}


def _name(step: Step, output: Output) -> str:
    return f"{step.number} {output.symbol or output.name}"


def _library(document: PlanDocument) -> str | None:
    record = document.document
    if record is None or record.library is None:
        return None
    parts = [p for p in (record.library.commit, record.library.version) if p]
    return " · ".join(parts)


def _compare_config(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    left, right = _config_values(a), _config_values(b)
    stage_a = a.document.stage if a.document else None
    stage_b = b.document.stage if b.document else None
    if stage_a != stage_b and (a.document and b.document):
        yield Change(kind="config", what="stage", a=stage_a or "", b=stage_b or "")
    lib_a, lib_b = _library(a), _library(b)
    if lib_a is not None and lib_b is not None and lib_a != lib_b:
        yield Change(kind="config", what="library", a=lib_a, b=lib_b)
    for key in [*left, *(k for k in right if k not in left)]:
        va, _ = left.get(key, ("", []))
        vb, steps = right.get(key, ("", []))
        if va != vb:
            yield Change(kind="config", what=compact_key(key), a=va, b=vb, steps=steps)
    if a.config.sha256 != b.config.sha256 and not any(left.get(k) != right.get(k) for k in right):
        yield Change(
            kind="config",
            what=Path(b.config.path).name,
            detail="file hash",
            a=a.config.sha256[:8],
            b=b.config.sha256[:8],
        )


def _touched(step: Step, output: Output) -> list[str]:
    return list(dict.fromkeys([step.id, output.name]))


def _both(x: object, y: object) -> bool:
    """True when both sides record a measurement."""
    return x not in (None, "") and y not in (None, "")


def _measured(a: PlanDocument, b: PlanDocument) -> bool:
    """True when a side is read from a document: a measurement counts only if both hold it."""
    return a.source != "config" or b.source != "config"


def _input_changed(a: PlanDocument, b: PlanDocument, out_a: Output, out_b: Output) -> bool:
    if _measured(a, b):
        return (_both(out_a.sha256, out_b.sha256) and out_a.sha256 != out_b.sha256) or (
            _both(out_a.file, out_b.file) and out_a.file != out_b.file
        )
    return out_a.sha256 != out_b.sha256 or out_a.file != out_b.file


def _rows(value: int | None) -> str:
    return "" if value is None else f"{value:,}"


def _compare_outputs(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    left, right = _outputs(a), _outputs(b)
    for name, (step_b, out_b) in right.items():
        if name not in left:
            continue
        _, out_a = left[name]
        what = _name(step_b, out_b)
        if step_b.op == "load" and _input_changed(a, b, out_a, out_b):
            yield Change(
                kind="input",
                what=what,
                detail=Path(out_b.file or out_a.file or "?").name,
                a=f"sha {out_a.sha256[:8]}" if out_a.sha256 else (out_a.file or "?"),
                b=f"sha {out_b.sha256[:8]}" if out_b.sha256 else (out_b.file or "?"),
                steps=[step_b.id],
            )
        if [d.name for d in out_a.dims] != [d.name for d in out_b.dims] or _shape(out_a) != _shape(
            out_b
        ):
            yield Change(
                kind="shape",
                what=what,
                detail=_dims(out_b),
                a=_shape(out_a) or _dims(out_a),
                b=_shape(out_b) or _dims(out_b),
                steps=_touched(step_b, out_b),
            )
        if _measured(a, b) and _both(out_a.rows, out_b.rows) and out_a.rows != out_b.rows:
            yield Change(
                kind="size",
                what=what,
                detail="rows",
                a=_rows(out_a.rows),
                b=_rows(out_b.rows),
                steps=_touched(step_b, out_b),
            )
        if out_a.bytes != out_b.bytes or out_a.dtype != out_b.dtype:
            yield Change(
                kind="size",
                what=what,
                detail=out_b.dtype or out_a.dtype or "",
                a=human_bytes(out_a.bytes),
                b=human_bytes(out_b.bytes),
                steps=_touched(step_b, out_b),
            )


def _place(step: Step) -> str:
    return " · ".join(p for p in (step.pass_, step.unit) if p)


def _compare_steps(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    left = {s.id: s for s in a.steps}
    right = {s.id: s for s in b.steps}

    def name(document: PlanDocument, step: Step) -> str:
        # The id of a document step is the name of its op, which says more than the verb.
        return step.op if document.source == "config" else step.id

    for step in a.steps:
        if step.id not in right:
            yield Change(kind="step", what=step.number, detail=step.title, a=name(a, step), b="")
    for step in b.steps:
        old = left.get(step.id)
        if old is None:
            yield Change(
                kind="step",
                what=step.number,
                detail=step.title,
                a="",
                b=name(b, step),
                steps=[step.id],
            )
            continue
        if (old.op, old.formula) != (step.op, step.formula):
            yield Change(
                kind="step",
                what=step.number,
                detail=step.title,
                a=old.formula or old.op,
                b=step.formula or step.op,
                steps=[step.id],
            )
        if _both(_place(old), _place(step)) and _place(old) != _place(step):
            yield Change(
                kind="step",
                what=step.number,
                detail=f"{step.title} · pass and unit",
                a=_place(old),
                b=_place(step),
                steps=[step.id],
            )


def _value_text(value: Any) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _compare_params(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """A param of a matched step whose value differs is a config change that touches it."""
    left = {s.id: s for s in a.steps}
    for step in b.steps:
        old = left.get(step.id)
        if old is None:
            continue
        for key in [*old.params, *(k for k in step.params if k not in old.params)]:
            x, y = old.params.get(key), step.params.get(key)
            if x != y:
                yield Change(
                    kind="config",
                    what=f"{step.number} {step.id} · {key}",
                    a=_value_text(x),
                    b=_value_text(y),
                    steps=[step.id],
                )


def _compare_rows(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """Rows a step read or made, when both plans record them."""
    left = {s.id: s for s in a.steps}
    for step in b.steps:
        old = left.get(step.id)
        if old is None:
            continue
        for name, label in (("rows_in", "rows in"), ("rows_out", "rows out")):
            x, y = getattr(old, name), getattr(step, name)
            if _both(x, y) and x != y:
                yield Change(
                    kind="size",
                    what=f"{step.number} {step.id}",
                    detail=label,
                    a=_rows(x),
                    b=_rows(y),
                    steps=[step.id],
                )


def _known(b: PlanDocument, step: str | None) -> list[str]:
    return [step] if step and step in {s.id for s in b.steps} else []


def _refusals(document: PlanDocument) -> dict[tuple[str, str | None], tuple[int, str, str]]:
    """``(check, step)`` to (count, unit, reason) of the refusals that fired."""
    out: dict[tuple[str, str | None], tuple[int, str, str]] = {}
    for r in (document.document.refusals if document.document else None) or []:
        count = out.get((r.check, r.step), (0, r.unit, r.reason))[0]
        out[(r.check, r.step)] = (count + r.count, r.unit, r.reason)
    return out


def _compare_refusals(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """Refusals that fired, by ``(check, step)``.

    A planned plan expects none, so each refusal of an as-run plan is a change against it,
    on whichever side the as-run plan stands. A side that records none is compared as empty,
    and nothing is compared when neither side records them.
    """
    if not any(d.document and d.document.refusals is not None for d in (a, b)):
        return
    before = _refusals(a)
    now = _refusals(b)
    for key in [*now, *(k for k in before if k not in now)]:
        x, y = before.get(key), now.get(key)
        if x is not None and y is not None and x[0] == y[0]:
            continue
        reason = (y or x or (0, "", ""))[2]
        yield Change(
            kind="refusal",
            what=key[0],
            detail=reason,
            a=f"{x[0]} {x[1]}" if x else "",
            b=f"{y[0]} {y[1]}" if y else "",
            steps=_known(b, key[1]) or _known(a, key[1]),
        )


def _share(value: float | None) -> str:
    return "" if value is None else f"{value:g}"


def _compare_coverage(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """Between two as-run plans: targets, what is left out, partial targets, basis behind."""
    x, y = a.coverage, b.coverage
    if a.source != "as-run" or b.source != "as-run" or x is None or y is None:
        return
    touches = _known(b, y.step)

    def change(what: str, detail: str, left: str, right: str) -> Change:
        return Change(kind="coverage", what=what, detail=detail, a=left, b=right, steps=touches)

    if x.targets != y.targets:
        yield change("targets", "", _rows(x.targets), _rows(y.targets))
    left_a = {r.reason: r.count for r in x.left_out or []}
    left_b = {r.reason: r.count for r in y.left_out or []}
    for reason in [*left_a, *(r for r in left_b if r not in left_a)]:
        if left_a.get(reason) != left_b.get(reason):
            yield change(
                "left out",
                reason,
                _rows(left_a.get(reason)),
                _rows(left_b.get(reason)),
            )
    pa, pb = x.partial, y.partial
    if (pa.count if pa else None) != (pb.count if pb else None):
        yield change(
            "partial", "targets", _rows(pa.count if pa else None), _rows(pb.count if pb else None)
        )
    if (pa.smallest if pa else None) != (pb.smallest if pb else None):
        yield change(
            "partial",
            "smallest share",
            _share(pa.smallest if pa else None),
            _share(pb.smallest if pb else None),
        )
    if x.basis_behind != y.basis_behind:
        yield change("basis behind", "at least", _share(x.basis_behind), _share(y.basis_behind))


def _coverage_note(side: str, document: PlanDocument) -> str:
    """One line with the coverage of an as-run side that a planned side cannot hold."""
    cover = document.coverage
    if cover is None:
        return f"Coverage in {side} (as-run): not recorded."
    if not cover.weighted:
        return (
            f"Coverage in {side} (as-run): no weights, every source region is a row of the product."
        )
    parts = [f"{cover.targets:,} targets"] if cover.targets is not None else []
    out = sum(r.count for r in cover.left_out or [])
    if cover.left_out is not None:
        parts.append(f"{out:,} left out")
    if cover.partial is not None:
        text = f"{cover.partial.count:,} partial"
        if cover.partial.smallest is not None:
            text += f", smallest share {cover.partial.smallest:g}"
        parts.append(text)
    if cover.basis_behind is not None:
        pct = math.floor(cover.basis_behind * 100)
        parts.append(f"at least {pct} % of the {cover.basis or 'basis'} arrives")
    return f"Coverage in {side} (as-run): " + (", ".join(parts) or "not recorded") + "."


def _notes(a: PlanDocument, b: PlanDocument) -> list[str]:
    """Lines for the reader that are not changes (section 8 of the readers spec)."""
    out: list[str] = []
    if (a.source == "config") != (b.source == "config"):
        out.append(
            "A is read from a config and B from a document. Their step ids differ, "
            "so most steps show as added and removed."
            if a.source == "config"
            else "A is read from a document and B from a config. Their step ids differ, "
            "so most steps show as added and removed."
        )
    if {a.source, b.source} == {"planned", "as-run"}:
        side, run = ("a", a) if a.source == "as-run" else ("b", b)
        out.append(_coverage_note(side, run))
    return out


def _compare_annotations(a: PlanDocument, b: PlanDocument) -> list[Change]:
    """Keys that differ in value, on the run first, then on steps in the order of B then A."""
    from okasa.provenance.runtext import value_text

    scopes: list[tuple[str, Mapping[str, Any], Mapping[str, Any]]] = [
        ("run", a.annotations.run, b.annotations.run)
    ]
    numbers = {s.id: s.number for s in a.steps} | {s.id: s.number for s in b.steps}
    order = [s.id for s in b.steps] + [s.id for s in a.steps if s.id not in {t.id for t in b.steps}]
    for step_id in order:
        scopes.append(
            (
                numbers[step_id],
                a.annotations.steps.get(step_id, {}),
                b.annotations.steps.get(step_id, {}),
            )
        )
    out: list[Change] = []
    for scope, left, right in scopes:
        for key in sorted({*left, *right}):
            if key in left and key in right and left[key] == right[key]:
                continue
            out.append(
                Change(
                    kind="annotation",
                    what=key,
                    detail=scope,
                    a=value_text(left[key]) if key in left else "",
                    b=value_text(right[key]) if key in right else "",
                )
            )
    return out


_PROPERTIES = {
    "linear": "linear",
    "commutes": "commutes",
    "conditions": "conditions",
    "couples": "couples",
    "operands": "operands",
    "stated_linear": "stated linear",
    "stated_transforms": "stated transforms",
}


def _compare_plan(a: PlanDocument, b: PlanDocument) -> list[Change]:
    """Differences of the plan itself: completeness, gaps and step properties."""
    from okasa.provenance.gaps import gap_line, state_word

    out: list[Change] = []
    if a.complete != b.complete:
        out.append(Change(kind="plan", what="complete", a=state_word(a), b=state_word(b)))
    left = {gap_line(a, g) for g in a.gaps}
    right = {gap_line(b, g) for g in b.gaps}
    for line in sorted(left - right):
        out.append(Change(kind="plan", what="gap", a=line, b=""))
    for line in sorted(right - left):
        out.append(Change(kind="plan", what="gap", a="", b=line))
    old = {s.id: s for s in a.steps}
    for step in b.steps:
        before = old.get(step.id)
        if before is None:
            continue
        for name in _PROPERTIES:
            x, y = getattr(before, name), getattr(step, name)
            if x != y and not (isinstance(x, list) and not x and not y):
                text = {True: "true", False: "false", None: "-"}
                out.append(
                    Change(
                        kind="plan",
                        what=f"{step.number} {_PROPERTIES[name]}",
                        detail=step.title,
                        a=" ".join(x) if isinstance(x, list) else text.get(x, str(x)),
                        b=" ".join(y) if isinstance(y, list) else text.get(y, str(y)),
                        steps=[step.id],
                    )
                )
    out.extend(_compare_pairs(a, b))
    out.extend(_compare_dims(a, b))
    out.extend(_compare_step_structure(a, b))
    out.extend(_compare_document(a, b))
    return out


def _words(values: list[str]) -> str:
    return " ".join(values)


def _compare_dims(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """A dimension that gains or loses its ragged length."""
    left = {d.name: d for d in a.dims}
    for dim in b.dims:
        old = left.get(dim.name)
        if old is not None and old.ragged_over != dim.ragged_over:
            yield Change(
                kind="plan",
                what=f"dim {dim.name} · ragged over",
                a=_words(old.ragged_over),
                b=_words(dim.ragged_over),
            )


def _structure(step: Step) -> dict[str, str]:
    """What a step states beyond its kind: overlap, broadcast, a select by data, producers."""
    out: dict[str, str] = {}
    broadcast = [t.dim for t in step.transform if t.kind == "broadcast"]
    if broadcast:
        out["broadcast"] = _words(broadcast)
    for t in step.transform:
        if t.overlap is not None:
            out[f"overlap {t.dim}"] = "yes" if t.overlap else "no"
        if t.by is not None or t.decided_by:
            decided = f" ({t.decided_by})" if t.decided_by else ""
            out[f"select {t.dim} by"] = f"{t.by or 'data'}{decided}"
    if step.produced_by:
        out["produced by"] = "; ".join(
            f"{p.title} ({p.by})" if p.by else p.title for p in step.produced_by
        )
    return out


def _compare_step_structure(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    left = {s.id: s for s in a.steps}
    for step in b.steps:
        old = left.get(step.id)
        if old is None:
            continue
        x, y = _structure(old), _structure(step)
        for key in [*x, *(k for k in y if k not in x)]:
            if x.get(key) != y.get(key):
                yield Change(
                    kind="plan",
                    what=f"{step.number} {step.title} · {key}",
                    a=x.get(key, ""),
                    b=y.get(key, ""),
                    steps=[step.id],
                )


#: How a diff shows a pair of steps that has no order constraint on one side.
NOT_STATED = "not stated"


def _pairs(document: PlanDocument) -> dict[tuple[str, str], str]:
    """``(earlier step id, later step id)`` to the reason, from the order constraints."""
    return {(p.before, p.after): p.reason for p in document.order_constraints}


def _compare_pairs(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """An order constraint that one side states and the other does not, or with a new reason.

    It is named by both step numbers. The side with no constraint reads ``not stated``."""
    left, right = _pairs(a), _pairs(b)
    numbers = {s.id: s.number for s in a.steps} | {s.id: s.number for s in b.steps}
    known = {s.id for s in a.steps} & {s.id for s in b.steps}
    for key in [*left, *(k for k in right if k not in left)]:
        if key[0] not in known or key[1] not in known or left.get(key) == right.get(key):
            continue
        yield Change(
            kind="plan",
            what=f"order {numbers[key[0]]} before {numbers[key[1]]}",
            detail=key[1],
            a=left.get(key, NOT_STATED),
            b=right.get(key, NOT_STATED),
            steps=[key[1]],
        )


def _compare_document(a: PlanDocument, b: PlanDocument) -> Iterator[Change]:
    """The versions the document states and the contract it follows."""
    if a.document is None or b.document is None:
        return
    for name, label in (
        ("schema_version", "document schema version"),
        ("ops_list_version", "op list version"),
        ("contract", "contract"),
    ):
        x, y = getattr(a.document, name), getattr(b.document, name)
        if x != y:
            yield Change(
                kind="plan",
                what=label,
                a="" if x is None else str(x),
                b="" if y is None else str(y),
            )


def _side(document: PlanDocument, label: str | None) -> PlanSide:
    return PlanSide(
        label=label or Path(document.config.path).name,
        mode=document.mode,
        source=document.source,
        steps=len(document.steps),
        config_sha256=document.config.sha256,
    )


def diff_plans(
    a: PlanDocument,
    b: PlanDocument,
    *,
    labels: tuple[str | None, str | None] | Mapping[str, Any] = (None, None),
) -> PlanDiff:
    """The changes from plan A to plan B.

    Parameters
    ----------
    a, b
        The two plans. Steps are matched by id.
    labels
        How to name A and B in the views, for example the files they came from.
    """
    names = tuple(labels.values()) if isinstance(labels, Mapping) else tuple(labels)
    changes = [
        *_compare_config(a, b),
        *_compare_outputs(a, b),
        *_compare_steps(a, b),
        *_compare_params(a, b),
        *_compare_rows(a, b),
        *_compare_refusals(a, b),
        *_compare_coverage(a, b),
    ]
    changes.sort(key=lambda c: KINDS.index(c.kind))
    return PlanDiff(
        a=_side(a, names[0]),
        b=_side(b, names[1]),
        changes=changes,
        # A dry run holds no annotation of a run, so none is compared against it.
        annotations=[] if "planned" in (a.source, b.source) else _compare_annotations(a, b),
        plan=_compare_plan(a, b),
        notes=_notes(a, b),
    )


def diff_figure(
    diff: PlanDiff,
    b: PlanDocument,
    *,
    layout: str | None = "mission",
    theme: str = "paper",
    **options: Any,
) -> Any:
    """The scene of the flow of B with the changed steps marked (design section 8).

    Changed steps keep full weight and print ``Δ <kinds>``. Everything else is
    dimmed. A diff figure shows no track: both would dim the rest of the figure.
    """
    if options.get("track"):
        raise ValueError("a diff figure shows no track: both dim everything else")
    if b.spec is None:
        raise ValueError("plan B carries no flow spec to draw")
    from okasa.flow import Flow
    from okasa.scene.diff import mark_diff
    from okasa.spec.io import from_dict
    from okasa.themes import load_theme

    flow = Flow.from_spec(from_dict(b.spec, origin="plan B"))  # type: ignore[arg-type]
    flow.bind_plan(b)
    scene = flow.scene(layout, theme=theme, **options)
    kinds: dict[str, list[str]] = {}
    new_in_b: list[str] = []
    for change in diff.changes:
        if change.kind == "step" and not change.a:
            new_in_b.extend(change.steps)
            continue
        for step in change.steps:
            kinds.setdefault(step, []).append(change.kind)
    only_in_a = [f"{c.what} {c.detail}".strip() for c in diff.of_kind("step") if c.a and not c.b]
    return mark_diff(scene, kinds, load_theme(theme), only_in_a=only_in_a, new_in_b=new_in_b)
