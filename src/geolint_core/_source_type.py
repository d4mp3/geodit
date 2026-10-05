from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceType:
    """A field type named in its format's own vocabulary, such as an OGR type and subtype."""

    name: str
    subtype: str

    def __str__(self) -> str:
        return f"{self.name}/{self.subtype}"
