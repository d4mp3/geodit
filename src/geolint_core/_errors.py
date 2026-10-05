from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal


class _StructuredPublicError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self._code = code
        self._message = message
        # Defensive copy + MappingProxyType guarantees deep immutability across public boundaries.
        self._details = MappingProxyType(dict(details or {}))

    @property
    def code(self) -> str:
        return self._code

    @property
    def message(self) -> str:
        return self._message

    @property
    def details(self) -> Mapping[str, object]:
        return self._details


class InvalidValidationRequestError(ValueError, _StructuredPublicError):
    """The Python caller supplied invalid values to the public boundary."""


class ContractValidationError(_StructuredPublicError):
    """Validation Contract bytes were structurally or semantically invalid."""


class ArtifactGenerationError(_StructuredPublicError):
    """A completed Validation Result could not be projected into an artifact."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        artifact_kind: Literal["validation_result_json", "findings_geopackage"],
        details: Mapping[str, object] | None = None,
    ) -> None:
        if artifact_kind not in ("validation_result_json", "findings_geopackage"):
            raise ValueError("Artifact kind is unsupported.")
        super().__init__(code, message, details=details)
        self._artifact_kind = artifact_kind

    @property
    def artifact_kind(self) -> str:
        return self._artifact_kind
