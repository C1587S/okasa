"""Build the view payload 0.3 from a resolved model.

The payload holds content, not position. It carries the nodes, edges and groups
of the model with their rows, links and tracks, the drawings made by
Python (glyphs per carried theme, notation and icons for every theme), the
inspector sections and the tokens of every carried theme. It never holds array
values. Equal input gives equal JSON.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any, Literal

from okasa.nodetypes import FieldValue, SectionRows, node_types, presentation
from okasa.semantics.lineage import _summary as _track_summary
from okasa.semantics.model import (
    BoundData,
    Check,
    Dim,
    DimChange,
    Link,
    SemanticModel,
    Track,
    VariantSetModel,
    worst_status,
)
from okasa.semantics.model import EdgeView as ModelEdge
from okasa.semantics.model import GroupView as ModelGroup
from okasa.semantics.model import NodeView as ModelNode
from okasa.semantics.model import Row as ModelRow
from okasa.spec.models import (
    CodeRef,
    ConfigRef,
    DataNode,
    ExternalNode,
    FlowSpec,
    OpNode,
    Provenance,
    VariantSetSpec,
)
from okasa.themes import Theme, available_themes, load_theme
from okasa.view.art import (
    NOTATION_SIZE,
    SIGNATURE_SIZE,
    glyph_art,
    notation_art,
    store,
    transform_art,
)
from okasa.view.payload import (
    FACES,
    PAYLOAD_VERSION,
    Art,
    Badge,
    ChangeView,
    CheckView,
    Columns,
    ConfigRefView,
    DiffView,
    DimView,
    EdgeView,
    ForceOptions,
    GroupSummary,
    GroupView,
    IconView,
    LevelView,
    Line,
    LineView,
    LinkView,
    MarkTokens,
    MotionStep,
    NodeTypeView,
    NodeView,
    PackView,
    PlanView,
    RadiusTokens,
    RoleTokens,
    Row,
    RowView,
    Section,
    Shape,
    SpaceTokens,
    StrokeTokens,
    ThemeTokens,
    Tone,
    TrackView,
    TypeTokens,
    ViewOptions,
    ViewPayload,
    ViewState,
)
from okasa.view.preview import preview_views
from okasa.view.runs import run_views

__all__ = ["build_view", "carried_themes", "view_options", "viewer_only_options"]

GROUP_WORDS = {"stage": "stage", "each_of": "each of", "one_of": "one of", "variant": "variant"}
Face = Literal["card", "table", "notation", "tui", "compact", "block"]
Direction = Literal["LR", "TB"]
Detail = Literal["full", "minimal"]
Arrange = Literal["layered", "force", "radial", "manual"]
ThemeChoice = str | Path | Theme


# ------------------------------------------------------------------ themes and packs


def carried_themes(
    theme: ThemeChoice = "paper", themes: Iterable[ThemeChoice] | None = None
) -> dict[str, Theme]:
    """Return the themes a payload carries, by name, with the opening theme among them.

    Parameters
    ----------
    theme
        The theme the figure opens in: a name, an alias such as ``light``, a
        theme file or a :class:`okasa.themes.Theme`.
    themes
        Themes to carry. ``None`` carries every built-in theme the viewer can
        draw: the families ``patent`` and ``blueprint`` have a grammar only the
        static layouts draw, so they are carried only when asked for or opened.
        The opening theme is always carried.

    Notes
    -----
    Built-in themes come in their listed order, other themes after them by name.
    """
    if themes is None:
        chosen = [load_theme(t) for t in viewer_themes()]
    else:
        chosen = [load_theme(t) for t in themes]
    out: dict[str, Theme] = {}
    for item in [load_theme(theme), *chosen]:
        known = out.get(item.name)
        if known is not None and known != item:
            raise ValueError(f"two different themes are named {item.name!r}. Theme names are keys")
        out[item.name] = item
    order = {name: i for i, name in enumerate(available_themes())}
    return dict(sorted(out.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0])))


#: Theme families drawn by static layouts only. The
#: viewer does not carry them unless asked, which keeps the page budget.
_STATIC_FAMILIES = frozenset({"patent", "blueprint"})


def viewer_themes() -> list[str]:
    """Names of the built-in themes a payload carries by default, in listed order."""
    return [t for t in available_themes() if load_theme(t).family not in _STATIC_FAMILIES]


def _icon_registry() -> Any | None:
    """The icon registry ``okasa.icons``, or ``None`` while it is not installed.

    The folder ``okasa/icons`` holds the pack data before the registry exists,
    so a module without ``resolve_icon`` counts as missing.
    """
    try:
        import okasa.icons as registry
    except ImportError:
        return None
    return registry if hasattr(registry, "resolve_icon") else None


def _carried_packs(registry: Any | None, packs: Iterable[str] | None, active: str) -> list[Any]:
    """The icon packs a payload carries. Every available pack by default."""
    if registry is None:
        return []
    names = list(registry.available_packs()) if packs is None else list(packs)
    if active not in names:
        names.insert(0, active)
    return [registry.get_pack(name) for name in dict.fromkeys(names)]


# ------------------------------------------------------------------ context


@dataclass
class _Context:
    """What every part of one build shares."""

    themes: dict[str, Theme]
    inspect: bool
    registry: Any | None = None
    packs: list[Any] = field(default_factory=list)
    assets: dict[str, str] = field(default_factory=dict)
    types: dict[str, NodeTypeView] = field(default_factory=dict)
    _art: dict[tuple[Any, ...], Art | None] = field(default_factory=dict)
    _notation: dict[tuple[str, float], Art] = field(default_factory=dict)

    def glyph(self, node: ModelNode, name: str | None = None) -> Art | None:
        key = (node.kind, node.glyph, node.symbol, node.dims if node.is_data else None, name)
        if key not in self._art:
            self._art[key] = glyph_art(node, self.themes, self.assets, name)
        return self._art[key]

    def strip(self, node: ModelNode) -> Art | None:
        return transform_art(node, self.themes, self.assets)

    def notation(self, source: str, size: float, name: str = "notation") -> Art:
        key = (source, size)
        if key not in self._notation:
            self._notation[key] = notation_art(source, self.assets, name=name, size=size)[0]
        return self._notation[key]

    def icon(self, ref: str, node_id: str) -> IconView | None:
        """The icon of a reference in every carried pack, stored once per drawing."""
        if self.registry is None or not self.packs:
            return None
        error = getattr(self.registry, "IconError", ValueError)
        art: dict[str, str] = {}
        for pack in self.packs:
            try:
                found = self.registry.resolve_icon(ref, active=pack.id)
            except error as err:
                raise ValueError(f"node {node_id!r}: icon {ref!r}: {err}") from None
            svg = getattr(found, "svg", None) if found is not None else None
            if isinstance(svg, str) and svg:
                art[pack.id] = store(svg, self.assets)
        return IconView(ref=ref, art=art) if art else None


# ------------------------------------------------------------------ small helpers


def _dim_view(dim: Dim, chunks: int | None = None) -> DimView:
    return DimView(
        name=dim.name,
        size=dim.size,
        role=dim.role,
        shade=dim.shade,
        label=dim.label,
        symbol=dim.symbol,
        origin=dim.origin,
        chunks=chunks,
        size_source=dim.size_source,
        ragged_over=list(dim.ragged_over),
    )


def _node_dims(node: ModelNode) -> list[DimView] | None:
    if node.dims is None:
        return None
    chunks = node.bound.chunks if node.bound is not None and node.bound.chunks else {}
    return [_dim_view(d, chunks.get(d.name)) for d in node.dims]


def _change_view(change: DimChange, node: ModelNode | None = None) -> ChangeView:
    decided = node.decided_by(change.name) if node is not None and change.kind == "select" else None
    return ChangeView(
        dim=change.name,
        kind=change.kind,
        into=change.into,
        source=list(change.source),
        starts=change.starts,
        ends=change.ends,
        overlap=bool(node is not None and change.kind == "contract" and node.overlaps),
        decided_by=decided,
    )


def _check_view(check: Check, prefix: str = "") -> CheckView:
    node = f"{prefix}{check.node}" if check.node is not None else None
    return CheckView(
        label=check.label, status=check.status, node=node, detail=check.detail, key=check.key
    )


def _row(key: str | None, value: object, *, mono: bool = False, copy: bool = False) -> Row | None:
    if value is None or value == "":
        return None
    return Row(key=key, value=str(value), mono=mono, copyable=copy)


def _rows(*rows: Row | None) -> list[Row]:
    return [r for r in rows if r is not None]


def _section(section_id: str, title: str, **fields: Any) -> Section:
    return Section(id=section_id, title=title, **fields)


def _compact(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _bytes(count: int | None) -> str | None:
    if count is None:
        return None
    size, unit = float(count), "bytes"
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            break
        size /= 1000
    human = "" if unit == "bytes" else f" ({size:.1f} {unit})"
    return f"{count:,} bytes{human}"


def _pairs(values: Mapping[str, int] | None) -> str | None:
    if not values:
        return None
    return ", ".join(f"{name} {size:,}" for name, size in values.items())


def _tokens(theme: Theme) -> ThemeTokens:
    fonts = theme.fonts
    return ThemeTokens(
        family=theme.family,
        face=theme.prefers.face,
        description=theme.description,
        role_hue=theme.role_hue,
        colors=dict(theme.colors.model_dump()),
        status=dict(theme.status.model_dump()),
        marks=MarkTokens(**theme.marks.model_dump()),
        fonts={"sans": fonts.sans, "mono": fonts.mono, "math": fonts.math},
        type=TypeTokens(**theme.type.model_dump()),
        strokes=StrokeTokens(**theme.strokes.model_dump()),
        radius=RadiusTokens(**theme.radius.model_dump()),
        space=SpaceTokens(**theme.space.model_dump()),
        roles={
            name: RoleTokens(
                color=style.color,
                shades=list(style.shades),
                dash=style.dash,
                initial=style.initial,
            )
            for name, style in theme.roles.items()
        },
        min_size=fonts.min_size,
    )


# ------------------------------------------------------------------ notation

#: Letters steps 3 and 4 never give.
_RESERVED = frozenset("efilo")
#: Step 4: fallback letters, in order.
_FALLBACK = "jkmnuvs"
#: Step 2: strong conventions.
_CONVENTIONS = {
    "lat": r"\varphi",
    "latitude": r"\varphi",
    "lon": r"\lambda",
    "longitude": r"\lambda",
}
#: Relations that make a ``needs`` item notation instead of words.
_RELATION = re.compile(r"=|<|>|\\le\b|\\ge\b|\\in\b|\\ne\b|≤|≥|∈|≠")


def _figure_order(model: SemanticModel) -> list[str]:
    """Dimension names in figure order: the main path first, then the lane order."""
    names: list[str] = []
    for node_id in model.main_path:
        names += [d.name for d in model.node(node_id).dims or ()]
    names += [d.name for d in model.dims]
    return list(dict.fromkeys(names))


def _taken_symbols(model: SemanticModel) -> set[str]:
    """Letters that object and variable symbols use. An index never reuses them."""
    taken: set[str] = set()
    for node in model.nodes:
        spec = node.spec
        symbols = [getattr(spec, "symbol", None) if not node.is_op else None]
        symbols += [v.symbol for v in getattr(spec, "variables", {}).values()]
        for symbol in symbols:
            if symbol and symbol[0].isalpha():
                taken.add(symbol[0])
    return taken


def _index_letters(model: SemanticModel) -> dict[str, str]:
    """Index letter of every dimension, by the steps below.

    Step 1: the declared ``symbol``. Step 2: ``lat`` and ``lon`` conventions.
    Step 3: the first free letter of the name. Step 4: the first free letter of
    ``j k m n u v s``. Step 5: the name, upright. Declared letters are given
    first, in figure order. A second dimension that declares a taken letter
    gets a prime when the roles agree, else it takes the later steps.
    """
    order = _figure_order(model)
    roles = {d.name: d.role for d in model.dims}
    declared = {n: s.symbol for n, s in model.spec.dimensions.items() if s.symbol}
    taken = _taken_symbols(model)
    out: dict[str, str] = {}
    owner: dict[str, str] = {}
    for name in order:
        letter = declared.get(name)
        if letter is None:
            continue
        if letter not in owner:
            out[name], owner[letter] = letter, name
        elif roles.get(owner[letter]) == roles.get(name):
            out[name] = f"{letter}'"
    used = set(owner) | set(out.values()) | taken
    for name in order:
        if name in out:
            continue
        candidates = [_CONVENTIONS.get(name.lower(), "")]
        candidates += [c.lower() for c in name if c.isalpha() and c.lower() not in _RESERVED]
        candidates += list(_FALLBACK)
        letter = next((c for c in candidates if c and c not in used), None)
        # design: open. Step 3 lower-cases the letters of the name, for example GID_1 gives g
        out[name] = letter if letter is not None else rf"\mathrm{{{name}}}"
        used.add(out[name])
    return out


def _indices(dims: Sequence[Dim] | None, letters: Mapping[str, str], sep: str) -> str:
    """The index letters of a node, joined by ``sep``. Unknown dimensions are ``?``."""
    if dims is None:
        return "?"
    found = [letters.get(d.name, rf"\mathrm{{{d.name}}}") for d in dims]
    if sep == " " and any(x.startswith(r"\mathrm") for x in found):
        sep = r"\,"  # a multi-letter index needs a gap
    return sep.join(found)


def _object_source(node: ModelNode, letters: Mapping[str, str]) -> str | None:
    """``x \\in \\mathbb{R}^{r \\times t}`` for a data or external node with a symbol."""
    symbol = getattr(node.spec, "symbol", None)
    if node.is_op or not symbol:
        return None
    if node.dims is not None and not node.dims:
        return rf"{symbol} \in \mathbb{{R}}"
    # design: open. The carried set and the ellipsis are left to
    # the notation layout. The payload lists every index
    indices = _indices(node.dims, letters, r" \times ")
    return rf"{symbol} \in \mathbb{{R}}^{{{indices}}}"


def _op_source(node: ModelNode) -> str:
    """The operator label of an operation. ``ƒ`` is outside the subset, so the default is ``f``."""
    spec = node.spec
    return spec.symbol if isinstance(spec, OpNode) and spec.symbol else "f"


def _signature_source(node: ModelNode, model: SemanticModel, letters: Mapping[str, str]) -> str:
    """The index signature of an operation: one string per input edge, then the output."""
    inputs = [e for e in model.edges if e.target == node.id and e.kind == "data"]
    main = set(model.main_path)
    inputs.sort(key=lambda e: e.source not in main)  # the main input first, else edge order
    parts = [_indices(model.node(e.source).dims, letters, " ") or r"\emptyset" for e in inputs]
    out = _indices(node.dims, letters, " ") or r"\emptyset"
    return f"{', '.join(parts)} \\to {out}" if parts else rf"\to {out}"


def _needs(node: ModelNode, ctx: _Context) -> list[LineView]:
    """The ``needs`` lines of an operation. The needed normalization is the last line."""
    spec = node.spec
    if not isinstance(spec, OpNode):
        return []
    lines = [str(n) for n in spec.needs]
    wanted = spec.needs_normalization
    if wanted is not None and not any(wanted in line for line in lines):
        # design: open. The math style writes it with the index letters of the weights
        lines.append(wanted)
    out = []
    for line in lines:
        art = ctx.notation(line, SIGNATURE_SIZE, "needs") if _RELATION.search(line) else None
        out.append(LineView(text=line, art=art))
    return out


def _weights_line(node: ModelNode) -> str | None:
    """``per_source · Σ over GID_1 = 1 for each hierid`` for a weights node."""
    spec = node.spec
    if not isinstance(spec, DataNode) or spec.normalization is None:
        return None
    dims = list(node.dims or ())
    if len(dims) != 2:
        return spec.normalization
    targets = [d for d in dims if d.role == "target"]
    dest = targets[0] if len(targets) == 1 else dims[1]
    source = next(d for d in dims if d is not dest)
    over, each = (dest, source) if spec.normalization == "per_source" else (source, dest)
    return f"{spec.normalization} · Σ over {over.name} = 1 for each {each.name}"


# ------------------------------------------------------------------ presentation


@dataclass
class _Presentation:
    """How one node looks. The node type registry fills it in."""

    shape: Shape
    glyph: Art | None
    badges: list[Badge] = field(default_factory=list)
    face: list[Row] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    late: list[Section] = field(default_factory=list)
    type: str | None = None
    icon: str | None = None
    concept: str | None = None


def _badge(value: FieldValue) -> Badge:
    """A badge from a resolved field. The label is the tooltip."""
    if value.label == "Array":
        return Badge(text=f"array {value.text.replace('%', ' %')}", title="job array")
    return Badge(text=value.text, title=value.label)


def _resources_badge(spec: DataNode | OpNode | ExternalNode) -> Badge | None:
    run = getattr(spec, "exec", None)
    res = run.resources if run is not None else None
    if res is None:
        return None
    parts = [f"{res.cpus_per_task} cpu" if res.cpus_per_task else None, res.mem]
    if res.mem_per_cpu:
        parts.append(f"{res.mem_per_cpu}/cpu")
    parts.append(res.time)
    text = " · ".join(p for p in parts if p)
    return Badge(text=text, title="resources per task") if text else None


def _exec_badges(spec: DataNode | OpNode | ExternalNode) -> list[Badge]:
    badges = [b for b in [_resources_badge(spec)] if b is not None]
    run = getattr(spec, "exec", None)
    if run is not None and run.container is not None:
        badges.append(Badge(text=run.container.image, title="container image"))
    return badges


def _section_of(rows: SectionRows) -> Section:
    out = [
        Row(
            key=r.label,
            value=r.text,
            mono=r.label in _MONO_LABELS,
            copyable=r.label in _MONO_LABELS,
        )
        for r in rows.rows
    ]
    return _section(rows.id, rows.title, rows=out)


#: Labels whose values are code or paths. They print in mono and have a copy button.
_MONO_LABELS = frozenset({"Command", "Path", "Image", "Working directory"})


def _change_text(node: ModelNode) -> str | None:
    """The change of dimensions of an operation in one line, as the static figures print it."""
    if not isinstance(node.spec, OpNode):
        return None
    if node.spec.transform.unknown:
        return "change unknown"
    added = [c.name for c in node.changes if c.kind in ("introduce",)]
    removed = [c.name for c in node.changes if c.kind in ("reduce", "drop")]
    moved = [f"{c.name} → {c.into}" for c in node.changes if c.kind in ("contract", "rename")]
    kept = [c.name for c in node.changes if c.kind == "keep"]
    parts = []
    if moved:
        parts.append(", ".join(moved))
    if removed:
        parts.append("− " + ", ".join(removed))
    if added:
        parts.append("+ " + ", ".join(added))
    if kept:
        parts.append("length 1: " + ", ".join(kept))
    return " · ".join(parts) if parts else None


def _condition_text(node: ModelNode, model: SemanticModel) -> str | None:
    """Say when a node runs only on failure: every dependency into it is ``afternotok``."""
    words = [e for e in model.edges if e.target == node.id and e.dependency is not None]
    if not words or any(e.dependency != "afternotok" for e in words):
        return None
    sources = ", ".join(dict.fromkeys(model.node(e.source).short for e in words))
    return f"only if {sources} failed"


#: States that count as a failed run, as ``sacct`` names them.
_FAILED_STATES = frozenset({"FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL"})


def _not_needed(node_id: str, model: SemanticModel) -> bool:
    """True for a failure handler that never started: nothing failed, so it had no work.

    Such a job is not a problem of the run. It gets a quiet badge and is left
    out of the counts of its group.
    """
    records = model.runs_of(node_id)
    if not records or any(r.start is not None for r in records):
        return False
    return _condition_text(model.node(node_id), model) is not None


def _run_badges(node: ModelNode, model: SemanticModel) -> list[Badge]:
    """Short markers of what the run records say about one operation."""
    records = model.runs_of(node.id)
    if not records:
        return []
    if _not_needed(node.id, model):
        title = "from the run records: it runs only on failure, and nothing failed"
        return [Badge(text="not needed", tone="neutral", title=title)]
    return _count_badges(list(records))


def _count_badges(records: list[Any]) -> list[Badge]:
    """Badges for counts of run states. A check mark is earned only when all completed."""
    total = len(records)
    done = sum(1 for r in records if r.state == "COMPLETED")
    failed = sum(1 for r in records if r.state in _FAILED_STATES)
    idle = sum(1 for r in records if r.start is None)
    title = "from the run records"
    badges = []
    if done:
        text = "completed" if total == 1 else f"{done} of {total} completed"
        badges.append(Badge(text=text, tone="ok" if done == total else "neutral", title=title))
    if failed:
        text = "failed" if total == 1 else f"{failed} of {total} failed"
        badges.append(Badge(text=text, tone="fail", title=title))
    if idle:
        text = "did not start" if total == 1 else f"{idle} did not start"
        badges.append(Badge(text=text, tone="warn", title=title))
    return badges


def _group_run_badges(node_ids: Sequence[str], model: SemanticModel) -> list[Badge]:
    """What the run records say about the jobs inside a group, counted by job.

    A job is one operation with run records. An array of 200 tasks is one job.
    Tasks of different jobs are never added up, so a count always has one
    meaning. A job counts as completed only when every record of it completed.
    """
    done = failed = idle = spare = total = 0
    for node_id in node_ids:
        records = model.runs_of(node_id)
        if not records:
            continue
        total += 1
        if _not_needed(node_id, model):
            spare += 1  # a failure handler with no failure to handle
        elif all(r.state == "COMPLETED" for r in records):
            done += 1
        elif any(r.state in _FAILED_STATES for r in records):
            failed += 1
        elif all(r.start is None for r in records):
            idle += 1
    if not total:
        return []
    title = "from the run records, counted by job. An array is one job"
    jobs = "job" if total == 1 else "jobs"
    badges = []
    if done:
        text = f"{done} of {total} {jobs} completed"
        fine = done + spare == total  # nothing failed and nothing is left waiting
        badges.append(Badge(text=text, tone="ok" if fine else "neutral", title=title))
    if failed:
        text = f"{failed} of {total} {jobs} with failed runs"
        badges.append(Badge(text=text, tone="fail", title=title))
    if idle:
        text = f"{idle} of {total} {jobs} did not start"
        badges.append(Badge(text=text, tone="warn", title=title))
    if spare:
        note = "it runs only on failure, and nothing failed"
        badges.append(Badge(text=f"{spare} not needed", tone="neutral", title=note))
    return badges


def _document_badges(model: SemanticModel | VariantSetModel) -> list[Badge]:
    """Markers of the whole figure. Run records say whether they are made up."""
    runs = model.runs if isinstance(model, SemanticModel) else None
    if runs is None:
        return []
    if runs.synthetic:
        return [Badge(text="synthetic run records", tone="warn", title=runs.source)]
    return [Badge(text="run records", tone="info", title=runs.source)]


def _plan_view(spec: FlowSpec | VariantSetSpec) -> PlanView | None:
    """The plan of a spec that an adapter derived from a config (``meta.plan``).

    A spec whose ``meta.plan`` is missing, empty or not a mapping is no plan,
    as in the static figures. ``inspect`` is true only when the adapter says so.
    """
    plan = spec.meta.get("plan")
    if not isinstance(plan, Mapping) or not plan:
        return None

    def text(key: str) -> str | None:
        value = plan.get(key)
        return None if value is None else str(value)

    return PlanView(
        adapter=text("adapter"),
        follows=text("follows"),
        entry=text("entry"),
        inspect=plan.get("inspect") is True,
    )


def _icon_ref(node: ModelNode, document: FlowSpec | VariantSetSpec, look: Any) -> str | None:
    """The icon reference of a node, by the order.

    ``view.icon``, the node type's ``icon``, the node's concept, none. An
    operation with a symbol shows the symbol, not an icon. When
    ``okasa.nodetypes.presentation`` names the icon itself, its choice wins.
    """
    spec = node.spec
    if isinstance(spec, OpNode) and spec.symbol:
        return None
    named = getattr(look, "icon", None)
    if isinstance(named, str) and named:
        return named
    if spec.view is not None and spec.view.icon:
        return spec.view.icon
    if look.type is not None:
        known = node_types(document).get(look.type)
        if known is not None and known.icon:
            return known.icon
    return spec.concept


def _presentation(node: ModelNode, model: SemanticModel, ctx: _Context) -> _Presentation:
    """Choose the shape, the drawing, the badges, the face rows and the extra sections."""
    spec = node.spec
    look = presentation(node, model.spec, strict=False)
    badges: list[Badge] = []
    face: list[Row] = []
    if isinstance(spec, OpNode):
        face += _rows(_row("op", spec.op))
        face += _rows(_row("dims", _change_text(node)))
        face += _rows(_row("runs", _condition_text(node, model)))
    elif isinstance(spec, ExternalNode):
        badges.append(Badge(text="external", title="outside the described repository"))
    elif isinstance(spec, DataNode):
        face += _rows(_row("units", spec.units))
    if spec.view is not None and spec.view.face is not None:
        face = []  # the node states its own face. Nothing is added to it
    if ctx.inspect and node.bound is not None:
        badges.append(Badge(text=node.bound.format, tone="info", title="bound file format"))
    if any(g.declared_default == node.id for g in model.groups_of(node.id, "one_of")):
        badges.append(Badge(text="default", title="default member of a one of group"))
    if isinstance(spec, DataNode) and spec.normalization is not None:
        words = spec.normalization.replace("_", " ")
        badges.append(Badge(text=words, title="normalization of the weights"))
    badges += [_badge(b) for b in look.badges]
    badges += _exec_badges(spec)
    badges += _run_badges(node, model)
    face += [Row(key=r.label, value=r.text) for r in look.face]
    own = [s for s in look.sections if s.id not in ("execution", "storage")]
    late = [_section_of(s) for s in look.sections if s.id in ("execution", "storage")]
    runs = _runs_section(node, model)
    if runs is not None:
        late.append(runs)
    if look.type is not None and look.type not in ctx.types:
        ctx.types[look.type] = _type_view(look.type, model.spec, look.shape)
    drawn = look.glyph if not node.is_data else None
    concept = getattr(look, "concept", None) or spec.concept
    return _Presentation(
        shape=look.shape,
        glyph=ctx.glyph(node, drawn),
        badges=badges,
        face=face,
        sections=[_section_of(s) for s in own],
        late=late,
        type=look.type,
        icon=_icon_ref(node, model.spec, look),
        concept=concept if isinstance(concept, str) else None,
    )


def _type_view(name: str, document: FlowSpec | VariantSetSpec, shape: Shape) -> NodeTypeView:
    known = node_types(document)[name]
    return NodeTypeView(
        name=name,
        label=known.label or name,
        shape=known.shape or shape,
        description=known.description,
    )


def _duration(seconds: float) -> str:
    total = round(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"


def _runs_section(node: ModelNode, model: SemanticModel) -> Section | None:
    records = model.runs_of(node.id)
    if not records:
        return None
    states = Counter(r.state for r in records)
    counted = ", ".join(f"{s} {n}" for s, n in sorted(states.items(), key=lambda p: (-p[1], p[0])))
    times = [r.elapsed for r in records if r.elapsed is not None]
    memory = [r for r in records if r.max_rss is not None]
    rows = _rows(
        _row("records", len(records)),
        _row("states", counted),
        _row("median elapsed", _duration(median(times)) if times else None),
        _row("longest elapsed", _duration(max(times)) if times else None),
    )
    if memory:
        top = max(memory, key=lambda r: r.max_rss or 0)
        scope = f", scope {top.scope}" if top.scope else ", scope not stated"
        rows += _rows(_row("largest max rss", f"{_bytes(top.max_rss)}{scope}"))
    if model.runs is not None and model.runs.synthetic:
        rows.append(Row(value="Synthetic run records", tone="warn"))
    return _section("runs", "Runs", rows=rows)


# ------------------------------------------------------------------ inspector sections


def _overview(node: ModelNode) -> Section:
    spec = node.spec
    rows = _rows(
        _row("kind", node.kind),
        _row("id", node.id, mono=True, copy=True),
        _row("label", node.label),
        _row("description", spec.description),
    )
    if isinstance(spec, DataNode):
        words = spec.normalization.replace("_", " ") if spec.normalization else None
        rows += _rows(
            _row("units", spec.units),
            _row("format", spec.format),
            _row("dtype", spec.dtype),
            _row("normalization", words),
        )
    if isinstance(spec, ExternalNode):
        rows += _rows(_row("system", spec.system))
    if isinstance(spec, OpNode):
        rows += _rows(_row("op", spec.op))
    return _section("overview", "Overview", rows=rows)


def _code(code: CodeRef | None) -> Section | None:
    if code is None:
        return None
    rows = _rows(
        _row("path", code.path, mono=True, copy=True),
        _row("call", code.call, mono=True),
        _row("language", code.language),
        _row("lines", code.lines),
    )
    return _section("code", "Implementation", rows=rows) if rows else None


def _file(bound: BoundData | None) -> Section | None:
    if bound is None:
        return None
    lazy = "yes, metadata only" if bound.lazy else "no, rows were scanned"
    rows = _rows(
        _row("format", bound.format),
        _row("name", bound.name),
        _row("path", bound.path, mono=True, copy=True),
        _row("dtype", bound.dtype),
        _row("sizes", _pairs(bound.sizes)),
        _row("chunks", _pairs(bound.chunks) if bound.chunks is not None else "not chunked"),
        _row("in memory", _bytes(bound.nbytes)),
        _row("on disk", _bytes(bound.disk_bytes)),
        _row("variables", ", ".join(bound.variables)),
        _row("lazy", lazy),
    )
    return _section("file", "File", rows=rows)


def _config_view(record: ConfigRef) -> ConfigRefView:
    return ConfigRefView(
        file=record.file,
        key=record.key,
        line=record.line,
        value=record.value,
        dim=record.dim,
        argument=record.argument,
    )


def _config_section(records: Sequence[ConfigRef]) -> Section | None:
    """The config records of a node: one row per key, with the file and line."""
    if not records:
        return None
    rows = []
    for record in records:
        key = f"call: {record.key}" if record.argument else record.key
        where = record.file if record.line is None else f"{record.file}, line {record.line}"
        # design: open. Value then place, as the inspector of the canvas brief lists them
        value = where if record.value is None else f"{record.value} · {where}"
        rows.append(Row(key=key, value=value, mono=True, copyable=True))
    return _section("config", "Config", rows=rows)


def _node_sections(
    node: ModelNode,
    dims: list[DimView] | None,
    look: _Presentation,
    ctx: _Context,
    prefix: str,
    notation: str | None,
) -> list[Section]:
    spec = node.spec
    out: list[Section] = [_overview(node)]
    if dims:
        out.append(_section("dims", "Dimensions", kind="dims", dims=dims))
    changes = [_change_view(c) for c in node.changed()]
    if node.is_op and changes:
        out.append(
            _section("transform", "Transform", kind="changes", changes=changes, art=ctx.strip(node))
        )
    if isinstance(spec, OpNode) and spec.formula:
        out.append(_section("formula", "Formula", kind="text", text="\n".join(spec.formula_lines)))
    if notation is not None:
        out.append(_section("notation", "Notation", kind="code", text=notation))
    code = _code(spec.code)
    if code is not None:
        out.append(code)
    out += look.sections
    if spec.meta:
        rows = [Row(key=str(k), value=_compact(v)) for k, v in spec.meta.items()]
        out.append(_section("attributes", "Attributes", rows=rows))
    out += look.late
    file = _file(node.bound)
    if file is not None:
        out.append(file)
    config = _config_section(node.config)
    if config is not None:
        out.append(config)
    if node.checks:
        checks = [_check_view(c, prefix) for c in node.checks]
        out.append(_section("checks", "Checks", kind="checks", checks=checks))
    notes = [n for n in spec.notes if n.strip()]
    if notes:
        out.append(_section("notes", "Notes", kind="text", text="\n\n".join(notes)))
    return out


#: Stroke style and tone of an edge with a scheduler condition. Python decides, not the viewer.
_DEPENDENCY_STYLE: dict[str, tuple[Line, Tone | None]] = {
    "after": ("solid", None),
    "afterok": ("solid", None),
    "aftercorr": ("solid", None),
    "afterany": ("dashed", None),
    "afternotok": ("double", "fail"),
}
_KIND_LINE: dict[str, Line] = {"data": "solid", "control": "dashed", "reference": "dotted"}


def _edge_style(edge: ModelEdge) -> tuple[Line, Tone | None]:
    if edge.dependency in _DEPENDENCY_STYLE:
        return _DEPENDENCY_STYLE[edge.dependency]
    return _KIND_LINE.get(edge.kind, "solid"), None


def _flows_section(links: Sequence[Link], rows: Mapping[str, ModelRow]) -> Section | None:
    """The links of an edge: what happens to each row as it crosses."""
    if not links:
        return None
    out = []
    for link in links:
        name = rows[link.source].name if link.source in rows else link.source
        if link.target is None:
            value = f"{link.kind}, does not continue"
        else:
            into = rows[link.target].name if link.target in rows else link.target
            value = link.kind if into == name else f"{link.kind} into {into}"
        out.append(Row(key=name, value=value))
    return _section("flows", "Flows", rows=out)


def _edge_sections(
    edge: ModelEdge,
    key: str,
    labels: Mapping[str, str],
    dims: list[DimView],
    rows: Mapping[str, ModelRow],
    signature: str | None,
) -> list[Section]:
    overview = _rows(
        _row("key", key, mono=True, copy=True),
        _row("kind", edge.kind),
        _row("port", edge.port),
        _row("dependency", edge.dependency),
        _row("label", edge.label),
        _row("from", labels.get(edge.source, edge.source)),
        _row("to", labels.get(edge.target, edge.target)),
    )
    out = [_section("overview", "Overview", rows=overview)]
    if dims:
        out.append(_section("dims", "Dimensions", kind="dims", dims=dims))
    flows = _flows_section(edge.links, rows)
    if flows is not None:
        out.append(flows)
    if signature is not None:
        out.append(_section("notation", "Notation", kind="code", text=signature))
    return out


def _document_sections(
    model: SemanticModel | VariantSetModel, checks: list[CheckView]
) -> list[Section]:
    spec = model.spec
    out: list[Section] = []
    prov: Provenance | None = spec.provenance
    if prov is not None:
        rows = _rows(
            _row("repository", prov.repository, mono=True, copy=True),
            _row("commit", prov.commit, mono=True, copy=True),
            *[_row("path", p, mono=True, copy=True) for p in prov.paths],
            _row("url", prov.url),
            _row("note", prov.note),
        )
        if rows:
            out.append(_section("provenance", "Provenance", rows=rows))
    if spec.description:
        out.append(_section("description", "Description", kind="text", text=spec.description))
    notes = [n for n in spec.notes if n.strip()]
    if notes:
        out.append(_section("notes", "Notes", kind="text", text="\n\n".join(notes)))
    if spec.notation:
        out.append(_section("notation", "Notation", kind="code", text="\n".join(spec.notation)))
    if checks:
        out.append(_section("checks", "Checks", kind="checks", checks=checks))
    return out


# ------------------------------------------------------------------ groups


@dataclass
class _Nesting:
    """Derived nesting of the flat groups of a spec.

    A group is a child of the smallest group whose members strictly contain its
    own. A node belongs to the smallest group that holds it. Ties go to the
    group that comes first in the spec. So every node has one parent.
    """

    group_parent: dict[str, str | None]
    node_parent: dict[str, str | None]

    def chain(self, group_id: str | None) -> list[str]:
        """Return the group and its ancestors, innermost first."""
        out: list[str] = []
        while group_id is not None:
            out.append(group_id)
            group_id = self.group_parent[group_id]
        return out


def _nest(groups: Sequence[ModelGroup], node_ids: Iterable[str]) -> _Nesting:
    sets = {g.id: frozenset(g.members) for g in groups}
    order = {g.id: i for i, g in enumerate(groups)}

    def smallest(candidates: list[str]) -> str | None:
        return min(candidates, key=lambda i: (len(sets[i]), order[i]), default=None)

    group_parent = {
        g.id: smallest([h.id for h in groups if h.id != g.id and sets[g.id] < sets[h.id]])
        for g in groups
    }
    node_parent = {n: smallest([g.id for g in groups if n in sets[g.id]]) for n in node_ids}
    return _Nesting(group_parent, node_parent)


def _children(
    group: ModelGroup, groups: Sequence[ModelGroup], nest: _Nesting, prefix: str
) -> list[str]:
    nodes = [m for m in group.members if nest.node_parent.get(m) == group.id]
    subs = [g.id for g in groups if nest.group_parent[g.id] == group.id]
    return [f"{prefix}{i}" for i in [*nodes, *subs]]


def _group_sections(
    group: ModelGroup, members: int, dims: list[DimView], prefix: str
) -> list[Section]:
    default = f"{prefix}{group.declared_default}" if group.declared_default else None
    rows = _rows(
        _row("kind", GROUP_WORDS.get(group.kind, group.kind)),
        _row("id", f"{prefix}{group.id}", mono=True, copy=True),
        _row("label", group.label),
        _row("sublabel", group.sublabel),
        _row("default", default, mono=True, copy=True),
        _row("members", members),
    )
    out = [_section("overview", "Overview", rows=rows)]
    if dims:
        out.append(_section("dims", "Dimensions", kind="dims", dims=dims))
    return out


# ------------------------------------------------------------------ lineage


def _size_sources(node: ModelNode) -> dict[str, str]:
    """Dimension name to where documentation states its size, on this node.

    The model keeps ``size_source`` only while the size is the documented one
    (:attr:`okasa.semantics.model.Dim.size_source`). A dimension row has the
    size of the dimension of its name.
    """
    return {d.name: d.size_source for d in node.dims or () if d.size_source is not None}


def _row_view(row: ModelRow, prefix: str, sources: Mapping[str, str]) -> RowView:
    return RowView(
        id=row.id,
        node=f"{prefix}{row.node}",
        name=row.name,
        kind=row.kind,
        label=row.label,
        symbol=row.symbol,
        size=row.size,
        dtype=row.dtype,
        role=row.role,
        shade=row.shade,
        labels=list(row.labels) if row.labels is not None else None,
        change=row.change,
        origin=row.origin,
        size_source=sources.get(row.name) if row.kind == "dim" else None,
    )


def _link_view(link: Link) -> LinkView:
    return LinkView(id=link.id, kind=link.kind, source=link.source, target=link.target)


def _track_view(track: Track, prefix: str) -> TrackView:
    """A track of the model, with node ids and edge keys of the payload."""
    return TrackView(
        id=track.id,
        kind=track.kind,
        name=track.name,
        label=track.label,
        role=track.role,
        rows=list(track.rows),
        links=list(track.links),
        edges=[f"{prefix}{e}" for e in track.edges],
        nodes=[f"{prefix}{n}" for n in track.nodes],
        starts=[f"{prefix}{n}" for n in track.starts],
        ends=[f"{prefix}{n}" for n in track.ends],
        summary=track.summary if not prefix else "",
        motion=[
            [
                MotionStep(
                    node=f"{prefix}{s.node}",
                    kind=s.kind,
                    links=list(s.links),
                    end=s.end,
                    group=f"{prefix}{s.group}" if s.group else None,
                    members=[f"{prefix}{m}" for m in s.members],
                    chosen=f"{prefix}{s.chosen}" if s.chosen else None,
                )
                for s in stage
            ]
            for stage in track.stages
        ],
    )


def _join_tracks(views: list[TrackView]) -> list[TrackView]:
    """Join the tracks of the variants of a set by id, in first-seen order.

    A dimension track ``dim:x`` of every variant becomes one track that holds the
    ids of all variants, so a reader tracks ``x`` across the set. Label tracks
    name one row, so their ids are already unique.
    """
    joined: dict[str, TrackView] = {}
    for view in views:
        known = joined.get(view.id)
        if known is None:
            joined[view.id] = view.model_copy(deep=True)
            continue
        for name in ("rows", "links", "edges", "nodes", "starts", "ends"):
            getattr(known, name).extend(getattr(view, name))
        # The stages of the variants run side by side: stage i of each is one stage.
        for i, stage in enumerate(view.motion):
            if i < len(known.motion):
                known.motion[i].extend(stage)
            else:
                known.motion.append(list(stage))
    for view in joined.values():
        view.summary = _track_summary(
            view.kind, view.name, view.label, view.starts, view.ends, view.nodes
        )
    return list(joined.values())


# ------------------------------------------------------------------ one flow


@dataclass
class _Parts:
    nodes: list[NodeView] = field(default_factory=list)
    edges: list[EdgeView] = field(default_factory=list)
    groups: list[GroupView] = field(default_factory=list)
    tracks: list[TrackView] = field(default_factory=list)
    #: top level children: node ids and group ids that have no parent group
    top: list[str] = field(default_factory=list)
    #: processing levels the nodes use, D1 first
    levels: list[str] = field(default_factory=list)


def _summary(
    ids: Sequence[str],
    nodes: Mapping[str, ModelNode],
    model: SemanticModel,
    facts: _PlanFacts | None = None,
) -> GroupSummary:
    inside = [nodes[i] for i in ids]
    names = {d.name for n in inside for d in n.dims or ()}
    dims = [_dim_view(d) for d in model.dims if d.name in names]
    return GroupSummary(
        nodes=len(inside),
        steps=sum(1 for i in ids if facts is not None and i in facts.number),
        dims=dims,
        status=worst_status([n.status for n in inside if n.status is not None]),
    )


#: Words of each processing level.
LEVEL_WORDS = {
    "D1": "model output, native regions",
    "D2": "aggregated to target regions",
    "D3": "summary statistics",
}


@dataclass
class _PlanFacts:
    """Per node: step number, function group and level, from the plan."""

    number: dict[str, str] = field(default_factory=dict)
    function: dict[str, str] = field(default_factory=dict)
    level: dict[str, str] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    ops: set[str] = field(default_factory=set)


def _plan_facts(model: SemanticModel) -> _PlanFacts:
    from okasa.provenance import plan_for

    facts = _PlanFacts()
    try:
        document = plan_for(model)
    except Exception as error:  # a flow the plan builder cannot read still gets a viewer
        import warnings

        warnings.warn(
            f"no step numbers, groups or levels in the viewer: the plan failed: {error}",
            stacklevel=3,
        )
        document = None
    known = {n.id for n in model.nodes}
    if document is not None:
        facts.titles = {f"{g.number}.0": g.title.capitalize() for g in document.groups}
        for step in document.steps:
            if step.id in known:
                facts.number[step.id] = step.number
                if step.op != "load":
                    facts.ops.add(step.id)
                facts.function[step.id] = f"{step.group}.0"
                if step.level:
                    facts.level[step.id] = step.level
            for out in step.outputs:
                if out.name in known and out.name != step.id:
                    facts.function.setdefault(out.name, f"{step.group}.0")
                    if step.level:
                        facts.level.setdefault(out.name, step.level)
    for node in model.nodes:
        stated_group = getattr(node.spec, "group", None)
        if stated_group:
            facts.function[node.id] = stated_group
        stated_level = getattr(node.spec, "level", None)
        if stated_level:
            facts.level[node.id] = str(stated_level)
        title = getattr(node.spec, "group_title", None)
        if stated_group and title:
            facts.titles.setdefault(stated_group, title)
    return facts


def _edge_view(
    edge: ModelEdge,
    model: SemanticModel,
    ctx: _Context,
    letters: Mapping[str, str],
    prefix: str,
    variant: str | None,
) -> EdgeView:
    key = f"{prefix}{edge.key}"
    carried = edge.dims or () if edge.kind == "data" else ()
    views = [_dim_view(d) for d in carried]
    line, tone = _edge_style(edge)
    source = model.node(edge.source)
    signature = None
    if edge.kind == "data" and source.is_op:
        signature = _signature_source(source, model, letters)
    rows = {r.id: r for n in (source, model.node(edge.target)) for r in n.rows}
    labels = {n: model.node(n).label for n in (edge.source, edge.target)}
    return EdgeView(
        key=key,
        source=f"{prefix}{edge.source}",
        target=f"{prefix}{edge.target}",
        kind=edge.kind,
        port=edge.port,
        label=edge.label or edge.dependency,
        dims=[d.name for d in carried],
        links=[_link_view(k) for k in edge.links],
        notation=ctx.notation(signature, SIGNATURE_SIZE, "signature") if signature else None,
        dependency=edge.dependency,
        line=line,
        tone=tone,
        variant=variant,
        sections=_edge_sections(edge, key, labels, views, rows, signature),
    )


def _flow_parts(
    model: SemanticModel,
    ctx: _Context,
    *,
    prefix: str = "",
    variant: str | None = None,
    collapsed: frozenset[str] = frozenset(),
) -> _Parts:
    nest = _nest(model.groups, [n.id for n in model.nodes])
    nodes_by_id = {n.id: n for n in model.nodes}
    letters = _index_letters(model)
    facts = _plan_facts(model)
    attached = getattr(model, "plan", None)
    runs = run_views(attached)
    previews = preview_views(attached) if attached is not None else {}
    parts = _Parts()
    # A function group that no stage group stands for, around nodes with no parent group,
    # becomes a group of kind ``function``, so the viewer can fold it (design section 6).
    staged = {
        f
        for g in model.groups
        if g.kind == "stage"
        for f in [_function_of(g.members, facts)]
        if f is not None
    }
    loose: dict[str, list[str]] = {}
    for node in model.nodes:
        number = getattr(node.spec, "group", None)  # stated in the spec, never derived
        if number and number not in staged and nest.node_parent[node.id] is None:
            loose.setdefault(number, []).append(node.id)
    synth = {number: ids for number, ids in loose.items() if len(ids) >= 2}
    synth_of = {i: f"function_{n.split('.')[0]}" for n, ids in synth.items() for i in ids}
    for node in model.nodes:
        view = _node_view(node, model, ctx, nest, prefix, variant, letters)
        update: dict[str, Any] = {
            "number": facts.number.get(node.id),
            "level": facts.level.get(node.id),
            "function": facts.function.get(node.id),
            "run": runs.get(node.id),
            "preview": previews.get(node.id),
        }
        if node.id in synth_of:
            gid = f"{prefix}{synth_of[node.id]}"
            update |= {"parent": gid, "groups": [gid]}
        parts.nodes.append(view.model_copy(update=update))
    for edge in model.edges:
        parts.edges.append(_edge_view(edge, model, ctx, letters, prefix, variant))
    for group in model.groups:
        parent = nest.group_parent[group.id]
        members = _children(group, model.groups, nest, prefix)
        inside = [n.id for n in model.nodes if group.id in nest.chain(nest.node_parent[n.id])]
        summary = _summary(inside, nodes_by_id, model, facts)
        gid = f"{prefix}{group.id}"
        parts.groups.append(
            GroupView(
                id=gid,
                kind=group.kind,
                label=group.title,
                sublabel=group.sublabel,
                tag=group.tag,
                members=members,
                parent=f"{prefix}{parent}" if parent else None,
                default=f"{prefix}{group.declared_default}" if group.declared_default else None,
                collapsed=gid in collapsed,
                function=_function_of(inside, facts) if group.kind == "stage" else None,
                levels=_levels_of(inside, facts),
                summary=summary,
                badges=_group_run_badges(inside, model),
                sections=_group_sections(group, len(members), summary.dims, prefix),
            )
        )
    for number, ids in synth.items():
        gid = f"{prefix}function_{number.split('.')[0]}"
        title = facts.titles.get(number, f"Group {number}")
        parts.groups.append(
            GroupView(
                id=gid,
                kind="function",
                label=f"{number} {title}",
                members=[f"{prefix}{i}" for i in ids],
                collapsed=gid in collapsed,
                function=number,
                levels=_levels_of(ids, facts),
                summary=_summary(ids, nodes_by_id, model, facts),
            )
        )
    parts.tracks = [_track_view(t, prefix) for t in model.tracks]
    parts.top = (
        [
            f"{prefix}{n.id}"
            for n in model.nodes
            if nest.node_parent[n.id] is None and n.id not in synth_of
        ]
        + [f"{prefix}{g.id}" for g in model.groups if nest.group_parent[g.id] is None]
        + [f"{prefix}function_{n.split('.')[0]}" for n in synth]
    )
    parts.levels = sorted(set(facts.level.values()))
    return parts


def _function_of(ids: Iterable[str], facts: _PlanFacts) -> str | None:
    """The one function group of the operations among these nodes, or None.

    Loads are left out: a stage often holds the inputs it reads, which are in 1.0.
    """
    found = {facts.function[i] for i in ids if i in facts.ops and i in facts.function}
    return found.pop() if len(found) == 1 else None


def _levels_of(ids: Iterable[str], facts: _PlanFacts) -> list[str]:
    return sorted({facts.level[i] for i in ids if i in facts.level})


def _node_view(
    node: ModelNode,
    model: SemanticModel,
    ctx: _Context,
    nest: _Nesting,
    prefix: str,
    variant: str | None,
    letters: Mapping[str, str],
) -> NodeView:
    spec = node.spec
    look = _presentation(node, model, ctx)
    dims = _node_dims(node)
    chain = nest.chain(nest.node_parent[node.id])
    is_op = node.is_op
    source = _op_source(node) if is_op else _object_source(node, letters)
    declared = getattr(spec, "symbol", None)
    stated = _size_sources(node)
    return NodeView(
        id=f"{prefix}{node.id}",
        kind=node.kind,
        type=look.type,
        concept=look.concept,
        label=node.label,
        short=spec.short,
        description=spec.description,
        shape=look.shape,
        glyph=look.glyph,
        icon=ctx.icon(look.icon, node.id) if look.icon else None,
        notation=ctx.notation(source, NOTATION_SIZE, "op" if is_op else "object")
        if source
        else None,
        symbol=node.symbol if is_op else declared,
        face=look.face,
        badges=look.badges,
        rows=[_row_view(r, prefix, stated) for r in node.rows],
        dims=dims,
        input_dims=[_dim_view(d) for d in node.input_dims] if is_op and node.input_dims else None,
        changes=[_change_view(c, node) for c in node.changed()] if is_op else [],
        couples=list(node.couples),
        commutes=getattr(spec, "commutes", None) if is_op else None,
        conditions=list(getattr(spec, "conditions", None) or ()) if is_op else [],
        config=[_config_view(c) for c in node.config],
        needs=_needs(node, ctx),
        caveats=[str(c) for c in spec.caveats],
        checks=[_check_view(c, prefix) for c in node.checks],
        weights=_weights_line(node),
        status=node.status,
        parent=f"{prefix}{chain[0]}" if chain else None,
        groups=[f"{prefix}{g}" for g in chain],
        rank=node.rank,
        variant=variant,
        sections=_node_sections(node, dims, look, ctx, prefix, source),
    )


# ------------------------------------------------------------------ documents


def _variant_set_parts(model: VariantSetModel, ctx: _Context, collapsed: frozenset[str]) -> _Parts:
    out = _Parts()
    tracks: list[TrackView] = []
    for variant in model.variants:
        prefix = f"{variant.id}/"
        parts = _flow_parts(
            variant.model, ctx, prefix=prefix, variant=variant.id, collapsed=collapsed
        )
        nodes = {n.id: n for n in parts.nodes}
        summary = _variant_summary(nodes, variant.model)
        rows = _rows(
            _row("kind", "variant"),
            _row("id", variant.id, mono=True, copy=True),
            _row("label", variant.label),
            _row("note", variant.note),
            _row("members", len(parts.top)),
        )
        sections = [_section("overview", "Overview", rows=rows)]
        if summary.dims:
            sections.append(_section("dims", "Dimensions", kind="dims", dims=summary.dims))
        out.groups.append(
            GroupView(
                id=variant.id,
                kind="variant",
                label=variant.label,
                sublabel=variant.note,
                members=parts.top,
                collapsed=variant.id in collapsed,
                summary=summary,
                badges=[Badge(text="baseline", tone="info")]
                if variant.id == model.baseline
                else [],
                sections=sections,
            )
        )
        for group in parts.groups:
            if group.parent is None:
                group.parent = variant.id
        for node in parts.nodes:
            if node.parent is None:
                node.parent = variant.id
            node.groups.append(variant.id)
        out.groups += parts.groups
        out.nodes += parts.nodes
        out.edges += parts.edges
        tracks += parts.tracks
    out.tracks = _join_tracks(tracks)
    return out


def _variant_summary(nodes: Mapping[str, NodeView], model: SemanticModel) -> GroupSummary:
    names = {d.name for n in nodes.values() for d in n.dims or ()}
    return GroupSummary(
        nodes=len(nodes),
        dims=[_dim_view(d) for d in model.dims if d.name in names],
        status=worst_status([n.status for n in nodes.values() if n.status is not None]),
    )


def _check_collapsed(collapsed: Iterable[str] | None, known: set[str]) -> frozenset[str]:
    wanted = frozenset(collapsed or ())
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(
            f"collapsed: no group {unknown[0]!r}. Groups: {', '.join(sorted(known)) or 'none'}"
        )
    return wanted


def _group_ids(model: SemanticModel | VariantSetModel) -> set[str]:
    if isinstance(model, SemanticModel):
        return {g.id for g in model.groups}
    ids: set[str] = set()
    for v in model.variants:
        ids.add(v.id)
        ids |= {f"{v.id}/{g.id}" for g in v.model.groups}
    return ids


def _opening_state(
    model: SemanticModel | VariantSetModel, state: ViewState | Mapping[str, Any] | None
) -> ViewState:
    """The state the figure opens with: the spec's layout hints, then the given state.

    Layout hints give ``arrange``, ``direction``, ``force`` and
    ``positions``. A key that the given state sets wins.
    """
    given = state if isinstance(state, ViewState) else ViewState.model_validate(state or {})
    hints = model.spec.layout_hints if isinstance(model, SemanticModel) else None
    if hints is None:
        return given
    base: dict[str, Any] = {"version": given.version}
    if hints.arrange is not None:
        base["arrange"] = hints.arrange
    if hints.direction is not None:
        base["direction"] = hints.direction
    if hints.force is not None:
        base["force"] = hints.force.model_dump(exclude_none=True)
    if hints.positions:
        base["positions"] = {k: list(v) for k, v in hints.positions.items()}
    base.update(given.model_dump(exclude_none=True, exclude={"version"}))
    return ViewState.model_validate(base)


def _carried_only(state: ViewState, themes: Mapping[str, Theme], packs: Sequence[Any]) -> ViewState:
    """Leave out a theme or pack the payload does not carry, for example from a saved state."""
    drop: dict[str, None] = {}
    if state.theme is not None and state.theme not in themes:
        drop["theme"] = None
    if state.icons is not None and state.icons not in {p.id for p in packs}:
        drop["icons"] = None
    return state.model_copy(update=drop) if drop else state


def _face(face: str | None, face_style: str | None, theme: Theme) -> Face:
    chosen = face or face_style or theme.prefers.face
    if chosen not in FACES:
        raise ValueError(f"unknown face {chosen!r}. Faces: {', '.join(FACES)}")
    return chosen  # type: ignore[return-value]


def build_view(
    model: SemanticModel | VariantSetModel,
    *,
    theme: ThemeChoice = "paper",
    themes: Iterable[ThemeChoice] | None = None,
    icons: str | None = None,
    packs: Iterable[str] | None = None,
    detail: Detail = "full",
    face: Face | None = None,
    face_style: Face | None = None,
    direction: Direction = "LR",
    arrange: Arrange = "layered",
    force: ForceOptions | Mapping[str, Any] | None = None,
    columns: Columns | Mapping[str, Any] | None = None,
    collapsed: Iterable[str] | None = None,
    state: ViewState | Mapping[str, Any] | None = None,
    minimap: bool = True,
    inspector: bool = True,
    layers: bool = False,
    diff: Any = None,
    watch: bool = False,
) -> ViewPayload:
    """Build the payload of the interactive viewer from a resolved model.

    Parameters
    ----------
    model
        A resolved flow or variant set.
    theme
        The theme the figure opens in: a name (``light`` is ``paper``), a theme
        file or a :class:`okasa.themes.Theme`.
    themes
        Themes to carry. ``None`` carries every built-in theme the viewer can
        draw: the families ``patent`` and ``blueprint`` have a grammar only the
        static layouts draw, so they are carried only when asked for or opened.
        The opening theme is always carried. The toolbar offers only carried themes.
    icons
        The active icon pack. By default the pack the theme prefers.
    packs
        Icon packs to carry. ``None`` carries every available pack. Icons need
        ``okasa.icons``. Without it no pack is carried.
    detail
        ``full`` or ``minimal``.
    face
        How nodes are drawn. By default the face of the theme.
    face_style
        The v0.2 name of ``face``.
    direction, arrange, force
        How the canvas arranges the graph when it opens.
    columns
        Row fields each native face prints, per detail level.
    collapsed
        Ids of groups that start collapsed. In a variant set they are
        ``variant`` or ``variant/group``.
    state
        State to restore when the figure opens. A 0.2 state is migrated. The
        layout hints of a flow spec come first, and keys set here win. A
        theme or icon pack that the payload does not carry is left out.
    minimap, inspector
        Whether the viewer shows them.

    layers
        Open with layer bands by processing level. Ignored when no node has a level.
    diff
        A :class:`okasa.provenance.diff.PlanDiff`. Marks the changed nodes and
        dims the rest. It cannot be combined with tracks in ``state``.
    watch
        Mark the page as written by ``--watch``. The page then polls a sidecar file and reloads.

    Returns
    -------
    ViewPayload
        The payload. Use ``model_dump(mode="json")`` for plain data.
    """
    carried = carried_themes(theme, themes)
    opening = load_theme(theme)
    registry = _icon_registry()
    active = icons or opening.prefers.icons
    activate = getattr(registry, "activate", None)
    if activate is not None and active:
        active = activate(active)  # a folder becomes its pack id, as in a static render
    ctx = _Context(carried, model.inspecting, registry, _carried_packs(registry, packs, active))
    marked = _check_collapsed(collapsed, _group_ids(model))
    if isinstance(model, SemanticModel):
        parts = _flow_parts(model, ctx, collapsed=marked)
        kind: Literal["flow", "variants"] = "flow"
    else:
        parts = _variant_set_parts(model, ctx, marked)
        kind = "variants"
    checks = [_check_view(c) for c in model.checks]
    spec = model.spec
    diff_view: DiffView | None = None
    if diff is not None:
        if state is not None and (dict(state) if isinstance(state, Mapping) else {}).get("tracks"):
            raise ValueError("a diff figure shows no track: both dim everything else")
        kinds: dict[str, list[str]] = {}
        for change in diff.changes:
            word = "new" if change.kind == "step" and not change.a else change.kind
            for node_id in change.steps:
                kinds.setdefault(node_id, [])
                if word not in kinds[node_id]:
                    kinds[node_id].append(word)
        parts.nodes = [
            n.model_copy(update={"diff": kinds[n.id]}) if n.id in kinds else n for n in parts.nodes
        ]
        diff_view = DiffView(
            a=diff.a.label,
            b=diff.b.label,
            key="Δ changed from A to B. Unchanged steps are dimmed.",
            only_in_a=[
                f"{c.what} {c.detail}".strip() for c in diff.of_kind("step") if c.a and not c.b
            ],
        )
    return ViewPayload(
        payload_version=PAYLOAD_VERSION,
        kind=kind,
        id=model.id,
        title=model.title,
        subtitle=model.subtitle,
        mode=model.mode,
        plan=_plan_view(spec),
        watch=watch,
        schematic=spec.schematic,
        caveats=list(spec.caveats),
        badges=_document_badges(model),
        dims=[_dim_view(d) for d in model.dims],
        nodes=parts.nodes,
        edges=parts.edges,
        groups=parts.groups,
        tracks=parts.tracks,
        levels=[LevelView(id=lv, label=LEVEL_WORDS[lv]) for lv in parts.levels],
        diff=diff_view,
        checks=checks,
        sections=_document_sections(model, checks),
        node_types=[ctx.types[name] for name in sorted(ctx.types)],
        assets=dict(sorted(ctx.assets.items())),
        themes={name: _tokens(item) for name, item in carried.items()},
        packs=[PackView(id=p.id, name=p.name, license=p.license) for p in ctx.packs],
        options=ViewOptions(
            direction=direction,
            face=_face(face, face_style, opening),
            theme=opening.name,
            icons=active if ctx.packs else None,
            detail=detail,
            arrange=arrange,
            force=ForceOptions.model_validate(force or {}),
            columns=Columns.model_validate(columns or {}),
            minimap=minimap,
            inspector=inspector,
            layers=layers and bool(parts.levels),
        ),
        state=_carried_only(_opening_state(model, state), carried, ctx.packs),
    )


# ------------------------------------------------------------------ render options

#: Options that only the static layouts read. The interactive graph ignores them.
_STATIC_ONLY = frozenset({"width"})

#: Options of :func:`build_view`, plus ``mode`` for the caller.
_VIEW_KEYS = frozenset(
    {
        "theme",
        "themes",
        "icons",
        "packs",
        "detail",
        "face",
        "face_style",
        "direction",
        "arrange",
        "force",
        "columns",
        "collapsed",
        "state",
        "minimap",
        "inspector",
        "layers",
        "diff",
        "watch",
        "mode",
    }
)

#: Options that the graph and the static figure both read.
_SHARED = frozenset({"theme", "icons", "detail", "mode"})


def viewer_only_options() -> frozenset[str]:
    """Option names that only the interactive graph reads. A static figure ignores them.

    A layout that has an option of the same name, for example ``face`` on a
    layout that places faces, still receives it.
    """
    return frozenset(_VIEW_KEYS - _SHARED)


def view_options(layout: str | None, options: Mapping[str, Any]) -> dict[str, Any]:
    """Turn render options into the keyword arguments of :func:`build_view`.

    The layout name is only a style hint: ``compute`` opens compact,
    ``blocks`` opens with array blocks, any other name opens with the face of
    the theme. Every name opens left to right. An explicit ``direction`` or ``face``
    wins. ``face_style`` is the v0.2 name of ``face``. ``width`` and the options
    of the named layout are ignored. The key ``mode`` is kept for the caller.
    Unknown options are errors.
    """
    from okasa.layouts import get_layout

    known = set(_VIEW_KEYS | _STATIC_ONLY)
    if layout is not None:
        known |= set(get_layout(layout).options)
    unknown = sorted(set(options) - known)
    if unknown:
        raise ValueError(
            f"unknown option {unknown[0]!r} for the interactive view. "
            f"Options: {', '.join(sorted(known))}"
        )
    out = {k: v for k, v in options.items() if k in _VIEW_KEYS and v is not None}
    style = out.pop("face_style", None)
    if style is not None and "face" not in out:
        out["face"] = style
    hint: dict[str, Any] = {"direction": "LR"}
    if layout == "compute":
        hint["face"] = "compact"
    elif layout == "blocks":
        hint["face"] = "block"
    return {**hint, **out}
