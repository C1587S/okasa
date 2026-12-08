"""Optional notebook widget. Needs the ``widget`` extra.

The widget runs the same interactive viewer as the standalone page. Python
sends the view payload and the built viewer module. The viewer syncs the
selection and the view state back. Nothing but the payload travels, so no array
value is ever sent. The widget works in Jupyter and in marimo.

Python reads what the reader did from ``view_state``: tracks, moved
nodes, marks and notes. :meth:`FlowWidget.track` sets the tracks from Python.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

try:
    import anywidget
    import traitlets
except ImportError as error:  # pragma: no cover - exercised without the extra
    raise ImportError(
        'okasa.widget needs the "widget" extra. Install it with: pip install "okasa[widget]"'
    ) from error

from okasa.view.html import _load_bundle
from okasa.view.payload import MAX_TRACKS, ViewState

if TYPE_CHECKING:
    from okasa.spec.models import LayoutHints

__all__ = ["FlowWidget"]


class FlowWidget(anywidget.AnyWidget):  # type: ignore[misc]
    """The interactive viewer in a notebook.

    Parameters
    ----------
    payload
        A view payload as plain data, for example ``flow.view_payload()``.

    Attributes
    ----------
    payload
        The view payload. It holds metadata and small summaries only.
    selected
        Id of the selected node, group or edge key, or ``None``. Set it from
        Python to select. A click in the viewer sets it.
    view_state
        State the reader can change: collapsed groups, viewport, tracks, moved
        nodes, marks, notes and so on. It has the shape of ``okasa.view.ViewState``.

    Raises
    ------
    okasa.view.html.ViewerNotBuilt
        When the built viewer is not in the package.
    """

    payload = traitlets.Dict({}).tag(sync=True)
    selected = traitlets.Unicode(None, allow_none=True).tag(sync=True)
    view_state = traitlets.Dict({}).tag(sync=True)

    def __init__(self, payload: dict[str, Any] | None = None, **kwargs: Any) -> None:
        script, style = _load_bundle()
        self._esm = script
        self._css = style
        super().__init__(payload=payload or {}, **kwargs)

    @property
    def node(self) -> dict[str, Any] | None:
        """The payload node of the selection, or ``None``."""
        if not self.selected:
            return None
        for item in self.payload.get("nodes", []):
            if item.get("id") == self.selected:
                return dict(item)
        return None

    @property
    def selection(self) -> Literal["node", "group", "edge"] | None:
        """Kind of the selection: ``node``, ``group`` or ``edge``. ``None`` when unknown."""
        if not self.selected:
            return None
        pools: dict[str, tuple[str, str]] = {
            "nodes": ("id", "node"),
            "groups": ("id", "group"),
            "edges": ("key", "edge"),
        }
        for name, (key, kind) in pools.items():
            if any(item.get(key) == self.selected for item in self.payload.get(name, [])):
                return kind  # type: ignore[return-value]
        return None

    # ------------------------------------------------------------------ read back

    def _state(self) -> ViewState:
        """The view state, validated. A state of the 0.2 viewer is migrated."""
        return ViewState.model_validate(dict(self.view_state))

    @property
    def tracks(self) -> list[str]:
        """Open track ids, in channel order, for example ``["dim:GID_1"]``."""
        return list(self._state().tracks or [])

    @property
    def positions(self) -> dict[str, tuple[float, float]]:
        """Nodes the reader moved: id to ``(x, y)`` in canvas units at zoom 1.

        A pinned collapsed group appears under its group id.
        """
        return {
            key: (float(x), float(y)) for key, (x, y) in (self._state().positions or {}).items()
        }

    @property
    def marks(self) -> dict[str, str]:
        """The reader's colour marks: node id to ``m1`` … ``m4``."""
        return dict(self._state().marks or {})

    @property
    def notes(self) -> dict[str, str]:
        """The reader's notes: node, group or edge id to plain text."""
        return dict(self._state().notes or {})

    def layout_hints(self) -> LayoutHints:
        """Return the arrangement and the moved nodes as layout hints for the spec.

        Pass the result to ``flow.layout_hints(...)``. Positions of groups are
        left out, because layout hints name nodes only.
        """
        nodes = [str(item.get("id")) for item in self.payload.get("nodes", [])]
        return self._state().to_layout_hints(nodes)

    def track(self, *ids: str) -> None:
        """Open these tracks, in channel order. Call it with no id to close every track.

        Parameters
        ----------
        ids
            Track ids of the payload, for example ``"dim:GID_1"``. At most four.

        Raises
        ------
        ValueError
            When an id is not a track of the payload, or when there are more than four.
        """
        known = [str(item.get("id")) for item in self.payload.get("tracks", [])]
        wanted = list(dict.fromkeys(ids))
        listed = ", ".join(known) or "none"
        for track_id in wanted:
            if track_id not in known:
                raise ValueError(f"unknown track {track_id!r}. Tracks of this figure: {listed}")
        if len(wanted) > MAX_TRACKS:
            raise ValueError(f"at most {MAX_TRACKS} tracks are open at once, not {len(wanted)}")
        state = self._state().model_dump(mode="json", exclude_none=True)
        # The viewer applies every key it gets. Its selection stays the one of Python.
        self.view_state = {**state, "tracks": wanted, "selected": self.selected}
