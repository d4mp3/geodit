from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class TechnicalFailureDiagnostic:
    """Safe diagnostic attached to a Technical Failure."""

    code: str
    message: str
    details: Mapping[str, object]

    def __post_init__(self) -> None:
        # object.__setattr__ bypasses FrozenInstanceError to freeze mappings in frozen dataclasses.
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))


class TechnicalFailure(Exception):
    """Validation could not complete and produced no Validation Result."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        diagnostic: TechnicalFailureDiagnostic | None = None,
    ) -> None:
        super().__init__(message)
        self._code = code
        self._message = message
        self._diagnostic = diagnostic

    @property
    def code(self) -> str:
        return self._code

    @property
    def message(self) -> str:
        return self._message

    @property
    def diagnostic(self) -> TechnicalFailureDiagnostic | None:
        return self._diagnostic


def unexpected_failure(error: Exception) -> TechnicalFailure:
    if isinstance(error, MemoryError):
        code = "engine_resource_exhausted"
        message = "Validation engine resources were exhausted."
    else:
        code = "engine_internal_error"
        message = "Validation engine could not complete."
    return TechnicalFailure(code, message, diagnostic=TechnicalFailureDiagnostic(code, message, {}))
