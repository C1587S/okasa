"""The ``worked-example`` document: a checked spec that renders like a flow does."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from okasa.layouts import get_layout, layouts_for
from okasa.render import choose, measure_families
from okasa.scene.primitives import Scene
from okasa.scene.text import measured_as
from okasa.spec.worked import WorkedSpec, dumps_worked, load_worked, worked_from_dict
from okasa.worked.evaluate import Checked, check

__all__ = ["WorkedExample", "load_worked_example"]

LAYOUT = "worked-example"
_UNSUPPORTED = (
    "a worked example is drawn as a figure: SVG, PNG or PDF. "
    "It has no viewer page, no nodes and no data to bind"
)


class WorkedExample:
    """A worked example. Draw it with the ``worked-example`` layout.

    Rendering checks every declared result and every invariant first. A figure of
    toy values that is wrong is not drawn: the call raises
    :class:`okasa.worked.WorkedError` and names the cell.

    Parameters
    ----------
    spec
        The validated document, or plain data that validates as one.

    Examples
    --------
    >>> import okasa as dt
    >>> example = dt.load("examples/worked_regionalization/worked.yaml")
    >>> svg = example.to_svg(detail="minimal", width=700)
    """

    def __init__(self, spec: WorkedSpec | dict[str, Any]) -> None:
        from okasa._experimental import experimental

        experimental("worked-example")
        self._spec = spec if isinstance(spec, WorkedSpec) else worked_from_dict(spec)

    @property
    def spec(self) -> WorkedSpec:
        """The validated document."""
        return self._spec

    def check(self) -> Checked:
        """Compute every result exactly and check every invariant. Raise when one is false."""
        return check(self._spec)

    def layouts(self) -> list[str]:
        """Return the names of the layouts that draw a worked example."""
        return layouts_for(self._spec.kind)

    def scene(
        self,
        layout: str | None = None,
        *,
        detail: str = "full",
        theme: Any = "paper",
        width: float | None = None,
        mode: str | None = None,
        icons: str | None = None,
        **options: Any,
    ) -> Scene:
        """Check the example and build its scene.

        Parameters
        ----------
        layout
            ``worked-example``, the only layout, by default.
        detail
            ``full`` or ``minimal``. Minimal draws no shade, no shade key and no code line.
        theme
            ``paper``, ``print``, ``dark`` or ``math``. Other themes are refused.
        width
            Target width in pixels. The row of arrays wraps to it.
        """
        if mode is not None:
            raise ValueError("a worked example has no mode: it reads no data")
        name = layout or LAYOUT
        cls = get_layout(name)
        if self._spec.kind not in cls.supports:
            fitting = ", ".join(layouts_for(self._spec.kind))
            raise ValueError(
                f"layout {name!r} does not draw a worked example. Layouts that do: {fitting}"
            )
        user = {**options, **({"width": width} if width is not None else {})}
        choice = choose(
            self._spec.kind, name, theme=theme, icons=icons, detail=detail, options=user
        )
        if choice.options.get("width") is not None and not choice.options["width"] > 0:
            raise ValueError(f"width must be a positive number of pixels, not {width!r}")
        checked = check(self._spec)
        instance = cls(**{"width": None, **choice.options})
        with measured_as(measure_families(choice.theme)):
            scene = instance.build(checked, detail=choice.detail, theme=choice.theme)  # type: ignore[arg-type]
        scene.meta.setdefault("layout", name)
        scene.meta.setdefault("detail", detail)
        scene.meta.setdefault("spec", self._spec.id)
        if not scene.title:
            scene.title = self._spec.title
        return scene

    def to_svg(
        self, path: str | Path | None = None, layout: str | None = None, **options: Any
    ) -> str:
        """Render to SVG. Write the file when a path is given. Return the SVG text."""
        from okasa.backends.svg import to_svg

        prefix = options.pop("id_prefix", None)
        svg = to_svg(self.scene(layout, **options), id_prefix=prefix)
        if path is not None:
            Path(path).write_text(svg, encoding="utf-8")
        return svg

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
        """Render to a PNG with the caption of the document under it. Needs the ``export`` extra.

        ``caption`` is the ``caption`` of the document by default, without the sentence that the
        values are illustrative, which the footer of the figure says. ``""`` draws none.
        ``""`` draws none.
        """
        from okasa.backends.raster import caption_text, link_line, svg_to_png, with_caption
        from okasa.backends.svg import to_svg

        link_line(link)
        options = dict(options)
        prefix = options.pop("id_prefix", None)
        scene = self.scene(layout, **options)
        if caption is None:
            # the figure's footer already says "Illustrative values. Schematic.": not twice
            words = re.sub(
                r"\s*The values are illustrative( and checked)?\.",
                "",
                self._spec.caption or self._spec.title,
            ).strip()
            text = caption_text(self._spec.title, schematic=False, caption=words)
        else:
            text = caption_text(self._spec.title, schematic=True, caption=caption)
        data = svg_to_png(to_svg(with_caption(scene, text, link), id_prefix=prefix), scale=scale)
        if path is not None:
            Path(path).write_bytes(data)
        return data

    def to_pdf(
        self, path: str | Path | None = None, layout: str | None = None, **options: Any
    ) -> bytes:
        """Render to a one-page vector PDF. Needs the ``export`` extra."""
        from okasa.backends.raster import svg_to_pdf

        data = svg_to_pdf(self.to_svg(None, layout, **options), title=self._spec.title)
        if path is not None:
            Path(path).write_bytes(data)
        return data

    def to_html(self, *args: Any, **options: Any) -> str:
        """Not available: a worked example has no viewer page."""
        raise ValueError(_UNSUPPORTED)

    to_excalidraw = to_mermaid = to_dot = publish = widget = to_html

    def to_dict(self) -> dict[str, Any]:
        """The document as plain data. Values keep their text."""
        import yaml

        data: dict[str, Any] = yaml.safe_load(dumps_worked(self._spec))
        return data

    def to_yaml(self) -> str:
        """The document as YAML text."""
        return dumps_worked(self._spec, "yaml")

    def to_json(self) -> str:
        """The document as JSON text."""
        return dumps_worked(self._spec, "json")

    def save(self, path: str | Path) -> Path:
        """Write the document. The suffix selects YAML or JSON."""
        path = Path(path)
        path.write_text(
            dumps_worked(self._spec, "json" if path.suffix == ".json" else "yaml"), encoding="utf-8"
        )
        return path

    def _repr_svg_(self) -> str:
        return self.to_svg()

    def __repr__(self) -> str:
        return f"WorkedExample({self._spec.id!r}, {len(self._spec.arrays)} arrays)"


def peek_kind(path: str | Path) -> str | None:
    """The ``kind`` of a spec file, or ``None`` when it cannot be read. No validation."""
    import json

    import yaml

    target = Path(path)
    if target.suffix.lower() not in (".yaml", ".yml", ".json"):
        return None
    try:
        text = target.read_text(encoding="utf-8")
        raw = json.loads(text) if target.suffix.lower() == ".json" else yaml.safe_load(text)
    except (OSError, ValueError, yaml.YAMLError):
        return None
    kind = raw.get("kind") if isinstance(raw, dict) else None
    return kind if isinstance(kind, str) else None


def load_worked_example(path: str | Path) -> WorkedExample:
    """Read a worked example file (``.yaml`` or ``.json``)."""
    return WorkedExample(load_worked(path))
