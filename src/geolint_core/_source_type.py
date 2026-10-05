from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceType:
    """A field type named in its format's own vocabulary, such as an OGR type and subtype.

    `subtype` is None for a format whose vocabulary has no subtypes.
    """

    name: str
    subtype: str | None

    def __str__(self) -> str:
        return self.name if self.subtype is None else f"{self.name}/{self.subtype}"
