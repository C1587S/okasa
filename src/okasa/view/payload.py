"""The view payload: what Python sends to the interactive viewer.

The payload is plain JSON. Python builds it from a resolved model. The viewer
reads it and draws nodes, edges and groups. It is the only contract between the
two sides.

Rules of the contract:

- Python decides content. The viewer decides position and interaction.
- Every drawing of a scientific object (glyph, notation, icon, lane strip) is
  made by Python and travels as sanitized SVG text in ``assets``. The viewer
  embeds it and never draws glyphs or typesets notation itself.
- Rows, links and tracks arrive computed. The viewer looks tracks
  up by id and never walks lineage.
- Inspector content travels as ordered :class:`Section` lists. The viewer
  renders a section by its ``kind`` and knows nothing about science, execution
  engines or node types.
- The payload holds metadata and small summaries only. It never holds array values.
- ``payload_version`` changes when a key changes meaning or goes away.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from okasa.shapes import SHAPES, Shape

if TYPE_CHECKING:
    from okasa.spec.models import LayoutHints

__all__ = [
    "ANY_THEME",
    "ARRANGES",
    "DETAILS",
    "FACES",
    "MARKS",
    "MAX_NOTE",
    "MAX_NOTES",
    "MAX_TRACKS",
    "PAYLOAD_VERSION",
    "SHAPES",
    "STATE_VERSION",
    "Art",
    "Badge",
    "ChangeView",
    "CheckView",
    "Columns",
    "ConfigRefView",
    "DiffView",
    "DimView",
    "EdgeView",
    "ForceOptions",
    "ForceState",
    "GroupSummary",
    "GroupView",
    "IconView",
    "LevelView",
    "LineView",
    "LinkView",
    "MarkTokens",
    "MotionStep",
    "NodeTypeView",
    "NodeView",
    "PackView",
    "PlanView",
    "PreviewLine",
    "PreviewRow",
    "PreviewTable",
    "PreviewView",
    "RadiusTokens",
    "RoleTokens",
    "Row",
    "RowView",
    "RunField",
    "RunLine",
    "RunNote",
    "RunTask",
    "RunView",
    "Section",
    "Shape",
    "SpaceTokens",
    "StrokeTokens",
    "ThemeTokens",
    "TrackView",
    "TypeTokens",
    "UiState",
    "ViewOptions",
    "ViewPayload",
    "ViewState",
    "Viewport",
    "view_schema",
    "view_state_schema",
]

#: Version of the view payload. The viewer refuses a payload with another major.minor.
PAYLOAD_VERSION: Final = "0.3"
#: Version of the view state. A state without ``version`` is 0.2 and is migrated.
STATE_VERSION: Final = "0.3"

#: Faces the viewer can draw. ``compact`` and ``block`` stay as viewer faces of v0.2.
FACES: tuple[str, ...] = ("card", "table", "notation", "tui", "compact", "block")
#: Live arrangements of the canvas.
ARRANGES: tuple[str, ...] = ("layered", "force", "radial", "manual")
#: Detail levels.
DETAILS: tuple[str, ...] = ("full", "minimal")
#: Names of the reader's marks. Their colours are theme tokens.
MARKS: tuple[str, ...] = ("m1", "m2", "m3", "m4")
#: Most tracks open at once.
MAX_TRACKS = 4
#: Most notes in one state, and the longest note.
MAX_NOTES = 500
MAX_NOTE = 1000
#: Key of an asset that suits every theme. Art that paints with ``currentColor`` uses it.
ANY_THEME = "*"

Status = Literal["ok", "warn", "fail", "unknown"]
Tone = Literal["neutral", "info", "ok", "warn", "fail", "unknown"]
Direction = Literal["LR", "TB"]
Face = Literal["card", "table", "notation", "tui", "compact", "block"]
Detail = Literal["full", "minimal"]
Arrange = Literal["layered", "force", "radial", "manual"]
Mark = Literal["m1", "m2", "m3", "m4"]
Origin = Literal["declared", "flow", "bound", "propagated", "derived", "unknown"]
Line = Literal["solid", "dashed", "dotted", "double"]
RowChange = Literal[
    "source", "pass", "introduce", "rename", "contract", "reduce", "select", "unknown"
]
LinkKind = Literal["pass", "rename", "contract", "reduce", "select", "unknown"]
TrackKind = Literal["dim", "var", "labels", "config"]
RowField = Literal["name", "label", "symbol", "size", "dtype", "role", "change", "origin", "labels"]
Family = Literal["paper", "schema", "math", "terminal", "patent", "blueprint"]
Preset = Literal["sans", "mono", "math"]

#: Row fields a face prints by default. Minimal keeps the change
#: marks.
_FULL_COLUMNS: tuple[RowField, ...] = ("name", "size", "dtype", "change")
_MINIMAL_COLUMNS: tuple[RowField, ...] = ("name", "size", "change")


class _View(BaseModel):
    """Base of all payload models. Unknown keys are errors."""

    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ small parts


class DimView(_View):
    """One dimension on a node or in the flow.

    Attributes
    ----------
    size
        Length. ``None`` means unknown and prints as ``?``.
    role, shade
        Semantic role and index inside the role family. They select the colour
        and the dash pattern from the theme tokens.
    origin
        Where the size comes from: ``declared``, ``flow``, ``bound``,
        ``propagated``, ``derived`` or ``unknown``.
    chunks
        Chunk length in the bound file, when known.
    size_source
        Where documentation states the size, for example ``README.md:110``,
        while the size is that one. ``None`` when the size is declared on a
        node, read from a file, unknown or stated nowhere. The viewer prints
        such a size as ``24,378 *``.
    """

    name: str
    size: int | None = None
    role: str = "other"
    shade: int = 0
    label: str | None = None
    symbol: str | None = None
    origin: Origin = "unknown"
    chunks: int | None = None
    size_source: str | None = None
    ragged_over: list[str] = Field(default_factory=list)


class ChangeView(_View):
    """What an operation does to one dimension. ``kind`` is a ``ChangeKind``.

    Deprecated in 0.3: tracking reads ``tracks``. Kept for the inspector.

    Attributes
    ----------
    starts
        The dimension does not exist before the operation.
    ends
        The dimension is gone after the operation.
    overlap
        For a contraction: one cell may fall into two targets, as overlapping windows do.
    decided_by
        For a select: the id of the array whose values decide the labels kept. ``None`` when
        the config names the labels.
    """

    dim: str
    kind: str
    into: str | None = None
    source: list[str] = Field(default_factory=list)
    starts: bool = False
    ends: bool = False
    overlap: bool = False
    decided_by: str | None = None


class CheckView(_View):
    """Result of one check. ``key`` is the config key it concerns."""

    label: str
    status: Status = "unknown"
    node: str | None = None
    detail: str | None = None
    key: str | None = None


class Art(_View):
    """A drawing made by Python.

    ``assets`` maps a carried theme name to a key of ``ViewPayload.assets``.
    Art that depends on the theme has one entry per carried theme. Art that
    paints with ``currentColor`` suits every theme and has the one key ``*``.
    Each asset is one complete, sanitized ``<svg>`` element with a
    ``viewBox``. A key is the first 12 hex digits of the SHA-256 of the SVG text.
    """

    name: str
    assets: dict[str, str]
    width: float
    height: float

    @field_validator("assets")
    @classmethod
    def _star_alone(cls, value: dict[str, str]) -> dict[str, str]:
        if not value:
            raise ValueError("art needs at least one asset")
        if ANY_THEME in value and len(value) > 1:
            raise ValueError(
                f"art with the key {ANY_THEME!r} suits every theme and has no other key"
            )
        return value


class Row(_View):
    """One key and value line, on a node face or in an inspector section.

    Attributes
    ----------
    key
        Label of the row. ``None`` gives a full-width value.
    mono
        Print the value in the monospace font (ids, paths, code).
    copyable
        Offer a copy button for the value.
    tone
        Optional emphasis. It never uses a dimension hue.
    """

    key: str | None = None
    value: str
    mono: bool = False
    copyable: bool = False
    tone: Tone | None = None


class Badge(_View):
    """A short marker on a node or group, for example ``array 0-999 %50``."""

    text: str
    tone: Tone = "neutral"
    title: str | None = None


class Section(_View):
    """One block of the inspector panel. The viewer renders it by ``kind``.

    | kind | Content used |
    | --- | --- |
    | ``rows`` | ``rows`` as a key and value table |
    | ``dims`` | ``dims`` as a table of name, size, role and chunks |
    | ``changes`` | ``art`` (the lane strip, optional) and ``changes`` |
    | ``checks`` | ``checks`` with status marks |
    | ``text`` | ``text`` as paragraphs. ``mono`` rows are not used |
    | ``code`` | ``text`` in the monospace font, with a copy button |
    | ``art`` | ``art`` as a drawing, with ``text`` as its caption |

    Standard section ids: ``overview``, ``dims``, ``transform``, ``formula``,
    ``code``, ``attributes``, ``execution``, ``storage``, ``runs``, ``file``,
    ``config`` (the config records of a node), ``flows`` (the links of an
    edge), ``checks``, ``notes``, ``provenance``, ``description``,
    ``notation`` (notation source text). Other ids are allowed.
    """

    id: str
    title: str
    kind: Literal["rows", "dims", "changes", "checks", "text", "code", "art"] = "rows"
    rows: list[Row] = Field(default_factory=list)
    dims: list[DimView] = Field(default_factory=list)
    changes: list[ChangeView] = Field(default_factory=list)
    checks: list[CheckView] = Field(default_factory=list)
    text: str | None = None
    art: Art | None = None


# ------------------------------------------------------------------ lineage


class RowView(_View):
    """One row of a node: a dimension or a variable.

    Attributes
    ----------
    id
        ``<node id>#<name>``. In a variant set ``<variant>/<node id>#<name>``.
    node
        Id of the node that holds the row, as in ``ViewPayload.nodes``.
    kind
        ``dim`` or ``var``. Dimensions come first, then variables.
    size
        Dimensions only. ``None`` prints ``?``.
    role, shade
        Dimensions only. Variables have no role.
    labels
        Known label set, at most 50 labels, or ``None``.
    change
        How the row came to be: ``source``, ``pass``, ``introduce``,
        ``rename``, ``contract``, ``reduce``, ``select`` or ``unknown``.
    size_source
        Dimensions only. Where documentation states the size, as
        :attr:`DimView.size_source`.
    """

    id: str
    node: str
    name: str
    kind: Literal["dim", "var"]
    label: str | None = None
    symbol: str | None = None
    size: int | None = None
    dtype: str | None = None
    role: str | None = None
    shade: int = 0
    labels: list[str] | None = None
    change: RowChange = "unknown"
    origin: str = "unknown"
    size_source: str | None = None


class LinkView(_View):
    """One row crossing one edge. The edge that lists it is its edge.

    Attributes
    ----------
    source
        Row id on the source node of the edge.
    target
        Row id on the target node of the edge, or ``None``: the row does not
        continue past the target.
    """

    id: str
    kind: LinkKind
    source: str
    target: str | None = None


class MotionStep(_View):
    """One stop of a trace motion (0.3, optional).

    Attributes
    ----------
    node
        Node id where the marker stops.
    kind
        ``start``, or the kind of the link that arrives: ``pass`` (the row is
        carried to the end of its path), ``rename``, ``contract``, ``reduce``,
        ``select`` or ``unknown``.
    links
        Link ids the marker travels to reach the stop, in order. Empty for a start.
    end
        True when the path stops here.
    group
        Id of the ``one_of`` group when the stop stands for its members: a run
        takes one of them, so they are one stop. ``None`` for a plain stop.
    members
        Node ids of the members of the group that the track enters, in flow order.
    chosen
        The member that the document chose, or ``None``. Then ``node`` is that member.
    """

    node: str
    kind: Literal["start", "pass", "rename", "contract", "reduce", "select", "unknown"]
    links: list[str] = Field(default_factory=list)
    end: bool = False
    group: str | None = None
    members: list[str] = Field(default_factory=list)
    chosen: str | None = None


class TrackView(_View):
    """A track: one dimension, variable, label set or config key along its path.

    Every field holds ids, not objects. The viewer highlights exactly these
    ids. In a variant set a dimension, variable or config track joins the
    variants: its id is the same in each, and its lists hold the ids of every
    variant.

    ``motion`` (0.3, optional) holds the stages of a trace motion. A stage is a
    list of stops (:class:`MotionStep`) reached at the same depth of the track. The
    stops of a stage have no order between them. In a variant set the stage ``i`` of
    every variant is one stage. The viewer plays a track from it and never orders
    or walks links.
    """

    id: str
    kind: TrackKind
    name: str
    label: str
    role: str | None = None
    rows: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    edges: list[str] = Field(default_factory=list)
    nodes: list[str] = Field(default_factory=list)
    starts: list[str] = Field(default_factory=list)
    ends: list[str] = Field(default_factory=list)
    summary: str = ""
    motion: list[list[MotionStep]] = Field(default_factory=list)


class IconView(_View):
    """The icon of a node.

    Attributes
    ----------
    ref
        The icon reference, ``id`` or ``pack:id``.
    art
        Carried pack id to asset key. An icon paints with ``currentColor``, so
        one asset serves every theme. A pack without the icon has no entry.
    """

    ref: str
    art: dict[str, str] = Field(default_factory=dict)


class ConfigRefView(_View):
    """One config key that produced a node.

    ``argument`` is true for a call argument, which figures print as ``call: <key>``.
    """

    file: str
    key: str
    line: int | None = None
    value: str | None = None
    dim: str | None = None
    argument: bool = False


class LineView(_View):
    """One printed line of a node, for example a ``needs`` condition.

    ``text`` is the source. ``art`` is the typeset line when the text is
    notation, else ``None`` and the line prints as words.
    """

    text: str
    art: Art | None = None


class PackView(_View):
    """An icon pack the payload carries. The toolbar offers only carried packs."""

    id: str
    name: str
    license: str


class PlanView(_View):
    """The document is the plan of a config file, from ``meta.plan`` of the spec.

    Attributes
    ----------
    adapter
        Name of the adapter that read the config.
    follows
        The upstream schema the adapter follows, as ``repo@sha``.
    entry
        The function that takes the call arguments, or ``None``.
    inspect
        True when the adapter read file metadata (``--inspect``). False when
        no file but the config and the call file was read.
    """

    adapter: str | None = None
    follows: str | None = None
    entry: str | None = None
    inspect: bool = False


class RunLine(_View):
    """One line of the badge under a node card.

    ``status`` lines (the word of a failed, cancelled or unstarted step) stay at
    minimal detail. The numbers line is hidden there. ``shape`` is the status
    shape drawn before the word, or ``None``.
    """

    shape: Literal["fail", "warn"] | None = None
    text: str
    status: bool = False


class RunField(_View):
    """One label and value of the ``Run`` section. Python formats ``value`` and ``note``.

    ``ratio``, ``percent`` and ``over`` are set on the ``max RSS`` field only, when the job
    asked for memory on one CPU of one node: ``ratio`` is max RSS over the request, ``percent``
    its text (``6 %``) and ``over`` is true above 100 %. The viewer draws a track from them.
    """

    label: str
    value: str
    note: str | None = None
    unit: str | None = None
    shape: Literal["fail", "warn"] | None = None
    copyable: bool = False
    ratio: float | None = None
    percent: str | None = None
    over: bool = False


class RunTask(_View):
    """The tasks of an array in one state: count, state and the task ids."""

    count: int
    state: str
    ids: str | None = None


class RunNote(_View):
    """A ``user.*`` or ``git.*`` annotation of a step."""

    key: str
    value: str


class RunView(_View):
    """The Slurm record and the notes of one step, as strings ready to print.

    ``badge`` is empty and ``fields`` is empty for a step that has notes only.
    ``not_stored`` is the last line of the section: the ``sacct`` fields never stored, and how
    to add one. ``stored_on_request`` names the ones let in by ``--slurm-include``.
    """

    badge: list[RunLine] = Field(default_factory=list)
    fields: list[RunField] = Field(default_factory=list)
    tasks: list[RunTask] = Field(default_factory=list)
    notes: list[RunNote] = Field(default_factory=list)
    synthetic: bool = False
    not_stored: str | None = None
    stored_on_request: str | None = None


class PreviewLine(_View):
    """The line of the data preview: at most 1,000 values, ``None`` for a NaN."""

    values: list[float | None]
    first: str
    last: str
    low: str
    high: str
    nan: int = 0
    stride: int = 1
    total: int = 0


class PreviewRow(_View):
    label: str
    cells: list[str]


class PreviewTable(_View):
    """The head table of the data preview: at most 5 rows of 4 columns, as strings."""

    head: str = ""
    corner: str = ""
    columns: list[str]
    rows: list[PreviewRow]


class PreviewView(_View):
    """The data preview of a node. Inspect mode only.

    ``message`` is set instead of the data when there is nothing to preview.
    """

    title: str = ""
    synthetic: bool = False
    units: str | None = None
    line: PreviewLine | None = None
    table: PreviewTable | None = None
    message: str | None = None


# ------------------------------------------------------------------ nodes, edges, groups


class NodeView(_View):
    """A node as the viewer draws it.

    Attributes
    ----------
    type
        Name of the node type, or ``None`` for a plain node. The type is already
        applied: ``shape``, ``glyph``, ``face``, ``badges`` and ``sections``
        hold its result.
    concept
        Vocabulary id of the node, or ``None``.
    shape
        Outline of the node.
    glyph
        Drawing shown on the ``card`` face. ``None`` shows no drawing.
    block
        Drawing shown on the ``block`` face. ``None`` falls back to ``glyph``.
    icon
        Icon of the node in each carried pack, or ``None``.
    notation
        The typeset object (``x ∈ ℝ^{r×t}``) of a data or external node with a
        symbol, or the typeset operator symbol of an operation. Operator
        symbols are notation in every theme. The source is in the ``notation``
        section.
    symbol
        Operation symbol, for example ``Σ``, or the declared symbol of a data
        or external node.
    face
        Extra lines printed on the node, below the label.
    rows
        Dimensions, then variables. An operation holds the rows of
        its output. A face decides which rows it draws.
    dims
        Dimensions of the node (for an operation: of its output). ``None`` is unknown.
    input_dims, changes
        For operations. Deprecated in 0.3: kept for the inspector, not read for
        tracking. Removed in 0.4.
    couples
        For an opaque operation: the dimensions it couples.
    commutes, conditions
        For an operation: whether it commutes with a weighted sum, and the ids of the
        conditions under which it does. ``None`` when the spec declares nothing.
    config
        Config records that produced the node.
    needs
        Conditions the operation needs, printed at every detail level. The
        normalization the operation needs is the last line.
    caveats
        Short lines that every detail level prints.
    checks
        Checks of the node, for example the check of kind against
        normalization. A face prints the ``warn`` and ``fail`` lines.
    weights
        The weights line of a node with ``normalization``, for example
        ``per_source · Σ over GID_1 = 1 for each hierid``.
    parent
        Id of the innermost group that holds the node, or ``None``.
    groups
        Ids of every group that holds the node, innermost first.
    number
        The step number of the plan, for example ``2.2``.
    level
        Processing level of what the node holds or makes: ``D1``, ``D2`` or ``D3``.
    function
        Function group of the node, for example ``2.0``.
    diff
        In a diff figure: the kinds of change from run A that touch the node,
        for example ``["config", "shape"]``, or ``["new"]``. ``None`` outside a diff.
    run
        The Slurm record and notes of the step, from the bound plan, as strings
        for the badge and the ``Run`` section. ``None`` without a record or notes.
    preview
        The data preview of the inspector. ``None`` without a plan.
    sections
        Inspector content, in display order.
    """

    id: str
    kind: Literal["data", "op", "external"]
    type: str | None = None
    concept: str | None = None
    label: str
    short: str | None = None
    description: str | None = None
    shape: Shape = "card"
    glyph: Art | None = None
    block: Art | None = None
    icon: IconView | None = None
    notation: Art | None = None
    symbol: str | None = None
    face: list[Row] = Field(default_factory=list)
    badges: list[Badge] = Field(default_factory=list)
    rows: list[RowView] = Field(default_factory=list)
    dims: list[DimView] | None = None
    input_dims: list[DimView] | None = None
    changes: list[ChangeView] = Field(default_factory=list)
    couples: list[str] = Field(default_factory=list)
    commutes: Literal["yes", "no", "when", "unknown"] | None = None
    conditions: list[str] = Field(default_factory=list)
    config: list[ConfigRefView] = Field(default_factory=list)
    needs: list[LineView] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    checks: list[CheckView] = Field(default_factory=list)
    weights: str | None = None
    status: Status | None = None
    parent: str | None = None
    groups: list[str] = Field(default_factory=list)
    rank: int = 0
    variant: str | None = None
    number: str | None = None
    level: Literal["D1", "D2", "D3"] | None = None
    function: str | None = None
    diff: list[str] | None = None
    run: RunView | None = None
    preview: PreviewView | None = None
    sections: list[Section] = Field(default_factory=list)


class EdgeView(_View):
    """An edge as the viewer draws it.

    Attributes
    ----------
    kind
        ``data`` carries an array. ``control`` orders steps. ``reference``
        points to related material.
    dims
        Names of the dimensions the edge carries.
    links
        The rows that cross the edge. Control and reference edges have none.
    notation
        The index signature of an edge out of an operation, typeset, for
        example ``rtb, ra → atb``. Its source is in the ``notation`` section.
    dependency
        Scheduler condition as a plain label, for example ``afterok``. The
        viewer never styles an edge by it. Python sets ``line`` and ``tone``.
    line
        Stroke style. ``data`` is solid, ``control`` without a dependency is
        dashed, ``reference`` is dotted. ``afterok``, ``after`` and ``aftercorr``
        are solid, ``afterany`` is dashed and ``afternotok`` is double.
    tone
        Optional emphasis, for example ``fail`` for ``afternotok``.
    """

    key: str
    source: str
    target: str
    kind: Literal["data", "control", "reference"] = "data"
    port: str | None = None
    label: str | None = None
    dims: list[str] = Field(default_factory=list)
    links: list[LinkView] = Field(default_factory=list)
    notation: Art | None = None
    dependency: str | None = None
    line: Line = "solid"
    tone: Tone | None = None
    variant: str | None = None
    sections: list[Section] = Field(default_factory=list)


class GroupSummary(_View):
    """What a collapsed group shows.

    Attributes
    ----------
    nodes
        Number of nodes inside, at any depth.
    steps
        Number of plan steps inside: loads and operations. A folded function
        group prints it as ``4 steps``.
    dims
        Union of the dimensions of the nodes inside, in flow order.
    status
        Worst status of the checks inside. ``None`` when there are no checks.
    """

    nodes: int = 0
    steps: int = 0
    dims: list[DimView] = Field(default_factory=list)
    status: Status | None = None


class GroupView(_View):
    """A group that the viewer can expand and collapse.

    Attributes
    ----------
    kind
        ``stage``, ``each_of``, ``one_of`` or ``variant`` for groups of the
        spec. Execution views add ``job``, ``array`` and ``container``. The
        viewer styles the kinds it knows and draws any other kind as a plain frame.
    members
        Direct children: node ids and group ids. The order is the display
        order inside the group. A group with no members is listed and not drawn.
    parent
        Id of the group that holds this one, or ``None`` at the top.
    default
        For ``one_of``: the member that linear layouts follow.
    collapsed
        State when the figure opens.
    function
        The function group number the group stands for, for example ``2.0``,
        when all its steps share one. Kind ``function`` marks a
        group made only for that, around inputs that no stage holds.
    levels
        The processing levels of the nodes inside, in order, for ``D1–D2``.
    """

    id: str
    kind: str
    label: str
    sublabel: str | None = None
    tag: str | None = None
    members: list[str] = Field(default_factory=list)
    parent: str | None = None
    default: str | None = None
    collapsed: bool = False
    function: str | None = None
    levels: list[str] = Field(default_factory=list)
    summary: GroupSummary = Field(default_factory=GroupSummary)
    badges: list[Badge] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)


class LevelView(_View):
    """One processing level of the okasa scale, for layer bands."""

    id: Literal["D1", "D2", "D3"]
    label: str


class DiffView(_View):
    """What a diff figure says beside its nodes.

    Attributes
    ----------
    a, b
        Names of the two runs.
    key
        The key line, for example ``Δ changed from A to B. Unchanged steps are dimmed.``
    only_in_a
        Steps of A that B does not have, as ``number title``.
    """

    a: str
    b: str
    key: str
    only_in_a: list[str] = Field(default_factory=list)


class NodeTypeView(_View):
    """A node type used in the figure. The viewer lists the types in its legend."""

    name: str
    label: str
    shape: Shape = "card"
    description: str | None = None


# ------------------------------------------------------------------ theme tokens


class RoleTokens(_View):
    """Style of one semantic role. See ``okasa.themes.RoleStyle``."""

    color: str
    shades: list[str] = Field(default_factory=list)
    dash: str = ""
    initial: str = ""


class MarkTokens(_View):
    """Colours of the reader's marks ``m1`` to ``m4``. View only."""

    m1: str
    m2: str
    m3: str
    m4: str


class TypeTokens(_View):
    """Which font preset each class of text uses."""

    title: Preset = "sans"
    label: Preset = "sans"
    name: Preset = "mono"
    number: Preset = "mono"


class StrokeTokens(_View):
    """Stroke weights in pixels. See ``okasa.themes.Strokes``."""

    hair: float
    outline: float
    edge: float
    op: float
    lane: float
    track: float
    track_bar: float
    select: float
    mark: float


class RadiusTokens(_View):
    """Corner radii in pixels. See ``okasa.themes.Radius``."""

    card: float
    chip: float
    panel: float
    group: float


class SpaceTokens(_View):
    """Spacing in pixels: grid unit, inner padding and the height of one row."""

    unit: float
    pad: float
    row: float


class ThemeTokens(_View):
    """Visual tokens of one theme, copied from an ``okasa.themes.Theme``.

    Attributes
    ----------
    family
        Drawing grammar: ``paper``, ``schema``, ``math``, ``terminal``, ``patent`` or ``blueprint``.
    face
        The face the theme draws nodes with (``prefers.face``).
    role_hue
        False when every role colour is ``ink``.
    colors
        Neutral colours, with ``track`` (the one accent) and ``chip_ink``.
    fonts
        Font stacks ``sans``, ``mono`` and ``math``.
    """

    family: Family = "paper"
    face: Face = "card"
    description: str = ""
    role_hue: bool = True
    colors: dict[str, str]
    status: dict[str, str]
    marks: MarkTokens
    fonts: dict[str, str]
    type: TypeTokens = Field(default_factory=TypeTokens)
    strokes: StrokeTokens
    radius: RadiusTokens
    space: SpaceTokens
    roles: dict[str, RoleTokens]
    min_size: float = 11.0


# ------------------------------------------------------------------ options and state


class Viewport(_View):
    """Pan and zoom of the canvas."""

    x: float = 0.0
    y: float = 0.0
    zoom: float = 1.0


class ForceOptions(_View):
    """Parameters of the force arrangement (d3-force). The seed gives one layout.

    The defaults are those of the viewer.
    """

    seed: int = Field(1, ge=0)
    charge: float = Field(-900.0, le=0)
    link: float = Field(120.0, gt=0)
    collide: float = Field(1.0, ge=0)
    frozen: bool = False


class ForceState(_View):
    """Force parameters a reader changed. Every key is optional."""

    seed: int | None = Field(None, ge=0)
    charge: float | None = Field(None, le=0)
    link: float | None = Field(None, gt=0)
    collide: float | None = Field(None, ge=0)
    frozen: bool | None = None


class Columns(_View):
    """Row fields a native face prints, for each detail level."""

    full: list[RowField] = Field(default_factory=lambda: list(_FULL_COLUMNS))
    minimal: list[RowField] = Field(default_factory=lambda: list(_MINIMAL_COLUMNS))


class UiState(_View):
    """Panel state of the viewer, as in the 0.2 hash."""

    legend: bool | None = None
    inspector: bool | None = None
    view: Literal["graph", "figure"] | None = None


#: Keys of a 0.2 state that 0.3 renames.
_STATE_02_RENAMES = {"face_style": "face"}


def _migrate_state(data: dict[str, Any]) -> dict[str, Any]:
    """Bring a 0.2 state to 0.3: ``trace``, ``face_style`` and ``light``. Unknown keys go."""
    out = {_STATE_02_RENAMES.get(k, k): v for k, v in data.items()}
    trace = out.pop("trace", None)
    if trace and not out.get("tracks"):
        out["tracks"] = [f"dim:{trace}"]
    known = set(ViewState.model_fields)
    return {k: v for k, v in out.items() if k in known}


class ViewState(_View):
    """What a reader can change. Saved in the URL hash, the widget and the page.

    Every field is optional. ``None`` means "use the option of the payload".
    A state without ``version`` is a 0.2 state: ``trace`` becomes
    ``tracks: ["dim:<trace>"]``, ``face_style`` becomes ``face``, theme
    ``light`` becomes ``paper`` and unknown keys are dropped. A 0.3 state with
    an unknown key is an error.

    Attributes
    ----------
    selected
        A node id, group id, edge key or row id.
    collapsed, hidden
        Collapsed groups. Hidden nodes, each with every node downstream of it.
    arrange, direction, force
        The live arrangement and its parameters.
    positions
        Node id to ``[x, y]``: the top left corner in canvas units at zoom 1.
        A collapsed group may be pinned under its group id. Pinned in every arrangement.
    tracks
        Up to four track ids, in channel order.
    marks
        Node id to ``m1`` … ``m4``.
    notes
        Node, group or edge id to plain text. At most 500 notes of 1,000 characters.
    theme, icons, detail, face, layers
        Override the payload options.
    ui
        Panel state.
    """

    version: Literal["0.3"] = STATE_VERSION
    selected: str | None = None
    collapsed: list[str] | None = None
    hidden: list[str] | None = None
    viewport: Viewport | None = None
    arrange: Arrange | None = None
    direction: Direction | None = None
    force: ForceState | None = None
    positions: dict[str, tuple[float, float]] | None = None
    tracks: list[str] | None = Field(None, max_length=MAX_TRACKS)
    marks: dict[str, Mark] | None = None
    notes: dict[str, str] | None = None
    theme: str | None = None
    icons: str | None = None
    detail: Detail | None = None
    face: Face | None = None
    layers: bool | None = None
    ui: UiState | None = None

    @model_validator(mode="before")
    @classmethod
    def _versions(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        version = data.get("version")
        if version is None:
            data = _migrate_state(data)
        elif version != STATE_VERSION:
            raise ValueError(
                f"view state version {version!r} is not supported. Versions: "
                f"{STATE_VERSION}, and 0.2 for a state without a version"
            )
        if data.get("theme") == "light":
            data = {**data, "theme": "paper"}
        return {**data, "version": STATE_VERSION}

    @field_validator("positions")
    @classmethod
    def _finite(
        cls, value: dict[str, tuple[float, float]] | None
    ) -> dict[str, tuple[float, float]] | None:
        for key, point in (value or {}).items():
            if not all(math.isfinite(v) for v in point):
                raise ValueError(f"positions: {key!r} is not at a finite point")
        return value

    @field_validator("notes")
    @classmethod
    def _note_limits(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return value
        if len(value) > MAX_NOTES:
            raise ValueError(f"notes: {len(value)} notes, at most {MAX_NOTES} are allowed")
        for key, text in value.items():
            if len(text) > MAX_NOTE:
                raise ValueError(
                    f"notes: the note on {key!r} has {len(text)} characters, "
                    f"at most {MAX_NOTE} are allowed"
                )
        return value

    def to_layout_hints(self, nodes: Iterable[str]) -> LayoutHints:
        """Return the layout hints of this state, for ``Flow.layout_hints``.

        Layout hints allow node ids only. Positions under any other
        id, for example a pinned collapsed group, are dropped.

        Parameters
        ----------
        nodes
            Node ids of the flow.
        """
        from okasa.spec.models import ForceHints, LayoutHints

        known = set(nodes)
        positions = {k: v for k, v in (self.positions or {}).items() if k in known}
        force = ForceHints(**self.force.model_dump()) if self.force is not None else None
        return LayoutHints(
            arrange=self.arrange,
            direction=self.direction,
            force=force,
            positions=dict(sorted(positions.items())),
        )


class ViewOptions(_View):
    """How the figure opens.

    Attributes
    ----------
    direction
        Direction of flow: left to right or top to bottom.
    face
        How nodes are drawn: ``card``, ``table``, ``notation`` or ``tui``, and
        the v0.2 viewer faces ``compact`` and ``block``. By default the face of
        the theme.
    theme
        Any key of ``ViewPayload.themes``.
    icons
        Active icon pack, a carried pack id, or ``None`` when no pack is carried.
    detail
        ``full`` or ``minimal``.
    arrange, force
        The live arrangement and the parameters of the force arrangement.
    columns
        Row fields each native face prints, per detail level.
    layers
        Draw layer bands by processing level. Needs ``ViewPayload.levels``.
    """

    direction: Direction = "LR"
    face: Face = "card"
    theme: str = "paper"
    icons: str | None = None
    detail: Detail = "full"
    arrange: Arrange = "layered"
    force: ForceOptions = Field(default_factory=ForceOptions)
    columns: Columns = Field(default_factory=Columns)
    minimap: bool = True
    inspector: bool = True
    layers: bool = False


class ViewPayload(_View):
    """Everything the interactive viewer needs to draw one flow or variant set.

    Attributes
    ----------
    plan
        The plan an adapter made from a config, or ``None`` for any other document.
    nodes
        All nodes in topological order. In a variant set the ids are
        ``variant/node``.
    groups
        All groups. Nesting is given by ``parent`` and ``members``.
    tracks
        Every track of the flow, by kind then flow order.
    levels
        The processing levels used by the nodes, for layer bands. Empty when no
        node states a level.
    diff
        Set in a diff figure: the viewer marks the nodes with ``diff`` and dims
        the rest. A diff figure shows no track.
    assets
        Asset key to sanitized SVG text. Keys are content hashes, so equal
        drawings are stored once.
    themes
        Tokens of every carried theme. The toolbar offers only these.
    packs
        Carried icon packs. The toolbar offers only these.
    sections
        Inspector content of the document itself. Shown when nothing is selected.
    badges
        Short markers of the document, shown next to the title in every view,
        for example ``synthetic run records``.
    figure
        The static figure of one layout, as art in every carried theme. The
        viewer offers it beside the interactive graph. ``None`` when no figure travels.
    figure_layout
        Name of the layout of ``figure``, for example ``hpc-plan``.
    state
        State to restore when the figure opens.
    watch
        True when ``--watch`` writes the page. The page polls ``<page>.watch.js`` and reloads.
    """

    payload_version: Literal["0.3"] = PAYLOAD_VERSION
    generator: str = "okasa"
    kind: Literal["flow", "variants"] = "flow"
    id: str
    title: str
    subtitle: str | None = None
    mode: Literal["concept", "inspect"] = "concept"
    plan: PlanView | None = None
    schematic: bool = True
    caveats: list[str] = Field(default_factory=list)
    badges: list[Badge] = Field(default_factory=list)
    figure: Art | None = None
    figure_layout: str | None = None
    watch: bool = False
    dims: list[DimView] = Field(default_factory=list)
    nodes: list[NodeView] = Field(default_factory=list)
    edges: list[EdgeView] = Field(default_factory=list)
    groups: list[GroupView] = Field(default_factory=list)
    tracks: list[TrackView] = Field(default_factory=list)
    levels: list[LevelView] = Field(default_factory=list)
    diff: DiffView | None = None
    checks: list[CheckView] = Field(default_factory=list)
    node_types: list[NodeTypeView] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    assets: dict[str, str] = Field(default_factory=dict)
    themes: dict[str, ThemeTokens] = Field(default_factory=dict)
    packs: list[PackView] = Field(default_factory=list)
    options: ViewOptions = Field(default_factory=ViewOptions)
    state: ViewState = Field(default_factory=ViewState)

    @model_validator(mode="after")
    def _consistent(self) -> ViewPayload:
        _check_payload(self)
        return self


# ------------------------------------------------------------------ checks


class _Ids:
    """The ids of one payload, collected once for the checks."""

    def __init__(self, payload: ViewPayload) -> None:
        self.nodes = _unique([n.id for n in payload.nodes], "node id")
        self.groups = _unique([g.id for g in payload.groups], "group id")
        self.edges = _unique([e.key for e in payload.edges], "edge key")
        self.rows = _unique([r.id for n in payload.nodes for r in n.rows], "row id")
        self.links = _unique([k.id for e in payload.edges for k in e.links], "link id")
        self.tracks = _unique([t.id for t in payload.tracks], "track id")
        self.themes = set(payload.themes)
        self.packs = _unique([p.id for p in payload.packs], "pack id")


def _unique(ids: list[str], what: str) -> set[str]:
    seen: set[str] = set()
    for item in ids:
        if item in seen:
            raise ValueError(f"duplicate {what} {item!r}")
        seen.add(item)
    return seen


def _check_ends(payload: ViewPayload, ids: _Ids) -> None:
    shared = sorted(ids.nodes & ids.groups)
    if shared:
        raise ValueError(f"id {shared[0]!r} is used by a node and by a group")
    for edge in payload.edges:
        for end in (edge.source, edge.target):
            if end not in ids.nodes:
                raise ValueError(f"edge {edge.key!r}: end {end!r} is not a node id")


def _check_nesting(payload: ViewPayload, ids: _Ids) -> None:
    listed: dict[str, str] = {}
    for group in payload.groups:
        for member in group.members:
            if member not in ids.nodes and member not in ids.groups:
                raise ValueError(f"group {group.id!r}: member {member!r} is not a node or a group")
            if member in listed:
                raise ValueError(
                    f"{member!r} is a member of {listed[member]!r} and of {group.id!r}"
                )
            listed[member] = group.id
    items: list[NodeView | GroupView] = [*payload.nodes, *payload.groups]
    for item in items:
        if item.parent is not None and item.parent not in ids.groups:
            raise ValueError(f"{item.id!r}: parent {item.parent!r} is not a group id")
        if item.parent != listed.get(item.id):
            raise ValueError(
                f"{item.id!r}: parent is {item.parent!r} "
                f"but it is a member of {listed.get(item.id)!r}"
            )


def _check_lineage(payload: ViewPayload, ids: _Ids) -> None:
    """Rows sit on their node, links join rows of their edge's ends, tracks name known ids."""
    row_node: dict[str, str] = {}
    for node in payload.nodes:
        for row in node.rows:
            if row.node != node.id:
                raise ValueError(f"row {row.id!r} names node {row.node!r} but sits on {node.id!r}")
            row_node[row.id] = node.id
    for edge in payload.edges:
        for link in edge.links:
            if row_node.get(link.source) != edge.source:
                raise ValueError(
                    f"link {link.id!r}: source {link.source!r} is not a row of {edge.source!r}, "
                    f"the source of edge {edge.key!r}"
                )
            if link.target is not None and row_node.get(link.target) != edge.target:
                raise ValueError(
                    f"link {link.id!r}: target {link.target!r} is not a row of {edge.target!r}, "
                    f"the target of edge {edge.key!r}"
                )
    for track in payload.tracks:
        pools = (
            ("rows", track.rows, ids.rows, "row"),
            ("links", track.links, ids.links, "link"),
            ("edges", track.edges, ids.edges, "edge"),
            ("nodes", track.nodes, ids.nodes, "node"),
            ("starts", track.starts, ids.nodes, "node"),
            ("ends", track.ends, ids.nodes, "node"),
        )
        for field, values, known, what in pools:
            missing = [v for v in values if v not in known]
            if missing:
                raise ValueError(
                    f"track {track.id!r}: {field} names a missing {what} {missing[0]!r}"
                )
        for step in (s for stage in track.motion for s in stage):
            if step.node not in ids.nodes:
                raise ValueError(f"track {track.id!r}: motion names a missing node {step.node!r}")
            missing = [k for k in step.links if k not in ids.links]
            if missing:
                raise ValueError(f"track {track.id!r}: motion names a missing link {missing[0]!r}")
            absent = [m for m in step.members if m not in ids.nodes]
            if absent:
                raise ValueError(f"track {track.id!r}: motion names a missing node {absent[0]!r}")


def _arts(payload: ViewPayload) -> list[tuple[str, Art]]:
    found: list[tuple[str, Art]] = []
    owners: list[Any] = [*payload.nodes, *payload.edges, *payload.groups, payload]
    for owner in owners:
        label = getattr(owner, "id", None) or getattr(owner, "key", None) or "document"
        for name in ("glyph", "block", "notation", "figure"):
            art = getattr(owner, name, None)
            if art is not None:
                found.append((str(label), art))
        found += [(str(label), line.art) for line in getattr(owner, "needs", []) if line.art]
        found += [(str(label), s.art) for s in owner.sections if s.art is not None]
    return found


def _check_assets(payload: ViewPayload, ids: _Ids) -> None:
    for label, art in _arts(payload):
        for theme, key in art.assets.items():
            if theme != ANY_THEME and theme not in ids.themes:
                raise ValueError(
                    f"{label!r}: art {art.name!r} has an asset for theme {theme!r}, "
                    f"which is not carried. Themes: {', '.join(sorted(ids.themes))}"
                )
            if key not in payload.assets:
                raise ValueError(
                    f"{label!r}: art {art.name!r} uses asset {key!r}, which is missing"
                )
    for node in payload.nodes:
        if node.icon is None:
            continue
        for pack, key in node.icon.art.items():
            if pack not in ids.packs:
                raise ValueError(
                    f"{node.id!r}: icon {node.icon.ref!r} names pack {pack!r}, which is not "
                    f"carried. Packs: {', '.join(sorted(ids.packs)) or 'none'}"
                )
            if key not in payload.assets:
                raise ValueError(
                    f"{node.id!r}: icon {node.icon.ref!r} uses asset {key!r}, which is missing"
                )


def _check_options(payload: ViewPayload, ids: _Ids) -> None:
    carried = ", ".join(sorted(ids.themes)) or "none"
    if payload.options.theme not in ids.themes:
        raise ValueError(
            f"options.theme: theme {payload.options.theme!r} is not carried. Themes: {carried}"
        )
    icons = payload.options.icons
    if icons is not None and icons not in ids.packs:
        packs = ", ".join(sorted(ids.packs)) or "none"
        raise ValueError(f"options.icons: pack {icons!r} is not carried. Packs: {packs}")


def _check_state(payload: ViewPayload, ids: _Ids) -> None:
    state = payload.state

    def every(field: str, values: Iterable[str], known: set[str], what: str) -> None:
        for value in values:
            if value not in known:
                raise ValueError(f"state.{field}: {value!r} is not {what}")

    every("collapsed", state.collapsed or [], ids.groups, "a group id")
    every("hidden", state.hidden or [], ids.nodes, "a node id")
    every("tracks", state.tracks or [], ids.tracks, "a track id")
    every("marks", state.marks or {}, ids.nodes, "a node id")
    every("positions", state.positions or {}, ids.nodes | ids.groups, "a node or group id")
    every(
        "notes", state.notes or {}, ids.nodes | ids.groups | ids.edges, "a node, group or edge id"
    )
    every("theme", [state.theme] if state.theme else [], ids.themes, "a carried theme")
    every("icons", [state.icons] if state.icons else [], ids.packs, "a carried pack")
    chosen = state.selected
    if chosen is not None and chosen not in ids.nodes | ids.groups | ids.edges | ids.rows:
        raise ValueError(
            f"state.selected: {chosen!r} is not a node id, a group id, an edge key or a row id"
        )


def _check_payload(payload: ViewPayload) -> None:
    ids = _Ids(payload)
    _check_ends(payload, ids)
    _check_nesting(payload, ids)
    _check_lineage(payload, ids)
    _check_assets(payload, ids)
    _check_options(payload, ids)
    _check_state(payload, ids)


def view_schema() -> dict[str, Any]:
    """Return the JSON Schema of the view payload."""
    schema = ViewPayload.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = f"Okasa view payload {PAYLOAD_VERSION}"
    return schema


def view_state_schema() -> dict[str, Any]:
    """Return the JSON Schema of the view state."""
    schema = ViewState.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = f"Okasa view state {STATE_VERSION}"
    return schema
