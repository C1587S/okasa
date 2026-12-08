"""Experimental surfaces: one warning per surface and process."""

from __future__ import annotations

import warnings

__all__ = ["SURFACES", "ExperimentalWarning", "experimental"]


class ExperimentalWarning(UserWarning):
    """A surface that may change or go in any 1.x minor release. See the stability page."""


#: The text of each experimental surface, by key.
SURFACES = {
    "documents": (
        "Reading run documents is experimental. The readers follow a draft contract that "
        "cil_regionalization has not shipped, and may change in a minor release."
    ),
    "worked-example": "The worked-example kind is experimental. It may change in a minor release.",
    "rupestre": (
        "The rupestre layout is experimental. Its look and glyphs may change in a minor release."
    ),
}

_seen: set[str] = set()


def experimental(surface: str) -> None:
    """Warn once per process that ``surface`` is experimental."""
    if surface in _seen:
        return
    warnings.warn(SURFACES[surface], ExperimentalWarning, stacklevel=3)
    _seen.add(surface)
