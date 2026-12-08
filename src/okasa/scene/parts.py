"""Shared drawing parts: the furniture that every layout uses.

Layouts must not import each other. Title blocks, dimension chips, status
marks, operation symbols, group frames and legends live here, so all layouts
look like one family.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from okasa.scene.notation import draw_symbol, note_paragraph, symbol_mark
from okasa.scene.primitives import Box, Canvas, Group, Scene, Span, Viewport
from okasa.scene.text import text_width, wrap
from okasa.scene.wires import WIRE_RADIUS
from okasa.semantics.model import Dim, NodeView, SemanticModel, VariantSetModel
from okasa.semantics.stepwords import broadcast_dims, node_caveat_lines
from okasa.themes import ROLES, Theme

if TYPE_CHECKING:
    from okasa.icons.model import Icon
    from okasa.nodetypes import Document

__all__ = [
    "SIZE",
    "badge",
    "broadcast_spans",
    "call_sentence",
    "chips_height",
    "couples_spans",
    "curve",
    "data_box",
    "default_tag",
    "derived",
    "dim_chip",
    "dim_chips",
    "dim_color",
    "dim_dash",
    "dim_ink",
    "dim_spans",
    "edge",
    "external_box",
    "footer",
    "fork_path",
    "group_frame",
    "index_letters",
    "legend",
    "mode_text",
    "on_fill",
    "op_symbol",
    "op_symbol_width",
    "or_separator",
    "paragraph",
    "size_span",
    "status_mark",
    "tall_notice",
    "title_block",
    "without_guards",
]

#: Type scale in pixels. Nothing is smaller than ``small``.
SIZE = {"title": 18.0, "subtitle": 12.5, "heading": 13.0, "label": 12.0, "small": 11.0}

#: Set by a journal preset (``okasa.presets``) while a scene is built. It keeps the title,
#: the subtitle and the source clause out of the figure and collects them for the legend file.
PRESET_HOOK: ContextVar[Any] = ContextVar("preset_hook", default=None)
#: Names of the dimensions whose role the spec states, set while a figure is built.
#: A role no stated dimension carries was inferred from the names, and a key says so.
#: ``None`` when unknown, for instance for a scene built outside :func:`okasa.render.build_scene`.
STATED_ROLES: ContextVar[frozenset[str] | None] = ContextVar("stated_roles", default=None)


def role_inferred(role: str, dims: Iterable[Dim]) -> bool:
    """True when no dimension of ``role`` has a role the spec states: it was inferred."""
    stated = STATED_ROLES.get()
    if stated is None or role == "other":
        return False
    names = [d.name for d in dims if d.role == role]
    return bool(names) and not any(n in stated for n in names)


GROUP_TAG = {"one_of": "one of", "each_of": "each of", "stage": ""}


def on_fill(theme: Theme) -> str:
    """Text colour on a filled role chip: card in light themes, canvas in dark ones."""
    canvas = theme.colors.canvas
    dark = sum(int(canvas[i : i + 2], 16) for i in (1, 3, 5)) < 3 * 128
    return canvas if dark else theme.colors.card


def dim_color(theme: Theme, dim: Dim) -> str:
    """Fill or line colour of a dimension: its role family and its shade."""
    return theme.role(dim.role).shade(dim.shade)


def dim_ink(theme: Theme, dim: Dim) -> str:
    """Text colour of a dimension name. Always the text-safe hue of the role."""
    return theme.role(dim.role).color


def dim_dash(theme: Theme, dim: Dim) -> str | None:
    """Dash pattern of a dimension line. The second channel next to colour."""
    return theme.role(dim.role).dash or None


def _letter_pool(name: str) -> list[str]:
    return [ch for ch in name.lower() if ch.isalpha()]


def to_legend(*lines: str) -> bool:
    """In a journal preset, move ``lines`` to the legend file and return ``True``.

    Detail that is not needed to read the marks goes there, as the title does.
    Outside a preset nothing moves and the caller draws the lines.
    """
    hook = PRESET_HOOK.get()
    if hook is None:
        return False
    hook.moved.extend(line for line in lines if line)
    return True


def index_letters(dims: Iterable[Dim]) -> dict[str, str]:
    """Return one unique index letter per dimension name.

    The spec symbol wins. Otherwise the first free letter of the name is used,
    then the first letter with a number.
    """
    out: dict[str, str] = {}
    used: set[str] = set()
    dims = list(dims)
    for d in dims:
        if d.symbol and d.symbol not in used:
            out[d.name] = d.symbol
            used.add(d.symbol)
    for d in dims:
        if d.name in out:
            continue
        pool = _letter_pool(d.name) or ["x"]
        pick = next((ch for ch in pool if ch not in used), None)
        if pick is None:
            k = 2
            while f"{pool[0]}{k}" in used:
                k += 1
            pick = f"{pool[0]}{k}"
        out[d.name] = pick
        used.add(pick)
    return out


def derived(dim: Dim, inspect: bool) -> bool:
    """True when ``dim`` has a size that was not read from a file, in inspect mode."""
    return inspect and dim.size is not None and dim.origin != "bound"


def size_span(dim: Dim, theme: Theme, inspect: bool = False, prefix: str = " ") -> Span:
    """The size of a dimension. See :func:`size_state` for the styles of inspect mode."""
    c = theme.colors
    state = size_state(dim, inspect)
    if state == "derived":
        return Span(f"{prefix}{dim.size_text}", fill=c.muted, italic=True)
    if state == "declared":
        return Span(f"{prefix}{dim.size_text}", fill=c.muted)
    return Span(f"{prefix}{dim.size_text}", fill=c.ink)


def couples_spans(node: NodeView, theme: Theme) -> list[Span]:
    """``couples r, crop``: the dimensions an opaque step couples, in the ink of each."""
    muted = theme.colors.muted
    spans = [Span("couples ", fill=muted)]
    held = [*(node.input_dims or ()), *(node.dims or ())]
    for k, name in enumerate(node.couples):
        dim = next((d for d in held if d.name == name), None)
        fill = dim_ink(theme, dim) if dim is not None else muted
        spans.append(Span(name, fill=fill, weight=600, family="mono"))
        if k < len(node.couples) - 1:
            spans.append(Span(", ", fill=muted))
    return spans


def broadcast_spans(node: NodeView, theme: Theme) -> list[Span]:
    """``broadcast r m``: the dimensions a step lays over an operand that lacks them."""
    muted = theme.colors.muted
    spans = [Span("broadcast ", fill=muted)]
    held = [*(node.input_dims or ()), *(node.dims or ())]
    names = broadcast_dims(node)
    for k, name in enumerate(names):
        dim = next((d for d in held if d.name == name), None)
        spans.append(Span(name, fill=dim_ink(theme, dim) if dim is not None else muted, weight=600))
        if k < len(names) - 1:
            spans.append(Span(" ", fill=muted))
    return spans


def dim_spans(
    dims: Iterable[Dim],
    theme: Theme,
    *,
    sizes: bool = True,
    sep: str = " × ",
    inspect: bool = False,
) -> list[Span]:
    """Return spans that print dimensions in their role colour, for one text line."""
    spans: list[Span] = []
    for i, dim in enumerate(dims):
        if i:
            spans.append(Span(sep, fill=theme.colors.muted))
        spans.append(Span(dim.name, fill=dim_ink(theme, dim), weight=600))
        if sizes:
            spans.append(size_span(dim, theme, inspect))
    return spans


def paragraph(
    canvas: Canvas,
    x: float,
    y: float,
    text: str,
    max_width: float,
    *,
    size: float = SIZE["small"],
    fill: str,
    family: str = "sans",
    weight: int = 400,
    italic: bool = False,
    anchor: str = "start",
    line_height: float = 1.35,
    max_lines: int | None = None,
) -> float:
    """Draw wrapped text. ``y`` is the first baseline. Return the next free baseline."""
    for line in wrap(text, max_width, size, family, weight, max_lines):
        canvas.text(
            x,
            y,
            line,
            size=size,
            fill=fill,
            family=family,
            weight=weight,
            italic=italic,
            anchor=anchor,
        )
        y += size * line_height
    return y


def badge(
    canvas: Canvas,
    x: float,
    y: float,
    text: str,
    *,
    fill: str,
    ink: str,
    size: float = SIZE["small"],
    anchor: str = "start",
    radius: float = 3.0,
    weight: int = 700,
) -> float:
    """Draw a small filled label. ``y`` is the baseline. Return its width."""
    w = text_width(text, size, "sans", weight, 0.04) + 14
    x0 = x - w if anchor == "end" else x
    canvas.rect(x0, y - size - 3, w, size + 9, fill=fill, rx=radius)
    canvas.text(x0 + 7, y + 1, text, size=size, fill=ink, weight=weight, letter_spacing=0.04)
    return w


def default_tag(
    canvas: Canvas,
    right: float,
    top: float,
    theme: Theme,
    *,
    ink: str | None = None,
    left: bool = False,
    word: str = "default",
) -> Group:
    """Mark the default member of a ``one_of`` group with the quiet word ``default``.

    ``right`` and ``top`` are the top right corner of the tag. It has an outline
    and no fill, so it never hides the node under it. It uses no dimension hue.
    ``ink`` sets the colour, for a tag on a dark band. With ``left`` the first
    argument is the left edge of the tag.
    """
    line = ink or theme.colors.muted
    small = SIZE["small"]
    w = text_width(word, small, "sans", 600) + 10
    g = canvas.group(role="default-tag")
    right = right + w if left else right
    g.rect(right - w, top, w, small + 5, stroke=line, sw=1, rx=3)
    g.text(
        right - w / 2,
        top + small + 0.5,
        word,
        size=small,
        fill=line,
        weight=600,
        anchor="middle",
    )
    return g


#: A figure that is taller than this many times its width gets a footer line.
TALL_RATIO = 8.0
NOTES_SEE_LEGEND = "Notes: see legend."
TALL_NOTE = "Very tall figure. Group nodes into stages or draw part of the flow."


def tall_notice(height: float, width: float) -> list[str]:
    """The footer line for a figure that is far taller than it is wide. Else nothing."""
    return [TALL_NOTE] if height > TALL_RATIO * width else []


def mode_text(model: SemanticModel | VariantSetModel) -> str:
    """Words for the mode badge. Concept figures say that no data is attached.

    A flow with a bound plan takes the plan's mode: the checks of an
    adapter put the model in inspect mode, but a concept plan reads no data file.
    """
    plan = getattr(model, "plan", None)
    from okasa.provenance.doctext import document_badge, is_document

    if plan is not None and is_document(plan):  # it says which document it is
        return document_badge(plan)
    if plan is not None and getattr(plan, "mode", None) in ("concept", "inspect"):
        if plan.mode == "inspect":
            return "INSPECT · sizes read from files"
        runs = model.runs if isinstance(model, SemanticModel) else None
        if runs is not None:
            kind = "synthetic run records" if runs.synthetic else "run records"
            return f"CONCEPT · {kind}, no data files"
        return "CONCEPT · no data read"
    if model.mode == "inspect":
        bound = 0
        if isinstance(model, SemanticModel):
            bound = sum(1 for n in model.nodes if n.bound is not None)
        return f"INSPECT · {bound} file{'s' if bound != 1 else ''} bound" if bound else "INSPECT"
    runs = model.runs if isinstance(model, SemanticModel) else None
    if runs is not None:
        # run records are attached, but no data file is. Say both, and say when they are made up
        kind = "synthetic run records" if runs.synthetic else "run records"
        return f"CONCEPT · {kind}, no data files"
    return "CONCEPT · no data attached"


#: Most gap lines a title block prints. The rest are counted.
GAP_LINES = 4


def _gap_entries(model: SemanticModel | VariantSetModel) -> list[dict[str, Any]]:
    """The gaps of a plan figure as mappings: the gaps the spec states, then the steps it leaves
    undescribed. A model with an attached document holds its own gaps in ``meta.plan``."""
    from okasa.provenance.gaps import unknown_step_gaps

    spec = model.spec
    plan = spec.meta.get("plan") if isinstance(spec.meta, dict) else None
    plan = plan if isinstance(plan, dict) else {}
    found = [g for g in plan.get("gaps") or () if isinstance(g, dict)]
    if isinstance(model, SemanticModel) and getattr(model, "plan", None) is None:
        found += unknown_step_gaps(model)  # a spec plan: a step not described is a gap
    return found


def plan_gaps(model: SemanticModel | VariantSetModel) -> list[str]:
    """One line per gap of a plan figure, from ``meta.plan.gaps`` of the spec.

    A line reads ``not modelled · window means: <sentence>``. Empty for a complete plan
    and for a figure that is not a plan. A step that the spec marks ``unknown``, with no
    output dimensions, is a gap of kind ``unknown-op`` when the spec states none for it.
    """
    from okasa.provenance.gaps import KIND_WORDS

    labels: dict[str, str] = {}
    for node in getattr(model.spec, "nodes", None) or ():
        labels[node.id] = node.label or node.id
    lines = []
    for gap in _gap_entries(model):
        head = KIND_WORDS.get(str(gap.get("kind")), str(gap.get("kind", "gap")))
        step = gap.get("step")
        if step:
            head += f" · {labels.get(str(step), str(step))}"
        lines.append(f"{head}: {gap.get('text', '')}")
    return lines


def unknown_steps(model: SemanticModel | VariantSetModel) -> set[str]:
    """The ids of the steps that a figure draws as not described: gaps of kind ``unknown-op``."""
    return {
        str(g["step"])
        for g in _gap_entries(model)
        if g.get("kind") == "unknown-op" and g.get("step")
    }


def plan_coverage(model: SemanticModel | VariantSetModel) -> str | None:
    """The one ``Coverage:`` line of a plan read from a document that lost targets, or None.

    Silent for a config plan, a dry run, full coverage, no weights and not recorded. A spec that
    states coverage in ``meta.plan.coverage`` gets one line, such as ``2 of 12 stations left out
    at 2.1: no region in the lookup table.`` ``sankey`` and ``minard`` print their own key.
    """
    plan = getattr(model, "plan", None)
    if plan is None and _states_coverage(model):
        from okasa.provenance import plan_for

        plan = plan_for(model)  # type: ignore[arg-type]
    if plan is None or (getattr(plan, "document", None) is None and not plan.stated_coverage):
        return None
    from okasa.provenance.coverage import notice_line

    return notice_line(plan)


def _states_coverage(model: object) -> bool:
    """True for a flow whose spec states ``meta.plan.coverage``."""
    meta = getattr(getattr(model, "spec", None), "meta", None)
    stated = meta.get("plan") if isinstance(meta, dict) else None
    return hasattr(model, "nodes") and isinstance(stated, dict) and bool(stated.get("coverage"))


def gap_block(
    canvas: Canvas,
    model: SemanticModel | VariantSetModel,
    theme: Theme,
    *,
    x: float,
    y: float,
    width: float,
    hue: bool = True,
    coverage: bool = True,
) -> float:
    """Draw the INCOMPLETE mark and the gap lines of a plan. Return the y below them.

    ``hue=False`` draws the warning triangle in ink, for a layout that keeps its hues
    for other meanings.

    The block sits in the title block, never in a footnote: a figure of a plan with a
    gap must say so where the reader starts. Nothing is drawn for a complete plan.
    A plan read from a document that left targets out adds one ``Coverage:`` line after the gap
    lines, in the same block, unless ``coverage`` is false (``sankey`` and ``minard`` print
    their own key).
    """
    lines = plan_gaps(model)
    note = plan_coverage(model) if coverage else None
    if not lines and not note:
        return y
    c = theme.colors
    g = canvas.group(role="gaps")
    if not lines:
        return _coverage_line(g, theme, note or "", x=x, y=y, width=width) + SIZE["small"] * 1.6
    if hue:
        status_mark(g, x + 7, y - 4, "warn", theme, r=6.5)
    else:
        cx, cy, r = x + 7, y - 4, 6.5
        g.polygon(
            [(cx, cy - r), (cx + r * 1.05, cy + r * 0.8), (cx - r * 1.05, cy + r * 0.8)], fill=c.ink
        )
        g.line(cx, cy - r * 0.35, cx, cy + r * 0.2, stroke=c.canvas, sw=1.6)
        g.circle(cx, cy + r * 0.5, 0.9, fill=c.canvas)
    n = len(lines)
    head = f"INCOMPLETE · {n} gap{'s' if n != 1 else ''}. "
    head += "The figure may leave out or misplace these steps"
    g.text(x + 20, y, head, size=SIZE["small"], fill=c.ink, weight=600)
    cursor = y
    shown = lines[:GAP_LINES]
    for line in shown:
        cursor += SIZE["small"] * 1.45
        for part in wrap(line, width - 20, SIZE["small"], "sans", 400):
            g.text(x + 20, cursor, part, size=SIZE["small"], fill=c.ink)
            cursor += SIZE["small"] * 1.3
        cursor -= SIZE["small"] * 1.3
    if n > len(shown):
        cursor += SIZE["small"] * 1.45
        g.text(
            x + 20,
            cursor,
            f"and {n - len(shown)} more, listed in the plan.",
            size=SIZE["small"],
            fill=c.muted,
        )
    if note:
        cursor = _coverage_line(
            g, theme, note, x=x + 20, y=cursor + SIZE["small"] * 1.45, width=width - 20
        )
    return cursor + SIZE["small"] * 1.6


def _coverage_parts(line: str, width: float) -> list[str]:
    return wrap(f"Coverage: {line}", width, SIZE["small"], "sans", 400)


def _coverage_line(
    g: Canvas, theme: Theme, line: str, *, x: float, y: float, width: float
) -> float:
    """``Coverage:`` at weight 600, then the line, in ``ink`` at the caption size. Returns the
    baseline of the last line."""
    ink = theme.colors.ink
    size = SIZE["small"]
    cursor = y
    for n, part in enumerate(_coverage_parts(line, width)):
        if n == 0:
            g.text(x, cursor, "Coverage:", size=size, fill=ink, weight=600)
            lead = text_width("Coverage: ", size, "sans", 600)
            g.text(x + lead, cursor, part.removeprefix("Coverage:").lstrip(), size=size, fill=ink)
        else:
            g.text(x, cursor, part, size=size, fill=ink)
        cursor += size * 1.3
    return cursor - size * 1.3


def coverage_key(
    g: Canvas, theme: Theme, lines: Sequence[Any], *, x: float, y: float, width: float
) -> float:
    """The coverage key of ``sankey`` and ``minard``. Returns the y below it.

    A line is an ``okasa.provenance.coverage.KeyLine``. ``Coverage:`` is set at weight 600 when
    the line says that something is missing, and a line that is not full is ``ink``, never
    ``muted``. Nothing is drawn for an empty list (a config plan).
    """
    c = theme.colors
    for kl in lines:
        text = f"{kl.lead} {kl.text}".strip()
        if not text:
            continue
        size = SIZE["small"] if kl.muted else SIZE["label"]
        fill = c.muted if kl.muted else c.ink
        y += size * 1.45
        for n, part in enumerate(wrap(text, width, size, "sans", 400)):
            if n == 0 and kl.bold and kl.lead:
                g.text(x, y, kl.lead, size=size, fill=fill, weight=600)
                lead = text_width(f"{kl.lead} ", size, "sans", 600)
                g.text(x + lead, y, part[len(kl.lead) :].lstrip(), size=size, fill=fill)
            else:
                g.text(x, y, part, size=size, fill=fill)
            y += size * 1.3
        y -= size * 1.3
    return y + 6.0


def gap_block_height(
    model: SemanticModel | VariantSetModel, width: float, *, coverage: bool = True
) -> float:
    """The height :func:`gaps_below` adds, for a layout that sizes its header first."""
    lines = plan_gaps(model)
    line = plan_coverage(model) if coverage else None
    if not lines and not line:
        return 0.0
    height = SIZE["small"] * 1.6 + 16
    if line:
        height += SIZE["small"] * 1.3 * (len(_coverage_parts(line, width - 20 * bool(lines))) - 1)
        height += SIZE["small"] * 1.45 if lines else 0.0
    for line in lines[:GAP_LINES]:
        height += SIZE["small"] * 1.45
        height += (
            SIZE["small"] * 1.3 * (len(wrap(line, width - 20, SIZE["small"], "sans", 400)) - 1)
        )
    if len(lines) > GAP_LINES:
        height += SIZE["small"] * 1.45
    return height


def gaps_below(
    canvas: Canvas,
    model: SemanticModel | VariantSetModel,
    theme: Theme,
    *,
    x: float,
    y: float,
    width: float,
    coverage: bool = True,
) -> float:
    """Draw the gap block where the content would start, and return the new start.

    For a layout with a title of its own. Returns ``y`` unchanged for a complete plan that
    lost no target.
    """
    if not plan_gaps(model) and not (plan_coverage(model) if coverage else None):
        return y
    return gap_block(canvas, model, theme, x=x, y=y + 4, width=width, coverage=coverage) + 12


def title_block(
    canvas: Canvas,
    model: SemanticModel | VariantSetModel,
    theme: Theme,
    *,
    x: float = 32.0,
    y: float = 40.0,
    width: float = 900.0,
    detail: str = "full",
    stacked: bool = False,
) -> float:
    """Draw title, subtitle, mode badge and source. Return the y below the block.

    ``stacked`` puts the badge under the title, as a narrow block does, at any width."""
    hook = PRESET_HOOK.get()
    if hook is not None:  # a journal preset prints these in the legend, outside the figure
        hook.title = model.title
        hook.subtitle = model.subtitle or ""
        hook.mode = mode_text(model)
        if plan_gaps(model) or plan_coverage(model):  # the notices stay inside the figure
            return gap_block(canvas, model, theme, x=x, y=y, width=width) - 24.0
        return y - 24.0
    c = theme.colors
    g = canvas.group(role="title")
    badge_text = mode_text(model)
    # the patent family sets the badge square and at weight 600, and the subtitle shares its
    # row with the source line only (the badge sits above both)
    patent = theme.family == "patent"
    shape = {"radius": 0.0, "weight": 600} if patent else {}
    badge_w = text_width(badge_text, SIZE["small"], "sans", 600 if patent else 700, 0.04) + 14
    narrow = width < 620 or stacked
    title_w = width if narrow else width - badge_w - 24
    cursor = y
    for line in wrap(model.title, title_w, SIZE["title"], "sans", 600):
        g.text(x, cursor, line, size=SIZE["title"], fill=c.ink, weight=600)
        cursor += SIZE["title"] * 1.25
    cursor -= SIZE["title"] * 1.25
    provenance = model.spec.provenance
    source = ""
    if provenance and provenance.repository:
        source = provenance.repository
        if provenance.commit:
            source += f" @ {provenance.commit[:7]}"
    if model.subtitle and detail == "full":
        cursor += 20
        sub_w = title_w
        if source and not narrow:  # the source line sits at the same height as the subtitle
            base = width if patent else title_w
            sub_w = max(base - text_width(source, SIZE["small"], "mono") - 16, 200.0)
        cursor = (
            paragraph(g, x, cursor, model.subtitle, sub_w, size=SIZE["subtitle"], fill=c.muted)
            - SIZE["subtitle"] * 1.35
        )
    if narrow:
        cursor += 24
        badge(g, x, cursor, badge_text, fill=c.ink, ink=c.canvas, **shape)  # type: ignore[arg-type]
        if source and detail == "full":
            cursor += 20
            g.text(x, cursor, source, size=SIZE["small"], fill=c.muted, family="mono")
    else:
        badge(
            g,
            x + width,
            y - 2,
            badge_text,
            fill=c.ink,
            ink=c.canvas,
            anchor="end",
            **shape,  # type: ignore[arg-type]
        )
        if source and detail == "full":
            g.text(
                x + width,
                y + 20,
                source,
                size=SIZE["small"],
                fill=c.muted,
                family="mono",
                anchor="end",
            )
            cursor = max(cursor, y + 20)
    if plan_gaps(model) or plan_coverage(model):
        cursor = gap_block(canvas, model, theme, x=x, y=cursor + 24, width=width) - 22
    return cursor + 22


CONFIG_PLAN_CLAUSE = "okasa derived these steps from the config and read no record of a run."
SPEC_PLAN_CLAUSE = "okasa drew this from the spec and ran nothing."
RUN_PLAN_CLAUSE = "okasa ran nothing."


def plan_sentence(model: SemanticModel | VariantSetModel) -> str:
    """The sentence that says a figure is the plan of a config file, or ``""``.

    An adapter writes ``meta.plan`` into the spec it derives and lists the
    config, then the call file, in ``provenance.paths``. Every
    layout says the same (``CONFIG_PLAN_CLAUSE``). Files are named without their
    folders, so equal input gives equal bytes from any working folder.
    """
    spec = model.spec
    plan = spec.meta.get("plan") if isinstance(spec.meta, dict) else None
    if not plan:
        return ""
    from okasa.provenance.doctext import document_sentence, is_document

    read = getattr(model, "plan", None)
    if read is not None and is_document(read):  # the words come from the document alone
        return document_sentence(read)
    prov = spec.provenance
    paths = list(prov.paths) if prov is not None and prov.paths else []
    # File names, not paths: a path changes with the folder a command runs in
    text = f"Plan of {_file_name(paths[0]) if paths else spec.id}"
    if len(paths) > 1:
        text += f" with {_file_name(paths[1])}"
    if isinstance(plan, dict) and plan.get("follows"):
        text += f", following {plan['follows']}"
    bound = getattr(model, "plan", None)
    ran = bound is not None and any(
        key.startswith("slurm.")
        for scope in (bound.annotations.run, *bound.annotations.steps.values())
        for key in scope
    )
    clause = (
        CONFIG_PLAN_CLAUSE if isinstance(plan, dict) and plan.get("adapter") else SPEC_PLAN_CLAUSE
    )
    if getattr(model, "runs", None) is not None:  # a figure of run records draws from them
        clause = RUN_PLAN_CLAUSE
    text += "." if ran else f". {clause}"
    if isinstance(plan, dict) and plan.get("complete") is False:
        n = len(plan.get("gaps") or ())
        text += f" The plan is incomplete: {n} gap{'s' if n != 1 else ''}."
    return text


_IDENT = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")  # a snake_case code name
_CALLED = re.compile(r"call argument ([A-Za-z_][A-Za-z0-9_]*)")


def call_sentence(model: SemanticModel) -> str:
    """The footer line for a call argument, the same in every layout.

    ``call: an argument of <entry point>, not a key of <config>.`` The entry
    point is ``meta.plan.entry``, else the first note of the spec that names
    one, else the line names none. The config is printed by its file name. In
    a plan it is the first path of the provenance, never the call file. Otherwise it is the one file
    the config records name, else the run
    file.
    """
    spec = model.spec
    plan = spec.meta.get("plan") if isinstance(spec.meta, dict) else None
    plan = plan if isinstance(plan, dict) else {}
    entry = plan.get("entry") or _entry_from_notes(model)
    if not entry:
        return "call: a call argument, not a key of the config."
    prov = spec.provenance
    paths = list(prov.paths) if prov is not None and prov.paths else []
    files = sorted({r.file for n in model.nodes for r in n.config if not r.argument})
    if plan and paths:
        where = _file_name(paths[0])
    elif len(files) == 1:
        where = _file_name(files[0])
    else:
        where = "the config" if plan else "the run file"
    return f"call: an argument of {entry}, not a key of {where}."


def _file_name(path: str) -> str:
    """The last part of a path, so a figure never depends on the folder a command ran in."""
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def _entry_from_notes(model: SemanticModel) -> str | None:
    """The entry point a note of the spec names: the first identifier of the first
    note about a call argument, other than the argument itself (design: open)."""
    spec = model.spec
    prov = spec.provenance
    notes = [prov.note] if prov is not None and prov.note else []
    notes += list(spec.notes or [])
    for note in notes:
        if "call argument" not in note:
            continue
        arguments = set(_CALLED.findall(note))
        for name in _IDENT.findall(note):
            if name not in arguments:
                return str(name)
    return None


def footer(
    canvas: Canvas,
    model: SemanticModel | VariantSetModel,
    theme: Theme,
    *,
    x: float = 32.0,
    y: float,
    width: float = 900.0,
    detail: str = "full",
    extra: Sequence[str] = (),
    node_notes: bool = False,
    conditions: bool = True,
    guards: bool = True,
    scale: str | None = None,
) -> float:
    """Draw the closing rule, the schematic notice, caveats and notes. Return the y below it.

    A layout that sets a length from a size passes its own ``scale`` sentence. It takes the place
    of "Shapes carry no sizes.", which such a figure must not say.

    Caveats of the spec are printed in every detail level. Notes only in full detail.
    With ``node_notes`` the figure also states, with the name of the node, what it has no place
    to say at the node: the step that made an input before the tool, and the condition under
    which a step commutes with a sum, unless ``conditions`` is ``False``. A layout that draws the
    caveats of a node leaves it off.
    """
    c = theme.colors
    hook = PRESET_HOOK.get()
    g = canvas.group(role="footer")
    g.line(x, y, x + width, y, stroke=c.hair, sw=1)
    lines: list[str] = []
    sized = isinstance(model, SemanticModel) and detail == "full"
    from okasa.provenance.doctext import is_document

    plan = plan_sentence(model)
    nosize = scale or "Shapes carry no sizes."
    style = nosize
    if model.spec.schematic:
        if plan and is_document(getattr(model, "plan", None)):
            lengths = "The document records no lengths. ? marks one."
            shown = (
                sized
                and isinstance(model, SemanticModel)
                and any(d.size is None for n in model.nodes for d in n.dims or ())
            )
            lines.append(f"Schematic. {plan}" + (f" {lengths}" if shown else ""))
            style = lengths if shown else nosize
        elif plan and detail != "full":  # a layout that prints no sizes promises no "?"
            lines.append(f"Schematic. {plan} {nosize}")
        elif plan:
            read = getattr(model, "plan", None)
            if read is not None and read.steps:  # the sizes the plan holds are the ones drawn
                unknown = any(d.size is None for s in read.steps for o in s.outputs for d in o.dims)
            else:
                unknown = isinstance(model, SemanticModel) and any(
                    d.size is None for n in model.nodes for d in n.dims or ()
                )
            shown = sized and unknown
            who = "config" if (model.spec.meta.get("plan") or {}).get("adapter") else "spec"
            question = f"? marks a size the {who} does not fix."
            lines.append(f"Schematic. {plan}" + (f" {question}" if shown else f" {nosize}"))
            style = question if shown else nosize
        elif model.mode == "inspect":
            lines.append(
                "Schematic. Sizes of bound nodes come from file metadata. Other sizes follow "
                "from the declared changes. Nothing was computed."
            )
            style = "Sizes of bound nodes come from file metadata."
        elif sized and isinstance(model, SemanticModel) and _unknown_size(model):
            lines.append(f"Schematic. {nosize} ? marks an unknown size.")
            style = f"{nosize} ? marks an unknown size."
        else:
            lines.append(f"Schematic. {nosize}")
    said = bool(lines) and lines[0].startswith("Schematic.")
    for caveat in model.spec.caveats:  # caveats stay in every detail level
        # the notice already says "Schematic.": a caveat does not open with it again
        lines.append(caveat.removeprefix("Schematic. ") if said else caveat)
    if node_notes and isinstance(model, SemanticModel):
        lines.extend(node_caveat_lines(model, conditions))
    if detail == "full":
        lines.extend(model.spec.notes)
    lines.extend(extra)
    for line in guard_lines(model) if guards else ():
        if line not in lines:
            lines.append(line)
    if hook is not None:  # the full notice goes to the legend. The figure keeps the short one
        hook.notice = [*lines, *hook.source_clause(model)] if model.spec.schematic else lines
        lines = hook.short(style) if model.spec.schematic else []
        if detail == "full" and model.spec.notes:
            lines.append(NOTES_SEE_LEGEND)
    cursor = y + 20
    for line in lines:  # a note may hold $…$ notation. Text without it is a plain paragraph
        cursor = note_paragraph(g, x, cursor, line, width, size=SIZE["small"], fill=c.muted)
    return cursor


def _unknown_size(model: SemanticModel) -> bool:
    """True when a node holds a dimension of unknown size, so a figure that prints sizes draws ?.

    The footer explains ? only when one is drawn.
    """
    return any(d.size is None for n in model.nodes for d in n.dims or ())


def guard_lines(model: SemanticModel | VariantSetModel) -> list[str]:
    """The footer line for the guards of a document plan, when the figure draws none of them.

    A guard has no box, band or row in such a figure: one line says which steps they are."""
    plan = getattr(model, "plan", None)
    if not isinstance(model, SemanticModel):
        return []
    from okasa.provenance.doctext import guards_line, is_document, is_guard

    if plan is None or not is_document(plan):
        return []
    drawn = {n.id for n in model.nodes}
    if any(s.id in drawn for s in plan.steps if is_guard(s)):
        return []
    line = guards_line(plan)
    return [line] if line else []


def dim_chip(
    canvas: Canvas,
    x: float,
    y: float,
    dim: Dim,
    theme: Theme,
    *,
    size: bool = True,
    filled: bool = False,
    font: float = SIZE["small"],
    inspect: bool = False,
) -> float:
    """Draw one dimension as a chip: role initial, name and size. Return its width.

    With ``inspect`` a size takes the style of its state, see :func:`size_state`.
    A derived size also gets a quiet fill. Only an unknown size has a dashed outline.

    ``y`` is the text baseline. An unknown size shows ``?`` in a dashed outline.
    The role initial repeats the role without colour.
    """
    role = theme.role(dim.role)
    label = f"{dim.name} {dim.size_text}" if size else dim.name
    tab = font + 3
    w = tab + text_width(label, font, "mono", 600) + 11
    h = font + 8
    top = y - font - 2
    unknown = size and dim.size is None  # a dashed outline means an unknown size, only that
    state = size_state(dim, inspect) if size else "plain"
    if filled:
        ink = theme.colors.chip_ink  # text on a filled role chip
        canvas.rect(x, top, w, h, fill=role.color, rx=3)
        canvas.text(
            x + tab / 2 + 1, y + 1, role.initial, size=font, fill=ink, weight=700, anchor="middle"
        )
        canvas.text(x + tab + 4, y + 1, label, size=font, fill=ink, family="mono", weight=600)
    else:
        canvas.rect(
            x,
            top,
            w,
            h,
            fill=theme.colors.faint if state == "derived" else theme.colors.card,
            stroke=role.color,
            sw=1.1,
            rx=3,
            dash="3 2" if unknown else None,
        )
        canvas.rect(x, top, tab, h, fill=dim_color(theme, dim), rx=3)
        canvas.text(
            x + tab / 2,
            y + 1,
            role.initial,
            size=font,
            fill=theme.colors.card,
            weight=700,
            anchor="middle",
        )
        text: str | list[Span] = label
        if state in ("derived", "declared"):
            text = [
                Span(dim.name, fill=role.color),
                Span(f" {dim.size_text}", fill=theme.colors.muted, italic=state == "derived"),
            ]
        canvas.text(x + tab + 5, y + 1, text, size=font, fill=role.color, family="mono", weight=600)
    return w


def dim_chips(
    canvas: Canvas,
    x: float,
    y: float,
    dims: Iterable[Dim],
    theme: Theme,
    max_width: float,
    *,
    size: bool = True,
    filled: bool = False,
    font: float = SIZE["small"],
    gap: float = 5.0,
    inspect: bool = False,
) -> float:
    """Draw chips left to right and wrap at ``max_width``. Return the y below the last row."""
    line = font + 13
    cx, cy = x, y
    for dim in dims:
        label = f"{dim.name} {dim.size_text}" if size else dim.name
        w = font + 3 + text_width(label, font, "mono", 600) + 11
        if cx > x and cx + w > x + max_width:
            cx, cy = x, cy + line
        dim_chip(canvas, cx, cy, dim, theme, size=size, filled=filled, font=font, inspect=inspect)
        cx += w + gap
    return cy + line - font + 2


def chips_height(
    dims: Sequence[Dim],
    max_width: float,
    *,
    size: bool = True,
    font: float = SIZE["small"],
    gap: float = 5.0,
) -> float:
    """Height that :func:`dim_chips` needs for these dimensions."""
    rows, cx = 1, 0.0
    for dim in dims:
        label = f"{dim.name} {dim.size_text}" if size else dim.name
        w = font + 3 + text_width(label, font, "mono", 600) + 11
        if cx > 0 and cx + w > max_width:
            rows, cx = rows + 1, 0.0
        cx += w + gap
    return rows * (font + 13) if dims else 0.0


def op_symbol_width(symbol: str, *, r: float = 14.0) -> float:
    """Width of the mark that :func:`op_symbol` draws: a circle, or a pill for a wide symbol."""
    return symbol_mark(symbol, r=r).width


def op_symbol(
    canvas: Canvas,
    cx: float,
    cy: float,
    symbol: str,
    theme: Theme,
    *,
    r: float = 14.0,
    selected: bool = False,
    dashed: bool = False,
) -> None:
    """Draw an operation as a circle with its symbol, set from the outline table.

    The symbol is notation. Its group paints in ``ink``. A symbol
    that is not notation keeps the serif text of v0.2: Latin letters italic,
    Greek letters and set symbols upright. A wide symbol widens the circle into
    a pill, by the rule of :func:`okasa.scene.notation.symbol_mark`. Selection
    is a heavier outline with a solid neutral ring. It never uses a dimension
    hue. ``dashed`` marks an operation that is skipped or not inspected.
    """
    c = theme.colors
    mark = symbol_mark(symbol, r=r)
    half = mark.half
    dash = "4 3" if dashed else None
    if selected:
        canvas.rect(
            cx - half - 3,
            cy - r - 3,
            2 * half + 6,
            2 * r + 6,
            stroke=c.select,
            sw=1,
            rx=r + 3,
        )
    canvas.rect(
        cx - half,
        cy - r,
        2 * half,
        2 * r,
        fill=c.card,
        stroke=c.ink,
        sw=theme.strokes.select if selected else 1.5,
        rx=r,
        dash=dash,
    )
    draw_symbol(canvas, mark, cx, cy, fill=c.ink)


def data_box(
    canvas: Canvas,
    box: Box,
    theme: Theme,
    *,
    selected: bool = False,
    unknown: bool = False,
) -> None:
    """Draw the body of a data node: a rectangle with small corners.

    ``unknown`` gives a dashed outline. Use it when a size of the node is unknown.
    """
    c = theme.colors
    if selected:
        canvas.rect(box.x - 3, box.y - 3, box.w + 6, box.h + 6, stroke=c.select, sw=1, rx=4)
    canvas.rect(
        box.x,
        box.y,
        box.w,
        box.h,
        fill=c.card,
        stroke=c.select if selected else c.edge,
        sw=theme.strokes.select if selected else 1,
        rx=2,
        dash="4 3" if unknown and not selected else None,
    )


def external_box(canvas: Canvas, box: Box, theme: Theme, *, selected: bool = False) -> None:
    """Draw the body of an external node: a rectangle with a folded top-right corner."""
    c = theme.colors
    fold = 8.0
    x, y, x2, y2 = box.x, box.y, box.x2, box.y2
    if selected:
        canvas.rect(x - 3, y - 3, box.w + 6, box.h + 6, stroke=c.select, sw=1, rx=4)
    canvas.polygon(
        [(x, y), (x2 - fold, y), (x2, y + fold), (x2, y2), (x, y2)],
        fill=c.canvas,
        stroke=c.select if selected else c.muted,
        sw=theme.strokes.select if selected else 1,
    )
    canvas.polygon(
        [(x2 - fold, y), (x2 - fold, y + fold), (x2, y + fold)], stroke=c.muted, sw=1, closed=False
    )


def status_mark(
    canvas: Canvas, cx: float, cy: float, status: str | None, theme: Theme, *, r: float = 7.0
) -> None:
    """Draw a status mark. Shape carries the meaning. Colour only supports it.

    ok is a filled circle with a check. warn is a triangle with a bar. fail is a
    square with a cross. unknown is a solid circle with a question mark: a dashed
    outline means an unknown size and nothing else.
    """
    if status is None:
        return
    c = theme.colors
    s = theme.status
    if status == "ok":
        canvas.circle(cx, cy, r, fill=s.ok)
        canvas.path(
            f"M{cx - r * 0.45:.2f},{cy:.2f} L{cx - r * 0.1:.2f},{cy + r * 0.38:.2f} "
            f"L{cx + r * 0.5:.2f},{cy - r * 0.36:.2f}",
            stroke=c.card,
            sw=1.6,
        )
    elif status == "warn":
        canvas.polygon(
            [(cx, cy - r), (cx + r * 1.05, cy + r * 0.8), (cx - r * 1.05, cy + r * 0.8)],
            fill=s.warn,
        )
        canvas.line(cx, cy - r * 0.35, cx, cy + r * 0.2, stroke=c.card, sw=1.6)
        canvas.circle(cx, cy + r * 0.5, 0.9, fill=c.card)
    elif status == "fail":
        canvas.rect(cx - r, cy - r, 2 * r, 2 * r, fill=s.fail, rx=1.5)
        k = r * 0.45
        canvas.line(cx - k, cy - k, cx + k, cy + k, stroke=c.card, sw=1.6)
        canvas.line(cx - k, cy + k, cx + k, cy - k, stroke=c.card, sw=1.6)
    else:
        canvas.circle(cx, cy, r, fill=c.card, stroke=s.unknown, sw=1.2)
        canvas.text(
            cx, cy + 4, "?", size=SIZE["small"], fill=s.unknown, weight=700, anchor="middle"
        )


def group_frame(
    canvas: Canvas,
    box: Box,
    kind: str,
    theme: Theme,
    *,
    label: str | None = None,
    tag: str | None = None,
    sublabel: str | None = None,
    detail: str = "full",
) -> Group:
    """Draw the frame of a group. The three kinds differ by line style and by a text tag.

    - ``stage``: a quiet band with a heading. No outline.
    - ``each_of``: a solid outline with the tag "each of". All members run.
    - ``one_of``: a dashed outline with the tag "one of". Only one member is used.
    """
    c = theme.colors
    g = canvas.group(role="group", data={"kind": kind})
    if kind == "stage":
        g.rect(box.x, box.y, box.w, box.h, fill=c.faint, fill_opacity=0.55, rx=6)
        spans: list[Span] = []
        if tag:
            spans.append(Span(f"{tag}  ", fill=c.ink, weight=700))
        if label:
            spans.append(Span(label, fill=c.ink, weight=600))
        if spans:
            g.text(box.x + 10, box.y + 18, spans, size=SIZE["label"], fill=c.ink)
        if sublabel and detail == "full":
            g.text(
                box.x + 10, box.y + 33, sublabel, size=SIZE["small"], fill=c.muted, family="mono"
            )
        return g
    dashed = kind == "one_of"
    g.rect(
        box.x,
        box.y,
        box.w,
        box.h,
        stroke=c.muted if dashed else c.edge,
        sw=1,
        rx=6,
        dash="5 4" if dashed else None,
    )
    words = GROUP_TAG.get(kind, kind)
    text = f"{words} · {label}" if label else words
    g.text(box.x + 10, box.y + 16, text, size=SIZE["small"], fill=c.muted)
    return g


def or_separator(
    canvas: Canvas, x: float, y1: float, y2: float, theme: Theme, *, horizontal: bool = False
) -> None:
    """Draw the "or" mark between two members of a ``one_of`` group.

    By default it is a vertical hairline from (x, y1) to (x, y2), broken by the
    word "or". With ``horizontal`` the arguments are (y, x1, x2) and the line is horizontal.
    """
    c = theme.colors
    mid = (y1 + y2) / 2
    if horizontal:
        y, x1, x2 = x, y1, y2
        canvas.line(x1, y, mid - 12, y, stroke=c.hair, sw=1)
        canvas.line(mid + 12, y, x2, y, stroke=c.hair, sw=1)
        canvas.text(mid, y + 4, "or", size=SIZE["small"], fill=c.muted, anchor="middle")
        return
    canvas.line(x, y1, x, mid - 9, stroke=c.hair, sw=1)
    canvas.line(x, mid + 9, x, y2, stroke=c.hair, sw=1)
    canvas.text(x, mid + 4, "or", size=SIZE["small"], fill=c.muted, anchor="middle")


def curve(
    x1: float, y1: float, x2: float, y2: float, *, vertical: bool = False, bend: float = 0.5
) -> str:
    """Return the path of a smooth edge between two points."""
    if vertical:
        dy = (y2 - y1) * bend
        return (
            f"M{x1:.2f},{y1:.2f} C{x1:.2f},{y1 + dy:.2f} {x2:.2f},{y2 - dy:.2f} {x2:.2f},{y2:.2f}"
        )
    dx = (x2 - x1) * bend
    return f"M{x1:.2f},{y1:.2f} C{x1 + dx:.2f},{y1:.2f} {x2 - dx:.2f},{y2:.2f} {x2:.2f},{y2:.2f}"


def fork_path(x1: float, y1: float, x2: float, y2: float) -> str:
    """Return one branch of an orthogonal fork: a square T on the trunk, a rounded elbow.

    The branches of one fork share the trunk and the vertical position. The trunk is
    square where it splits, so the junction does not read as a brace. Only the elbow of
    each branch has the wire radius.
    """
    xm = (x1 + x2) / 2
    if abs(y2 - y1) < 0.01:
        return f"M{x1:.2f},{y1:.2f} L{x2:.2f},{y2:.2f}"
    r = min(WIRE_RADIUS, abs(y2 - y1), abs(x2 - xm))
    s = 1.0 if y2 > y1 else -1.0
    return (
        f"M{x1:.2f},{y1:.2f} L{xm:.2f},{y1:.2f} L{xm:.2f},{y2 - s * r:.2f} "
        f"Q{xm:.2f},{y2:.2f} {xm + r:.2f},{y2:.2f} L{x2:.2f},{y2:.2f}"
    )


def edge(
    canvas: Canvas,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    theme: Theme,
    *,
    vertical: bool = False,
    dash: str | None = None,
    sw: float = 1.2,
    head: float = 7.0,
    color: str | None = None,
) -> None:
    """Draw a smooth edge with an arrow head at the end."""
    stroke = color or theme.colors.edge
    if vertical:
        canvas.path(
            curve(x1, y1, x2, y2 - head * 0.8, vertical=True), stroke=stroke, sw=sw, dash=dash
        )
        canvas.arrow_head(x2, y2, math.pi / 2, fill=stroke, size=head)
    else:
        canvas.path(curve(x1, y1, x2 - head * 0.8, y2), stroke=stroke, sw=sw, dash=dash)
        canvas.arrow_head(x2, y2, 0.0, fill=stroke, size=head)


def bracket_sample(canvas: Canvas, x: float, y: float, theme: Theme) -> None:
    """A small bracket for the key: a bar with its feet and one tick between them."""
    c = theme.colors
    top, bottom = y - 7.0, y + 7.0
    canvas.line(x + 4, top, x + 4, bottom, stroke=c.edge, sw=2.0, cap="butt")
    for t in (top, y, bottom):
        canvas.line(x + 4, t, x + 9, t, stroke=c.edge, sw=1.4, cap="butt")
    canvas.line(x, y, x + 4, y, stroke=c.edge, sw=1.25, cap="butt")


def legend(
    canvas: Canvas,
    x: float,
    y: float,
    dims: Iterable[Dim],
    theme: Theme,
    max_width: float,
    *,
    marks: Sequence[str] = (),
    initials: bool = True,
) -> float:
    """Draw a compact legend: the roles in use, then optional marks.

    Each role shows its colour, its dash pattern and its initial, so it reads
    in grayscale. ``initials=False`` leaves the initial out, for a figure whose dimensions
    carry letters of their own: the dash and the word still name the role. ``marks`` may
    list ``data``, ``op``, ``external``, ``one_of``, ``each_of``, ``bracket``, ``unknown``
    and ``status``. Return the y below the legend.
    """
    c = theme.colors
    g = canvas.group(role="legend")
    dims = list(dims)
    used = {d.role for d in dims}
    roles = [r for r in ROLES if r in used]
    size = SIZE["small"]
    cx, cy = x, y
    g.text(cx, cy, "Roles", size=size, fill=c.muted, weight=700)
    cx += text_width("Roles", size, "sans", 700) + 12
    items: list[tuple[str, Any]] = [("role", r) for r in roles] + [("mark", m) for m in marks]
    for what, name in items:
        text = (
            name.replace("_", " ") + (", inferred" if role_inferred(name, dims) else "")
            if what == "role"
            else {
                "data": "data",
                "op": "operation",
                "external": "external code",
                "one_of": "one of (alternatives)",
                "each_of": "each of (parallel)",
                "bracket": "one edge for all alternatives",
                "unknown": "size unknown",
                "status": "ok · warning · failed · not checked",
            }.get(name, name)
        )
        if what == "role":
            swatch = 34.0 if initials else 22.0
        else:
            swatch = 62.0 if name == "status" else 22.0
        w = swatch + 6 + text_width(text, size) + 16
        if cx > x and cx + w > x + max_width:
            cx, cy = x, cy + size + 9
        if what == "role":
            style = theme.role(name)
            g.line(cx, cy - 4, cx + 22, cy - 4, stroke=style.color, sw=3, dash=style.dash or None)
            if initials:
                g.text(
                    cx + 29,
                    cy,
                    style.initial,
                    size=size,
                    fill=style.color,
                    weight=700,
                    anchor="middle",
                )
        elif name == "data":
            g.rect(cx, cy - 10, 20, 12, fill=c.card, stroke=c.ink, sw=1, rx=2)
        elif name == "op":
            g.circle(cx + 10, cy - 4, 7, fill=c.card, stroke=c.ink, sw=1.2)
        elif name == "external":
            external_box(g, Box(cx, cy - 11, 20, 13), theme)
        elif name == "one_of":
            g.rect(cx, cy - 10, 20, 12, stroke=c.ink, sw=1.1, rx=4, dash="6 4")
        elif name == "each_of":
            g.rect(cx, cy - 10, 20, 12, stroke=c.ink, sw=1.3, rx=4)
        elif name == "bracket":
            bracket_sample(g, cx, cy - 4, theme)
        elif name == "unknown":
            g.rect(cx, cy - 10, 20, 12, fill=c.card, stroke=c.muted, sw=1, rx=2, dash="3 2")
            g.text(cx + 10, cy, "?", size=size, fill=c.muted, weight=700, anchor="middle")
        elif name == "status":
            for k, status in enumerate(("ok", "warn", "fail", "unknown")):
                status_mark(g, cx + 7 + k * 16, cy - 4, status, theme, r=6)
        g.text(cx + swatch + 6, cy, text, size=size, fill=c.muted)
        cx += w
    return cy + size + 8


# Execution parts: dependency edges and resource marks ---------------------------------------

__all__ += [
    "DEPENDENCIES",
    "LABEL_OFFSET",
    "dependency_edge",
    "dependency_label_box",
    "resource_marks",
]

#: Dependency types of control edges, in legend order. Names follow ``sbatch --dependency``.
DEPENDENCIES = ("afterok", "afterany", "afternotok", "after", "aftercorr")

_Pt = tuple[float, float]
_Seg = tuple[_Pt, _Pt, _Pt, _Pt]


def _line_seg(a: _Pt, b: _Pt) -> _Seg:
    return (a, a, b, b)


def _is_line(seg: _Seg) -> bool:
    return seg[1] == seg[0] and seg[2] == seg[3]


def _route(points: Sequence[_Pt], smooth: bool) -> list[_Seg]:
    """Return cubic segments through the points. Lines are segments with handles on the ends."""
    pts = list(points)
    if smooth and len(pts) == 2:
        (x1, y1), (x2, y2) = pts
        if abs(x2 - x1) >= abs(y2 - y1):
            dx = (x2 - x1) * 0.5
            return [((x1, y1), (x1 + dx, y1), (x2 - dx, y2), (x2, y2))]
        dy = (y2 - y1) * 0.5
        return [((x1, y1), (x1, y1 + dy), (x2, y2 - dy), (x2, y2))]
    if smooth:  # Catmull-Rom spline through every point
        ext = [pts[0], *pts, pts[-1]]
        segs: list[_Seg] = []
        for i in range(1, len(ext) - 2):
            p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
            c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
            c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
            segs.append((p1, c1, c2, p2))
        return segs
    segs = []
    cur = pts[0]
    for i in range(1, len(pts) - 1):
        a, b, n = pts[i - 1], pts[i], pts[i + 1]
        d1 = math.hypot(b[0] - a[0], b[1] - a[1])
        d2 = math.hypot(n[0] - b[0], n[1] - b[1])
        r = min(WIRE_RADIUS, d1 / 2, d2 / 2)
        cross = (b[0] - a[0]) * (n[1] - b[1]) - (b[1] - a[1]) * (n[0] - b[0])
        if r <= 0.5 or abs(cross) < 1e-6:
            segs.append(_line_seg(cur, b))
            cur = b
            continue
        p_in = (b[0] - (b[0] - a[0]) * r / d1, b[1] - (b[1] - a[1]) * r / d1)
        p_out = (b[0] + (n[0] - b[0]) * r / d2, b[1] + (n[1] - b[1]) * r / d2)
        segs.append(_line_seg(cur, p_in))
        c1 = (p_in[0] + (b[0] - p_in[0]) * 2 / 3, p_in[1] + (b[1] - p_in[1]) * 2 / 3)
        c2 = (p_out[0] + (b[0] - p_out[0]) * 2 / 3, p_out[1] + (b[1] - p_out[1]) * 2 / 3)
        segs.append((p_in, c1, c2, p_out))
        cur = p_out
    segs.append(_line_seg(cur, pts[-1]))
    return segs


def _bez(seg: _Seg, t: float) -> _Pt:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = seg
    u = 1 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3)


def _samples(segs: Sequence[_Seg]) -> list[_Pt]:
    out: list[_Pt] = [segs[0][0]]
    for seg in segs:
        n = 1 if _is_line(seg) else 16
        out.extend(_bez(seg, k / n) for k in range(1, n + 1))
    return out


def _at(samples: Sequence[_Pt], frac: float) -> tuple[_Pt, _Pt]:
    """Point and unit tangent at a fraction of the length of a sampled path."""
    lengths = [0.0]
    for i in range(1, len(samples)):
        (ax, ay), (bx, by) = samples[i - 1], samples[i]
        lengths.append(lengths[-1] + math.hypot(bx - ax, by - ay))
    goal = lengths[-1] * frac
    for i in range(1, len(samples)):
        if lengths[i] >= goal and lengths[i] > lengths[i - 1]:
            (ax, ay), (bx, by) = samples[i - 1], samples[i]
            t = (goal - lengths[i - 1]) / (lengths[i] - lengths[i - 1])
            d = math.hypot(bx - ax, by - ay)
            return (ax + (bx - ax) * t, ay + (by - ay) * t), ((bx - ax) / d, (by - ay) / d)
    return samples[-1], (1.0, 0.0)


def _path_d(segs: Sequence[_Seg]) -> str:
    x, y = segs[0][0]
    parts = [f"M{x:.2f},{y:.2f}"]
    for seg in segs:
        (_, (x1, y1), (x2, y2), (x3, y3)) = seg
        if _is_line(seg):
            parts.append(f"L{x3:.2f},{y3:.2f}")
        else:
            parts.append(f"C{x1:.2f},{y1:.2f} {x2:.2f},{y2:.2f} {x3:.2f},{y3:.2f}")
    return " ".join(parts)


#: Distance of a dependency word from its line.
LABEL_OFFSET = 6.0


def dependency_edge(
    canvas: Canvas,
    points: Sequence[tuple[float, float]],
    theme: Theme,
    kind: str,
    *,
    label: bool = True,
    smooth: bool = False,
    head: float = 7.0,
    side: int = 1,
) -> Box | None:
    """Draw a control edge between two jobs in the style of its dependency type.

    Shape and dash carry the meaning first. Colour comes second.

    - ``afterok``: solid line.
    - ``afterany``: dashed line.
    - ``afternotok``: double line in the ``fail`` status colour, with the fail
      mark (a square with a cross) at the middle.
    - ``after``: thin solid line.
    - ``aftercorr``: solid line with paired ticks (task n waits for task n).
    - other words: thin dotted line in ``muted``. The word is printed.

    ``points`` is the route from the first job to the second. Two or more points
    give a polyline with rounded corners, or a smooth curve with ``smooth``. The
    arrow head sits on the last point. With ``label`` the type is printed in mono
    11 px beside the middle of the run, 6 px off the line, with no backing. It is
    above a horizontal run and to the right of a vertical one, or below and to the
    left with ``side=-1``. Return the label box.
    """
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 2:
        raise ValueError("a dependency edge needs at least two points")
    c = theme.colors
    fail = theme.status.fail
    segs = _route(pts, smooth)
    angle = _cut_head(segs, head)
    d = _path_d(segs)
    samples = _samples(segs)

    color = c.ink
    if kind == "afterok":
        canvas.path(d, stroke=color, sw=1.25)
    elif kind == "afterany":
        canvas.path(d, stroke=color, sw=1.25, dash="6 4", cap="butt")
    elif kind == "afternotok":
        color = fail
        canvas.path(d, stroke=fail, sw=4.2, cap="butt")
        canvas.path(d, stroke=c.canvas, sw=1.8, cap="butt")
    elif kind == "after":
        canvas.path(d, stroke=color, sw=0.75)
    elif kind == "aftercorr":
        canvas.path(d, stroke=color, sw=1.25)
        for frac in (0.25, 0.75):
            (mx, my), (ux, uy) = _at(samples, frac)
            nx, ny = -uy, ux
            for off in (-1.8, 1.8):
                px, py = mx + ux * off, my + uy * off
                canvas.line(
                    px - nx * 3.5, py - ny * 3.5, px + nx * 3.5, py + ny * 3.5,
                    stroke=color, sw=1.2, cap="butt",
                )  # fmt: skip
    else:
        color = c.muted
        canvas.path(d, stroke=color, sw=1.0, dash="2 3", cap="butt")
    canvas.arrow_head(pts[-1][0], pts[-1][1], angle, fill=color, size=head)

    (mx, my), tangent = _at(samples, 0.5)
    if kind == "afternotok":
        canvas.rect(mx - 7, my - 7, 14, 14, fill=c.canvas, rx=2)
        status_mark(canvas, mx, my, "fail", theme, r=5.0)
    if not label:
        return None
    box, along_x = _label_box(kind, (mx, my), tangent, side, 7.0 if kind == "afternotok" else 0.0)
    size = SIZE["small"]
    if along_x:
        canvas.text(box.x, box.y2 - 3, kind, size=size, fill=c.muted, family="mono")
    else:
        canvas.text(box.x, my + size * 0.36, kind, size=size, fill=c.muted, family="mono")
    return box


def _label_box(
    kind: str, mid: _Pt, tangent: _Pt, side: int, clear: float = 0.0
) -> tuple[Box, bool]:
    """Return the box of a dependency word beside the run and whether the run is horizontal."""
    size = SIZE["small"]
    tw = text_width(kind, size, "mono")
    h = size + 2.0
    off = LABEL_OFFSET + clear
    if abs(tangent[0]) >= abs(tangent[1]):
        y = mid[1] - off - h if side > 0 else mid[1] + off
        return Box(mid[0] - tw / 2, y, tw, h), True
    x = mid[0] + off if side > 0 else mid[0] - off - tw
    return Box(x, mid[1] - h / 2, tw, h), False


def _cut_head(segs: list[_Seg], head: float) -> float:
    """Pull the end of the route back for the arrow head. Return the angle of the head."""
    p0, c1, c2, p3 = segs[-1]
    tx, ty = (p3[0] - c2[0], p3[1] - c2[1]) if not _is_line(segs[-1]) else (0.0, 0.0)
    if math.hypot(tx, ty) < 1e-6:
        tx, ty = p3[0] - p0[0], p3[1] - p0[1]
    angle = math.atan2(ty, tx)
    back = 0.8 * head
    end = (p3[0] - back * math.cos(angle), p3[1] - back * math.sin(angle))
    segs[-1] = _line_seg(p0, end) if _is_line(segs[-1]) else (p0, c1, c2, end)
    return angle


def dependency_label_box(
    points: Sequence[tuple[float, float]],
    kind: str,
    *,
    smooth: bool = False,
    side: int = 1,
    head: float = 7.0,
) -> tuple[Box, bool]:
    """Return where ``dependency_edge`` prints the word of a route and if its run is horizontal."""
    pts = [(float(x), float(y)) for x, y in points]
    segs = _route(pts, smooth)
    _cut_head(segs, head)
    (mx, my), tangent = _at(_samples(segs), 0.5)
    return _label_box(kind, (mx, my), tangent, side, 7.0 if kind == "afternotok" else 0.0)


def resource_marks(
    canvas: Canvas,
    x: float,
    y: float,
    theme: Theme,
    *,
    cpus: int | str | None = None,
    mem: str | None = None,
    time: str | None = None,
    gres: str | None = None,
    rss: str | None = None,
    time_of: str | None = None,
    width: float = 160.0,
) -> float:
    """Print the stated resources of a job as short marked labels. Return the height used.

    Labels read ``8 cpu``, ``16G``, ``requested 12:00:00`` and ``gpu:1``. ``None`` is
    not stated and is skipped. Every mark has the same fixed length. No mark is
    scaled to a value. Items flow left to right from the top-left corner
    (``x``, ``y``) and wrap at ``width``.

    ``rss`` follows ``mem`` (``max RSS per task 7.9 GiB``). ``time_of`` follows
    ``time`` on the same item when it fits, else it takes the next line
    (``recorded 0:41:08 of 12:00:00``).
    """
    c = theme.colors
    size = SIZE["small"]
    row = size + 5
    mark = 8.0
    items = [
        text
        for text in (None if cpus is None else f"{cpus} cpu", mem, rss, time, gres)
        if text is not None
    ]
    if not items:
        return 0.0
    cx, cy = x, y
    for text in items:
        tail = time_of if text == time else None
        w = mark + 4 + text_width(text, size, "mono")
        if tail is not None:
            joined = mark + 4 + text_width(f"{text} {tail}", size, "mono")
            if cx > x and cx + joined > x + width:
                cx, cy = x, cy + row  # a fresh row gives the joined item its best chance
            if cx + joined <= x + width:
                text, tail, w = f"{text} {tail}", None, joined
        if cx > x and cx + w > x + width:
            cx, cy = x, cy + row
        mid = cy + row / 2 - 1
        canvas.line(cx, mid, cx + mark, mid, stroke=c.muted, sw=2, cap="butt")
        if cx + w > x + width:  # alone it is wider than the card: wrap at its words
            lines = wrap(text, x + width - cx - mark - 4, size, "mono")
            for k, line in enumerate(lines):
                canvas.text(
                    cx + mark + 4, cy + size + 0.5, line, size=size, fill=c.ink, family="mono"
                )
                if k < len(lines) - 1:
                    cy += row
            cx = x + width  # the next item starts on a new row
        else:
            canvas.text(cx + mark + 4, cy + size + 0.5, text, size=size, fill=c.ink, family="mono")
            cx += w + 10
        if tail is not None:
            cy += row
            canvas.text(x + mark + 4, cy + size + 0.5, tail, size=size, fill=c.ink, family="mono")
            cx = x + mark + 4 + text_width(tail, size, "mono") + 10
    return cy - y + row


# Brackets of frames: the target of an edge that means "any member" -------------------------

__all__ += ["frame_bracket"]


def frame_bracket(
    canvas: Canvas,
    a: tuple[float, float],
    b: tuple[float, float],
    theme: Theme,
    *,
    toward: tuple[float, float],
    ticks: Sequence[float] = (),
) -> Group:
    """Draw the bracket of a frame: a bar from ``a`` to ``b`` with short feet.

    The bar lies just outside the side of a ``one_of`` frame and spans its
    members. An edge into the group ends on it, an edge out of the group starts
    on it, so the frame, not one member, reads as the end of the edge. The feet
    point along ``toward``, a unit vector to the frame. ``ticks`` lists
    positions along the bar. Each gets a tick like the feet, one per member,
    so the bracket reads "any one of these".
    """
    c = theme.colors
    g = canvas.group(role="bracket")
    g.line(a[0], a[1], b[0], b[1], stroke=c.edge, sw=2.0, cap="butt")
    flat = abs(a[1] - b[1]) < 1e-6
    marks = [(t, a[1]) if flat else (a[0], t) for t in ticks]
    for x, y in [a, b, *marks]:
        g.line(x, y, x + toward[0] * 5.0, y + toward[1] * 5.0, stroke=c.edge, sw=1.4, cap="butt")
    return g


# The default member of a group of alternatives ----------------------------------------------

__all__ += [
    "default_members",
    "default_tag_size",
    "default_word",
    "is_declared_default",
    "unchosen_members",
]


def default_members(model: SemanticModel) -> set[str]:
    """Ids of the declared default members of ``one_of`` groups of two or more.

    A group whose spec names no default has no default member here, so no
    figure marks one.
    """
    return {
        g.default
        for g in model.groups
        if g.kind == "one_of" and g.default and g.default_declared and len(g.members) > 1
    }


def is_declared_default(model: SemanticModel, node_id: str) -> bool:
    """True when the node is the default that the spec names for one of its groups."""
    return any(g.declared_default == node_id for g in model.groups_of(node_id, "one_of"))


CHOSEN_WORD = "chosen by the config"


def default_word(model: SemanticModel, node_id: str) -> str:
    """The word of the tag of a default member.

    ``chosen by the config`` when a config record of a plan chose the member, else ``default``.
    """
    meta = model.spec.meta
    chosen = any(r.value is not None for r in model.node(node_id).config)
    return CHOSEN_WORD if isinstance(meta, dict) and meta.get("plan") and chosen else "default"


def unchosen_members(model: SemanticModel) -> set[str]:
    """Ids of the members of a ``one_of`` group that a config chose against.

    In a plan, the member with a config record that holds a value is the chosen one. Its
    siblings stay in the figure and are drawn dashed and muted, with their title
    only. A spec with no choice stated gives the empty set.
    """
    meta = model.spec.meta
    if not (isinstance(meta, dict) and meta.get("plan")):
        return set()
    out: set[str] = set()
    for g in model.groups:
        if g.kind != "one_of" or len(g.members) < 2:
            continue
        chosen = [m for m in g.members if any(r.value is not None for r in model.node(m).config)]
        if len(chosen) == 1:
            out |= {m for m in g.members if m != chosen[0]}
    return out


def default_tag_size(word: str = "default") -> tuple[float, float]:
    """Width and height of the tag that :func:`default_tag` draws."""
    small = SIZE["small"]
    return text_width(word, small, "sans", 600) + 10, small + 5


# Where a size comes from, in inspect mode -----------------------------------------------------

__all__ += ["SIZE_KEY", "size_key_spans", "size_state"]

#: Words of the key of the three size states, in the order read, declared, derived.
SIZE_KEY = ("read from the file", "declared in the spec", "derived from the changes")


def size_state(dim: Dim, inspect: bool) -> str:
    """Where the size of a dimension comes from, for its style in inspect mode.

    ``read`` from a bound file: ink, upright. ``declared`` in the spec, for the
    node or the flow: muted, upright. ``derived`` from the changes of the flow:
    muted, italic. ``unknown``: a question mark. Outside inspect mode ``plain``.
    """
    if not inspect:
        return "plain"
    if dim.size is None:
        return "unknown"
    if dim.origin == "bound":
        return "read"
    if dim.origin in ("declared", "flow"):
        return "declared"
    return "derived"


def size_key_spans(theme: Theme) -> list[Span]:
    """The key of the three size states as spans, each phrase in its own style."""
    c = theme.colors
    read, declared, made = SIZE_KEY
    return [
        Span(read, fill=c.ink),
        Span(" · ", fill=c.muted),
        Span(declared, fill=c.muted),
        Span(" · ", fill=c.muted),
        Span(made, fill=c.muted, italic=True),
    ]


# Icons in node headers ---------------------------------

__all__ += ["ICON_SIZE", "header_icon", "icon_room", "node_icon", "snap_icons"]

#: Size of the icon beside a node label, in pixels ("Size and alignment").
ICON_SIZE = 16
#: x-height of the label face in em. Inter 0.546, JetBrains Mono about the same.
_X_HEIGHT = 0.546
#: A face name other than ``card``: ``Presentation.pictogram`` draws no body glyph there.
_NO_BODY = "header"


def node_icon(
    resolve: Callable[[NodeView], Icon | None] | None,
    node: NodeView,
    document: Document,
    *,
    glyph: bool = True,
) -> Icon | None:
    """Return the icon a node shows in its header, or ``None``.

    ``None`` when no pack was chosen (``resolve`` is ``None``, see
    ``Layout.icon_resolver``), so a figure without a pack stays as it was.
    Else :meth:`okasa.nodetypes.Presentation.pictogram` decides. An explicit
    glyph wins on a card that draws it. An icon that resolves wins over the
    kind default glyph, which the layout then does not draw. Operations keep
    their symbol in every static layout and never get an icon here.

    Parameters
    ----------
    resolve
        The resolver of ``Layout.icon_resolver(model)``.
    node
        A data or external node. An operation gives ``None``.
    document
        The flow the node belongs to (``model.spec``).
    glyph
        Whether the layout draws the node's glyph in a card body. A layout
        whose node has no glyph slot (a pill, a lane column) passes ``False``.
        There an explicit glyph has no body to win, so the icon shows.

    Raises
    ------
    okasa.icons.IconError
        When the node names ``pack:id`` and the pack or the id does not exist.
    """
    if resolve is None or node.is_op:
        return None
    from okasa.nodetypes import presentation

    look = presentation(node, document, strict=False)
    if look.icon is None:
        return None
    icon = resolve(node)  # a qualified reference that misses raises here
    face = "card" if glyph else _NO_BODY
    pictogram = look.pictogram(face, icon_found=icon is not None)
    return icon if pictogram is not None and pictogram.kind == "icon" else None


def icon_room(icon: Icon | None, theme: Theme) -> float:
    """Width that a header icon and its gap take before the label. Zero for no icon."""
    return 0.0 if icon is None else ICON_SIZE + theme.space.unit


def header_icon(
    canvas: Canvas,
    icon: Icon | None,
    x: float,
    baseline: float,
    theme: Theme,
    *,
    size: float = SIZE["label"],
) -> float:
    """Draw a node's icon left of its label and return the width it took.

    The icon is :data:`ICON_SIZE` px, centred on the x-height of the label
    line, ``space.unit`` before the text. It paints in ``ink`` through
    ``currentColor``, never in a role, status or track colour. The label
    starts at ``x`` plus the returned width.
    Without an icon nothing is drawn and the width is zero. The box keeps
    its exact place: :func:`snap_icons` puts it on whole pixels of the
    figure once the layout has placed every group.

    Parameters
    ----------
    canvas
        The node group.
    icon
        The icon of :func:`node_icon`, or ``None``.
    x
        Left edge of the icon: where the label starts without an icon.
    baseline
        Baseline of the first label line.
    size
        Font size of the label.
    """
    if icon is None:
        return 0.0
    from okasa.icons import place_icon

    top = baseline - _X_HEIGHT * size / 2 - ICON_SIZE / 2
    group = place_icon(canvas, icon, x, top, ICON_SIZE, color=theme.colors.ink)
    for box in group.children:  # place_icon rounds in the group. The figure rounds once, later
        if isinstance(box, Viewport):
            box.x, box.y = x, top
    return icon_room(icon, theme)


def snap_icons(scene: Scene) -> Scene:
    """Put every icon box on whole pixels of the figure, in place, and return the scene.

    A box at a fractional position blurs every stroke ("Size and alignment").
    Rounding happens once, in the coordinates of the figure, so a node group
    moved by a fraction of a pixel keeps its icon crisp. Every layout that
    draws icons calls this at the end of ``build``. A scene without icons is
    not changed.
    """
    for item, dx, dy in scene.walk():
        if not (isinstance(item, Group) and item.role == "icon"):
            continue
        ox, oy = dx + item.dx, dy + item.dy
        for box in item.children:
            if isinstance(box, Viewport):
                box.x = float(round(box.x + ox)) - ox
                box.y = float(round(box.y + oy)) - oy
    return scene


def without_guards(model: SemanticModel) -> SemanticModel:
    """The model of a document plan with its guards (steps of kind ``check``) left out.

    A guard moves no mass and computes no value: it has no box, band or row of its own. Its
    sentence is a line under the step it reads.
    Any other model is returned as it is."""
    from dataclasses import replace

    from okasa.provenance import plan_for
    from okasa.provenance.doctext import is_document, is_guard

    plan = plan_for(model)
    if not is_document(plan):
        return model
    gone = {s.id for s in plan.steps if is_guard(s)}
    if not gone:
        return model
    groups = tuple(
        replace(g, members=tuple(m for m in g.members if m not in gone)) for g in model.groups
    )
    return replace(
        model,
        nodes=tuple(
            replace(
                n,
                inputs=tuple(i for i in n.inputs if i not in gone),
                outputs=tuple(o for o in n.outputs if o not in gone),
            )
            for n in model.nodes
            if n.id not in gone
        ),
        edges=tuple(e for e in model.edges if e.source not in gone and e.target not in gone),
        groups=tuple(g for g in groups if g.members or g.kind != "stage"),
        main_path=tuple(m for m in model.main_path if m not in gone),
        _index={},
    )
