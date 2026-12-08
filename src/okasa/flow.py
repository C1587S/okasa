"""Authoring API: build a flow in Python, bind data, render it.
This module is internal. Import ``Flow``, ``VariantSet`` and ``load`` from ``okasa``.

Example
-------
>>> import okasa as dt
>>> flow = dt.Flow("Spatial aggregation")
>>> x = flow.data("leaves", dims=["hierid", "year", "batch"])
>>> w = flow.data("weights", dims=["hierid", "gid_1"], glyph="matrix")
>>> y = flow.op("apply_weights", inputs=[x, w], contract={"hierid": "gid_1"}, symbol="Σ")
>>> svg = flow.to_svg(layout="lanes")

Nothing here runs a computation. Rendering never executes the described pipeline.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import TypeAdapter, ValidationError

from okasa._version import BASE_SCHEMA_VERSION
from okasa.layouts import layouts_for
from okasa.notebook import Figure, Grid, svg_to_html
from okasa.render import Mode, build_scene, render_svg, resolve_document
from okasa.scene.primitives import Scene
from okasa.semantics.model import BoundData, Check, SemanticModel, Status, VariantSetModel
from okasa.spec.execution import RunSet
from okasa.spec.io import SpecError, dumps, from_dict, load_runs, load_spec, save_spec, to_dict
from okasa.spec.models import (
    DimensionSpec,
    Edge,
    FlowSpec,
    Group,
    LayoutHints,
    Node,
    NodeTypeSpec,
    Provenance,
    SymbolSpec,
    VariantSetSpec,
    ViewHints,
    fields_newer_than,
    version_key,
)

if TYPE_CHECKING:
    from okasa.view.payload import ViewPayload

__all__ = ["Flow", "VariantSet", "load"]

_NODE: TypeAdapter[Any] = TypeAdapter(Node)


def _slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", name.strip()).strip("_")
    return slug or "node"


def _provenance(source: str | None, provenance: Provenance | Mapping[str, Any] | None) -> Any:
    if provenance is not None:
        return provenance
    if source is None:
        return None
    repository, _, commit = source.partition("@")
    return Provenance(repository=repository or None, commit=commit or None)


def _with_view(fields: dict[str, Any], icon: str | None) -> dict[str, Any]:
    """Put an ``icon`` keyword into the ``view`` hints of a node."""
    if icon is None:
        return fields
    view = fields.get("view")
    if isinstance(view, ViewHints):
        view = view.model_dump(exclude_defaults=True)
    return {**fields, "view": {**dict(view or {}), "icon": icon}}


#: A loaded flow that is edited in Python saves at least this version, as in v0.2.
_EDITED_FLOOR = "0.2"

#: Start of the warning of :meth:`_Renderable.publish` when the PNG cannot be drawn.
_PNG_SKIPPED = "figure.png skipped"


def _status(value: bool | str | None) -> Status:
    if value is True:
        return "ok"
    if value is False:
        return "fail"
    if value is None:
        return "unknown"
    if value in ("ok", "warn", "fail", "unknown"):
        return value  # type: ignore[return-value]
    raise ValueError(f"unknown status {value!r}. Use True, False, None, 'ok', 'warn' or 'fail'")


class _Renderable:
    """Rendering methods shared by flows and variant sets."""

    @property
    def spec(self) -> FlowSpec | VariantSetSpec:
        raise NotImplementedError

    def _render_args(self) -> dict[str, Any]:
        return {}

    def model(self, mode: Mode | None = None) -> SemanticModel | VariantSetModel:
        raise NotImplementedError

    def layouts(self) -> list[str]:
        """Return the names of the layouts that can draw this document.

        A layout that needs execution facts or run records is listed only when
        the document has them.
        """
        return layouts_for(self.spec.kind, self.model())

    def scene(self, layout: str | None = None, **options: Any) -> Scene:
        """Build the scene with one layout. See :func:`okasa.render.build_scene`."""
        return build_scene(self.spec, layout, **{**self._render_args(), **options})

    def to_svg(
        self, path: str | Path | None = None, layout: str | None = None, **options: Any
    ) -> str:
        """Render to SVG. Write the file when a path is given. Return the SVG text."""
        svg = render_svg(self.spec, layout, **{**self._render_args(), **options})
        if path is not None:
            Path(path).write_text(svg, encoding="utf-8")
        return svg

    def _view(
        self, layout: str | None, options: Mapping[str, Any], *, figure: bool = False
    ) -> ViewPayload:
        from okasa.view.build import build_view, view_options

        kwargs = view_options(layout, options)
        mode = kwargs.pop("mode", None)
        payload = build_view(self.model(mode), **kwargs)
        if figure:
            self._attach_figure(payload, layout, options)
        return payload

    def _figure_options(
        self, layout: str | None, options: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        """Return the layout of the static figure of a page and the options it takes.

        Without a layout it is the layout the opening theme prefers
        (``okasa.render.choose``). Options that only the viewer reads are left
        out, unless the layout has an option of that name.
        """
        from okasa.layouts import get_layout
        from okasa.render import choose
        from okasa.view.build import viewer_only_options

        theme = options.get("theme") or "paper"
        name = layout or choose(self.spec.kind, None, theme=theme).layout
        accepted = set(get_layout(name).options)
        static = {
            k: v for k, v in options.items() if k not in viewer_only_options() or k in accepted
        }
        return name, static

    def _attach_figure(
        self, payload: ViewPayload, layout: str | None, options: Mapping[str, Any]
    ) -> None:
        """Put the static figure of the layout into the payload, in every carried theme.

        The page then shows the exact figure of the layout beside the
        interactive graph. See :meth:`_figure_options` for the layout and its options.
        """
        from okasa.view.art import figure_art
        from okasa.view.build import carried_themes

        theme = options.get("theme") or "paper"
        name, static = self._figure_options(layout, options)
        themes = carried_themes(theme, options.get("themes"))
        svgs = {key: self.to_svg(None, name, **{**static, "theme": themes[key]}) for key in themes}
        payload.figure = figure_art(name, svgs, payload.assets)
        payload.figure_layout = name

    def view_payload(
        self, layout: str | None = None, *, figure: bool = False, **options: Any
    ) -> dict[str, Any]:
        """Return the payload of the interactive viewer as plain data.

        Options are those of :func:`okasa.view.build_view`, plus ``mode``
        (``concept`` or ``inspect``). With ``figure=True`` the payload also
        carries the static figure of ``layout``, as ``to_html`` writes it. The
        payload holds no array values.
        """
        return self._view(layout, options, figure=figure).model_dump(mode="json")

    def to_html(
        self,
        path: str | Path | None = None,
        layout: str | None = None,
        *,
        interactive: bool = True,
        **options: Any,
    ) -> str:
        """Render to one self-contained HTML file. Write it when a path is given.

        By default the file holds the interactive viewer. It shows the flow as
        an interactive graph, and the static figure of ``layout`` beside it
        (the same figure that ``to_svg`` gives, with ``detail``, ``width`` and
        the layout options). For the graph the layout name is a style hint:
        ``compute`` opens compact and top to bottom, ``blocks`` opens with
        array blocks, any other name opens as cards left to right. Pass
        ``direction``, ``face_style`` or ``theme`` to choose. With
        ``interactive=False`` the page is the basic viewer: a static SVG with
        pan, zoom and node details.
        """
        if interactive:
            from okasa.view.html import to_interactive_html

            html = to_interactive_html(self._view(layout, options, figure=True))
        else:
            from okasa.backends.html import to_html
            from okasa.semantics.export import model_payload

            scene = self.scene(layout, **options)
            html = to_html(scene, model_payload(self.model(options.get("mode"))))
        if path is not None:
            Path(path).write_text(html, encoding="utf-8")
        return html

    def to_png(
        self,
        path: str | Path | None = None,
        layout: str | None = None,
        *,
        scale: float = 2.0,
        caption: str | None = None,
        link: str | None = None,
        **options: Any,
    ) -> bytes:
        """Render to a PNG image with a caption and a link line. Needs the ``export`` extra.

        Google Docs and Slides take a PNG, not an interactive page. The
        caption and the link line are drawn under the figure, in the theme.

        Parameters
        ----------
        scale
            Image pixels per figure pixel.
        caption
            Text under the figure. By default the title. A schematic spec adds
            "Schematic.". ``""`` draws no caption. A plan, which prints its title and the
            word schematic in the figure, has no default caption.
        link
            A web address, for example of a published folder. It adds the line
            ``Interactive view: <URL>``. A PNG has no links, so it is text.
        options
            Render options, as for :meth:`to_svg`.

        Write the file when a path is given. Return the bytes.
        """
        from okasa.backends.raster import caption_text, link_line, svg_to_png, with_caption
        from okasa.backends.svg import to_svg

        link_line(link)  # a wrong link fails before the figure is drawn
        options = dict(options)
        prefix = options.pop("id_prefix", None)
        scene = self.scene(layout, **options)
        meta = self.spec.meta
        if caption is None and isinstance(meta, dict) and meta.get("plan"):
            caption = ""  # the caption would repeat the title of the figure
        text = caption_text(self.spec.title, schematic=self.spec.schematic, caption=caption)
        svg = to_svg(with_caption(scene, text, link), id_prefix=prefix)
        data = svg_to_png(svg, scale=scale)
        if path is not None:
            Path(path).write_bytes(data)
        return data

    def publish(
        self,
        folder: str | Path,
        layout: str | None = None,
        *,
        caption: str | None = None,
        link: str | None = None,
        scale: float = 2.0,
        **options: Any,
    ) -> list[Path]:
        """Write a folder for GitHub Pages or any static host.

        The folder gets ``index.html`` (the page of :meth:`to_html`),
        ``figure.svg``, ``figure.png`` (with caption and link line),
        ``view.json`` (the payload of the page), ``THIRD_PARTY_LICENSES.txt``
        and ``.nojekyll``. Files with these names are replaced. Other files
        stay. Equal input gives equal bytes.

        Parameters
        ----------
        folder
            The folder to write. It is made when missing.
        layout
            Layout of the static figure, as for :meth:`to_html`.
        caption, link, scale
            As for :meth:`to_png`.
        options
            Options of :meth:`to_html`.

        Returns
        -------
        list of Path
            The files written. Without the ``export`` extra ``figure.png`` is
            skipped with a warning, and an older ``figure.png`` is removed.
        """
        import warnings

        from okasa.backends.raster import link_line
        from okasa.view.html import publish_folder

        link_line(link)  # a wrong link fails before anything is written
        payload = self._view(layout, options, figure=True)
        name, static = self._figure_options(layout, options)
        svg = self.to_svg(None, name, **static)
        png: bytes | None
        try:
            png = self.to_png(None, name, scale=scale, caption=caption, link=link, **static)
        except ImportError as error:
            png = None
            warnings.warn(f"{_PNG_SKIPPED}: {error}", UserWarning, stacklevel=2)
        return publish_folder(folder, payload, svg=svg, png=png)

    def to_pdf(
        self, path: str | Path | None = None, layout: str | None = None, **options: Any
    ) -> bytes:
        """Render to a one-page vector PDF of the figure size. Needs the ``export`` extra.

        Write the file when a path is given. Return the bytes.
        """
        from okasa.backends.raster import svg_to_pdf

        data = svg_to_pdf(self.to_svg(None, layout, **options), title=self.spec.title)
        if path is not None:
            Path(path).write_bytes(data)
        return data

    def to_excalidraw(
        self,
        path: str | Path | None = None,
        layout: str | None = None,
        *,
        style: str = "clean",
        **options: Any,
    ) -> str:
        """Export the figure as an Excalidraw scene that stays editable.

        Shapes become Excalidraw shapes. Edges become arrows bound to their
        nodes, so they follow when a node is moved. Text stays text.

        Parameters
        ----------
        style
            ``clean`` for straight strokes, ``hand`` for the hand-drawn look.

        Write the file (``.excalidraw``) when a path is given. Return the JSON text.
        """
        from okasa.backends.excalidraw import dumps_excalidraw, to_excalidraw

        text = dumps_excalidraw(to_excalidraw(self.scene(layout, **options), style=style))
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    def to_mermaid(self, path: str | Path | None = None, *, direction: str = "LR") -> str:
        """Export the graph as Mermaid flowchart text.

        Glyphs, dimension lanes, role colours and checks are lost, and so are couples, overlap,
        ragged sizes, producers and commutation. Use it for a wiki or a README, not as a figure.
        """
        from okasa.backends.mermaid import to_mermaid

        text = to_mermaid(self.model(), direction=direction)
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    def to_dot(self, path: str | Path | None = None, *, direction: str = "LR") -> str:
        """Export the graph in the Graphviz DOT language.

        Glyphs, dimension lanes, role colours and checks are lost, and so are couples, overlap,
        ragged sizes, producers and commutation. Use it to pass a flow to graph tools.
        """
        from okasa.backends.dot import to_dot

        text = to_dot(self.model(), direction=direction)
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    def show(self, layout: str | None = None, **options: Any) -> Figure:
        """Return a figure that displays itself in a notebook."""
        return Figure(self.to_svg(None, layout, **options))

    def widget(self, layout: str | None = None, **options: Any) -> Any:
        """Return the interactive viewer as a notebook widget. Needs the ``widget`` extra.

        The options are those of :meth:`to_html`. With a layout name the widget
        also carries the static figure of that layout, as its Figure view.
        Read ``widget.selected``, ``widget.tracks``, ``widget.positions``,
        ``widget.marks`` and ``widget.notes`` from Python, and set tracks with
        ``widget.track(...)``. ``flow.layout_hints(widget.layout_hints())``
        saves the arrangement into the spec. In marimo wrap it with
        ``mo.ui.anywidget(...)``.
        """
        from okasa.view.html import page_payload
        from okasa.widget import FlowWidget

        payload = self._view(layout, options, figure=layout is not None)
        # The widget runs the committed bundle, so it gets the payload version that bundle reads.
        return FlowWidget(payload=page_payload(payload))

    def compare(
        self, layouts: Sequence[str] | None = None, *, columns: int = 2, **options: Any
    ) -> Grid:
        """Return the same spec drawn with several layouts, side by side.

        Parameters
        ----------
        layouts
            Layout names. All layouts that support this kind of spec by default.
        columns
            Number of columns in the grid.
        options
            Render options for every figure, for example ``detail`` or ``width``.
        """
        names = list(layouts) if layouts is not None else layouts_for(self.spec.kind)
        return Grid({name: self.to_svg(None, name, **options) for name in names}, columns)

    def _repr_svg_(self) -> str:
        return self.to_svg()

    def _repr_html_(self) -> str:
        return svg_to_html(self.to_svg())

    def to_dict(self) -> dict[str, Any]:
        """Return the spec as plain data."""
        return to_dict(self.spec)

    def to_yaml(self) -> str:
        """Return the spec as YAML text."""
        return dumps(self.spec, "yaml")

    def to_json(self) -> str:
        """Return the spec as JSON text."""
        return dumps(self.spec, "json")

    def save(self, path: str | Path) -> Path:
        """Write the spec to a ``.yaml`` or ``.json`` file."""
        return save_spec(self.spec, path)


class Flow(_Renderable):
    """One pipeline, described once and drawn with any layout.

    Parameters
    ----------
    title
        Title of the figure.
    id
        Stable id. Derived from the title by default.
    source
        Short provenance as ``"repository@commit"``.
    dimensions
        Flow-wide facts: name to size, role name or a mapping with ``size``,
        ``role``, ``label`` and ``symbol``.
    roles
        Role overrides, for example ``{"model": "scenario"}``.
    symbols
        Symbols that are not index letters, each ``{symbol, label, value}``,
        for example ``{"symbol": r"\\eta", "label": "risk aversion"}``.

    A new flow is spec version 0.3. A flow read from an older file keeps its
    version until Python sets a 0.3 field on it.
    """

    def __init__(
        self,
        title: str,
        *,
        id: str | None = None,
        subtitle: str | None = None,
        description: str | None = None,
        source: str | None = None,
        provenance: Provenance | Mapping[str, Any] | None = None,
        dimensions: Mapping[str, Any] | None = None,
        roles: Mapping[str, str] | None = None,
        schematic: bool = True,
        symbols: Sequence[SymbolSpec | Mapping[str, Any]] | None = None,
    ) -> None:
        self._head: dict[str, Any] = {
            "id": id or _slug(title).lower(),
            "title": title,
            "subtitle": subtitle,
            "description": description,
            "provenance": _provenance(source, provenance),
            "schematic": schematic,
        }
        self._dimensions: dict[str, Any] = dict(dimensions or {})
        self._roles: dict[str, str] = dict(roles or {})
        self._node_types: dict[str, Any] = {}
        self._runs: RunSet | None = None
        self._plan: Any = None
        self._origin: tuple[Path, FlowSpec] | None = None
        self._declared: Any = None
        self._nodes: list[Any] = []
        self._edges: list[Edge] = []
        self._groups: list[Group] = []
        self._notation: list[str] = []
        self._notes: list[str] = []
        self._caveats: list[str] = []
        self._main_path: list[str] | None = None
        self._meta: dict[str, Any] = {}
        self._symbols: list[Any] = list(symbols or [])
        self._layout_hints: LayoutHints | None = None
        self._schema_version: str = BASE_SCHEMA_VERSION
        self._bindings: dict[str, BoundData] = {}
        self._checks: list[Check] = []
        self._spec: FlowSpec | None = None

    # ------------------------------------------------------------------ building

    @classmethod
    def from_spec(cls, spec: FlowSpec) -> Flow:
        """Wrap an existing spec."""
        flow = cls(spec.title, id=spec.id)
        flow._head.update(
            subtitle=spec.subtitle,
            description=spec.description,
            provenance=spec.provenance,
            schematic=spec.schematic,
        )
        flow._dimensions = dict(spec.dimensions)
        flow._roles = dict(spec.roles)
        flow._node_types = dict(spec.node_types)
        flow._nodes = list(spec.nodes)
        flow._edges = list(spec.edges)
        flow._groups = list(spec.groups)
        flow._notation = list(spec.notation)
        flow._notes = list(spec.notes)
        flow._caveats = list(spec.caveats)
        flow._main_path = list(spec.main_path) if spec.main_path else None
        flow._meta = dict(spec.meta)
        flow._symbols = list(spec.symbols)
        flow._layout_hints = spec.layout_hints
        flow._schema_version = spec.schema_version
        flow._spec = spec
        return flow

    def _auto_id(self, name: str) -> str:
        """Make a node id from its name.

        An id holds ASCII letters, digits, ``_``, ``-`` and ``.``. A name
        without any of these, for example a label in another script, gets
        ``node``, ``node_2``, ``node_3`` in the order of the calls. Pass ``id=``
        to choose a stable id.
        """
        slug = _slug(name)
        if re.search(r"[A-Za-z0-9]", name):
            return slug
        taken = {n.id for n in self._nodes}
        candidate, k = slug, 1
        while candidate in taken:
            k += 1
            candidate = f"{slug}_{k}"
        return candidate

    def _add_node(self, raw: dict[str, Any], inputs: Any) -> str:
        raw = {k: v for k, v in raw.items() if v is not None}
        if any(n.id == raw["id"] for n in self._nodes):
            raise SpecError(
                f"flow {self._head['id']!r}: duplicate node id {raw['id']!r}. "
                "Ids are made from the name. Pass id= to give this node its own id"
            )
        try:
            node = _NODE.validate_python(raw)
        except ValidationError as error:
            lines = "; ".join(
                f"{'.'.join(str(p) for p in e['loc'][1:]) or 'node'}: "
                f"{e['msg'].removeprefix('Value error, ')}"
                for e in error.errors()
            )
            raise SpecError(f"node {raw['id']!r}: {lines}") from None
        self._nodes.append(node)
        self._spec = None
        if isinstance(inputs, Mapping):
            for port, source in inputs.items():
                self.connect(source, node.id, port=str(port))
        else:
            for source in inputs or []:
                self.connect(source, node.id)
        return str(node.id)

    def data(
        self,
        name: str,
        dims: Sequence[str] | None = None,
        *,
        id: str | None = None,
        label: str | None = None,
        sizes: Mapping[str, int | None] | None = None,
        glyph: str | None = None,
        inputs: Sequence[str] | Mapping[str, str] | None = None,
        concept: str | None = None,
        icon: str | None = None,
        **fields: Any,
    ) -> str:
        """Add a data node and return its id.

        Parameters
        ----------
        name
            Name of the node. It is the label, and the id is derived from it.
        dims
            Dimension names in order. ``None`` takes them from the producing operation.
        sizes
            Known sizes for this node. Missing sizes stay unknown.
        glyph
            Registered glyph name, for example ``tensor``, ``matrix``, ``table``.
        inputs
            Nodes that produce this one.
        concept
            Vocabulary id, for example ``raster``. Inferred when unset.
        icon
            Icon reference, ``id`` or ``pack:id``. Stored as ``view.icon``.
        fields
            Other fields of :class:`~okasa.spec.DataNode`, for example ``short``,
            ``normalization``, ``format``, ``units``, ``notes``, ``code``, ``meta``,
            ``symbol``, ``variables``, ``caveats`` and ``config``.
        """
        raw = {
            "kind": "data",
            "id": id or self._auto_id(name),
            "label": label or name,
            "dims": list(dims) if dims is not None else None,
            "sizes": dict(sizes) if sizes else None,
            "glyph": glyph,
            "concept": concept,
            **_with_view(fields, icon),
        }
        return self._add_node(raw, inputs)

    def op(
        self,
        name: str,
        inputs: Sequence[str] | Mapping[str, str] | None = None,
        *,
        id: str | None = None,
        label: str | None = None,
        symbol: str | None = None,
        contract: Mapping[str, str] | None = None,
        reduce: Sequence[str] | str | None = None,
        introduce: Sequence[str] | Mapping[str, int | None] | None = None,
        select: Mapping[str, Any] | None = None,
        rename: Mapping[str, str] | None = None,
        keepdims: bool | Sequence[str] = False,
        quantiles: float | Sequence[float] | None = None,
        unknown: bool = False,
        concept: str | None = None,
        icon: str | None = None,
        **fields: Any,
    ) -> str:
        """Add an operation node and return its id.

        Parameters
        ----------
        inputs
            Input nodes in order. A mapping gives each input a port name.
        symbol
            Operator symbol such as ``Σ``, ``μ``, ``Q``, ``f``, ``Δ``, ``⋈``, or
            notation such as ``\\sum_r``. At most 120 characters.
        contract, reduce, introduce, select, rename, keepdims, quantiles, unknown
            The change of dimensions. See :class:`~okasa.spec.Transform`.
        concept
            Vocabulary id, for example ``contract``. Inferred when unset.
        icon
            Icon reference, ``id`` or ``pack:id``. Stored as ``view.icon``.
        fields
            Other fields of :class:`~okasa.spec.OpNode`, for example ``op``,
            ``formula``, ``short``, ``notes``, ``code``, ``needs``,
            ``needs_normalization``, ``caveats`` and ``config``.
        """
        transform = {
            "contract": dict(contract or {}),
            "reduce": [reduce] if isinstance(reduce, str) else list(reduce or []),
            "introduce": dict(introduce)
            if isinstance(introduce, Mapping)
            else list(introduce or []),
            "select": dict(select or {}),
            "rename": dict(rename or {}),
            "keepdims": keepdims if isinstance(keepdims, bool) else list(keepdims),
            "quantiles": list(quantiles) if isinstance(quantiles, Sequence) else quantiles,
            "unknown": unknown,
        }
        raw = {
            "kind": "op",
            "id": id or self._auto_id(name),
            "label": label or name,
            "symbol": symbol,
            "transform": transform,
            "concept": concept,
            **_with_view(fields, icon),
        }
        return self._add_node(raw, inputs)

    def external(
        self,
        name: str,
        inputs: Sequence[str] | Mapping[str, str] | None = None,
        *,
        id: str | None = None,
        label: str | None = None,
        dims: Sequence[str] | None = None,
        concept: str | None = None,
        icon: str | None = None,
        **fields: Any,
    ) -> str:
        """Add a node for code or a service outside the described repository.

        ``concept``, ``icon`` and the other fields are as in :meth:`data`.
        """
        raw = {
            "kind": "external",
            "id": id or self._auto_id(name),
            "label": label or name,
            "dims": list(dims) if dims is not None else None,
            "concept": concept,
            **_with_view(fields, icon),
        }
        return self._add_node(raw, inputs)

    def connect(
        self,
        source: str,
        target: str,
        *,
        kind: Literal["data", "control", "reference"] | None = None,
        port: str | None = None,
        label: str | None = None,
        dependency: str | None = None,
    ) -> Flow:
        """Add an edge from one node to another.

        Parameters
        ----------
        kind
            ``data`` (default), ``control`` or ``reference``.
        dependency
            Scheduler condition, for example ``afterok``: the target starts only
            after the source ended well. It makes the edge a ``control`` edge.
        """
        try:
            edge = Edge(
                source=source,
                target=target,
                kind=kind or ("control" if dependency else "data"),
                port=port,
                label=label,
                dependency=dependency,
            )
        except ValidationError as error:
            raise SpecError(error.errors()[0]["msg"].removeprefix("Value error, ")) from None
        self._edges.append(edge)
        self._spec = None
        return self

    def group(
        self,
        kind: Literal["stage", "each_of", "one_of"],
        members: Sequence[str],
        *,
        id: str | None = None,
        label: str | None = None,
        sublabel: str | None = None,
        default: str | None = None,
        tag: str | None = None,
    ) -> str:
        """Add a group of nodes and return its id."""
        group_id = id or f"{kind}_{len(self._groups) + 1}"
        try:
            group = Group(
                id=group_id,
                kind=kind,
                members=list(members),
                label=label,
                sublabel=sublabel,
                default=default,
                tag=tag,
            )
        except ValidationError as error:
            raise SpecError(error.errors()[0]["msg"].removeprefix("Value error, ")) from None
        self._groups.append(group)
        self._spec = None
        return group_id

    def stage(self, label: str, members: Sequence[str], **fields: Any) -> str:
        """Add a stage group: a phase of the pipeline."""
        return self.group("stage", members, label=label, **fields)

    def one_of(self, label: str, members: Sequence[str], **fields: Any) -> str:
        """Add a group of alternatives. Only one member is used in a run."""
        return self.group("one_of", members, label=label, **fields)

    def each_of(self, label: str, members: Sequence[str], **fields: Any) -> str:
        """Add a group of parallel members. All of them run."""
        return self.group("each_of", members, label=label, **fields)

    def dimension(self, name: str, size: int | None = None, **fields: Any) -> Flow:
        """Declare flow-wide facts about a dimension.

        Fields: size, size_source, role, label, symbol, units, dtype.
        """
        self._dimensions[name] = DimensionSpec(size=size, **fields)
        self._spec = None
        return self

    def node_type(self, name: str, **fields: Any) -> Flow:
        """Declare a node type in this flow. Nodes use it with ``type=name``.

        Parameters
        ----------
        fields
            Fields of :class:`~okasa.spec.NodeTypeSpec`: ``label``, ``description``,
            ``shape``, ``glyph``, ``face``, ``badges`` and ``inspector``.
        """
        try:
            self._node_types[name] = NodeTypeSpec(**fields)
        except ValidationError as error:
            lines = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'node type'}: "
                f"{e['msg'].removeprefix('Value error, ')}"
                for e in error.errors()
            )
            raise SpecError(f"node type {name!r}: {lines}") from None
        self._spec = None
        return self

    def main_path(self, nodes: Sequence[str]) -> Flow:
        """Set the main line through the flow. Linear layouts follow it.

        By default the main path is the longest path that avoids non-default
        alternatives.
        """
        self._main_path = list(nodes)
        self._spec = None
        return self

    def completeness(self, complete: bool, gaps: Sequence[Mapping[str, Any]] = ()) -> Flow:
        """State whether the flow draws every step of the run.

        The author of a spec states it by hand, as an adapter does. The plan of the flow
        then says ``complete`` or ``incomplete`` in every view. A flow that never calls this
        states nothing.

        Parameters
        ----------
        complete
            True when the flow draws every step the run takes. It is false when a gap is listed.
        gaps
            One mapping for each gap, with ``kind`` (``unknown-op``, ``unknown-key``,
            ``not-modelled`` or ``upstream``), ``text`` and optionally ``step`` (the id of a
            step) and ``key``.
        """
        self._meta["plan"] = {"complete": complete, "gaps": [dict(g) for g in gaps]}
        self._spec = None
        return self

    def note(self, text: str) -> Flow:
        """Add a note that layouts print below the figure."""
        self._notes.append(text)
        self._spec = None
        return self

    def caveat(self, text: str) -> Flow:
        """Add a caveat. Every layout prints it, also in minimal detail.

        Use it for statements that keep the figure honest, for example a step
        that was not found in the source.
        """
        self._caveats.append(text)
        self._spec = None
        return self

    def notation(self, *lines: str) -> Flow:
        """Add lines of notation, for example formulas."""
        self._notation.extend(lines)
        self._spec = None
        return self

    def layout_hints(self, hints: LayoutHints | Mapping[str, Any] | None) -> Flow:
        """Store the opening state of the interactive viewer in the spec.

        The block holds the live arrangement, the direction, the force
        parameters and node positions. The viewer opens with it. ``resolve``
        and every static layout ignore it, so figures stay the same.

        Parameters
        ----------
        hints
            A :class:`~okasa.spec.LayoutHints`, for example from
            ``widget.layout_hints()``, plain data in its shape, or ``None`` to
            remove the block.

        Raises
        ------
        SpecError
            When the hints are not valid or name a node the flow does not have.
        """
        if hints is None:
            self._layout_hints = None
            self._spec = None
            return self
        try:
            value = (
                hints if isinstance(hints, LayoutHints) else LayoutHints.model_validate(dict(hints))
            )
        except ValidationError as error:
            first = error.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "layout_hints"
            raise SpecError(
                f"layout_hints: {where}: {first['msg'].removeprefix('Value error, ')}"
            ) from None
        ids = [n.id for n in self._nodes]
        unknown = [key for key in value.positions if key not in ids]
        if unknown:
            raise SpecError(
                f"layout_hints.positions names unknown node {', '.join(map(repr, unknown))}. "
                f"Nodes: {', '.join(ids) or 'none'}"
            )
        self._layout_hints = value
        self._spec = None
        return self

    @property
    def spec(self) -> FlowSpec:
        """The validated spec of this flow.

        It is version 0.3 when it uses a 0.3 field or is new. A flow read
        from an older file keeps that version otherwise.
        """
        if self._spec is None:
            raw = {
                **{k: v for k, v in self._head.items() if v is not None},
                "kind": "flow",
                "dimensions": self._dimensions,
                "roles": self._roles,
                "node_types": self._node_types,
                "nodes": self._nodes,
                "edges": self._edges,
                "groups": self._groups,
                "notation": self._notation,
                "symbols": self._symbols,
                "notes": self._notes,
                "caveats": self._caveats,
                "main_path": self._main_path,
                "meta": self._meta,
                "layout_hints": self._layout_hints,
            }
            spec = from_dict(raw)
            assert isinstance(spec, FlowSpec)
            older = max(self._schema_version, _EDITED_FLOOR, key=version_key)
            if older != spec.schema_version and not fields_newer_than(spec, older):
                spec = spec.model_copy(update={"schema_version": older})
            self._spec = spec
        return self._spec

    # ------------------------------------------------------------------ inspect

    def bind(self, node: str, data: Any, *, rename: Mapping[str, str] | None = None) -> Flow:
        """Bind a data node to a file. Only metadata is read.

        Parameters
        ----------
        node
            Id of a data or external node.
        data
            A path, a :class:`okasa.data.DataRef` from :func:`okasa.open`, or a
            :class:`~okasa.semantics.BoundData`.
        rename
            File dimension name to spec dimension name, when they differ.
        """
        self.spec.node(node)  # fail early on an unknown id
        if isinstance(data, (str, Path)):
            from okasa.data import open as open_data

            data = open_data(data)
        bound = data if isinstance(data, BoundData) else data.summary()
        self._bindings[node] = bound.renamed(rename or {})
        return self

    def bind_runs(self, runs: RunSet | Mapping[str, Any] | str | Path | None) -> Flow:
        """Attach run records to the flow. Timelines draw them.

        Parameters
        ----------
        runs
            A :class:`~okasa.spec.RunSet`, plain data in its shape, the path of
            a run set file (``.yaml`` or ``.json``), or ``None`` to remove the records.

        Run records describe what a scheduler reported. Nothing is run or queried.
        """
        if isinstance(runs, (str, Path)):
            runs = load_runs(runs)
        elif runs is not None and not isinstance(runs, RunSet):
            try:
                runs = RunSet.model_validate(dict(runs))
            except ValidationError as error:
                first = error.errors()[0]
                where = ".".join(str(p) for p in first["loc"]) or "run set"
                raise SpecError(
                    f"run set: {where}: {first['msg'].removeprefix('Value error, ')}"
                ) from None
        self._runs = runs
        return self

    @property
    def runs(self) -> RunSet | None:
        """The attached run records, or ``None``."""
        return self._runs

    def bind_plan(self, plan: Any) -> Flow:
        """Attach the plan of a run. ``None`` removes it.

        Parameters
        ----------
        plan
            A :class:`okasa.provenance.PlanDocument`, the path of a ``plan.json``
            or an output that holds a plan. Layouts that draw steps, groups,
            levels or sizes in bytes read it. Without one they use a concept
            plan made from the spec.
        """
        if isinstance(plan, (str, Path)):
            from okasa.provenance import find_plan

            found = find_plan(plan)
            if found is None:
                from okasa.provenance.model import RESTAMP

                raise SpecError(f"{plan} holds no okasa plan. {RESTAMP}")
            plan = found
        self._plan = plan
        return self

    @property
    def plan(self) -> Any:
        """The attached plan of a run, or ``None``."""
        return self._plan

    def _declared_plan(self) -> Any:
        """The plan of the spec file this flow was read from, while it is unchanged, else None.

        It holds the sizes the spec declares and no run. A flow that was edited since it was
        read, or has a run plan or bound files attached, has none.
        """
        if self._plan is not None or self._origin is None or self._bindings:
            return None
        path, loaded = self._origin
        if self.spec is not loaded and _content(self.spec) != _content(loaded):
            return None  # edited since it was read: the file no longer says it
        if self._declared is None:
            from okasa.provenance.build import spec_plan

            self._declared = spec_plan(path)
        return self._declared

    def unbind(self, node: str | None = None) -> Flow:
        """Remove the binding of one node, or all bindings and checks."""
        if node is None:
            self._bindings.clear()
            self._checks.clear()
        else:
            self._bindings.pop(node, None)
        return self

    def check(
        self,
        label: str,
        status: bool | str | None = None,
        *,
        node: str | None = None,
        detail: str | None = None,
        key: str | None = None,
    ) -> Flow:
        """Attach the result of a check.

        Parameters
        ----------
        status
            ``True`` for passed, ``False`` for failed, ``None`` for not checked,
            or ``"warn"``.
        node
            The node the check is about. Leave empty for a check on the whole flow.
        key
            The config key the check is about, for example ``data.kind``.
        """
        self._checks.append(Check(label, _status(status), node, detail, key))
        return self

    def report(self) -> str:
        """Return a plain-text report of the bound files and the checks."""
        model = self.model()
        marks = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL", "unknown": "?   "}
        lines = [f"{model.title}", f"mode: {model.mode}"]
        bound = [n for n in model.nodes if n.bound is not None]
        if bound:
            lines.append("bound files:")
            for node in bound:
                assert node.bound is not None
                sizes = ", ".join(f"{d.name} {d.size_text}" for d in node.dims or ())
                lines.append(f"  {node.id:<10} {node.bound.format:<8} {node.bound.name}  ({sizes})")
        lines.append(f"checks ({len(model.checks)}):")
        for check in model.checks:
            where = f"  [{check.node}]" if check.node else ""
            lines.append(f"  {marks[check.status]}  {check.label}{where}")
        if not model.checks:
            lines.append("  none")
        return "\n".join(lines)

    @property
    def bindings(self) -> dict[str, BoundData]:
        """Bound file metadata by node id."""
        return dict(self._bindings)

    def _render_args(self) -> dict[str, Any]:
        return {
            "bindings": self._bindings or None,
            "checks": tuple(self._checks),
            "runs": self._runs,
            "plan": self._plan,
            "file_plan": self._declared_plan(),
        }

    def model(self, mode: Mode | None = None) -> SemanticModel:
        """Resolve the flow: dimensions per node, changes per operation, checks."""
        model = resolve_document(
            self.spec,
            mode=mode,
            bindings=self._bindings or None,
            checks=tuple(self._checks),
            runs=self._runs,
            plan=self._plan,
            file_plan=self._declared_plan(),
        )
        assert isinstance(model, SemanticModel)
        return model

    def __repr__(self) -> str:
        return (
            f"<okasa.Flow {self._head['id']!r}: {len(self._nodes)} nodes, {len(self._edges)} edges>"
        )


class VariantSet(_Renderable):
    """Variants of one pipeline, aligned by shared stages.

    Build one from a spec file with :func:`load`, or from flows with
    :meth:`from_flows`.
    """

    def __init__(self, spec: VariantSetSpec) -> None:
        self._spec = spec

    @classmethod
    def from_flows(
        cls,
        title: str,
        stages: Sequence[str] | Mapping[str, str],
        flows: Mapping[str, Flow],
        *,
        id: str | None = None,
        variant_notes: Mapping[str, str] | None = None,
        baseline: str | None = None,
        **fields: Any,
    ) -> VariantSet:
        """Build a variant set from flows.

        Parameters
        ----------
        stages
            Stage ids in order, or a mapping from stage id to label.
        flows
            Variant id to flow. Data nodes name their stage with ``stage=...``.
        variant_notes
            Variant id to a one-line note.
        fields
            Other fields of the variant set, for example ``subtitle``, ``provenance``,
            ``dimensions``, ``roles`` and ``notes``.
        """
        stage_items = (
            [{"id": k, "label": v} for k, v in stages.items()]
            if isinstance(stages, Mapping)
            else [{"id": s} for s in stages]
        )
        dimensions: dict[str, Any] = {}
        roles: dict[str, str] = {}
        variants = []
        for variant_id, flow in flows.items():
            spec = flow.spec
            dimensions.update(spec.dimensions)
            roles.update(spec.roles)
            variants.append(
                {
                    "id": variant_id,
                    "label": spec.title,
                    "note": (variant_notes or {}).get(variant_id, spec.subtitle),
                    "nodes": spec.nodes,
                    "edges": spec.edges,
                    "groups": spec.groups,
                }
            )
        raw = {
            "kind": "variants",
            "id": id or _slug(title).lower(),
            "title": title,
            "stages": stage_items,
            "baseline": baseline,
            "dimensions": {**dimensions, **fields.pop("dimensions", {})},
            "roles": {**roles, **fields.pop("roles", {})},
            "variants": variants,
            **fields,
        }
        built = from_dict(raw)
        assert isinstance(built, VariantSetSpec)
        return cls(built)

    @property
    def spec(self) -> VariantSetSpec:
        """The validated spec of this variant set."""
        return self._spec

    @property
    def variant_ids(self) -> list[str]:
        return [v.id for v in self._spec.variants]

    def flow(self, variant_id: str) -> Flow:
        """Return one variant as a flow. Flow layouts can draw it."""
        return Flow.from_spec(self._spec.flow(variant_id))

    def model(self, mode: Mode | None = None) -> VariantSetModel:
        """Resolve the variant set."""
        model = resolve_document(self._spec, mode=mode)
        assert isinstance(model, VariantSetModel)
        return model

    def __repr__(self) -> str:
        return f"<okasa.VariantSet {self._spec.id!r}: {len(self._spec.variants)} variants>"


def _content(spec: FlowSpec) -> dict[str, Any]:
    """A spec without what is only presentation: layout hints, and the version they raise."""
    data = to_dict(spec)
    data.pop("layout_hints", None)
    data.pop("schema_version", None)
    return data


def load(path: str | Path) -> Flow | VariantSet:
    """Read a spec file (``.yaml`` or ``.json``).

    Return a flow or a variant set. A file with ``kind: worked-example`` gives a
    :class:`okasa.WorkedExample`: toy values that okasa checks and draws as cell grids
    (``docs/worked-examples.md``). To get that type, call
    :func:`okasa.worked.document.load_worked_example`.
    """
    from okasa.worked.document import load_worked_example, peek_kind

    if peek_kind(path) == "worked-example":
        return load_worked_example(path)  # type: ignore[return-value]
    spec = load_spec(path)
    if isinstance(spec, VariantSetSpec):
        return VariantSet(spec)
    flow = Flow.from_spec(spec)
    flow._origin = (Path(path), spec)  # a spec drawn from a file takes the plan of that file
    return flow
