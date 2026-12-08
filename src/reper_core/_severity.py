from __future__ import annotations

from enum import StrEnum


class Severity(StrEnum):
    """Finding severity emitted by a validation Rule."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"

    @property
    def is_blocking(self) -> bool:
        """Return whether a Finding with this severity makes the Verdict FAIL."""

        if self in (Severity.INFO, Severity.WARNING):
            return False
        if self in (Severity.ERROR, Severity.CRITICAL):
            return True
        raise AssertionError(f"Severity '{self}' has no blocking classification.")
