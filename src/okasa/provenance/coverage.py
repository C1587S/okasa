"""The coverage of a plan read from a document, and the words every view prints for it.

The text view, the Sankey, ``minard`` and the methods paragraph all read :func:`facts` and
print what the functions here return, so the views cannot disagree. A spec can state coverage in
``meta.plan.coverage``. That is the ``stated`` state: okasa did not measure it, and the words
never say manifest, targets or weight basis. okasa reads no array value and no target id. It adds
the counts of ``left_out`` and subtracts the sum from ``targets``. Numbers print as the document
writes them. Reasons print as the document names them. A number the document does not hold prints
``?`` in a figure and ``not recorded`` in prose, never 0.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable
from dataclasses import dataclass

from okasa.provenance.model import PlanDocument, Step

__all__ = [
    "Facts",
    "KeyLine",
    "Stated",
    "facts",
    "footer_line",
    "key_lines",
    "loss_label",
    "methods_sentences",
    "notice_line",
    "num",
    "partial_line",
    "stated_label",
    "stated_lines",
    "stated_methods",
    "stated_splits",
    "stub_kind",
    "text_lines",
    "year_line",
]

NOT_RECORDED = "not recorded"
#: The states of the page: nothing to say, a dry run, a block, no block, no weights.
NONE, PLANNED, MEASURED, UNRECORDED, UNWEIGHTED, STATED = (
    "none",
    "planned",
    "measured",
    "not recorded",
    "no weights",
    "stated",
)
UNRECORDED_SENTENCE = "The manifest holds no target coverage."
UNREAD_SENTENCE = "okasa did not read the document."


def _unread(plan: PlanDocument) -> bool:
    """True when the document was refused: okasa read none of it, so it records nothing to say."""
    return plan.document is not None and plan.document.library is None


NO_WEIGHTS_SENTENCE = "the run applies no weights."
PLANNED_SENTENCE = "Planned: coverage is measured by the run."
#: Where the detail column of the text view starts.
DETAIL_AT = 20


def num(value: float | int) -> str:
    """A number as the document writes it: ``0.8915``, ``1`` for 1.0, ``33``."""
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


STATED_HEAD = "stated in the spec. okasa did not measure it"
STATED_FOOTER = "Coverage is stated in the spec. okasa did not measure it."


@dataclass(frozen=True)
class Stated:
    """One entry a spec states: ``total`` entries of ``dim`` enter a step and some leave."""

    step_id: str
    step: str
    title: str
    dim: str
    noun: str
    total: int
    left_out: tuple[tuple[str, int], ...] | None

    @property
    def lost(self) -> int | None:
        """Entries left out, summed over the reasons. ``None`` when the spec does not record."""
        return None if self.left_out is None else sum(n for _, n in self.left_out)

    @property
    def arrive(self) -> int | None:
        """``total`` minus the left out. Nothing else is computed."""
        return None if self.lost is None else self.total - self.lost

    @property
    def reasons(self) -> list[tuple[str, int]]:
        """The reasons above 0."""
        return [(r, n) for r, n in self.left_out or () if n > 0]


@dataclass(frozen=True)
class Facts:
    """What a plan says of coverage. ``None`` is a field the document does not record."""

    state: str
    basis: str | None = None
    targets: int | None = None
    left_out: tuple[tuple[str, int], ...] | None = None
    partial: int | None = None
    smallest: float | None = None
    behind: float | None = None
    step: str | None = None
    step_id: str | None = None
    step_title: str | None = None
    year_statement: str | None = None
    stated: tuple[Stated, ...] = ()

    @property
    def lost(self) -> int | None:
        """Targets left out, summed over the reasons. ``None`` when no list is recorded."""
        return None if self.left_out is None else sum(n for _, n in self.left_out)

    @property
    def arrive(self) -> int | None:
        """``targets`` minus the left out. Nothing else is computed."""
        if self.targets is None or self.lost is None:
            return None
        return self.targets - self.lost

    @property
    def full(self) -> bool:
        """As-run, weighted, nothing left out, no partial target and the whole basis behind."""
        return (
            self.state == MEASURED
            and self.lost == 0
            and self.partial == 0
            and self.behind is not None
            and self.behind == 1
        )

    @property
    def caveat(self) -> bool:
        """A measured plan that is not full: the figures of every layout say so."""
        return self.state == MEASURED and not self.full

    @property
    def basis_word(self) -> str:
        return self.basis if self.basis is not None else "weight basis"


def facts(plan: PlanDocument) -> Facts:
    """The coverage facts of a plan. State ``none`` for a plan not read from a document."""
    if plan.stated_coverage:
        return Facts(STATED, stated=_stated(plan))
    doc = plan.document
    if doc is None or plan.source is None:
        return Facts(NONE)
    year = doc.year_coverage
    statement = year.statement if year is not None and not year.recorded else None
    if plan.source == "planned":
        return Facts(PLANNED, year_statement=statement)
    cov = plan.coverage
    if cov is None:
        return Facts(UNRECORDED, year_statement=statement)
    if not cov.weighted:
        return Facts(UNWEIGHTED, year_statement=statement)
    found = next((s for s in plan.steps if s.id == cov.step), None)
    return Facts(
        MEASURED,
        basis=cov.basis,
        targets=cov.targets,
        left_out=None if cov.left_out is None else tuple((x.reason, x.count) for x in cov.left_out),
        partial=None if cov.partial is None else cov.partial.count,
        smallest=None if cov.partial is None else cov.partial.smallest,
        behind=cov.basis_behind,
        step=found.number if found is not None else None,
        step_id=cov.step,
        step_title=found.title if found is not None else None,
        year_statement=statement,
    )


def _stated(plan: PlanDocument) -> tuple[Stated, ...]:
    by_id = {s.id: s for s in plan.steps}
    order = {s.id: i for i, s in enumerate(plan.steps)}
    out = []
    for e in sorted(plan.stated_coverage, key=lambda e: order.get(e.step or "", 0)):
        step = by_id.get(e.step or "")
        out.append(
            Stated(
                step_id=e.step or "",
                step=step.number if step is not None else "",
                title=step.title if step is not None else "",
                dim=e.dim or "",
                noun=e.noun or f"{e.dim} entries",
                total=e.targets or 0,
                left_out=None
                if e.left_out is None
                else tuple((x.reason, x.count) for x in e.left_out),
            )
        )
    return tuple(out)


def stated_splits(plan: PlanDocument) -> tuple[Stated, ...]:
    """The stated entries a figure of bands draws: some left out, or not recorded."""
    return tuple(e for e in facts(plan).stated if e.lost is None or e.lost > 0)


def _reason_text(e: Stated, sep: str) -> str:
    """``no region in the lookup table``, or ``no data 2 · no weight 1`` for several reasons."""
    shown = e.reasons
    if len(shown) == 1:
        return shown[0][0]
    return sep.join(f"{r} {n}" for r, n in shown)


def stated_label(e: Stated, *, short: bool = False) -> tuple[str, str]:
    """The two lines at the end of a stated split.

    ``2 of 12 stations left out`` over ``no region in the lookup table``. A spec that does not
    record the count reads ``stations left out`` over ``? · not recorded``. With ``short``
    (``minard``) the second line is ``2 of 12 · no region in the lookup table`` and the first
    is ``stations left out``.
    """
    if e.lost is None:
        return f"{e.noun} left out", f"? · {NOT_RECORDED}"
    if short:
        return f"{e.noun} left out", f"{e.lost} of {e.total} · {_reason_text(e, ', ')}"
    return f"{e.lost} of {e.total} {e.noun} left out", _reason_text(e, " · ")


def footer_line(plan: PlanDocument) -> str | None:
    """The footer line of ``sankey`` and ``minard`` for stated coverage, else None."""
    return STATED_FOOTER if facts(plan).state == STATED else None


# ------------------------------------------------------------------ the pieces


def _of(n: int | None, total: int | None) -> str:
    return f"{'?' if n is None else n} of {'?' if total is None else total}"


def _reasons(f: Facts, *, all_reasons: bool, sep: str, joiner: str = " ") -> str:
    """``no data 2, no weight 1``. Only reasons above 0 unless ``all_reasons``."""
    shown = [f"{r}{joiner}{n}" for r, n in f.left_out or () if all_reasons or n > 0]
    return sep.join(shown)


def _at(f: Facts) -> str:
    return f" at {f.step}" if f.step is not None else ""


def _smallest(f: Facts) -> str:
    return num(f.smallest) if f.smallest is not None else NOT_RECORDED


def _behind_text(f: Facts) -> str:
    """``at least 0.8915 of pop_raw``, or ``1 of pop_raw`` when the whole basis lies behind."""
    if f.behind is None:
        return NOT_RECORDED
    lead = "" if f.behind == 1 else "at least "
    return f"{lead}{num(f.behind)} of {f.basis_word}"


def year_line(f: Facts) -> str | None:
    """``Coverage per year: not recorded.`` and the library's statement, as written."""
    if f.state in (NONE, STATED):
        return None
    line = "Coverage per year: not recorded."
    return f"{line} {f.year_statement}" if f.year_statement else line


# ------------------------------------------------------------------ text view


def _row(label: str, count: str, detail: str, indent: int = 2) -> str:
    return f"{' ' * indent}{label.ljust(DETAIL_AT - 6 - indent)}{count.rjust(4)}  {detail}".rstrip()


def _wrapped(row: str, width: int | None) -> list[str]:
    """A row wrapped at the view width, the rest hanging at column 20."""
    if width is None or len(row) <= width:
        return [row]
    head, detail = row[:DETAIL_AT], row[DETAIL_AT:]
    pieces = textwrap.wrap(detail, max(width - DETAIL_AT, 20), break_long_words=False)
    pad = " " * DETAIL_AT
    return [head + pieces[0], *(pad + p for p in pieces[1:])]


def text_lines(plan: PlanDocument, width: int | None = None) -> list[str]:
    """The ``COVERAGE`` section of the text view. Empty for a plan with no document."""
    f = facts(plan)
    if f.state in (NONE, STATED):
        return []
    if _unread(plan):
        return [
            f"COVERAGE  not read. {UNREAD_SENTENCE}",
            *_wrapped(_row("per year", "", "not read."), width),
        ]
    year = _row("per year", "", (year_line(f) or "").removeprefix("Coverage per year: "))
    if f.state == PLANNED:
        head = "COVERAGE  planned: coverage is measured by the run."
        return [head, *_wrapped(year, width)]
    if f.state == UNRECORDED:
        return [f"COVERAGE  {NOT_RECORDED}. {UNRECORDED_SENTENCE}", *_wrapped(year, width)]
    if f.state == UNWEIGHTED:
        return [f"COVERAGE  {NO_WEIGHTS_SENTENCE}", *_wrapped(year, width)]
    head = f"COVERAGE  per target, weight basis {f.basis or NOT_RECORDED}, from the manifest"
    arrive = "?" if f.arrive is None else str(f.arrive)
    rows = [
        _row(
            "targets",
            "?" if f.targets is None else str(f.targets),
            f"{arrive} arrive" if f.arrive is not None else NOT_RECORDED,
        )
    ]
    rows += _left_out_rows(f)
    partial = "?" if f.partial is None else str(f.partial)
    if f.partial is None:
        detail = NOT_RECORDED
    elif f.partial > 0:
        detail = f"smallest share {_smallest(f)}"
    else:
        detail = ""
    rows.append(_row("partial", partial, detail))
    behind = _behind_text(f)
    rows.append(
        _row(
            "basis behind",
            "",
            behind if f.behind is None else f"{behind} lies behind the statistics",
        )
    )
    rows.append(year)
    return [head, *(line for r in rows for line in _wrapped(r, width))]


def stated_lines(plan: PlanDocument, width: int | None = None) -> list[str]:
    """The ``COVERAGE`` section of the text view for stated coverage. Empty when none is stated.

    One row per entry: step, dimension, total, arrive, left out, reason. Several reasons print
    one row each under the first.
    """
    entries = facts(plan).stated
    if not entries:
        return []
    rows: list[list[str]] = [["step", "counts", "total", "arrive", "left out", "reason"]]
    for e in entries:
        lost, arrive = e.lost, e.arrive
        reasons = e.reasons
        if lost is None:
            reason = NOT_RECORDED
        elif lost == 0:
            reason = "none"
        else:
            reason = reasons[0][0] if len(reasons) == 1 else ""
        rows.append(
            [
                f"{e.step} {e.title}".strip(),
                e.dim,
                str(e.total),
                "?" if arrive is None else str(arrive),
                "?" if lost is None else str(lost),
                reason,
            ]
        )
        if len(reasons) > 1:
            rows += [["", "", "", "", "", f"{r} ({n})"] for r, n in reasons]
    cols = len(rows[0]) - 1
    widths = [max(len(r[i]) for r in rows) for i in range(cols)]
    lines = []
    for r in rows:
        cells = [
            (c.rjust(widths[i]) if i in (2, 3, 4) else c.ljust(widths[i]))
            for i, c in enumerate(r[:cols])
        ]
        head = "  " + "  ".join(cells) + "  "
        room = None if width is None else max(width - len(head), 20)
        pieces = textwrap.wrap(r[cols], room, break_long_words=False) if room else [r[cols]]
        lines.append((head + (pieces[0] if pieces else "")).rstrip())
        lines += [" " * len(head) + p for p in pieces[1:]]
    return [f"COVERAGE  {STATED_HEAD}", *lines]


def _left_out_rows(f: Facts) -> list[str]:
    if f.left_out is None:
        return [_row("left out", "?", NOT_RECORDED)]
    lost = f.lost or 0
    if lost == 0:
        return [_row("left out", "0", _reasons(f, all_reasons=True, sep=", "))]
    where = f"at {f.step} {f.step_title}".rstrip() if f.step is not None else "step not recorded"
    rows = [_row("left out", str(lost), where)]
    rows += [_row(reason, str(n), "", indent=4) for reason, n in f.left_out]
    return rows


# ------------------------------------------------------------------ figures


@dataclass(frozen=True)
class KeyLine:
    """One line of the coverage key of a volume figure. ``bold`` marks ``lead`` at weight 600."""

    lead: str
    text: str
    bold: bool = False
    muted: bool = True


def _arrive_sentence(f: Facts) -> str:
    if f.arrive is None:
        return "Targets that arrive: not recorded."
    return f"{_of(f.arrive, f.targets)} targets arrive."


def _partial_sentence(f: Facts) -> str:
    if not f.partial:
        return ""
    return f"{f.partial} rest on part of their {f.basis_word}, smallest share {_smallest(f)}."


def key_lines(plan: PlanDocument) -> list[KeyLine]:
    """The coverage key of ``sankey`` and ``minard``: the state, then coverage per year."""
    f = facts(plan)
    if f.state in (NONE, STATED):
        return []  # a stated entry is drawn at its step, and the footer says who stated it
    if _unread(plan):
        return [KeyLine("Coverage:", f"not read. {UNREAD_SENTENCE}", True, False)]
    if f.state == PLANNED:
        main = KeyLine("", PLANNED_SENTENCE)
    elif f.state == UNWEIGHTED:
        main = KeyLine("Coverage:", NO_WEIGHTS_SENTENCE)
    elif f.state == UNRECORDED:
        main = KeyLine("Coverage:", f"{NOT_RECORDED}. {UNRECORDED_SENTENCE}", True, False)
    else:
        parts = [_arrive_sentence(f)]
        if f.lost:
            parts.append(f"{f.lost} left out{_at(f)}.")
        partial = _partial_sentence(f)
        if partial:
            parts.append(partial)
        parts.append(f"Basis behind the statistics: {_behind_text(f)}.")
        main = KeyLine("Coverage:", " ".join(parts), bold=not f.full, muted=f.full)
    year = year_line(f)
    return [main, KeyLine("", year or "")]


def stub_kind(plan: PlanDocument) -> str | None:
    """``loss`` for targets left out, ``unrecorded`` for a manifest with no block, else None."""
    f = facts(plan)
    if f.state == MEASURED and f.lost:
        return "loss"
    if f.state == UNRECORDED:
        return "unrecorded"
    return None


def loss_label(plan: PlanDocument, *, short: bool = False) -> tuple[str, str] | None:
    """The two lines at the end of a loss stub.

    ``3 of 33 targets left out`` over ``no data 2 · no weight 1``. A dashed stub
    reads ``targets left out`` over ``? · not recorded``. With ``short`` (``minard``) the
    second line is ``3 of 33 · no data 2, no weight 1`` and the first ``targets left out``.
    """
    f = facts(plan)
    kind = stub_kind(plan)
    if kind is None:
        return None
    if kind == "unrecorded":
        return "targets left out", f"? · {NOT_RECORDED}"
    if short:
        return (
            "targets left out",
            f"{_of(f.lost, f.targets)} · {_reasons(f, all_reasons=False, sep=', ')}",
        )
    first = f"{f.lost} of {'?' if f.targets is None else f.targets} targets left out"
    return first, _reasons(f, all_reasons=False, sep=" · ")


def partial_line(plan: PlanDocument, *, short: bool = False) -> str | None:
    """The line under the band of the written statistics, for targets that arrive weakened.

    ``2 targets on part of pop_raw · smallest 0.62 · basis behind ≥ 0.8915``. ``short`` drops
    the word ``targets``. ``None`` for any state but a measured one with something to say.
    """
    f = facts(plan)
    if f.state != MEASURED:
        return None
    parts = []
    if f.partial:
        noun = "" if short else " targets"
        parts.append(f"{f.partial}{noun} on part of {f.basis_word}")
        if f.smallest is not None:
            parts.append(f"smallest {num(f.smallest)}")
    if f.behind is not None and f.behind != 1:
        parts.append(f"basis behind ≥ {num(f.behind)}")
    return " · ".join(parts) if parts else None


def _stated_notice(e: Stated) -> str:
    where = f" at {e.step}" if e.step else ""
    if e.lost is None:
        return f"{e.noun.capitalize()} left out{where}: not recorded."
    return f"{e.lost} of {e.total} {e.noun} left out{where}: {_reason_text(e, ', ')}."


def notice_line(plan: PlanDocument) -> str | None:
    """The one line every other figure prints when coverage is not full. None otherwise."""
    f = facts(plan)
    if f.state == STATED:
        found = [_stated_notice(e) for e in f.stated if e.lost is None or e.lost > 0]
        return " ".join(found) or None
    if not f.caveat:
        return None
    parts = []
    if f.lost:
        reasons = _reasons(f, all_reasons=False, sep=", ")
        parts.append(f"{_of(f.lost, f.targets)} targets left out{_at(f)}: {reasons}.")
    elif f.left_out is None:
        parts.append("Targets left out: not recorded.")
    if f.partial:
        parts.append(
            f"{f.partial} rest on part of their {f.basis_word}, smallest share {_smallest(f)}."
        )
    elif f.partial is None:
        parts.append("Targets on part of their weight basis: not recorded.")
    if f.behind is None:
        parts.append("The basis behind the statistics is not recorded.")
    elif f.behind != 1:
        parts.append(f"At least {num(f.behind)} of {f.basis_word} lies behind the statistics.")
    return " ".join(parts)


# ------------------------------------------------------------------ methods


def stated_methods(plan: PlanDocument) -> str | None:
    """The sentences of the methods paragraph for stated coverage, else None.

    ``The spec states that 2 of the 12 stations are left out at the region mean, for the
    reason “no region in the lookup table”. okasa did not measure this.``
    """
    f = facts(plan)
    if f.state != STATED:
        return None
    from okasa.provenance.methods import _join as join
    from okasa.provenance.methods import _label, _the

    by_id = {s.id: s for s in plan.steps}
    out = []
    for e in f.stated:
        step = by_id.get(e.step_id)
        at = f" at {_the(_label(step))}" if step is not None else ""
        if e.lost is None:
            out.append(
                f"The spec does not state how many of the {e.total} {e.noun} are left out{at}."
            )
            continue
        if e.lost == 0:
            out.append(
                f"The spec states that none of the {e.total} {e.noun} is left out{at}. "
                "okasa did not measure this."
            )
            continue
        head = f"The spec states that {e.lost} of the {e.total} {e.noun} are left out{at}"
        if len(e.reasons) == 1:
            why = f", for the reason “{e.reasons[0][0]}”"
        else:
            why = ": " + join([f"{n} for the reason “{r}”" for r, n in e.reasons])
        out.append(f"{head}{why}. okasa did not measure this.")
    return " ".join(out)


def methods_sentences(plan: PlanDocument, quote: Callable[[Step], str]) -> str | None:
    """The coverage sentences of the methods paragraph. ``quote`` names a step in the paragraph."""
    f = facts(plan)
    if f.state in (NONE, STATED):
        return None
    if f.state == PLANNED:
        return "Coverage is measured by the run. This plan was read from the dry run, before it."
    year = f.year_statement
    tail = f": {year[:1].lower()}{year[1:]}" if year else "."
    if f.state == UNRECORDED:
        text = (
            "The manifest of the run does not record target coverage, so this text cannot say "
            "which share of the targets or of their weight basis the statistics rest on. "
            f"Coverage per year is not recorded either{tail}"
        )
        return text
    if f.state == UNWEIGHTED:
        return "The run applies no weights, so no target is left out for a lack of weight or data."
    step = next((s for s in plan.steps if s.id == f.step_id), None)
    out = [f"Coverage was measured per target against the weight basis {f.basis_word}."]
    of = "an unrecorded number of" if f.targets is None else str(f.targets)
    if f.full:
        every = "All targets" if f.targets is None else f"All {f.targets} targets"
        out.append(
            f"{every} carry values, none rests on part of its weight basis, and the "
            "whole basis lies behind the statistics."
        )
    else:
        out += _loss_sentences(f, step, of, quote)
    out.append(f"Coverage per year is not recorded{tail}")
    return " ".join(out)


def _loss_sentences(
    f: Facts, step: Step | None, of: str, quote: Callable[[Step], str]
) -> list[str]:
    out = []
    if f.left_out is None:
        out.append(f"Of {of} targets, the number left out is not recorded.")
    elif f.lost:
        word = "input" if step is not None and step.op == "load" else "operation"
        where = f" at the {word} {quote(step)}" if step is not None else ""
        why = [f"{n} for the reason “{r}”" for r, n in f.left_out if n > 0]
        out.append(f"Of {of} targets, {f.lost} were left out{where}: {_join(why)}.")
    else:
        out.append("No target was left out.")
    if f.partial is None:
        out.append("The number of targets on part of their weight basis is not recorded.")
    elif f.partial:
        lead = "A further" if f.lost else "A total of"
        small = f", and the smallest share is {num(f.smallest)}" if f.smallest is not None else ""
        out.append(f"{lead} {f.partial} targets rest on part of their weight basis{small}.")
    if f.behind is None:
        out.append("The share of the weight basis behind the statistics is not recorded.")
    elif f.behind != 1:
        out.append(f"At least {num(f.behind)} of the weight basis lies behind the statistics.")
    return out


def _join(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + f", and {items[-1]}"
