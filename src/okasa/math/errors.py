"""The error of the notation parser."""

from __future__ import annotations


class MathError(ValueError):
    """Notation that cannot be parsed.

    Attributes
    ----------
    message
        What is wrong and what is valid.
    position
        Index of the offending character in the source text.
    source
        The source text, when known.
    command
        The refused command without its backslash, when the error is about one.
    """

    def __init__(
        self, message: str, position: int = 0, source: str = "", command: str | None = None
    ) -> None:
        super().__init__(f"{message} (at position {position})")
        self.message = message
        self.position = position
        self.source = source
        self.command = command

    def in_field(self, node: str, field: str) -> MathError:
        """Return the same error with the node and the field that hold the text."""
        text = f"node {node!r}, field {field!r}: {self.message}"
        return MathError(text, self.position, self.source, self.command)
