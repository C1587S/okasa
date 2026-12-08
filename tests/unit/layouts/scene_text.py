"""Shared test helper: the texts of a figure without its INCOMPLETE block."""

from __future__ import annotations

from okasa.scene import Box, Group, Scene, Text


def body_texts(scene: Scene) -> list[tuple[Text, Box]]:
    """Every text with its box, except the texts of the gap block of the title."""
    inside: set[int] = set()
    for item, _, _ in scene.walk():
        if isinstance(item, Group) and item.role == "gaps":
            holder = Scene()
            holder.children.append(item)
            inside.update(id(t) for t, _ in holder.texts())
    return [(t, b) for t, b in scene.texts() if id(t) not in inside]
