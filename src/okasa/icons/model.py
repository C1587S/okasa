"""Records of the icon pack system: packs, icons, the ``pack.yaml`` model and the errors.

The file format is the contract. :class:`PackFile` validates a
``pack.yaml``. :class:`IconPack` and :class:`Icon` are the frozen records the
registry hands out. Their SVG text is sanitized and normalized already.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from okasa.scene.primitives import Item

__all__ = [
    "ICON_REF",
    "MAX_ID",
    "PACK_ID",
    "Icon",
    "IconError",
    "IconPack",
    "IconWarning",
    "PackFile",
    "PackIcon",
]

#: A pack id or an icon id: ``[a-z0-9][a-z0-9-]*``.
PACK_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
#: Longest pack id.
MAX_ID = 32
#: An icon reference: ``id`` or ``pack:id``.
ICON_REF = re.compile(r"^([a-z0-9][a-z0-9-]*:)?[a-z0-9][a-z0-9-]*$")


class IconError(ValueError):
    """An icon pack, an icon file or an icon reference is not valid.

    The message names the file and the element or attribute, the pack, or the
    reference, and lists the valid choices where there is a short list.
    """


class IconWarning(UserWarning):
    """A pack loaded with a problem that does not stop it, or a node whose icon is missing."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PackIcon(_Strict):
    """One entry under ``icons`` in ``pack.yaml``.

    Attributes
    ----------
    title
        The plain meaning. Without it the ``title`` element of the file is used.
    tags
        Free words for search.
    """

    title: str | None = Field(default=None, min_length=1)
    tags: list[str] = Field(default_factory=list)


def _check_id(value: str, what: str) -> str:
    if not PACK_ID.match(value):
        raise ValueError(
            f"{what} {value!r} is not valid. Use lower-case letters, digits and '-', "
            f"starting with a letter or a digit"
        )
    return value


class PackFile(_Strict):
    """The ``pack.yaml`` of an icon pack.

    Attributes
    ----------
    format
        Pack format version. Must be 1.
    id
        Pack id, ``[a-z0-9][a-z0-9-]*``, at most 32 characters.
    name
        Name to show. By default the id.
    version
        Raise it when a drawing changes meaning.
    description
        One or two sentences.
    license
        Who made the drawings and under which licence. Required.
    fallback
        Pack used when an id is missing. ``null`` for none.
    grid
        Size of the square view box after normalization.
    stroke
        Nominal stroke width on the grid.
    icons
        Icon id to its entry. Every listed icon needs the file ``<id>.svg``.
    aliases
        Other ids that use one of the icons, for example ``parquet: table``.
    """

    format: Literal[1]
    id: str = Field(max_length=MAX_ID, json_schema_extra={"pattern": PACK_ID.pattern})
    name: str | None = Field(default=None, min_length=1)
    version: int = Field(default=1, ge=1)
    description: str = ""
    license: str = Field(min_length=1)
    fallback: str | None = None
    grid: int = Field(default=24, gt=0, le=1024)
    stroke: float = Field(default=1.5, gt=0)
    icons: dict[str, PackIcon] = Field(
        min_length=1, json_schema_extra={"propertyNames": {"pattern": PACK_ID.pattern}}
    )
    aliases: dict[str, str] = Field(
        default_factory=dict, json_schema_extra={"propertyNames": {"pattern": PACK_ID.pattern}}
    )

    @field_validator("format", mode="before")
    @classmethod
    def _format_one(cls, value: Any) -> Any:
        if value != 1 or isinstance(value, bool):
            raise ValueError(
                f"icon pack format {value!r} is not supported. This version of okasa reads format 1"
            )
        return value

    @field_validator("id")
    @classmethod
    def _valid_id(cls, value: str) -> str:
        return _check_id(value, "pack id")

    @field_validator("fallback")
    @classmethod
    def _valid_fallback(cls, value: str | None) -> str | None:
        return None if value is None else _check_id(value, "fallback pack id")

    @field_validator("icons")
    @classmethod
    def _valid_icons(cls, value: dict[str, PackIcon]) -> dict[str, PackIcon]:
        for key in value:
            _check_id(key, "icon id")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> PackFile:
        for alias, target in self.aliases.items():
            _check_id(alias, "alias")
            if alias in self.icons:
                raise ValueError(f"aliases: {alias!r} is also an icon id. Use one or the other")
            if target not in self.icons:
                raise ValueError(
                    f"aliases: {alias!r} points to {target!r}, which is not listed under icons"
                )
        if self.fallback == self.id:
            raise ValueError(f"fallback: pack {self.id!r} cannot fall back to itself")
        return self


@lru_cache(maxsize=1024)
def _items(svg: str) -> tuple[Any, list[Item]]:
    from okasa.glyphs.custom import sanitize_svg

    return sanitize_svg(svg)


@dataclass(frozen=True)
class Icon:
    """One sanitized, normalized icon.

    Attributes
    ----------
    pack
        Id of the pack that holds it.
    id
        Icon id in the pack.
    title
        The plain meaning: from ``pack.yaml``, else the ``title`` of the file, else the id.
    svg
        The normalized SVG text: ``viewBox="0 0 G G"``, strokes and fills in
        ``currentColor`` or ``none``. The viewer sanitizes it again.
    tags
        Free words for search.
    grid
        Side of the view box.
    """

    pack: str
    id: str
    title: str
    svg: str
    tags: tuple[str, ...] = ()
    grid: int = 24

    @property
    def ref(self) -> str:
        """The qualified reference ``pack:id``."""
        return f"{self.pack}:{self.id}"

    def items(self) -> list[Item]:
        """Return new scene primitives of the icon in grid coordinates, in ``currentColor``."""
        return copy.deepcopy(_items(self.svg)[1])


@dataclass(frozen=True)
class IconPack:
    """One loaded pack. Read it with :func:`okasa.icons.get_pack`.

    Attributes
    ----------
    id, name, version, description, license, fallback, grid, stroke
        As in ``pack.yaml`` (:class:`PackFile`).
    icons
        Icon id to icon, in the order of ``pack.yaml``.
    aliases
        Alias to icon id.
    source
        ``built in``, ``entry point <name> (<module>)`` or ``folder``.
    path
        The pack folder.
    warnings
        Problems that did not stop the load, for example an unlisted SVG file.
    """

    id: str
    name: str
    version: int
    description: str
    license: str
    fallback: str | None
    grid: int
    stroke: float
    icons: Mapping[str, Icon] = field(hash=False)
    aliases: Mapping[str, str] = field(hash=False)
    source: str = "folder"
    path: Path | None = None
    warnings: tuple[str, ...] = ()

    def icon(self, name: str) -> Icon | None:
        """Return the icon of an id or an alias of this pack, or ``None``."""
        found = self.icons.get(name)
        if found is None and name in self.aliases:
            found = self.icons.get(self.aliases[name])
        return found

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.icon(name) is not None
